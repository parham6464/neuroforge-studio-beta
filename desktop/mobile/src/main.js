import mqtt from 'mqtt';
import './styles.css';

const PAIR_KEY = 'nf.mobile.pairing.v1';
const DEVICE_KEY = 'nf.mobile.device.v1';
const ROOM_KEY = 'nf.mobile.room.v1';
const AGENT_KEY = 'nf.mobile.agent.v1';
const PROJECT_KEY = 'nf.mobile.project.v1';
const enc = new TextEncoder();
const dec = new TextDecoder();
const TABS = [
  ['chat', 'چت', '💬'],
  ['agents', 'ایجنت‌ها', '🤖'],
  ['projects', 'پروژه‌ها', '📁'],
  ['tasks', 'کارها', '✅'],
  ['more', 'بیشتر', '☰'],
];

const state = {
  pairing: null,
  client: null,
  status: 'idle',
  error: '',
  revoked: false,
  desktopOnline: false,
  snapshot: null,
  projects: [],
  agents: [],
  rooms: new Map(),
  tasks: [],
  runs: [],
  goals: [],
  schedules: [],
  memory: [],
  timeline: [],
  providers: [],
  references: [],
  integrations: { kinds: {}, items: [] },
  approvals: [],
  audit: [],
  workflows: [],
  benchmarks: [],
  infinity: {},
  settings: {},
  filesByProject: {},
  interactions: [],
  activeRoomId: '',
  activeAgentId: 'agt_karen',
  selectedProjectId: '',
  selectedGoalProjectId: '',
  screen: 'chat',
  taskTab: 'runs',
  taskFilterProject: '',
  fileProjectId: '',
  goalProjectId: '',
  scheduleProjectId: '',
  memoryProjectId: '',
  referenceProjectId: '',
  activityFilterProject: '',
  hubProvider: '',
  connectorKind: '',
  moreQuery: '',
  agentsQuery: '',
  draft: '',
  mention: null,
  pending: [],
  pendingAttachments: [],
  uploading: false,
  expandedFolders: {},
  hasMoreByRoom: {},
  loadingOlder: false,
  expandedRuns: {},
  expandedGoalAttempts: {},
  lastSnapshotRequest: 0,
  lastHelloAt: 0,
  waiters: {},
  pendingCloseAfterAck: null,
  toast: '',
  toastTimer: null,
  modal: null,
  modalBusy: false,
  modalError: '',
  sheetOpen: false,
  recording: false,
  recognition: null,
  voiceLang: 'fa-IR',
  booted: false,
  shellRoomId: '',
  lastRenderedScreen: '',
  scrollToBottomOnNext: false,
  attachmentPreview: null,
  relayConnectedOnce: false,
  refreshTimer: null,
};

const $ = (id) => document.getElementById(id);

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
}

function fmtText(value) {
  let text = escapeHtml(value || '');
  text = text.replace(/```([\s\S]*?)```/g, (_m, code) => `<pre>${code}</pre>`);
  text = text.replace(/`([^`]+)`/g, '<code>$1</code>');
  text = text.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  text = text.replace(/^### (.+)$/gm, '<strong class="m-md-h">$1</strong>');
  text = text.replace(/^## (.+)$/gm, '<strong class="m-md-h">$1</strong>');
  text = text.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  return text.replace(/\n/g, '<br>');
}

function fmtTime(value) {
  try {
    return new Date(value).toLocaleTimeString('fa-IR', { hour: '2-digit', minute: '2-digit' });
  } catch {
    return '';
  }
}

function fmtWhen(value) {
  if (!value) return '';
  try {
    const date = new Date(value);
    const diff = Math.max(0, Date.now() - date.getTime());
    if (diff < 60000) return 'همین حالا';
    if (diff < 3600000) return `${Math.round(diff / 60000)} دقیقه پیش`;
    if (diff < 86400000) return `${Math.round(diff / 3600000)} ساعت پیش`;
    return date.toLocaleDateString('fa-IR', { month: 'short', day: 'numeric' });
  } catch {
    return String(value).slice(0, 16);
  }
}

function formatBytes(size) {
  const n = Number(size) || 0;
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

function snippet(text, limit = 120) {
  const clean = String(text || '').replace(/\s+/g, ' ').trim();
  return clean.length > limit ? `${clean.slice(0, limit - 1)}…` : clean;
}

function loadStored(key, fallback = '') {
  try {
    const raw = localStorage.getItem(key);
    return raw !== null && raw !== '' ? raw : fallback;
  } catch {
    return fallback;
  }
}

function saveStored(key, value) {
  try {
    if (value === null || value === undefined || value === '') localStorage.removeItem(key);
    else localStorage.setItem(key, String(value));
  } catch { /* private mode */ }
}

function loadPairing() {
  try {
    const raw = loadStored(PAIR_KEY, '');
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function deviceId() {
  let id = loadStored(DEVICE_KEY, '');
  if (!id) {
    const bytes = crypto.getRandomValues(new Uint8Array(8));
    id = 'dev-' + Array.from(bytes).map((b) => b.toString(16).padStart(2, '0')).join('');
    saveStored(DEVICE_KEY, id);
  }
  return id;
}

function deviceName() {
  const ua = navigator.userAgent || '';
  if (/iPhone/i.test(ua)) return 'iPhone';
  if (/Android/i.test(ua)) return 'Android Phone';
  return 'Phone';
}

function b64urlEncode(bytes) {
  let binary = '';
  const arr = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  for (let i = 0; i < arr.length; i += 1) binary += String.fromCharCode(arr[i]);
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function b64urlDecode(text) {
  const padded = String(text).replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (String(text).length % 4)) % 4);
  const binary = atob(padded);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

function consumePairFragment() {
  const hash = location.hash || '';
  if (!hash.startsWith('#pair=')) return false;
  try {
    const bundle = JSON.parse(dec.decode(b64urlDecode(hash.slice(6))));
    if (!bundle || bundle.v !== 1 || !bundle.broker || !bundle.topic || !bundle.pair || !bundle.secret) throw new Error('bad bundle');
    state.pairing = bundle;
    saveStored(PAIR_KEY, JSON.stringify(bundle));
    history.replaceState(null, '', location.pathname + location.search);
    return true;
  } catch {
    state.error = 'لینک جفت‌سازی ناقص یا نامعتبر است. از دسکتاپ QR تازه بساز.';
    history.replaceState(null, '', location.pathname + location.search);
    return false;
  }
}

async function importKey(secret) {
  const digest = await crypto.subtle.digest('SHA-256', enc.encode('neuroforge-studio-mobile-v1:' + secret));
  return crypto.subtle.importKey('raw', digest, { name: 'AES-GCM' }, false, ['encrypt', 'decrypt']);
}

let cachedKey = null;
async function getKey() {
  if (!cachedKey) cachedKey = await importKey(state.pairing.secret);
  return cachedKey;
}

async function encryptPayload(payload) {
  const key = await getKey();
  const nonce = crypto.getRandomValues(new Uint8Array(12));
  const aad = enc.encode(`${state.pairing.pair}|up`);
  const cipher = await crypto.subtle.encrypt({ name: 'AES-GCM', iv: nonce, additionalData: aad }, key, enc.encode(JSON.stringify(payload)));
  const out = new Uint8Array(12 + cipher.byteLength);
  out.set(nonce, 0);
  out.set(new Uint8Array(cipher), 12);
  return b64urlEncode(out);
}

async function decryptPayload(token) {
  const key = await getKey();
  const bytes = b64urlDecode(token);
  if (bytes.length < 13) throw new Error('short envelope');
  const nonce = bytes.slice(0, 12);
  const cipher = bytes.slice(12);
  const aad = enc.encode(`${state.pairing.pair}|down`);
  const plain = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: nonce, additionalData: aad }, key, cipher);
  return JSON.parse(dec.decode(plain));
}

async function publishEncrypted(payload, qos = 1) {
  if (!state.client || !state.client.connected || !state.pairing) return false;
  try {
    const envelope = await encryptPayload(payload);
    state.client.publish(`${state.pairing.topic}/up`, envelope, { qos });
    return true;
  } catch (err) {
    showError('ارسال پیام رمزنگاری‌شده ممکن نشد: ' + (err?.message || err));
    return false;
  }
}

function setStatus(next) {
  if (state.status === next) return;
  state.status = next;
  renderHeader();
  renderStatusStrip();
}

function connect() {
  if (!state.pairing) return;
  if (state.client) {
    try { state.client.end(true); } catch { /* ignore */ }
  }
  cachedKey = null;
  state.status = 'connecting';
  state.revoked = false;
  renderAll();
  try {
    state.client = mqtt.connect(state.pairing.broker, {
      clientId: 'nfm-' + deviceId().slice(-8) + '-' + Math.random().toString(16).slice(2, 6),
      clean: true,
      keepalive: 30,
      reconnectPeriod: 4000,
      connectTimeout: 12000,
      protocolVersion: 4,
    });
  } catch (err) {
    state.status = 'offline';
    showError('اتصال به رله ممکن نشد: ' + (err?.message || err));
    return;
  }
  state.client.on('connect', async () => {
    state.client.subscribe(`${state.pairing.topic}/down`, { qos: 1 });
    setStatus('online');
    state.lastHelloAt = Date.now();
    await publishEncrypted({ type: 'hello', device_id: deviceId(), device_name: deviceName(), user_agent: (navigator.userAgent || '').slice(0, 180) });
  });
  state.client.on('reconnect', () => setStatus('connecting'));
  state.client.on('close', () => { if (!state.revoked) setStatus('offline'); });
  state.client.on('error', (err) => { showError('خطای رله: ' + (err?.message || 'connection failed')); });
  state.client.on('message', async (_topic, payload) => {
    try {
      const data = await decryptPayload(payload.toString());
      handleIncoming(data);
    } catch {
      // Wrong key / tampered / unrelated message: ignore silently.
    }
  });
}

function requestSnapshot(force = false) {
  const now = Date.now();
  if (!force && now - state.lastSnapshotRequest < 700) return;
  state.lastSnapshotRequest = now;
  publishEncrypted({ type: 'get_snapshot', device_id: deviceId(), device_name: deviceName() });
}

function scheduleSnapshot() {
  if (state.refreshTimer) clearTimeout(state.refreshTimer);
  state.refreshTimer = setTimeout(() => { state.refreshTimer = null; requestSnapshot(true); }, 280);
}

function command(action, extra = {}, timeoutMs = 45000, presetRequestId = '') {
  const requestId = presetRequestId || 'r-' + Math.random().toString(16).slice(2, 10) + Math.random().toString(16).slice(2, 5);
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      if (state.waiters[requestId]) {
        delete state.waiters[requestId];
        reject(new Error('پاسخی از دسکتاپ نرسید. اتصال را بررسی کن.'));
      }
    }, timeoutMs);
    state.waiters[requestId] = {
      resolve: (value) => { clearTimeout(timer); resolve(value); },
      reject: (err) => { clearTimeout(timer); reject(err); },
    };
    publishEncrypted({ type: 'command', device_id: deviceId(), device_name: deviceName(), request_id: requestId, action, ...extra }).then((ok) => {
      if (!ok && state.waiters[requestId]) {
        clearTimeout(timer);
        delete state.waiters[requestId];
        reject(new Error('اتصال به دسکتاپ برقرار نیست.'));
      }
    });
  });
}

async function runAction(action, extra = {}, { closeModal = true, silent = false } = {}) {
  try {
    const result = await command(action, extra);
    if (result?.snapshot) applySnapshot(result.snapshot);
    else requestSnapshot(false);
    if (closeModal) closeModalState();
    if (!silent) flash(result?.accepted === false ? (result.reason || 'انجام نشد') : 'انجام شد');
    return result;
  } catch (err) {
    if (state.modal) {
      state.modalError = err?.message || String(err);
      state.modalBusy = false;
      renderOverlay();
    } else {
      showError(err?.message || String(err));
    }
    throw err;
  }
}

function flash(text) {
  state.toast = text;
  state.error = '';
  renderStatusStrip();
  if (state.toastTimer) clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => { state.toast = ''; renderStatusStrip(); }, 2600);
}

function showError(text) {
  state.error = String(text || 'خطای نامشخص').replace(/^(?:ValueError|KeyError|RuntimeError):\s*/, '');
  state.toast = '';
  renderStatusStrip();
  notify('NeuroForge Studio', state.error, true);
}

function notify(title, body, urgent = false) {
  try {
    if (!('Notification' in window) || Notification.permission !== 'granted') return;
    if (!document.hidden && document.visibilityState === 'visible' && !urgent) return;
    const options = { body: snippet(body, 180), icon: './icons/icon-192.png', badge: './icons/icon-192.png', tag: urgent ? 'nf-error' : 'nf-chat', renotify: true };
    if (navigator.serviceWorker?.ready) navigator.serviceWorker.ready.then((registration) => registration.showNotification(title, options)).catch(() => undefined);
    else new Notification(title, options);
  } catch { /* best-effort */ }
}

// ---------------------------------------------------------------- state
function savedSelectedProject() {
  const id = loadStored(PROJECT_KEY, '');
  return state.projects.some((item) => item.id === id) ? id : (state.projects[0]?.id || '');
}

function applySnapshot(snapshot) {
  if (!snapshot) return;
  state.snapshot = snapshot;
  state.projects = snapshot.projects || [];
  state.agents = snapshot.agents || [];
  state.tasks = snapshot.tasks || [];
  state.runs = snapshot.runs || [];
  state.goals = snapshot.goals || [];
  state.schedules = snapshot.schedules || [];
  state.memory = snapshot.memory || [];
  state.timeline = snapshot.timeline || [];
  state.providers = snapshot.providers || [];
  state.references = snapshot.references || [];
  state.integrations = snapshot.integrations || { kinds: {}, items: [] };
  state.approvals = snapshot.approvals || [];
  state.audit = snapshot.audit || [];
  state.workflows = snapshot.workflows || [];
  state.benchmarks = snapshot.benchmarks || [];
  state.infinity = snapshot.infinity || {};
  state.settings = snapshot.settings || {};
  state.filesByProject = snapshot.files_by_project || {};
  state.interactions = (snapshot.interactions || []).filter((item) => item && item.status === 'waiting');

  const nextRooms = new Map();
  for (const room of snapshot.rooms || []) {
    const existing = state.rooms.get(room.id);
    const messages = new Map();
    for (const message of room.messages || []) messages.set(message.id, message);
    if (existing && existing.messages) {
      for (const message of existing.messages) if (!messages.has(message.id)) messages.set(message.id, message);
    }
    const merged = Array.from(messages.values()).sort((a, b) => String(a.created_at).localeCompare(String(b.created_at)) || String(a.id).localeCompare(String(b.id)));
    state.hasMoreByRoom[room.id] = Number(room.message_count || 0) > merged.length || merged.length >= 16;
    nextRooms.set(room.id, { ...room, messages: merged });
  }
  for (const [id, room] of state.rooms) if (!nextRooms.has(id) && String(id).startsWith('__')) nextRooms.set(id, room);
  state.rooms = nextRooms;

  if (!state.activeRoomId || !state.rooms.has(state.activeRoomId)) {
    const directKaren = Array.from(state.rooms.values()).find((room) => room.name === 'Direct: Karen');
    state.activeRoomId = directKaren ? directKaren.id : (Array.from(state.rooms.values())[0]?.id || '');
  }
  if (state.activeRoomId) saveStored(ROOM_KEY, state.activeRoomId);
  const savedAgent = loadStored(AGENT_KEY, 'agt_karen');
  state.activeAgentId = state.agents.some((agent) => agent.id === savedAgent) ? savedAgent : (state.agents.find((agent) => agent.super_agent)?.id || 'agt_karen');
  if (!state.selectedProjectId || !state.projects.some((project) => project.id === state.selectedProjectId)) state.selectedProjectId = savedSelectedProject();
  if (!state.fileProjectId || !state.projects.some((project) => project.id === state.fileProjectId)) state.fileProjectId = state.selectedProjectId;
  if (!state.goalProjectId || !state.projects.some((project) => project.id === state.goalProjectId)) state.goalProjectId = state.selectedProjectId;
  if (!state.scheduleProjectId) state.scheduleProjectId = state.selectedProjectId;
  if (!state.memoryProjectId) state.memoryProjectId = state.selectedProjectId;
  if (!state.referenceProjectId) state.referenceProjectId = state.selectedProjectId;
  if (!state.taskFilterProject) state.taskFilterProject = state.selectedProjectId;
  state.pending = [];
  state.desktopOnline = true;
  if (state.status !== 'online') state.status = 'online';
  // Preserve focus/draft when a snapshot arrives while typing in chat.
  const active = document.activeElement;
  const typingInChat = active && active.id === 'mInput' && state.screen === 'chat';
  const draft = typingInChat ? active.value : state.draft;
  renderAll();
  if (typingInChat) {
    const input = $('mInput');
    if (input) { input.value = draft; state.draft = draft; autoGrow(input); input.focus(); }
  }
}

function activeRoom() {
  return state.rooms.get(state.activeRoomId) || null;
}

function currentAgent() {
  return state.agents.find((agent) => agent.id === state.activeAgentId) || state.agents.find((agent) => agent.super_agent) || state.agents[0] || null;
}

function goalFor(projectId) {
  return state.goals.find((goal) => goal.project_id === projectId) || null;
}

function upsertMessage(message) {
  if (!message || !message.id) return;
  let room = state.rooms.get(message.room_id);
  if (!room) {
    const directAgent = state.agents.find((agent) => agent.id === message.sender_id);
    room = {
      id: message.room_id, name: directAgent ? `Direct: ${directAgent.name}` : 'Chat', project_id: null, project_name: '',
      kind: 'personal', category: 'Direct', agent_ids: directAgent ? [directAgent.id] : [], messages: [], message_count: 0,
    };
    state.rooms.set(room.id, room);
  }
  const index = (room.messages || []).findIndex((item) => item.id === message.id);
  if (index >= 0) room.messages[index] = { ...room.messages[index], ...message };
  else room.messages = [...(room.messages || []), message];
  room.messages.sort((a, b) => String(a.created_at).localeCompare(String(b.created_at)) || String(a.id).localeCompare(String(b.id)));
  room.message_count = Math.max(Number(room.message_count || 0), room.messages.length);
  room.last_message_at = message.created_at || room.last_message_at;
  if (state.activeRoomId === message.room_id && state.screen === 'chat') {
    state.scrollToBottomOnNext = true;
    renderChatMessages();
  }
}

function enterRevokedState() {
  state.revoked = true;
  state.pairing = null;
  cachedKey = null;
  saveStored(PAIR_KEY, '');
  try { state.client?.end(true); } catch { /* ignore */ }
}

function handleIncoming(data) {
  if (!data || typeof data !== 'object') return;
  switch (data.type) {
    case 'desktop_status':
      state.desktopOnline = Boolean(data.online);
      if (data.online) {
        state.error = '';
        if (Date.now() - (state.lastHelloAt || 0) > 2500) {
          state.lastHelloAt = Date.now();
          publishEncrypted({ type: 'hello', device_id: deviceId(), device_name: deviceName(), user_agent: (navigator.userAgent || '').slice(0, 180) });
        }
      }
      renderHeader();
      renderStatusStrip();
      break;
    case 'welcome':
      state.error = '';
      state.revoked = false;
      state.shellRoomId = '';
      applySnapshot(data.snapshot);
      break;
    case 'snapshot':
      applySnapshot(data.snapshot);
      break;
    case 'ack': {
      const result = data.result || {};
      const waiter = state.waiters[data.request_id];
      if (waiter) {
        delete state.waiters[data.request_id];
        if (result.error) waiter.reject(new Error(result.error));
        else waiter.resolve(result);
      }
      state.pending = state.pending.filter((item) => item.request_id !== data.request_id);
      if (result.snapshot) applySnapshot(result.snapshot);
      else if (result.room_id && result.action === 'chat' && !state.activeRoomId) {
        state.activeRoomId = result.room_id;
        saveStored(ROOM_KEY, state.activeRoomId);
      }
      if (state.screen === 'chat') {
        renderChatMessages();
        renderComposerState();
      }
      if (!result.snapshot) requestSnapshot(false);
      break;
    }
    case 'error': {
      const message = String(data.error || 'خطای نامشخص').replace(/^(?:ValueError|KeyError|RuntimeError):\s*/, '');
      const waiter = state.waiters[data.request_id];
      if (waiter) {
        delete state.waiters[data.request_id];
        waiter.reject(new Error(message));
      }
      if (message.toLowerCase().includes('revoked')) {
        enterRevokedState();
        renderAll();
        break;
      }
      // If an earlier command timed out, do not nag the user about its late error.
      if (data.request_id && !waiter) break;
      showError(message);
      renderOverlay();
      break;
    }
    case 'revoked':
      if (data.device_id && data.device_id !== deviceId()) break;
      enterRevokedState();
      renderAll();
      break;
    case 'event':
      handleEvent(data.event);
      break;
    case 'pong':
      state.desktopOnline = true;
      renderHeader();
      break;
    default:
      break;
  }
}

function handleEvent(event) {
  if (!event || !event.type) return;
  const payload = event.payload || {};
  switch (event.type) {
    case 'message.created':
    case 'agent.reply': {
      const message = payload.message || (payload.id && payload.room_id ? payload : null);
      if (!message) break;
      upsertMessage(message);
      if (message.sender_type === 'agent' && !['subagent_message', 'subagent_cleanup'].includes(message.kind) && message.sender_name !== 'Reference Learning') {
        notify(message.sender_name || 'ایجنت', message.content || 'پیام جدید', false);
      }
      if (state.screen === 'agents' || state.screen === 'projects') renderScreen();
      break;
    }
    case 'run.updated': {
      const run = payload.run;
      if (!run) break;
      const index = state.runs.findIndex((item) => item.id === run.id);
      if (index >= 0) state.runs[index] = { ...state.runs[index], ...run };
      else state.runs.unshift(run);
      state.runs.sort((a, b) => String(b.created_at || '').localeCompare(String(a.created_at || '')));
      state.runs = state.runs.slice(0, 20);
      if (run.status === 'failed' && run.meta?.last_retry) notify('اجرا ناموفق شد', run.summary || 'مدل پاسخ نداد', true);
      if (['tasks', 'goals'].includes(state.screen)) renderScreen();
      else if (state.screen === 'chat') renderChatLiveRun();
      break;
    }
    case 'agent.retry': {
      const run = state.runs.find((item) => item.id === payload.run_id);
      if (run) run.meta = { ...(run.meta || {}), last_retry: { attempt: payload.attempt, error: payload.error } };
      if (['tasks', 'goals', 'chat'].includes(state.screen)) renderScreen();
      break;
    }
    case 'interaction.created':
    case 'interaction.updated': {
      const interaction = payload.interaction;
      if (interaction) {
        if (interaction.status === 'waiting') {
          const idx = state.interactions.findIndex((item) => item.id === interaction.id);
          if (idx >= 0) state.interactions[idx] = interaction;
          else state.interactions.unshift(interaction);
          state.interactions = state.interactions.filter((item) => item.status === 'waiting').slice(0, 20);
          notify('نیاز به پاسخ تو', interaction.title || interaction.prompt || 'تعامل در انتظار پاسخ', false);
        } else {
          state.interactions = state.interactions.filter((item) => item.id !== interaction.id);
        }
      }
      if (state.screen === 'chat') renderChatMessages();
      else if (state.screen === 'more' || state.screen === 'tasks') renderScreen();
      break;
    }
    case 'goal.updated':
    case 'settings.changed':
    case 'agents.changed':
    case 'rooms.changed':
    case 'projects.changed':
    case 'mobile.changed':
    case 'references.changed':
    case 'integrations.changed':
    case 'approvals.changed':
    case 'tasks.changed':
    case 'timeline':
    case 'dispatch.error':
      scheduleSnapshot();
      break;
    case 'browser.open.requested':
      if (payload.url) flash('مرورگر Studio در دسکتاپ باز شد.');
      break;
    default:
      break;
  }
}

// ---------------------------------------------------------------- shell & rendering
function renderHeader() {
  const node = $('mHeader');
  if (!node) return;
  const online = state.status === 'online' && state.desktopOnline;
  const label = online ? 'Connected' : state.status === 'connecting' ? 'Connecting…' : 'Offline';
  const perm = 'Notification' in window ? Notification.permission : 'unsupported';
  node.innerHTML = `
    <div class="m-brand">
      <div class="m-logo">NF<span>•</span></div>
      <div><strong>NeuroForge Studio</strong><small>${escapeHtml(state.pairing?.label || 'NeuroForge Studio')} · Mobile Workspace</small></div>
    </div>
    <div class="m-header-right">
      <span class="m-online ${online ? 'on' : 'off'}"><i></i>${label}</span>
      <button type="button" class="m-icon-btn" data-act="refresh" title="به‌روزرسانی" aria-label="Refresh workspace snapshot">⟳</button>
      <button type="button" class="m-icon-btn" data-act="notify" title="اعلان‌ها" aria-label="Enable notifications">${perm === 'granted' ? '🔔' : '🔕'}</button>
      <button type="button" class="m-icon-btn" data-act="settings" title="تنظیمات" aria-label="Open settings">⚙︎</button>
    </div>`;
}

function renderStatusStrip() {
  const node = $('mStatus');
  if (!node) return;
  let html = '';
  if (state.error) {
    html = `<div class="m-status-strip error"><span>${escapeHtml(state.error)}</span><button type="button" data-act="clear-error">بستن</button></div>`;
  } else if (state.toast) {
    html = `<div class="m-status-strip ok"><span>${escapeHtml(state.toast)}</span></div>`;
  } else if (state.status !== 'online') {
    html = `<div class="m-status-strip"><span>اتصال به رلهٔ رمزنگاری‌شده…</span><button type="button" data-act="reconnect">تلاش دوباره</button></div>`;
  } else if (!state.desktopOnline) {
    html = `<div class="m-status-strip"><span>رله وصل است؛ منتظر روشن‌بودن NeuroForge Studio روی کامپیوتر…</span><button type="button" data-act="reconnect">تلاش دوباره</button></div>`;
  }
  node.innerHTML = html;
}

function renderAll() {
  const root = $('app');
  if (state.revoked) { renderRevoked(root); return; }
  if (!state.pairing) { renderNoPairing(root); return; }
  if (!state.booted || !$('mScreen')) {
    root.innerHTML = `
      <div class="m-app" id="mShell">
        <header class="m-header" id="mHeader"></header>
        <div id="mStatus"></div>
        <main class="m-screen" id="mScreen"></main>
        <nav class="m-tabbar" id="mTabbar" aria-label="بخش‌های اصلی"></nav>
        <div id="mOverlay"></div>
        <div id="mSheet"></div>
      </div>`;
    state.booted = true;
  }
  renderHeader();
  renderStatusStrip();
  renderTabbar();
  renderScreen();
  renderOverlay();
  renderSheet();
}

function renderNoPairing(root) {
  state.booted = false;
  root.innerHTML = `
    <div class="m-gate">
      <div class="m-gate-orb"><span>N</span></div>
      <h1>NeuroForge Mobile</h1>
      <p class="m-gate-lead">در کامپیوتر <strong>NeuroForge Studio</strong> را باز کن، به بخش <strong>Mobile</strong> برو و QR را با دوربین گوشی اسکن کن. بعد از جفت‌سازی، همهٔ امکانات Studio را روی گوشی داری: چت، ایجنت‌ها، پروژه‌ها، فایل‌ها، تسک‌ها، حالت هدف، ابزارها و تنظیمات.</p>
      <div class="m-gate-card">
        <strong>اتصال امن و بدون حساب</strong>
        <span>QR فقط یک بار نمایش داده می‌شود و کلید ۲۵۶ بیتی را مستقیم روی دو دستگاه نگه می‌دارد؛ پیام‌ها با AES-256-GCM رمزنگاری می‌شوند و هیچ کلیدی روی سرور ذخیره نمی‌شود.</span>
      </div>
      <div class="m-gate-grid">
        <div><strong>چت + پرامپت</strong><small>متن، عکس و منشن @ایجنت</small></div>
        <div><strong>ایجنت و Subagent</strong><small>ساخت، ویرایش مدل و چت شخصی</small></div>
        <div><strong>فایل و تسک</strong><small>درخت فایل، Task Board و todo</small></div>
        <div><strong>هدف و ابزارها</strong><small>Goal Mode، زمان‌بندی، حافظه</small></div>
      </div>
      ${state.error ? `<div class="m-alert">${escapeHtml(state.error)}</div>` : ''}
      <div class="m-gate-foot">End-to-end encrypted commands · AES-256-GCM · اجرای واقعی روی کامپیوتر خودت</div>
    </div>`;
}

function renderRevoked(root) {
  state.booted = false;
  root.innerHTML = `
    <div class="m-gate">
      <div class="m-gate-orb revoked"><span>!</span></div>
      <h1>Pairing revoked</h1>
      <p class="m-gate-lead">این گوشی از NeuroForge Studio حذف شد یا کلید جفت‌سازی از دسکتاپ عوض شد.</p>
      <div class="m-gate-card"><strong>دوباره جفت کن</strong><span>روی کامپیوتر Studio → Mobile را باز کن و QR جدید را اسکن کن. گفتگوها و داده‌ها روی دسکتاپ سالم می‌مانند.</span></div>
      <div class="m-gate-foot">NeuroForge Studio Mobile</div>
    </div>`;
}

function renderTabbar() {
  const node = $('mTabbar');
  if (!node) return;
  const activeRoot = ['chat', 'agents', 'projects', 'tasks'].includes(state.screen) ? state.screen : 'more';
  node.innerHTML = TABS.map(([id, label, icon]) => `
    <button type="button" class="m-tab ${activeRoot === id ? 'active' : ''}" data-nav="${id}" aria-current="${activeRoot === id ? 'page' : undefined}">
      <span class="m-tab-icon">${icon}</span><span>${label}</span>
      ${id === 'tasks' && state.runs.some((run) => ['running', 'waiting_input'].includes(run.status)) ? '<i class="m-tab-dot"></i>' : ''}
    </button>`).join('');
}

function navigate(screen) {
  state.screen = screen;
  state.error = '';
  if (screen === 'files' && !state.fileProjectId) state.fileProjectId = state.selectedProjectId || state.projects[0]?.id || '';
  if (screen === 'goals' && !state.goalProjectId) state.goalProjectId = state.selectedProjectId || state.projects[0]?.id || '';
  renderAll();
}

function renderScreen() {
  const node = $('mScreen');
  if (!node) return;
  const screen = state.screen;
  if (screen === 'chat') { renderChatScreen(node); return; }
  if (screen === 'agents') { node.innerHTML = agentsScreenHtml(); return; }
  if (screen === 'projects') { node.innerHTML = projectsScreenHtml(); return; }
  if (screen === 'tasks') { node.innerHTML = tasksScreenHtml(); return; }
  if (screen === 'more') { node.innerHTML = moreScreenHtml(); return; }
  if (screen === 'files') { node.innerHTML = filesScreenHtml(); return; }
  if (screen === 'goals') { node.innerHTML = goalsScreenHtml(); return; }
  if (screen === 'activity') { node.innerHTML = activityScreenHtml(); return; }
  if (screen === 'schedules') { node.innerHTML = schedulesScreenHtml(); return; }
  if (screen === 'memory') { node.innerHTML = memoryScreenHtml(); return; }
  if (screen === 'references') { node.innerHTML = referencesScreenHtml(); return; }
  if (screen === 'hub') { node.innerHTML = hubScreenHtml(); return; }
  if (screen === 'connectors') { node.innerHTML = connectorsScreenHtml(); return; }
  if (screen === 'workflows') { node.innerHTML = workflowsScreenHtml(); return; }
  if (screen === 'privacy') { node.innerHTML = privacyScreenHtml(); return; }
  if (screen === 'infinity') { node.innerHTML = infinityScreenHtml(); return; }
  if (screen === 'browser') { node.innerHTML = browserScreenHtml(); return; }
  node.innerHTML = moreScreenHtml();
}

function screenHead(title, subtitle, actions = '') {
  return `<div class="m-page-head"><div class="grow"><h2>${title}</h2>${subtitle ? `<p>${subtitle}</p>` : ''}</div><div class="m-page-actions">${actions}</div></div>`;
}

function projectOptions(selectedId) {
  return state.projects.map((project) => `<option value="${escapeHtml(project.id)}" ${project.id === selectedId ? 'selected' : ''}>${escapeHtml(project.name)}</option>`).join('');
}

function selectProject(projectId) {
  if (!projectId) return;
  state.selectedProjectId = projectId;
  saveStored(PROJECT_KEY, projectId);
}

// ---------------------------------------------------------------- chat
function activeInteractionsForRoom(roomId) {
  return state.interactions.filter((item) => item.status === 'waiting' && (!item.room_id || item.room_id === roomId));
}

function rootAgentChips() {
  const visible = state.agents.filter((agent) => !agent.internal);
  return visible.map((agent) => `
    <button type="button" class="m-agent-chip ${agent.id === state.activeAgentId ? 'active' : ''} ${agent.super_agent ? 'super' : ''} ${agent.subagent ? 'subagent' : ''}" data-act="select-agent" data-agent-id="${escapeHtml(agent.id)}" role="tab" aria-selected="${agent.id === state.activeAgentId}">
      <span class="m-agent-dot ${agent.status === 'working' ? 'working' : ''}"></span>
      <strong>${agent.super_agent ? '♛ ' : ''}${escapeHtml(agent.name)}</strong>
      <small>${agent.subagent ? 'subagent' : escapeHtml(agent.status === 'working' ? 'working' : agent.role || 'Agent')}</small>
    </button>`).join('');
}

function chatHeaderHtml(room) {
  if (!room) return '';
  const project = state.projects.find((item) => item.id === room.project_id);
  const memberCount = (room.agent_ids || []).length;
  return `
    <div class="m-chat-bar">
      <div class="grow">
        <strong class="truncate">${escapeHtml(room.name)}</strong>
        <small class="truncate">${escapeHtml(room.project_name || project?.name || '')} · ${escapeHtml(room.category || room.kind || 'Chat')} · ${memberCount} agent${memberCount === 1 ? '' : 's'}</small>
      </div>
      <button type="button" class="m-pill-btn" data-act="chat-goal" data-project-id="${escapeHtml(room.project_id || '')}" title="حالت هدف">🎯 هدف</button>
      <button type="button" class="m-pill-btn" data-act="chat-files" data-project-id="${escapeHtml(room.project_id || '')}" title="فایل‌ها">📁 فایل‌ها</button>
    </div>`;
}

function renderChatScreen(node) {
  const room = activeRoom();
  const hasMore = Boolean(state.hasMoreByRoom[state.activeRoomId]);
  node.innerHTML = `
    <div class="m-chat-screen">
      <div class="m-scroll" id="mScroll">
        <div class="m-agent-strip" id="mAgentStrip" role="tablist" aria-label="ایجنت‌ها">${rootAgentChips()}</div>
        ${chatHeaderHtml(room)}
        <div class="m-history-row">${hasMore ? `<button type="button" class="m-history-btn" data-act="history-older" ${state.loadingOlder ? 'disabled' : ''}>${state.loadingOlder ? 'در حال بارگذاری…' : '↑ بارگذاری پیام‌های قدیمی‌تر'}</button>` : (room ? '<span class="m-history-start">شروع این گفتگو</span>' : '')}</div>
        <div id="mIntro"></div>
        <div class="m-messages" id="mMessages"></div>
        <div id="mInteractions"></div>
        <div id="mChatLive"></div>
      </div>
      <div id="mComposer"></div>
    </div>`;
  renderChatMessages();
  renderComposer();
  renderChatLiveRun();
  const scroller = $('mScroll');
  if (scroller) {
    scroller.addEventListener('scroll', onChatScroll, { passive: true });
    if (state.scrollToBottomOnNext || !state.chatScrollRoom || state.chatScrollRoom !== state.activeRoomId) {
      state.chatScrollRoom = state.activeRoomId;
      requestAnimationFrame(() => { scroller.scrollTop = scroller.scrollHeight; });
    }
  }
  state.scrollToBottomOnNext = false;
}

function onChatScroll() {
  const scroller = $('mScroll');
  if (!scroller) return;
  if (scroller.scrollTop > 70) return;
  if (!state.loadingOlder && state.hasMoreByRoom[state.activeRoomId]) void loadOlderMessages();
}

function renderChatIntro() {
  const intro = $('mIntro');
  if (!intro) return;
  const room = activeRoom();
  const messages = room ? [...(room.messages || [])] : [];
  const pending = state.pending;
  const agent = currentAgent();
  if (messages.length === 0 && pending.length === 0) {
    intro.innerHTML = `
      <div class="m-welcome">
        <div class="m-welcome-orb">${agent?.super_agent ? 'N' : escapeHtml((agent?.name || 'N').slice(0, 1))}</div>
        <h2>${agent?.super_agent ? 'سلام! من کارن هستم' : escapeHtml(agent?.name || 'NeuroForge Studio')}</h2>
        <p>${agent?.super_agent ? 'پیام بده، عکس پیست کن، یا با @ ایجنت‌های دیگر را به همین گفتگو اضافه کن. دستورها روی کامپیوتر تو اجرا می‌شوند و NeuroForge همیشه همراه پاسخ‌هاست.' : escapeHtml(`${agent?.role || 'Agent'} · ${agent?.model || agent?.engine || ''}`)}</p>
        <div class="m-quick-row">
          <button type="button" data-act="quick" data-text="وضعیت همه ایجنت‌ها و کارها را بگو">وضعیت تیم</button>
          <button type="button" data-act="quick" data-text="فایل‌های پروژه را نشان بده">فایل‌های پروژه</button>
          <button type="button" data-act="quick" data-text="پروژه را تحلیل کن">تحلیل پروژه</button>
        </div>
      </div>`;
  } else {
    intro.innerHTML = '';
  }
}

function messageHtml(message) {
  const isUser = message.sender_type === 'user';
  const isSystem = message.sender_type === 'system';
  const artifact = message.artifact || {};
  const failed = artifact.ok === false;
  const isPeer = message.kind === 'peer_message' || message.kind === 'handoff';
  if (isSystem) return `<div class="m-sys-msg">${fmtText(message.content)}</div>`;
  const attachments = (message.attachments || []).map((att) => `
    <span class="m-att-chip-wrap">
      <button type="button" class="m-att-chip" data-act="att-view" data-att-id="${escapeHtml(att.id)}" title="پیش‌نمایش ${escapeHtml(att.name)}">📎 ${escapeHtml(att.name)} <small>${formatBytes(att.size)}</small></button>
      <button type="button" class="m-att-dl" data-act="att-download" data-att-id="${escapeHtml(att.id)}" aria-label="دانلود ${escapeHtml(att.name)}">⬇</button>
    </span>`).join('');
  const retry = artifact.evidence?.neuroforge_advisory?.mode ? ' · NeuroForge ✓' : '';
  return `
    <div class="m-msg ${isUser ? 'user' : 'agent'} ${failed ? 'failed' : ''} ${isPeer ? 'peer' : ''} ${message.pending ? 'pending' : ''}" data-message-id="${escapeHtml(message.id)}">
      ${!isUser ? `<div class="m-msg-head"><strong>${escapeHtml(message.sender_name)}</strong>${isPeer ? `<span class="m-tag">${message.kind === 'handoff' ? 'handoff' : 'agent chat'}</span>` : ''}${failed ? '<span class="m-tag failed">ناموفق</span>' : ''}<time>${fmtTime(message.created_at)}</time></div>` : ''}
      <div class="m-bubble">${fmtText(message.content)}${retry ? `<div class="m-msg-meta">${retry}</div>` : ''}</div>
      ${attachments ? `<div class="m-msg-attachments">${attachments}</div>` : ''}
      ${message.pending ? '<div class="m-msg-pending">در حال ارسال امن…</div>' : ''}
    </div>`;
}

function interactionHtml(item) {
  const waiting = item.status === 'waiting';
  const kindLabel = item.kind === 'approval' ? 'نیاز به اجازه' : item.kind === 'login' ? 'نیاز به اتصال' : 'پرسش از تو';
  let body = '';
  if (waiting && item.kind === 'question') {
    body = `<form class="m-question-form" data-interaction-form="${escapeHtml(item.id)}"><input class="m-question-input" name="answer" placeholder="پاسخ خود را بنویس…" autocomplete="off" /><button type="submit">ارسال</button></form>`;
  } else if (waiting && item.kind === 'login') {
    body = `<div class="m-interaction-actions"><button type="button" class="primary" data-interaction-action="done" data-interaction="${escapeHtml(item.id)}">انجام شد — وارد شدم</button><button type="button" data-interaction-action="cancel" data-interaction="${escapeHtml(item.id)}">لغو</button></div>`;
  } else if (waiting && item.kind === 'approval') {
    body = `<div class="m-interaction-actions"><button type="button" class="primary" data-interaction-action="approve" data-interaction="${escapeHtml(item.id)}">تأیید و اجرا</button><button type="button" data-interaction-action="deny" data-interaction="${escapeHtml(item.id)}">رد</button></div>`;
  } else if (!waiting) {
    body = `<div class="m-interaction-state">${escapeHtml(item.status)}</div>`;
  }
  return `
    <div class="m-interaction ${escapeHtml(item.kind || '')} ${waiting ? '' : 'resolved'}" data-interaction="${escapeHtml(item.id)}">
      <div class="m-interaction-head"><span>${kindLabel}</span><strong>${escapeHtml(item.title || '')}</strong></div>
      <div class="m-interaction-prompt">${escapeHtml(item.prompt || '')}</div>
      ${body}
    </div>`;
}

function renderChatMessages() {
  const node = $('mMessages');
  if (!node) return;
  const room = activeRoom();
  const messages = room ? [...(room.messages || [])] : [];
  const pendingHtml = state.pending
    .filter((item) => item.room_id === state.activeRoomId || (item.room_id === '__new__' && !state.activeRoomId))
    .map((item) => messageHtml({ ...item, pending: true })).join('');
  node.innerHTML = messages.map((message) => messageHtml(message)).join('') + pendingHtml;
  renderChatIntro();
  const interNode = $('mInteractions');
  if (interNode) {
    const waiting = activeInteractionsForRoom(state.activeRoomId);
    interNode.innerHTML = waiting.map((item) => `<div class="m-interaction-wrap">${interactionHtml(item)}</div>`).join('');
  }
  const scroller = $('mScroll');
  if (scroller && state.scrollToBottomOnNext) {
    state.scrollToBottomOnNext = false;
    requestAnimationFrame(() => { scroller.scrollTop = scroller.scrollHeight; });
  }
}

function renderChatLiveRun() {
  const node = $('mChatLive');
  if (!node) return;
  const run = state.runs.find((item) => item.room_id === state.activeRoomId && ['running', 'waiting_input', 'queued'].includes(item.status));
  if (!run) { node.innerHTML = ''; return; }
  const current = (run.tasks || []).find((task) => task.status === 'in_progress') || (run.tasks || [])[0];
  node.innerHTML = `
    <div class="m-live-run">
      <div class="m-live-head"><span>⚡ در حال انجام</span><strong>${run.progress ?? 0}%</strong></div>
      <div class="m-progress"><span style="width:${Math.max(0, Math.min(100, run.progress || 0))}%"></span></div>
      <div class="m-task-sub">${escapeHtml(run.title || '')}${current ? ` · ${escapeHtml(current.title)}` : ''}</div>
      <button type="button" class="m-mini-btn danger" data-act="run-cancel" data-run-id="${escapeHtml(run.id)}">توقف اجرا</button>
    </div>`;
}

function mentionCandidates() {
  if (!state.mention) return [];
  const query = state.mention.query.trim().toLowerCase();
  return state.agents
    .filter((agent) => !agent.internal)
    .filter((agent) => !query || agent.name.toLowerCase().includes(query) || String(agent.role || '').toLowerCase().includes(query))
    .slice(0, 7);
}

function renderMentionMenu() {
  const node = $('mMentionMenu');
  if (!node) return;
  const candidates = mentionCandidates();
  if (!state.mention || !candidates.length) { node.innerHTML = ''; return; }
  node.innerHTML = candidates.map((agent, index) => `
    <button type="button" class="m-mention-item ${index === state.mention.index ? 'active' : ''}" data-act="mention-pick" data-agent-id="${escapeHtml(agent.id)}">
      <span class="m-mention-avatar">${agent.super_agent ? '♛' : escapeHtml(agent.name.slice(0, 1))}</span>
      <span class="grow"><strong>${escapeHtml(agent.name)}</strong><small>${escapeHtml(agent.role)} · ${escapeHtml(agent.model || agent.engine)}</small></span>
    </button>`).join('');
}

function renderComposer() {
  const node = $('mComposer');
  if (!node) return;
  const room = activeRoom();
  const agent = currentAgent();
  if (!room && !agent) {
    node.innerHTML = `<div class="m-composer-empty">برای شروع گفتگو یک ایجنت یا روم انتخاب کن. <button type="button" class="m-mini-btn" data-nav="projects">پروژه‌ها</button> <button type="button" class="m-mini-btn" data-nav="agents">ایجنت‌ها</button></div>`;
    return;
  }
  const speech = 'webkitSpeechRecognition' in window || 'SpeechRecognition' in window;
  const targetName = room ? room.name.replace(/^Direct:\s*/, '') : (agent?.name || 'ایجنت');
  const placeholder = `پیام به ${targetName}… (@ برای منشن ایجنت)`;
  node.innerHTML = `
    <div class="m-mention-menu" id="mMentionMenu"></div>
    <div class="m-composer-attachments" id="mPendingAtts">${state.pendingAttachments.map((att) => `<span class="m-pending-att">📎 ${escapeHtml(att.name)} <small>${formatBytes(att.size)}</small><button type="button" data-act="remove-pending-att" data-att-id="${escapeHtml(att.id)}" aria-label="حذف پیوست">✕</button></span>`).join('')}</div>
    <div class="m-composer-box">
      <button type="button" class="m-tool-btn" data-act="composer-attach" aria-label="پیوست فایل" title="پیوست عکس یا فایل">📎</button>
      <input type="file" id="mFileInput" hidden multiple />
      <button type="button" class="m-tool-btn" data-act="composer-mention" aria-label="منشن ایجنت" title="منشن @ایجنت">@</button>
      <textarea id="mInput" rows="1" aria-label="Message" placeholder="${escapeHtml(placeholder)}"></textarea>
      <button type="button" class="m-mic ${state.recording ? 'recording' : ''}" data-act="mic" aria-label="${state.recording ? 'Stop recording' : 'Voice input'}" title="${speech ? 'ورودی صوتی' : 'ورودی صوتی در این مرورگر پشتیبانی نمی‌شود'}">${state.recording ? '■' : '🎙'}</button>
      <button type="button" class="m-send" id="mSend" data-act="send" aria-label="Send message">➤</button>
    </div>
    <div class="m-composer-hint">NeuroForge همیشه فعال · پیام‌ها رمزنگاری end-to-end · Enter ارسال، Shift+Enter خط جدید</div>`;
  const input = $('mInput');
  if (input) {
    input.value = state.voiceRecording ? state.interimText || '' : state.draft;
    autoGrow(input);
  }
  renderMentionMenu();
  renderComposerState();
}

function renderPendingAttachments() {
  const node = $('mPendingAtts');
  if (!node) return;
  node.innerHTML = state.pendingAttachments.map((att) => `<span class="m-pending-att">📎 ${escapeHtml(att.name)} <small>${formatBytes(att.size)}</small><button type="button" data-act="remove-pending-att" data-att-id="${escapeHtml(att.id)}" aria-label="حذف پیوست">✕</button></span>`).join('');
}

function renderComposerState() {
  const send = $('mSend');
  const hasText = Boolean((($('mInput')?.value ?? state.draft) || '').trim());
  if (send) send.disabled = (!hasText && state.pendingAttachments.length === 0) || state.uploading || !(state.client && state.client.connected);
}

function autoGrow(node) {
  if (!node) return;
  node.style.height = 'auto';
  node.style.height = Math.min(124, Math.max(22, node.scrollHeight)) + 'px';
}

function updateMentionFromInput(value, cursor) {
  const before = value.slice(0, cursor);
  const match = before.match(/(?:^|\s)@([\w\u0600-\u06FF-]*)$/);
  if (!match) { state.mention = null; renderMentionMenu(); return; }
  const query = match[1];
  const current = state.mention && state.mention.query === query ? state.mention.index : 0;
  state.mention = { start: cursor - query.length - 1, query, index: Math.min(current, Math.max(0, mentionCandidates().length - 1)) };
  renderMentionMenu();
}

// ---------------------------------------------------------------- other screens
function agentCardHtml(agent, parentName = '') {
  const children = state.agents.filter((item) => item.parent_agent_id === agent.id);
  const working = agent.status === 'working';
  return `
    <div class="m-card m-agent-card ${agent.super_agent ? 'super' : ''} ${agent.subagent ? 'subagent' : ''}">
      <div class="m-card-head">
        <span class="m-avatar ${agent.super_agent ? 'karen' : ''}">${agent.super_agent ? '♛' : escapeHtml(agent.name.slice(0, 2))}</span>
        <div class="grow">
          <div class="m-title-row"><strong>${escapeHtml(agent.name)}</strong>${agent.super_agent ? '<span class="m-badge accent">Super Agent</span>' : agent.subagent ? '<span class="m-badge violet">SUBAGENT</span>' : '<span class="m-badge">Agent</span>'}<span class="m-badge ${working ? 'ok' : agent.status === 'failed' ? 'danger' : ''}">${escapeHtml(working ? 'working' : agent.status)}</span></div>
          <small>${escapeHtml(agent.role)} · ${escapeHtml(agent.model || 'no model')} · ${escapeHtml(agent.provider_name || agent.engine || 'engine')}${parentName ? ` · والد: ${escapeHtml(parentName)}` : ''}</small>
        </div>
      </div>
      ${agent.instruction ? `<div class="m-card-note">${escapeHtml(agent.instruction)}</div>` : ''}
      ${children.length ? `<div class="m-subagent-list"><div class="m-sub-label">Subagentها (${children.length}) — با هم در پس‌زمینه همگام می‌شوند و Agent راهبرشان است</div>${children.map((child) => agentCardHtml(child, agent.name)).join('')}</div>` : ''}
      <div class="m-btn-row">
        <button type="button" class="m-btn primary" data-act="agent-chat" data-agent-id="${escapeHtml(agent.id)}">💬 چت شخصی</button>
        <button type="button" class="m-btn" data-act="edit-agent" data-agent-id="${escapeHtml(agent.id)}">✎ ویرایش مدل/نقش</button>
        ${!agent.super_agent ? (agent.status === 'paused'
          ? `<button type="button" class="m-btn" data-act="agent-toggle" data-agent-id="${escapeHtml(agent.id)}" data-subaction="resume">▶ ادامه</button>`
          : `<button type="button" class="m-btn" data-act="agent-toggle" data-agent-id="${escapeHtml(agent.id)}" data-subaction="pause">⏸ توقف</button>`)
        : ''}
        ${!agent.super_agent && !agent.subagent ? `<button type="button" class="m-btn" data-act="new-agent" data-parent-id="${escapeHtml(agent.id)}">＋ Subagent</button>` : ''}
        ${!agent.super_agent ? `<button type="button" class="m-btn danger" data-act="delete-agent" data-agent-id="${escapeHtml(agent.id)}">حذف</button>` : ''}
      </div>
    </div>`;
}

function agentsScreenHtml() {
  const roots = state.agents.filter((agent) => !agent.parent_agent_id && !agent.internal);
  return `
    <div class="m-page">
      ${screenHead('ایجنت‌ها', 'ساخت، ویرایش مدل و چت شخصی هر Agent و Subagent', '<button type="button" class="m-btn primary" data-act="new-agent">＋ ایجنت جدید</button>')}
      <div class="m-hint-banner">هر Agent می‌تواند Subagent با مدل مستقل داشته باشد. Subagentها در پس‌زمینه با هم چت و پیشرفت را همگام می‌کنند؛ خود Agent راهبر و مسئول پاک‌سازی نهایی است.</div>
      ${roots.map((agent) => agentCardHtml(agent)).join('') || '<div class="m-empty">هنوز ایجنتی ثبت نشده است.</div>'}
    </div>`;
}

function roomsForProject(projectId) {
  return Array.from(state.rooms.values()).filter((room) => room.project_id === projectId).sort((a, b) => String(b.last_message_at || b.created_at || '').localeCompare(String(a.last_message_at || a.created_at || '')));
}

function projectsScreenHtml() {
  return `
    <div class="m-page">
      ${screenHead('پروژه‌ها و روم‌ها', 'پروژه‌های باز، اتاق‌های گروهی و گفتگوهای شخصی', '<button type="button" class="m-btn primary" data-act="new-project">＋ پروژه</button>')}
      ${state.projects.map((project) => {
        const rooms = roomsForProject(project.id);
        const categories = Array.from(new Set(rooms.map((room) => room.category || 'General')));
        const goal = goalFor(project.id);
        return `
          <div class="m-card m-project-card">
            <div class="m-card-head">
              <span class="m-avatar folder">📁</span>
              <div class="grow"><div class="m-title-row"><strong>${escapeHtml(project.name)}</strong><span class="m-badge">${escapeHtml(project.category || 'General')}</span></div><small dir="auto">${escapeHtml(project.path || '')}</small></div>
            </div>
            ${project.description ? `<div class="m-card-note">${escapeHtml(project.description)}</div>` : ''}
            <div class="m-btn-row">
              <button type="button" class="m-btn primary" data-act="new-room" data-project-id="${escapeHtml(project.id)}">＋ روم جدید</button>
              <button type="button" class="m-btn" data-act="project-files" data-project-id="${escapeHtml(project.id)}">📁 فایل‌ها</button>
              <button type="button" class="m-btn" data-act="project-goal" data-project-id="${escapeHtml(project.id)}">🎯 ${goal ? `هدف ${goal.progress_percent ?? 0}%` : 'حالت هدف'}</button>
            </div>
            ${rooms.length === 0 ? '<div class="m-empty small">این پروژه هنوز اتاقی ندارد.</div>' : categories.map((category) => `
              <div class="m-room-group">
                <div class="m-group-title">${escapeHtml(category)}</div>
                ${rooms.filter((room) => (room.category || 'General') === category).map((room) => `
                  <div class="m-room-row">
                    <button type="button" class="m-room-main" data-act="open-room" data-room-id="${escapeHtml(room.id)}">
                      <span class="m-room-icon">${room.kind === 'personal' ? '👤' : room.kind === 'task' ? '🎯' : '👥'}</span>
                      <span class="grow"><strong>${escapeHtml(room.name)}</strong><small>${escapeHtml(room.kind)} · ${room.message_count || 0} پیام · ${(room.agent_ids || []).length} ایجنت</small></span>
                    </button>
                    <button type="button" class="m-icon-mini" data-act="edit-room" data-room-id="${escapeHtml(room.id)}" title="ویرایش روم" aria-label="ویرایش روم">✎</button>
                    <button type="button" class="m-icon-mini danger" data-act="delete-room" data-room-id="${escapeHtml(room.id)}" title="حذف روم" aria-label="حذف روم">🗑</button>
                  </div>`).join('')}
              </div>`).join('')}
          </div>`;
      }).join('') || '<div class="m-empty">هنوز پروژه‌ای باز نشده. با دکمهٔ «پروژه» یک پوشه را وارد کن.</div>'}
    </div>`;
}

function buildFileTree(files) {
  const root = { name: '', path: '', type: 'folder', children: [] };
  const map = new Map([['', root]]);
  for (const file of files || []) {
    const parts = String(file.path || '').replace(/\\/g, '/').split('/').filter(Boolean);
    if (!parts.length) continue;
    const name = parts.pop();
    let parent = root;
    let cur = '';
    for (const part of parts) {
      cur = cur ? `${cur}/${part}` : part;
      let node = map.get(cur);
      if (!node) { node = { name: part, path: cur, type: 'folder', children: [] }; map.set(cur, node); parent.children.push(node); }
      parent = node;
    }
    parent.children.push({ name, path: parts.concat(name).join('/'), type: 'file', size: file.size, children: [] });
  }
  const sortNode = (node) => {
    node.children.sort((a, b) => (a.type !== b.type ? (a.type === 'folder' ? -1 : 1) : a.name.localeCompare(b.name, undefined, { numeric: true })));
    node.children.forEach(sortNode);
  };
  sortNode(root);
  return root.children;
}

function treeHtml(nodes, depth = 0) {
  return nodes.map((node) => {
    const pad = 8 + depth * 14;
    if (node.type === 'folder') {
      const open = state.expandedFolders[node.path] !== false;
      return `<div class="m-tree-node"><button type="button" class="m-tree-row folder" style="padding-left:${pad}px" data-act="toggle-folder" data-folder="${escapeHtml(node.path)}"><span>${open ? '▾' : '▸'}</span> <span>📁</span> <span class="grow">${escapeHtml(node.name)}</span><small>${node.children.length}</small></button>${open ? treeHtml(node.children, depth + 1) : ''}</div>`;
    }
    return `<button type="button" class="m-tree-row file" style="padding-left:${pad + 14}px" data-act="file-open" data-path="${escapeHtml(node.path)}"><span>${/\.(md|txt|csv|log)$/i.test(node.name) ? '📄' : /\.json$/i.test(node.name) ? '🧾' : '📜'}</span><span class="grow truncate">${escapeHtml(node.name)}</span><small>${formatBytes(node.size)}</small></button>`;
  }).join('');
}

function filesScreenHtml() {
  const projectId = state.fileProjectId || state.projects[0]?.id || '';
  const files = state.filesByProject[projectId] || [];
  return `
    <div class="m-page">
      ${screenHead('فایل‌های پروژه', 'نمای درختی پوشه‌ها و پیش‌نمایش فایل روی گوشی', `<button type="button" class="m-btn" data-act="refresh">⟳ اسکن مجدد</button>`)}
      <div class="m-select-row"><label>پروژه</label><select data-change="file-project">${projectOptions(projectId)}</select></div>
      <div class="m-card m-tree-card">${files.length ? `<div class="m-tree">${treeHtml(buildFileTree(files))}</div>` : '<div class="m-empty">فایلی در این پروژه پیدا نشد.</div>'}</div>
    </div>`;
}

function runStatusLabel(status) {
  return ({ running: 'در حال اجرا', completed: 'تمام شد', failed: 'ناموفق', waiting_input: 'منتظر پاسخ', cancelled: 'متوقف شد', queued: 'در انتظار' })[status] || status;
}

function tasksScreenHtml() {
  const projectId = state.taskFilterProject || '';
  const runs = state.runs.filter((run) => !projectId || run.project_id === projectId);
  const tasks = state.tasks.filter((task) => !projectId || task.project_id === projectId);
  const runsHtml = runs.map((run) => {
    const open = Boolean(state.expandedRuns[run.id]);
    const tasksList = run.tasks || [];
    const todos = run.todos || [];
    return `
      <div class="m-card m-run-card status-${escapeHtml(run.status)}">
        <div class="m-card-head">
          <span class="m-run-orb">${run.status === 'running' ? '⚡' : run.status === 'completed' ? '✓' : run.status === 'failed' ? '✕' : '•'}</span>
          <div class="grow"><div class="m-title-row"><strong>${escapeHtml(run.title || 'اجرا')}</strong><span class="m-badge ${run.status === 'running' ? 'ok' : run.status === 'failed' ? 'danger' : ''}">${runStatusLabel(run.status)}</span></div><small>${fmtWhen(run.created_at)} · todo ${todos.filter((t) => t.status === 'done').length}/${todos.length}</small></div>
          <strong class="m-run-pct">${run.progress ?? 0}%</strong>
        </div>
        <div class="m-progress"><span style="width:${Math.max(0, Math.min(100, run.progress || 0))}%"></span></div>
        ${run.summary ? `<div class="m-card-note">${escapeHtml(run.summary)}</div>` : ''}
        ${open ? `<div class="m-run-details">${todos.map((todo) => `<div class="m-mini-row"><span>${todo.status === 'done' ? '✓' : todo.status === 'in_progress' ? '◉' : '○'}</span><span class="grow">${escapeHtml(todo.title)}</span><small>${todo.progress || 0}%</small></div>`).join('')}${tasksList.map((task) => `<div class="m-mini-row sub"><span>${task.status === 'done' ? '✓' : task.status === 'failed' ? '✕' : '▸'}</span><span class="grow">${escapeHtml(task.title)}${task.detail ? ` — ${escapeHtml(task.detail)}` : ''}</span><small>${task.progress || 0}%</small></div>`).join('')}</div>` : ''}
        <div class="m-btn-row">
          <button type="button" class="m-btn" data-act="run-toggle" data-run-id="${escapeHtml(run.id)}">${open ? 'بستن جزئیات' : 'نمایش todo و مراحل'}</button>
          ${['running', 'queued', 'waiting_input'].includes(run.status) ? `<button type="button" class="m-btn danger" data-act="run-cancel" data-run-id="${escapeHtml(run.id)}">توقف</button>` : ''}
        </div>
      </div>`;
  }).join('') || '<div class="m-empty">هنوز اجرایی ثبت نشده است.</div>';
  const boardHtml = ['backlog', 'in_progress', 'review', 'done', 'blocked'].map((status) => {
    const items = tasks.filter((task) => task.status === status);
    if (!items.length && status !== 'backlog') return '';
    const labels = { backlog: 'Backlog', in_progress: 'در حال انجام', review: 'بازبینی', done: 'انجام‌شده', blocked: 'مسدود' };
    return `<div class="m-board-col"><div class="m-group-title">${labels[status]} (${items.length})</div>${items.map((task) => `<div class="m-card m-task-card"><div class="m-title-row"><strong class="grow">${escapeHtml(task.title)}</strong><span class="m-badge ${task.priority === 'high' ? 'danger' : ''}">${escapeHtml(task.priority || 'normal')}</span></div>${task.description ? `<small>${escapeHtml(task.description)}</small>` : ''}<div class="m-btn-row"><select class="m-mini-select" data-change="task-status" data-task-id="${escapeHtml(task.id)}">${['backlog', 'in_progress', 'review', 'done', 'blocked'].map((s) => `<option value="${s}" ${task.status === s ? 'selected' : ''}>${labels[s]}</option>`).join('')}</select><button type="button" class="m-btn" data-act="edit-task" data-task-id="${escapeHtml(task.id)}">ویرایش</button><button type="button" class="m-btn danger" data-act="delete-task" data-task-id="${escapeHtml(task.id)}">حذف</button></div></div>`).join('') || '<div class="m-empty small">کاری در این ستون نیست.</div>'}</div>`;
  }).join('');
  return `
    <div class="m-page">
      ${screenHead('کارها و اجراها', 'todo هر پرامپت، مراحل زنده و Task Board پروژه')}
      <div class="m-segment-row">
        <button type="button" class="${state.taskTab === 'runs' ? 'active' : ''}" data-act="task-tab" data-tab="runs">اجراها و todoها</button>
        <button type="button" class="${state.taskTab === 'board' ? 'active' : ''}" data-act="task-tab" data-tab="board">Task Board</button>
      </div>
      <div class="m-select-row"><label>پروژه</label><select data-change="task-filter"><option value="">همهٔ پروژه‌ها</option>${projectOptions(projectId)}</select>${state.taskTab === 'board' ? '<button type="button" class="m-btn primary" data-act="new-task">＋ تسک</button>' : ''}</div>
      ${state.taskTab === 'runs' ? runsHtml : boardHtml}
    </div>`;
}

function goalsScreenHtml() {
  const projectId = state.goalProjectId || state.projects[0]?.id || '';
  const goal = goalFor(projectId);
  const attempts = goal ? [...(goal.attempts || [])].reverse() : [];
  const active = goal && ['running', 'pausing', 'stopping'].includes(goal.status);
  return `
    <div class="m-page">
      ${screenHead('حالت هدف', 'پیشرفت واقعی، مرحلهٔ فعلی و تلاش‌ها را ببین و ادامه بده', `<button type="button" class="m-btn primary" data-act="new-goal">${goal && goal.status !== 'achieved' ? 'هدف جدید' : '＋ شروع هدف'}</button>`)}
      <div class="m-select-row"><label>پروژه</label><select data-change="goal-project">${projectOptions(projectId)}</select></div>
      ${goal ? `
        <div class="m-card m-goal-card">
          <div class="m-title-row"><strong class="grow">${escapeHtml(goal.title || goal.goal?.slice(0, 80) || 'هدف')}</strong><span class="m-badge ${goal.status === 'achieved' ? 'ok' : active ? 'accent' : 'violet'}">${escapeHtml(goal.status)}</span></div>
          <div class="m-goal-progress-top"><span>${escapeHtml(goal.stage_label || goal.stage || '')}</span><strong>${goal.progress_percent ?? 0}%</strong></div>
          <div class="m-progress big"><span style="width:${Math.max(0, Math.min(100, goal.progress_percent ?? 0))}%"></span></div>
          ${goal.active_task ? `<div class="m-card-note">در حال انجام: ${escapeHtml(goal.active_task.title)} ${goal.active_task.progress ? `· ${goal.active_task.progress}%` : ''}</div>` : ''}
          <div class="m-kv-grid"><div><small>تلاش فعلی</small><strong>${goal.iteration || 0}</strong></div><div><small>تلاش ثبت‌شده</small><strong>${(goal.attempts || []).length}</strong></div><div><small>زمان فعال</small><strong>${Math.round(Number(goal.elapsed_seconds || 0))}s</strong></div><div><small>سقف دوره</small><strong>${Math.round((goal.max_runtime_seconds || 0) / 360) / 10}h</strong></div></div>
          <div class="m-card-note"><strong>هدف:</strong> ${escapeHtml(goal.goal || '')}${goal.acceptance_criteria ? `<br><strong>معیار پذیرش:</strong> ${escapeHtml(goal.acceptance_criteria)}` : ''}${goal.verify_command ? `<br><strong>دستور تأیید:</strong> <code>${escapeHtml(goal.verify_command)}</code>` : ''}</div>
          ${goal.last_error ? `<div class="m-alert">${escapeHtml(goal.last_error)}</div>` : ''}
          ${goal.output_path ? `<div class="m-card-note">گزارش: <code>${escapeHtml(goal.output_path)}</code></div>` : ''}
          <div class="m-btn-row">
            ${goal.status === 'running' ? `<button type="button" class="m-btn" data-act="goal-pause" data-project-id="${escapeHtml(projectId)}">⏸ توقف موقت</button>` : ''}
            ${['paused', 'blocked', 'stopped', 'failed'].includes(goal.status) ? `<button type="button" class="m-btn primary" data-act="goal-resume" data-project-id="${escapeHtml(projectId)}">▶ ادامه از تلاش ${goal.iteration || 0}</button>` : ''}
            ${!['achieved', 'stopped'].includes(goal.status) ? `<button type="button" class="m-btn danger" data-act="goal-stop" data-project-id="${escapeHtml(projectId)}">⏹ توقف کامل</button>` : ''}
          </div>
        </div>
        <div class="m-group-title">تلاش‌ها (${attempts.length})</div>
        ${attempts.map((attempt) => `<div class="m-card m-attempt-card"><div class="m-title-row"><strong>تلاش ${attempt.iteration}</strong><span class="m-badge ${attempt.status === 'reached' ? 'ok' : attempt.status === 'not_reached' ? 'violet' : 'danger'}">${escapeHtml(attempt.status)}</span><small>${Math.round((attempt.duration_ms || 0) / 100) / 10}s</small></div>${attempt.summary ? `<p>${escapeHtml(attempt.summary)}</p>` : ''}${attempt.evidence ? `<small>شاهد: ${escapeHtml(attempt.evidence)}</small>` : ''}${attempt.next_step ? `<small>قدم بعدی: ${escapeHtml(attempt.next_step)}</small>` : ''}</div>`).join('') || '<div class="m-empty">هنوز تلاشی ثبت نشده است.</div>'}
      ` : `<div class="m-empty">برای این پروژه هنوز حالت هدفی شروع نشده است. با دکمهٔ «شروع هدف» هدف و معیار پذیرش را مشخص کن؛ Goal Mode تا رسیدن واقعی یا توقف تو تلاش‌ها را ادامه می‌دهد.</div>`}
    </div>`;
}

function activityScreenHtml() {
  const projectId = state.activityFilterProject || '';
  const rows = state.timeline.filter((item) => !projectId || item.project_id === projectId);
  return `
    <div class="m-page">
      ${screenHead('فعالیت‌ها', 'رویدادهای مهندسی، اجراها، همگام‌سازی subagentها و تصمیم‌ها', `<button type="button" class="m-btn" data-act="refresh">⟳ به‌روزرسانی</button>`)}
      <div class="m-select-row"><label>پروژه</label><select data-change="activity-filter"><option value="">همه</option>${projectOptions(projectId)}</select></div>
      <div class="m-timeline">${rows.map((item) => `<div class="m-timeline-item"><span class="m-timeline-dot"></span><div class="grow"><div class="m-title-row"><strong>${escapeHtml(item.title || item.type)}</strong><small>${fmtWhen(item.created_at)}</small></div>${item.detail ? `<small>${escapeHtml(snippet(item.detail, 200))}</small>` : ''}<span class="m-type-tag">${escapeHtml(item.type || '')}</span></div></div>`).join('') || '<div class="m-empty">رویدادی ثبت نشده است.</div>'}</div>
    </div>`;
}

function schedulesScreenHtml() {
  const projectId = state.scheduleProjectId || state.projects[0]?.id || '';
  const jobs = state.schedules.filter((job) => !projectId || job.project_id === projectId);
  return `
    <div class="m-page">
      ${screenHead('زمان‌بندی‌ها', 'کارهای Cron و دوره‌ای روی کامپیوتر خودت', `<button type="button" class="m-btn primary" data-act="new-schedule">＋ زمان‌بندی</button>`)}
      <div class="m-select-row"><label>پروژه</label><select data-change="schedule-project">${projectOptions(projectId)}</select></div>
      ${jobs.map((job) => `<div class="m-card"><div class="m-title-row"><strong class="grow">${escapeHtml(job.name)}</strong><span class="m-badge ${job.enabled ? 'ok' : 'violet'}">${job.enabled ? 'فعال' : 'متوقف'}</span></div><small>${escapeHtml(job.schedule_label || '')} · اجرای بعدی: ${escapeHtml(job.next_run_at || '—')} · وضعیت آخر: ${escapeHtml(job.last_status || '—')}</small><div class="m-card-note">${escapeHtml(job.prompt || '')}</div><div class="m-btn-row"><button type="button" class="m-btn" data-act="schedule-run" data-job-id="${escapeHtml(job.id)}">▶ اجرای فوری</button><button type="button" class="m-btn" data-act="edit-schedule" data-job-id="${escapeHtml(job.id)}">ویرایش</button><button type="button" class="m-btn" data-act="${job.enabled ? 'schedule-pause' : 'schedule-resume'}" data-job-id="${escapeHtml(job.id)}">${job.enabled ? '⏸ توقف' : '▶ فعال'}</button><button type="button" class="m-btn danger" data-act="delete-schedule" data-job-id="${escapeHtml(job.id)}">حذف</button></div></div>`).join('') || '<div class="m-empty">زمان‌بندی‌ای ثبت نشده است.</div>'}
    </div>`;
}

function memoryScreenHtml() {
  const projectId = state.memoryProjectId || '';
  const entries = state.memory.filter((entry) => !projectId || entry.project_id === projectId);
  return `
    <div class="m-page">
      ${screenHead('حافظهٔ پروژه', 'تصمیم‌ها، درس‌ها و یادداشت‌های ماندگار', `<button type="button" class="m-btn primary" data-act="new-memory">＋ یادداشت</button>`)}
      <div class="m-select-row"><label>پروژه</label><select data-change="memory-project"><option value="">همه</option>${projectOptions(projectId)}</select></div>
      ${entries.map((entry) => `<div class="m-card"><div class="m-title-row"><span class="m-badge">${escapeHtml(entry.kind || 'note')}</span><strong class="grow">${escapeHtml(entry.title)}</strong><button type="button" class="m-icon-mini danger" data-act="delete-memory" data-entry-id="${escapeHtml(entry.id)}" aria-label="حذف">🗑</button></div><div class="m-card-note">${escapeHtml(entry.content || '')}</div><small>${fmtWhen(entry.created_at)}</small></div>`).join('') || '<div class="m-empty">حافظه‌ای ثبت نشده است.</div>'}
    </div>`;
}

function referencesScreenHtml() {
  const refs = state.references;
  return `
    <div class="m-page">
      ${screenHead('مرجع‌ها و یادگیری', 'پوشه‌ها و کتاب‌های index‌شده برای پاسخ‌های آگاه‌تر', `<button type="button" class="m-btn primary" data-act="new-reference">＋ پوشهٔ مرجع</button>`)}
      ${refs.map((ref) => `<div class="m-card"><div class="m-title-row"><strong class="grow">${escapeHtml(ref.title || ref.filename || 'مرجع')}</strong><span class="m-badge ${ref.status === 'ready' ? 'ok' : ref.status === 'failed' ? 'danger' : 'violet'}">${escapeHtml(ref.status || '')}</span></div><small>${escapeHtml(ref.kind || 'file')} · ${ref.chunks_count || 0} بخش · برای ${escapeHtml(ref.agent_name || 'همه')} · ${escapeHtml(ref.project_name || 'همه پروژه‌ها')}</small>${ref.summary ? `<div class="m-card-note">${escapeHtml(snippet(ref.summary, 240))}</div>` : ''}${ref.error ? `<div class="m-alert">${escapeHtml(ref.error)}</div>` : ''}<div class="m-btn-row"><button type="button" class="m-btn" data-act="reference-reindex" data-source-id="${escapeHtml(ref.id)}">↻ ایندکس مجدد</button><button type="button" class="m-btn danger" data-act="reference-delete" data-source-id="${escapeHtml(ref.id)}">حذف</button></div></div>`).join('') || '<div class="m-empty">هنوز مرجعی ثبت نشده است.</div>'}
    </div>`;
}

function hubScreenHtml() {
  const karen = state.agents.find((agent) => agent.super_agent);
  return `
    <div class="m-page">
      ${screenHead('AI Hub', 'مدل‌ها، پروایدرها و مغز کارن', `<button type="button" class="m-btn primary" data-act="new-provider">＋ پروایدر</button>`)}
      <div class="m-hint-banner">مغز فعلی کارن: <strong>${escapeHtml(karen?.brain_model || karen?.model || 'نامشخص')}</strong> از <strong>${escapeHtml(karen?.brain_provider_name || 'نامشخص')}</strong>. کلیدها فقط در Vault ویندوز ذخیره می‌شوند و هرگز در snapshot برنمی‌گردند.</div>
      ${state.providers.map((provider) => `<div class="m-card"><div class="m-title-row"><strong class="grow">${escapeHtml(provider.name)}</strong><span class="m-badge ${provider.status === 'available' ? 'ok' : provider.kind === 'neuroforge' ? 'accent' : ''}">${escapeHtml(provider.kind)}</span></div><small dir="auto">${escapeHtml(provider.base_url || '')} ${provider.default_model ? `· پیش‌فرض: ${escapeHtml(provider.default_model)}` : ''}</small><div class="m-card-note">مدل‌ها (${provider.models?.length || 0}): ${(provider.models || []).slice(0, 8).map(escapeHtml).join(' · ') || '—'} ${provider.has_key ? '· 🔐 کلید در Vault' : ''}</div><div class="m-btn-row">${provider.kind !== 'neuroforge' ? `<button type="button" class="m-btn" data-act="provider-test" data-provider-id="${escapeHtml(provider.id)}">تست اتصال</button><button type="button" class="m-btn" data-act="provider-set-key" data-provider-id="${escapeHtml(provider.id)}">${provider.has_key ? 'تغییر کلید' : 'ثبت کلید'}</button><button type="button" class="m-btn primary" data-act="set-karen-brain" data-provider-id="${escapeHtml(provider.id)}">مغز کارن</button><button type="button" class="m-btn danger" data-act="delete-provider" data-provider-id="${escapeHtml(provider.id)}">حذف</button>` : '<span class="m-badge accent">موتور داخلی همیشه فعال</span>'}</div></div>`).join('') || '<div class="m-empty">پروایدری ثبت نشده است.</div>'}
    </div>`;
}

function connectorLabel(kind) {
  return state.integrations.kinds?.[kind]?.label || kind;
}

function connectorsScreenHtml() {
  return `
    <div class="m-page">
      ${screenHead('اتصال‌ها و ابزارها', 'سرویس‌های بیرونی؛ تست و مدیریت امن', `<button type="button" class="m-btn primary" data-act="new-connector">＋ اتصال</button>`)}
      ${(state.integrations.items || []).map((item) => `<div class="m-card"><div class="m-title-row"><strong class="grow">${escapeHtml(item.name)}</strong><span class="m-badge ${item.status === 'available' ? 'ok' : item.configured ? 'violet' : ''}">${escapeHtml(item.status || 'unknown')}</span></div><small>${escapeHtml(item.label || connectorLabel(item.kind))} · ${item.configured ? 'پیکربندی کامل' : 'نیاز به تکمیل'}</small><div class="m-card-note">${Object.entries(item.config || {}).filter(([key]) => !/secret|token|key|password/i.test(key)).map(([key, value]) => `${escapeHtml(key)}: ${escapeHtml(String(value).slice(0, 80))}`).join(' · ') || 'کلیدها در Vault'}</div><div class="m-btn-row"><button type="button" class="m-btn" data-act="connector-action" data-integration-id="${escapeHtml(item.id)}" data-subaction="test">تست</button>${(item.actions || []).filter((a) => a !== 'test').slice(0, 2).map((sub) => `<button type="button" class="m-btn" data-act="connector-action" data-integration-id="${escapeHtml(item.id)}" data-subaction="${escapeHtml(sub)}">${escapeHtml(sub)}</button>`).join('')}<button type="button" class="m-btn" data-act="edit-connector" data-integration-id="${escapeHtml(item.id)}">ویرایش</button><button type="button" class="m-btn danger" data-act="delete-connector" data-integration-id="${escapeHtml(item.id)}">حذف</button></div></div>`).join('') || '<div class="m-empty">اتصالی ثبت نشده است.</div>'}
    </div>`;
}

function workflowsScreenHtml() {
  return `
    <div class="m-page">
      ${screenHead('ورک‌فلو و بنچمارک', 'ورک‌فلوهای چندایجنتی و آزمایش‌های NeuroForge', `<button type="button" class="m-btn" data-act="refresh">⟳</button>`)}
      <div class="m-group-title">ورک‌فلوها</div>
      ${state.workflows.map((wf) => `<div class="m-card"><div class="m-title-row"><strong class="grow">${escapeHtml(wf.name)}</strong><span class="m-badge">${(wf.nodes || []).length} مرحله</span></div><small>${escapeHtml(wf.project_name || '')} · ${escapeHtml(wf.description || '')}</small><div class="m-card-note">${(wf.nodes || []).map((node, index) => `${index + 1}. ${escapeHtml(node.title || '')}`).join(' → ') || 'مرحله‌ای ندارد'}</div><div class="m-btn-row"><button type="button" class="m-btn primary" data-act="run-workflow" data-workflow-id="${escapeHtml(wf.id)}">▶ اجرا</button></div></div>`).join('') || '<div class="m-empty small">ورک‌فلو ثبت نشده است.</div>'}
      <div class="m-group-title">بنچمارک‌ها</div>
      ${state.benchmarks.map((bench) => `<div class="m-card"><div class="m-title-row"><strong class="grow">${escapeHtml(bench.label || 'Benchmark')}</strong><span class="m-badge ${bench.measured_improvement ? 'ok' : ''}">${bench.measured_improvement ? 'بهبود ✓' : 'ثبت‌شده'}</span></div><small>${escapeHtml(bench.project_name || '')} · ${bench.runs} اجرا · ${fmtWhen(bench.created_at)}</small></div>`).join('') || '<div class="m-empty small">بنچمارکی ثبت نشده است.</div>'}
      <div class="m-btn-row"><button type="button" class="m-btn" data-act="run-benchmark" data-project-id="${escapeHtml(state.selectedProjectId || state.projects[0]?.id || '')}">اجرای بنچمارک پروژهٔ فعال</button></div>
    </div>`;
}

function privacyScreenHtml() {
  return `
    <div class="m-page">
      ${screenHead('حریم خصوصی و تأییدها', 'عملیات حساس فقط با اجازهٔ تو اجرا می‌شوند', `<button type="button" class="m-btn" data-act="refresh">⟳</button>`)}
      <div class="m-group-title">تأییدهای در انتظار (${state.approvals.length})</div>
      ${state.approvals.map((item) => `<div class="m-card m-approval"><div class="m-title-row"><strong class="grow">${escapeHtml(item.title || 'تأیید')}</strong><span class="m-badge violet">${escapeHtml(item.kind || 'approval')}</span></div><div class="m-card-note">${escapeHtml(item.detail || '')}</div><div class="m-btn-row"><button type="button" class="m-btn primary" data-act="approval-decide" data-approval-id="${escapeHtml(item.id)}" data-decision="approve">تأیید</button><button type="button" class="m-btn danger" data-act="approval-decide" data-approval-id="${escapeHtml(item.id)}" data-decision="deny">رد</button></div></div>`).join('') || '<div class="m-empty small">تأیید در انتظاری نیست.</div>'}
      <div class="m-group-title">Audit Log (${state.audit.length})</div>
      ${state.audit.slice(0, 20).map((entry) => `<div class="m-audit-row"><span class="m-badge">${escapeHtml(entry.provider_name || entry.provider_id || 'Studio')}</span><span class="grow">${escapeHtml(entry.metadata?.kind || entry.direction || '')}${entry.model ? ` · ${escapeHtml(entry.model)}` : ''}</span><small>${fmtWhen(entry.created_at)}</small></div>`).join('') || '<div class="m-empty small">Audit خالی است.</div>'}
    </div>`;
}

function infinityScreenHtml() {
  const projectId = state.goalProjectId || state.selectedProjectId || state.projects[0]?.id || '';
  const run = state.infinity[projectId];
  return `
    <div class="m-page">
      ${screenHead('یادگیری بی‌نهایت', 'چرخه‌های کاوش پروژه تا وقتی خودت متوقفش کنی')}
      <div class="m-select-row"><label>پروژه</label><select data-change="goal-project">${projectOptions(projectId)}</select></div>
      <div class="m-card"><div class="m-title-row"><strong class="grow">${run ? `وضعیت: ${escapeHtml(run.status)}` : 'هنوز شروع نشده'}</strong>${run ? `<span class="m-badge ${run.status === 'running' ? 'ok' : 'violet'}">${escapeHtml(run.status)}</span>` : ''}</div>
      ${run ? `<div class="m-kv-grid"><div><small>چرخه</small><strong>${run.iteration || 0}</strong></div><div><small>ایده‌ها</small><strong>${run.idea_count || 0}</strong></div></div>${run.latest_idea ? `<div class="m-card-note"><strong>آخرین ایده:</strong> ${escapeHtml(run.latest_idea.title || '')} — ${escapeHtml(snippet(run.latest_idea.detail || '', 260))}</div>` : ''}${run.output_path ? `<small>فایل: <code>${escapeHtml(run.output_path)}</code></small>` : ''}${run.last_error ? `<div class="m-alert">${escapeHtml(run.last_error)}</div>` : ''}` : '<div class="m-card-note">با شروع این حالت، Studio در چرخه‌های پس‌زمینه پروژه را با NeuroForge بررسی می‌کند، ایده می‌سازد و در فایل و حافظهٔ پروژه می‌نویسد.</div>'}
      <div class="m-btn-row"><button type="button" class="m-btn primary" data-act="infinity-action" data-subaction="start" data-project-id="${escapeHtml(projectId)}">▶ شروع</button><button type="button" class="m-btn" data-act="infinity-action" data-subaction="pause" data-project-id="${escapeHtml(projectId)}">⏸ توقف موقت</button><button type="button" class="m-btn" data-act="infinity-action" data-subaction="resume" data-project-id="${escapeHtml(projectId)}">▶ ادامه</button><button type="button" class="m-btn danger" data-act="infinity-action" data-subaction="stop" data-project-id="${escapeHtml(projectId)}">⏹ توقف</button></div></div>
    </div>`;
}

function browserScreenHtml() {
  return `
    <div class="m-page">
      ${screenHead('مرورگر Studio', 'یک نشانی را در مرورگر داخلی دسکتاپ باز کن')}
      <div class="m-card"><div class="m-card-note">مرورگر Chromium داخلی با کوکی‌های ماندگار و اسکرین‌شات روی کامپیوتر اجرا می‌شود؛ از گوشی نشانی را بفرست تا همان‌جا باز شود.</div><div class="m-field"><label>نشانی کامل (https://…)</label><input id="mBrowserUrl" type="url" dir="ltr" placeholder="https://example.com" /></div><div class="m-btn-row"><button type="button" class="m-btn primary" data-act="browser-open">🌐 باز کردن در Studio Browser</button></div></div>
      <div class="m-hint-banner">صفحه‌های ورود/OAuth را بهتر است یک بار روی دسکتاپ داخل Studio Browser انجام بدهی؛ سپس نشست آن برای ایجنت‌ها و تست‌های بصری در دسترس است.</div>
    </div>`;
}

function moreScreenHtml() {
  const tiles = [
    ['files', '📁', 'فایل‌ها', 'درخت پوشه و پیش‌نمایش'],
    ['goals', '🎯', 'حالت هدف', 'پیشرفت و تلاش‌ها'],
    ['activity', '📈', 'فعالیت‌ها', 'تایم‌لاین مهندسی'],
    ['schedules', '⏰', 'زمان‌بندی‌ها', 'Cron و کارهای دوره‌ای'],
    ['memory', '🧠', 'حافظه', 'تصمیم‌ها و یادداشت‌ها'],
    ['references', '📚', 'مرجع‌ها', 'یادگیری از فایل و پوشه'],
    ['hub', '🔌', 'AI Hub', 'پروایدرها و مدل‌ها'],
    ['connectors', '🔗', 'اتصال‌ها', 'سرویس‌ها و ابزارها'],
    ['workflows', '🧩', 'ورک‌فلو', 'اجرا و بنچمارک'],
    ['infinity', '♾', 'یادگیری بی‌نهایت', 'کاوش مداوم پروژه'],
    ['privacy', '🛡', 'حریم خصوصی', 'تأییدها و Audit'],
    ['browser', '🌐', 'مرورگر', 'باز کردن نشانی در دسکتاپ'],
  ];
  const query = state.moreQuery.trim().toLowerCase();
  const visible = tiles.filter(([, , title, hint]) => !query || `${title} ${hint}`.toLowerCase().includes(query));
  return `
    <div class="m-page">
      ${screenHead('همهٔ ابزارها', 'مثل خود Studio روی گوشی؛ همهٔ بخش‌ها یک‌جا', `<button type="button" class="m-btn" data-act="refresh">⟳ به‌روزرسانی</button>`)}
      <div class="m-search-box"><span>🔎</span><input id="mMoreSearch" type="search" value="${escapeHtml(state.moreQuery)}" placeholder="جستجوی ابزار…" aria-label="جستجوی ابزار" /></div>
      <div class="m-tile-grid">${visible.map(([screen, icon, title, hint]) => `<button type="button" class="m-tile" data-nav="${screen}"><span class="m-tile-icon">${icon}</span><strong>${title}</strong><small>${hint}</small></button>`).join('')}</div>
      ${visible.length === 0 ? '<div class="m-empty">ابزاری با این نام پیدا نشد.</div>' : ''}
      <div class="m-card m-summary-card"><div class="m-title-row"><strong class="grow">وضعیت اتصال</strong><span class="m-badge ${state.status === 'online' && state.desktopOnline ? 'ok' : 'violet'}">${state.status === 'online' && state.desktopOnline ? 'متصل' : 'قطع'}</span></div><small>${state.projects.length} پروژه · ${state.agents.length} ایجنت · ${Array.from(state.rooms.values()).length} روم · ${state.runs.length} اجرای اخیر · نسخهٔ ${escapeHtml(state.snapshot?.studio?.version || '')} / NeuroForge ${escapeHtml(state.snapshot?.studio?.neuroforge_version || '')}</small><div class="m-btn-row"><button type="button" class="m-btn" data-act="refresh">به‌روزرسانی snapshot</button><button type="button" class="m-btn" data-act="settings">⚙︎ تنظیمات</button></div></div>
    </div>`;
}

// ---------------------------------------------------------------- modal / sheet helpers
function openModal({ title, html, submitLabel = 'ذخیره', onSubmit = null, wide = false }) {
  state.modal = { title, html, submitLabel, onSubmit, wide };
  state.modalBusy = false;
  state.modalError = '';
  renderOverlay();
}

function closeModalState() {
  state.modal = null;
  state.modalBusy = false;
  state.modalError = '';
  if (state.attachmentPreview?.url) {
    try { URL.revokeObjectURL(state.attachmentPreview.url); } catch { /* ignore */ }
  }
  state.attachmentPreview = null;
  renderOverlay();
}

function renderOverlay() {
  const node = $('mOverlay');
  if (!node) return;
  const modal = state.modal;
  if (!modal) { node.innerHTML = ''; return; }
  const hasSubmit = typeof modal.onSubmit === 'function';
  node.innerHTML = `
    <div class="m-modal-backdrop" data-act="modal-close"></div>
    <div class="m-modal ${modal.wide ? 'wide' : ''}" role="dialog" aria-modal="true" aria-label="${escapeHtml(modal.title)}">
      <div class="m-modal-head"><strong>${escapeHtml(modal.title)}</strong><button type="button" class="m-icon-btn" data-act="modal-close" aria-label="بستن">✕</button></div>
      <form id="mModalForm" class="m-modal-body" novalidate>
        ${modal.html}
        ${state.modalError ? `<div class="m-alert" role="alert">${escapeHtml(state.modalError)}</div>` : ''}
        ${hasSubmit ? `<div class="m-modal-foot"><button type="submit" class="m-btn primary block" ${state.modalBusy ? 'disabled' : ''}>${state.modalBusy ? 'در حال انجام…' : escapeHtml(modal.submitLabel)}</button></div>` : ''}
      </form>
    </div>`;
}

function closeModalFromBackdrop(target) {
  if (state.modalBusy) return;
  if (target.classList.contains('m-modal-backdrop') || target.closest('[data-act="modal-close"]')) closeModalState();
}

async function handleModalSubmit(event) {
  event.preventDefault();
  if (!state.modal || state.modalBusy || typeof state.modal.onSubmit !== 'function') return;
  const modalRef = state.modal;
  const form = event.currentTarget;
  state.modalBusy = true;
  state.modalError = '';
  renderOverlay();
  try {
    const result = await modalRef.onSubmit(new FormData(form), form);
    if (state.modal !== modalRef) return;
    if (state.modal?.stayOpen) {
      state.modalBusy = false;
      if (result?.snapshot) applySnapshot(result.snapshot);
      renderOverlay();
      return;
    }
    closeModalState();
    requestSnapshot(false);
  } catch (err) {
    if (state.modal !== modalRef) return;
    state.modalBusy = false;
    state.modalError = err?.message || String(err);
    renderOverlay();
  }
}

function formValue(form, name) {
  const el = form.querySelector(`[name="${name}"]`);
  return el ? String(el.value || '').trim() : '';
}

function formChecked(form, name) {
  const el = form.querySelector(`[name="${name}"]`);
  return Boolean(el && el.checked);
}

function fieldHtml(label, inputHtml, hint = '') {
  return `<label class="m-field"><span>${label}</span>${inputHtml}${hint ? `<small>${hint}</small>` : ''}</label>`;
}

// ---------------------------------------------------------------- modal builders
function openAgentModal(agent = null, parentId = '') {
  const isEdit = Boolean(agent);
  const providers = state.providers.filter((provider) => provider.kind !== 'neuroforge');
  const roots = state.agents.filter((item) => !item.internal && !item.parent_agent_id && (!isEdit || item.id !== agent.id));
  const roles = ['Developer', 'Engineer', 'Reviewer', 'Researcher', 'Tester', 'Assistant', 'Architect', 'Security'];
  const selectedProvider = agent?.provider_id || providers[0]?.id || '';
  const selectedParent = agent?.parent_agent_id || parentId || '';
  const modelOptions = (name) => (providers.find((item) => item.id === agent?.provider_id)?.models || []).map((model) => `<option value="${escapeHtml(model)}"></option>`).join('');
  openModal({
    title: isEdit ? `ویرایش ${agent.name}` : (selectedParent ? 'ساخت Subagent جدید' : 'ساخت ایجنت جدید'),
    submitLabel: isEdit ? 'ذخیرهٔ تغییرات' : 'ساخت ایجنت',
    html: `
      ${fieldHtml('نام ایجنت', `<input name="name" value="${escapeHtml(agent?.name || '')}" placeholder="مثلاً Tester" autocomplete="off" />`)}
      <div class="m-form-grid">
        ${fieldHtml('نقش', `<select name="role">${roles.map((role) => `<option value="${role}" ${agent?.role === role ? 'selected' : ''}>${role}</option>`).join('')}</select>`)}
        ${fieldHtml('والد (اختیاری)', `<select name="parent_agent_id"><option value="">مستقل (Agent)</option>${roots.map((item) => `<option value="${escapeHtml(item.id)}" ${selectedParent === item.id ? 'selected' : ''}>${escapeHtml(item.super_agent ? 'Karen (Super Agent)' : item.name)}</option>`).join('')}</select>`, 'اگر والد انتخاب کنی، Subagent با مدل مستقل ساخته می‌شود.')}
      </div>
      <div class="m-form-grid">
        ${fieldHtml('پرووایدر', `<select name="provider_id"><option value="">${providers.length ? 'انتخاب پرووایدر…' : 'موتور داخلی NeuroForge'}</option>${providers.map((provider) => `<option value="${escapeHtml(provider.id)}" ${selectedProvider === provider.id ? 'selected' : ''}>${escapeHtml(provider.name)} (${escapeHtml(provider.kind)})</option>`).join('')}</select>`)}
        ${fieldHtml('مدل', `<input name="model" list="mModelOptions" dir="ltr" value="${escapeHtml(agent?.model || '')}" placeholder="مثلاً opencode-go/deepseek-v4.1-flash" autocomplete="off" /><datalist id="mModelOptions">${modelOptions('model')}</datalist>`)}
      </div>
      ${fieldHtml('دستور/تخصص (اختیاری)', `<textarea name="instruction" rows="3" placeholder="این ایجنت چه کاری را چطور انجام دهد؟">${escapeHtml(agent?.instruction || '')}</textarea>`)}
      <div class="m-card-note">${isEdit ? 'تغییر مدل/پرووایدر روی همین ایجنت ذخیره می‌شود و چت‌های قبلی حفظ می‌مانند.' : 'اگر مدل را خالی بگذاری، مدل پیش‌فرض پرووایدر یا مغز کارن استفاده می‌شود.'}</div>`,
    onSubmit: async (data) => {
      const name = String(data.get('name') || '').trim();
      if (!name) throw new Error('نام ایجنت را بنویس.');
      const payload = {
        name,
        role: String(data.get('role') || 'Engineer'),
        parent_agent_id: String(data.get('parent_agent_id') || ''),
        provider_id: String(data.get('provider_id') || ''),
        model: String(data.get('model') || '').trim(),
        instruction: String(data.get('instruction') || ''),
      };
      const result = isEdit
        ? await command('update_agent', { agent_id: agent.id, ...payload })
        : await command('create_agent', payload);
      if (result?.snapshot) applySnapshot(result.snapshot);
      flash(isEdit ? 'ایجنت ویرایش شد.' : (payload.parent_agent_id ? 'Subagent ساخته شد.' : 'ایجنت ساخته شد.'));
    },
  });
}

function openProviderKeyModal(provider) {
  openModal({
    title: `کلید API برای ${provider.name}`,
    submitLabel: 'ذخیره در Vault',
    html: `${fieldHtml('کلید API', '<input name="api_key" type="password" dir="ltr" autocomplete="off" placeholder="sk-..." />', 'کلید فقط رمزنگاری‌شده به Vault ویندوز دسکتاپ می‌رود و در snapshot نمایش داده نمی‌شود.')}`,
    onSubmit: async (data) => {
      const key = String(data.get('api_key') || '').trim();
      if (!key) throw new Error('کلید را وارد کن.');
      const result = await command('provider_set_key', { provider_id: provider.id, api_key: key });
      if (result?.snapshot) applySnapshot(result.snapshot);
      flash('کلید در Vault ذخیره شد.');
    },
  });
}

function openProviderModal() {
  openModal({
    title: 'افزودن پرووایدر مدل',
    submitLabel: 'اتصال و تست',
    html: `
      ${fieldHtml('نام', '<input name="name" placeholder="مثلاً OpenCode یا DeepSeek" />')}
      <div class="m-form-grid">
        ${fieldHtml('نوع', '<select name="kind"><option value="openai-compatible">OpenAI-compatible API</option><option value="ollama-local">Ollama (محلی)</option><option value="opencode">OpenCode CLI</option><option value="claude-code">Claude Code CLI</option><option value="codex">Codex CLI</option></select>')}
        ${fieldHtml('مدل پیش‌فرض', '<input name="model" dir="ltr" placeholder="اختیاری — مثلاً gpt-4.1-mini" />')}
      </div>
      ${fieldHtml('Base URL', '<input name="base_url" dir="ltr" placeholder="https://api.example.com/v1" />', 'برای CLIها معمولاً خالی باشد؛ برای سرویس‌های OpenAI-compatible آدرس کامل /v1 را وارد کن.')}
      ${fieldHtml('کلید API (اختیاری)', '<input name="api_key" type="password" dir="ltr" autocomplete="off" />', 'در Vault دسکتاپ ذخیره می‌شود.')}
      <label class="m-check"><input type="checkbox" name="use_for_self" value="1" /> از این پرووایدر به‌عنوان مغز کارن استفاده کن</label>`,
    onSubmit: async (data) => {
      const name = String(data.get('name') || '').trim();
      if (!name) throw new Error('نام پرووایدر را وارد کن.');
      const result = await command('provider_connect', {
        name,
        kind: String(data.get('kind') || 'openai-compatible'),
        base_url: String(data.get('base_url') || '').trim(),
        api_key: String(data.get('api_key') || '').trim(),
        model: String(data.get('model') || '').trim(),
        use_for_self: data.get('use_for_self') === '1',
      }, 90000);
      if (result?.snapshot) applySnapshot(result.snapshot);
      flash(result?.result?.ok ? 'پرووایدر وصل و تست شد.' : `پرووایدر ثبت شد؛ تست: ${result?.result?.detail || result?.result?.error || 'ناموفق'}`);
    },
  });
}

function openSetKarenBrainModal(provider) {
  const models = provider.models || [];
  openModal({
    title: `انتخاب مدل کارن از ${provider.name}`,
    submitLabel: 'تنظیم مغز کارن',
    html: `${fieldHtml('مدل', models.length ? `<select name="model">${models.map((model) => `<option value="${escapeHtml(model)}" ${model === provider.default_model ? 'selected' : ''}>${escapeHtml(model)}</option>`).join('')}</select>` : '<input name="model" dir="ltr" placeholder="نام مدل" />', 'کارن با همین پرووایدر و مدل پاسخ می‌دهد.')}`,
    onSubmit: async (data) => {
      const model = String(data.get('model') || '').trim();
      if (!model) throw new Error('مدل را انتخاب یا وارد کن.');
      const result = await command('set_karen_brain', { provider_id: provider.id, model });
      if (result?.snapshot) applySnapshot(result.snapshot);
      flash('مغز کارن به‌روزرسانی شد.');
    },
  });
}

function openProjectModal() {
  openModal({
    title: 'باز کردن پروژهٔ جدید',
    submitLabel: 'باز کردن پوشه',
    html: `
      ${fieldHtml('نام پروژه', '<input name="name" placeholder="مثلاً Trading Bot Pro" />')}
      ${fieldHtml('مسیر کامل پوشه روی کامپیوتر', '<input name="path" dir="ltr" placeholder="D:\\Projects\\MyApp" />', 'پوشه باید از قبل روی کامپیوتر وجود داشته باشد؛ فایل‌های آن حذف یا جابه‌جا نمی‌شوند.')}
      <div class="m-form-grid">
        ${fieldHtml('دسته', '<input name="category" value="General" />')}
        ${fieldHtml('توضیح کوتاه', '<input name="description" />')}
      </div>`,
    onSubmit: async (data) => {
      const name = String(data.get('name') || '').trim();
      const path = String(data.get('path') || '').trim();
      if (!path) throw new Error('مسیر پوشه را وارد کن.');
      const result = await command('create_project', { name, path, category: String(data.get('category') || 'General'), description: String(data.get('description') || '') });
      if (result?.snapshot) applySnapshot(result.snapshot);
      if (result?.project?.id) { selectProject(result.project.id); state.fileProjectId = result.project.id; }
      flash('پروژه باز شد.');
    },
  });
}

function openRoomModal(room = null, projectId = '') {
  const isEdit = Boolean(room);
  const pid = room?.project_id || projectId || state.selectedProjectId || state.projects[0]?.id || '';
  const selectedAgents = new Set(room?.agent_ids || [KAREN_ID_FALLBACK()]);
  const agents = state.agents.filter((agent) => !agent.internal);
  openModal({
    title: isEdit ? `ویرایش روم ${room.name}` : 'ساخت روم جدید',
    submitLabel: isEdit ? 'ذخیره' : 'ساخت روم',
    html: `
      ${fieldHtml('نام روم', `<input name="name" value="${escapeHtml(room?.name || '')}" placeholder="مثلاً Backend Team" />`)}
      <div class="m-form-grid">
        ${fieldHtml('نوع', `<select name="kind"><option value="team" ${(!room || room.kind === 'team') ? 'selected' : ''}>Team</option><option value="personal" ${room?.kind === 'personal' ? 'selected' : ''}>Personal</option><option value="task" ${room?.kind === 'task' ? 'selected' : ''}>Task</option></select>`)}
        ${fieldHtml('دسته', `<input name="category" value="${escapeHtml(room?.category || 'General')}" />`)}
      </div>
      ${fieldHtml('توضیح', `<input name="description" value="${escapeHtml(room?.description || '')}" />`)}
      <div class="m-field"><span>اعضای روم</span><div class="m-check-grid">${agents.map((agent) => `<label class="m-check"><input type="checkbox" name="agent" value="${escapeHtml(agent.id)}" ${selectedAgents.has(agent.id) ? 'checked' : ''} /> ${escapeHtml(agent.name)}${agent.subagent ? ' (subagent)' : ''}</label>`).join('')}</div><small>حتی اگر ایجنت عضو روم نباشد، با @نام در چت می‌توانی همان لحظه با او همکاری کنی.</small></div>`,
    onSubmit: async (data, form) => {
      const name = String(data.get('name') || '').trim();
      if (!name) throw new Error('نام روم را وارد کن.');
      const agentIds = Array.from(form.querySelectorAll('input[name="agent"]:checked')).map((el) => el.value);
      const payload = { name, kind: String(data.get('kind') || 'team'), category: String(data.get('category') || 'General'), description: String(data.get('description') || '') };
      let result;
      if (isEdit) {
        result = await command('update_room', { room_id: room.id, ...payload });
        if (agentIds.length) result = await command('assign_room_agents', { room_id: room.id, agent_ids: agentIds });
      } else {
        result = await command('create_room', { project_id: pid, ...payload, agent_ids: agentIds.length ? agentIds : [state.agents.find((a) => a.super_agent)?.id || 'agt_karen'] });
      }
      if (result?.snapshot) applySnapshot(result.snapshot);
      flash(isEdit ? 'روم ویرایش شد.' : 'روم ساخته شد.');
    },
  });
}

function KAREN_ID_FALLBACK() {
  return state.agents.find((agent) => agent.super_agent)?.id || 'agt_karen';
}

function openTaskModal(task = null) {
  const isEdit = Boolean(task);
  const projectId = task?.project_id || state.taskFilterProject || state.selectedProjectId || state.projects[0]?.id || '';
  const statuses = [['backlog', 'Backlog'], ['in_progress', 'در حال انجام'], ['review', 'بازبینی'], ['done', 'انجام‌شده'], ['blocked', 'مسدود']];
  openModal({
    title: isEdit ? 'ویرایش تسک' : 'تسک جدید',
    submitLabel: isEdit ? 'ذخیره' : 'ساخت تسک',
    html: `
      ${fieldHtml('عنوان', `<input name="title" value="${escapeHtml(task?.title || '')}" placeholder="مثلاً افزودن تست‌های پرداخت" />`)}
      ${fieldHtml('توضیح', `<textarea name="description" rows="3">${escapeHtml(task?.description || '')}</textarea>`)}
      <div class="m-form-grid">
        ${fieldHtml('وضعیت', `<select name="status">${statuses.map(([value, label]) => `<option value="${value}" ${(task?.status || 'backlog') === value ? 'selected' : ''}>${label}</option>`).join('')}</select>`)}
        ${fieldHtml('اولویت', `<select name="priority">${['low', 'normal', 'high'].map((value) => `<option value="${value}" ${(task?.priority || 'normal') === value ? 'selected' : ''}>${value}</option>`).join('')}</select>`)}
      </div>
      ${fieldHtml('مالک', `<select name="owner_agent_id"><option value="">بدون مالک</option>${state.agents.filter((a) => !a.internal).map((agent) => `<option value="${escapeHtml(agent.id)}" ${task?.owner_agent_id === agent.id ? 'selected' : ''}>${escapeHtml(agent.name)}</option>`).join('')}</select>`)}
      ${fieldHtml('شاهد/Evidence', `<input name="evidence" value="${escapeHtml(task?.evidence || '')}" placeholder="لینک تست، خروجی یا توضیح" />`)}
      ${!isEdit ? fieldHtml('پروژه', `<select name="project_id">${projectOptions(projectId)}</select>`) : ''}`,
    onSubmit: async (data) => {
      const title = String(data.get('title') || '').trim();
      if (!title) throw new Error('عنوان تسک را وارد کن.');
      const payload = {
        title,
        description: String(data.get('description') || ''),
        status: String(data.get('status') || 'backlog'),
        priority: String(data.get('priority') || 'normal'),
        owner_agent_id: String(data.get('owner_agent_id') || '') || null,
        evidence: String(data.get('evidence') || ''),
      };
      if (isEdit) await command('update_task', { task_id: task.id, ...payload });
      else await command('create_task', { ...payload, project_id: String(data.get('project_id') || projectId) || state.projects[0]?.id || '' });
      flash(isEdit ? 'تسک ذخیره شد.' : 'تسک ساخته شد.');
    },
  });
}

function openGoalModal(projectId) {
  const pid = projectId || state.goalProjectId || state.selectedProjectId || state.projects[0]?.id || '';
  const agents = state.agents.filter((agent) => !agent.internal && !agent.subagent);
  openModal({
    title: 'شروع حالت هدف',
    submitLabel: 'شروع Goal Mode',
    html: `
      ${fieldHtml('پروژه', `<select name="project_id">${projectOptions(pid)}</select>`)}
      ${fieldHtml('هدف (چه نتیجه‌ای باید محقق شود؟)', '<textarea name="goal" rows="3" placeholder="مثلاً تست‌ها را سبز کن و خطای پرداخت را طوری رفع کن که همه تست‌ها پاس شوند"></textarea>')}
      ${fieldHtml('معیار پذیرش (اختیاری)', '<textarea name="acceptance_criteria" rows="2" placeholder="مثلاً pytest exit 0"></textarea>')}
      <div class="m-form-grid">
        ${fieldHtml('دستور تأیید مستقل (اختیاری)', '<input name="verify_command" dir="ltr" placeholder="pytest -q" />')}
        ${fieldHtml('سقف زمان (ساعت)', '<input name="hours" type="number" min="0.1" max="168" step="0.5" value="6" />')}
      </div>
      ${fieldHtml('عامل اجراکننده', `<select name="agent_id">${agents.map((agent) => `<option value="${escapeHtml(agent.id)}" ${agent.super_agent ? 'selected' : ''}>${escapeHtml(agent.name)}</option>`).join('')}</select>`)}`,
    onSubmit: async (data) => {
      const goal = String(data.get('goal') || '').trim();
      if (!goal) throw new Error('هدف را واضح بنویس.');
      const hours = Math.max(0.1, Math.min(168, Number(data.get('hours') || 6)));
      const result = await command('goal_start', {
        project_id: String(data.get('project_id') || pid),
        goal,
        acceptance_criteria: String(data.get('acceptance_criteria') || ''),
        verify_command: String(data.get('verify_command') || ''),
        max_runtime_seconds: Math.round(hours * 3600),
        cooldown_seconds: 2,
        agent_id: String(data.get('agent_id') || KAREN_ID_FALLBACK()),
      });
      if (result?.snapshot) applySnapshot(result.snapshot);
      state.goalProjectId = String(data.get('project_id') || pid);
      flash('حالت هدف شروع شد.');
    },
  });
}

function openScheduleModal(job = null) {
  const isEdit = Boolean(job);
  const projectId = job?.project_id || state.scheduleProjectId || state.selectedProjectId || state.projects[0]?.id || '';
  openModal({
    title: isEdit ? `ویرایش ${job.name}` : 'زمان‌بندی جدید',
    submitLabel: isEdit ? 'ذخیره' : 'ساخت زمان‌بندی',
    html: `
      ${!isEdit ? fieldHtml('پروژه', `<select name="project_id">${projectOptions(projectId)}</select>`) : ''}
      ${fieldHtml('نام', `<input name="name" value="${escapeHtml(job?.name || '')}" placeholder="مثلاً گزارش روزانه" />`)}
      ${fieldHtml('کار (پرامپت)', `<textarea name="prompt" rows="3" placeholder="مثلاً وضعیت پروژه را گزارش بده">${escapeHtml(job?.prompt || '')}</textarea>`)}
      <div class="m-form-grid">
        ${fieldHtml('نوع', `<select name="schedule_kind">${[['interval', 'هر چند دقیقه/ساعت'], ['daily', 'روزانه'], ['weekly', 'هفتگی'], ['cron', 'Cron']].map(([value, label]) => `<option value="${value}" ${(job?.schedule_kind || 'interval') === value ? 'selected' : ''}>${label}</option>`).join('')}</select>`)}
        ${fieldHtml('فاصله (ثانیه) / زمان HH:MM', `<input name="interval_or_time" value="${escapeHtml(job?.schedule_kind === 'daily' || job?.schedule_kind === 'weekly' ? (job?.time_of_day || '09:00') : String(job?.interval_seconds || 3600))}" dir="ltr" placeholder="3600 یا 09:00" />`)}
      </div>
      ${fieldHtml('Cron expr (فقط برای نوع Cron)', `<input name="cron_expr" value="${escapeHtml(job?.cron_expr || '')}" dir="ltr" placeholder="*/5 * * * *" />`)}
      ${fieldHtml('عامل', `<select name="agent_id">${state.agents.filter((a) => !a.internal).map((agent) => `<option value="${escapeHtml(agent.id)}" ${(job?.agent_id || KAREN_ID_FALLBACK()) === agent.id ? 'selected' : ''}>${escapeHtml(agent.name)}</option>`).join('')}</select>`)}`,
    onSubmit: async (data) => {
      const prompt = String(data.get('prompt') || '').trim();
      if (!prompt) throw new Error('متن کار زمان‌بندی را بنویس.');
      const kind = String(data.get('schedule_kind') || 'interval');
      const rawTime = String(data.get('interval_or_time') || '').trim();
      const payload = {
        name: String(data.get('name') || prompt.slice(0, 50)),
        prompt,
        schedule_kind: kind,
        agent_id: String(data.get('agent_id') || KAREN_ID_FALLBACK()),
        enabled: true,
      };
      if (kind === 'interval') payload.interval_seconds = Math.max(10, Number(rawTime) || 3600);
      else if (kind === 'daily' || kind === 'weekly') payload.time_of_day = /^\d{1,2}:\d{2}$/.test(rawTime) ? rawTime : '09:00';
      else payload.cron_expr = String(data.get('cron_expr') || rawTime || '*/5 * * * *').trim();
      if (!isEdit) payload.project_id = String(data.get('project_id') || projectId);
      if (isEdit) await command('update_schedule', { job_id: job.id, ...payload });
      else await command('create_schedule', payload);
      flash(isEdit ? 'زمان‌بندی ذخیره شد.' : 'زمان‌بندی ساخته شد.');
    },
  });
}

function openMemoryModal() {
  const projectId = state.memoryProjectId || state.selectedProjectId || state.projects[0]?.id || '';
  openModal({
    title: 'یادداشت حافظهٔ جدید',
    submitLabel: 'ذخیره در حافظه',
    html: `
      ${fieldHtml('پروژه', `<select name="project_id">${projectOptions(projectId)}</select>`)}
      <div class="m-form-grid">
        ${fieldHtml('نوع', '<select name="kind"><option value="note">note</option><option value="decision">decision</option><option value="lesson">lesson</option><option value="rule">rule</option></select>')}
        ${fieldHtml('عنوان', '<input name="title" placeholder="عنوان کوتاه" />')}
      </div>
      ${fieldHtml('متن', '<textarea name="content" rows="4" placeholder="چه چیزی باید برای بعد بماند؟"></textarea>')}`,
    onSubmit: async (data) => {
      const title = String(data.get('title') || '').trim();
      const content = String(data.get('content') || '').trim();
      if (!title || !content) throw new Error('عنوان و متن یادداشت لازم است.');
      await command('add_memory', { project_id: String(data.get('project_id') || projectId), kind: String(data.get('kind') || 'note'), title, content, tags: ['mobile'] });
      flash('در حافظه ذخیره شد.');
    },
  });
}

function openReferenceModal() {
  const projectId = state.referenceProjectId || state.selectedProjectId || state.projects[0]?.id || '';
  openModal({
    title: 'افزودن پوشهٔ مرجع',
    submitLabel: 'ثبت و ایندکس',
    html: `
      ${fieldHtml('مسیر کامل پوشه روی کامپیوتر', '<input name="path" dir="ltr" placeholder="D:\\Books\\Handbook" />', 'پوشه در پس‌زمینه index می‌شود و در پاسخ‌ها استفاده خواهد شد.')}
      ${fieldHtml('عنوان (اختیاری)', '<input name="title" placeholder="مثلاً کتاب راهنمای تیم" />')}
      ${fieldHtml('پروژه', `<select name="project_id"><option value="">همهٔ پروژه‌ها</option>${projectOptions(projectId)}</select>`)}
      ${fieldHtml('برای ایجنت', `<select name="agent_id"><option value="">همهٔ ایجنت‌ها</option>${state.agents.filter((a) => !a.internal).map((agent) => `<option value="${escapeHtml(agent.id)}">${escapeHtml(agent.name)}</option>`).join('')}</select>`)}`,
    onSubmit: async (data) => {
      const path = String(data.get('path') || '').trim();
      if (!path) throw new Error('مسیر پوشه را وارد کن.');
      await command('reference_add_folder', { path, title: String(data.get('title') || ''), project_id: String(data.get('project_id') || ''), agent_id: String(data.get('agent_id') || '') }, 60000);
      flash('پوشهٔ مرجع ثبت شد و در حال ایندکس است.');
    },
  });
}

function openConnectorModal(item = null, kindValue = '') {
  const isEdit = Boolean(item);
  const kinds = state.integrations.kinds || {};
  const kind = kindValue || state.connectorKind || item?.kind || Object.keys(kinds)[0] || '';
  const meta = kinds[kind] || { label: kind, fields: [], actions: [] };
  state.connectorKind = kind;
  const fieldsHtml = (meta.fields || []).map((field) => {
    const existing = item?.config?.[field.key] ?? (field.secret ? '' : '');
    const inputType = field.secret ? 'password' : (field.type === 'number' ? 'number' : 'text');
    return fieldHtml(
      `${escapeHtml(field.label || field.key)}${field.required ? ' *' : ''}`,
      `<input name="field_${escapeHtml(field.key)}" type="${inputType}" dir="${field.secret || field.key.includes('url') || field.key.includes('token') ? 'ltr' : 'auto'}" value="${escapeHtml(existing)}" ${field.secret ? 'autocomplete="off" placeholder="برای تغییر مقدار جدید وارد کن"' : ''} />`,
      field.secret && item?.has_secret?.[field.key] ? 'کلید قبلاً در Vault ذخیره شده؛ برای تغییر مقدار جدید بنویس.' : '',
    );
  }).join('');
  if (!item) {
    openModal({
      title: 'انتخاب نوع اتصال',
      submitLabel: 'ادامه',
      html: `${fieldHtml('نوع سرویس', `<select name="kind">${Object.entries(kinds).map(([k, v]) => `<option value="${escapeHtml(k)}" ${k === kind ? 'selected' : ''}>${escapeHtml(v.label || k)}</option>`).join('')}</select>`)}`,
      onSubmit: async (data) => {
        const chosen = String(data.get('kind') || kind);
        state.connectorKind = chosen;
        openConnectorModal(null, chosen);
      },
    });
    return;
  }
  openModal({
    title: isEdit ? `ویرایش ${item.name}` : `افزودن ${meta.label || kind}`,
    submitLabel: isEdit ? 'ذخیره' : 'ساخت اتصال',
    html: `
      ${fieldHtml('نام', `<input name="name" value="${escapeHtml(item?.name || meta.label || '')}" />`)}
      ${fieldsHtml}`,
    onSubmit: async (data, form) => {
      const payload = { name: String(data.get('name') || meta.label || kind) };
      for (const field of meta.fields || []) {
        const value = String(data.get(`field_${field.key}`) || '').trim();
        if (value) payload[field.key] = value;
      }
      if (isEdit) await command('connector_update', { integration_id: item.id, data: payload });
      else await command('connector_create', { data: { ...payload, kind, name: payload.name } });
      state.connectorKind = '';
      flash(isEdit ? 'اتصال ذخیره شد.' : 'اتصال ساخته شد.');
    },
  });
}

function openConfirm({ title, message, submitLabel, onConfirm }) {
  openModal({
    title,
    submitLabel,
    html: `<p class="m-confirm-text">${message}</p>`,
    onSubmit: async () => { await onConfirm(); },
  });
}

// ---------------------------------------------------------------- chat & file actions
function selectAgent(agentId) {
  const agent = state.agents.find((item) => item.id === agentId);
  if (!agent) return;
  state.activeAgentId = agentId;
  saveStored(AGENT_KEY, agentId);
  const direct = Array.from(state.rooms.values()).find((room) => room.name === `Direct: ${agent.name}` || (room.kind === 'personal' && (room.agent_ids || []).length === 1 && room.agent_ids[0] === agentId));
  state.activeRoomId = direct ? direct.id : '';
  if (state.activeRoomId) saveStored(ROOM_KEY, state.activeRoomId);
  state.screen = 'chat';
  state.draft = '';
  state.mention = null;
  renderAll();
  if (state.activeRoomId) void refreshMessages(state.activeRoomId);
}

function openRoomChat(roomId) {
  const room = state.rooms.get(roomId);
  if (!room) return;
  state.activeRoomId = roomId;
  saveStored(ROOM_KEY, roomId);
  if (room.project_id) selectProject(room.project_id);
  if ((room.agent_ids || []).length === 1) { state.activeAgentId = room.agent_ids[0]; saveStored(AGENT_KEY, state.activeAgentId); }
  state.screen = 'chat';
  state.draft = '';
  state.mention = null;
  state.chatScrollRoom = '';
  state.scrollToBottomOnNext = true;
  renderAll();
  void refreshMessages(roomId);
}

async function refreshMessages(roomId, silent = true) {
  if (!roomId) return;
  try {
    const result = await command('get_messages', { room_id: roomId, limit: 30 }, 30000);
    const room = state.rooms.get(roomId);
    if (!room || !result) return;
    room.messages = result.messages || room.messages;
    state.hasMoreByRoom[roomId] = Boolean(result.has_more);
    if (state.activeRoomId === roomId && state.screen === 'chat') {
      if (!silent) renderChatScreen($('mScreen'));
      else renderChatMessages();
    }
  } catch { /* snapshot remains usable */ }
}

async function loadOlderMessages() {
  const roomId = state.activeRoomId;
  const room = state.rooms.get(roomId);
  if (!room || state.loadingOlder) return;
  const first = (room.messages || [])[0];
  if (!first) return;
  const scroller = $('mScroll');
  const prevHeight = scroller ? scroller.scrollHeight : 0;
  const prevTop = scroller ? scroller.scrollTop : 0;
  state.loadingOlder = true;
  try {
    const result = await command('get_messages', { room_id: roomId, before: first.id, limit: 30 }, 30000);
    const current = state.rooms.get(roomId);
    if (current && result?.messages) {
      const seen = new Set((current.messages || []).map((m) => m.id));
      const older = result.messages.filter((m) => !seen.has(m.id));
      current.messages = [...older, ...(current.messages || [])];
      state.hasMoreByRoom[roomId] = Boolean(result.has_more);
    }
  } catch (err) {
    showError(err?.message || String(err));
  } finally {
    state.loadingOlder = false;
    if (state.screen === 'chat') {
      renderChatScreen($('mScreen'));
      const node = $('mScroll');
      if (node && prevHeight) node.scrollTop = node.scrollHeight - prevHeight + prevTop;
    }
  }
}

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || '').split(',')[1] || '');
    reader.onerror = () => reject(new Error('خواندن فایل ممکن نشد.'));
    reader.readAsDataURL(file);
  });
}

async function uploadChatFiles(files) {
  const roomId = state.activeRoomId;
  if (!roomId) { showError('اول یک گفتگو را باز کن، بعد فایل بفرست.'); return; }
  if (!files.length) return;
  for (const file of files) {
    if (file.size > 8 * 1024 * 1024) { showError(`فایل ${file.name} بزرگ‌تر از ۸ مگابایت است.`); continue; }
    state.uploading = true;
    renderComposerState();
    try {
      const data = await fileToBase64(file);
      const result = await command('upload_attachment', { room_id: roomId, filename: file.name || `mobile-${Date.now()}.png`, mime: file.type || 'application/octet-stream', data_base64: data }, 90000);
      if (result?.attachment) state.pendingAttachments.push(result.attachment);
    } catch (err) {
      showError(err?.message || String(err));
    } finally {
      state.uploading = false;
      renderComposerState();
      renderPendingAttachments();
    }
  }
}

async function sendChat(overrideText = '') {
  const content = String(overrideText || state.draft || '').trim();
  const attachments = [...state.pendingAttachments];
  if ((!content && !attachments.length) || state.uploading) return;
  const agent = currentAgent();
  const room = activeRoom();
  const agentId = room && (room.agent_ids || []).length === 1 ? room.agent_ids[0] : (room && room.agent_ids?.length ? room.agent_ids[0] : (agent?.id || KAREN_ID_FALLBACK()));
  const projectId = room?.project_id || state.selectedProjectId || state.projects[0]?.id || '';
  const payload = {
    agent_id: agentId,
    content: content || `Shared ${attachments.length} attachment(s).`,
    attachment_ids: attachments.map((att) => att.id),
  };
  if (projectId) payload.project_id = projectId;
  if (room?.id) payload.room_id = room.id;
  if (room && (room.agent_ids || []).length > 1) payload.recipient_id = 'all';
  const requestId = 'chat-' + Math.random().toString(16).slice(2, 10);
  const pending = { id: 'tmp-' + requestId, request_id: requestId, room_id: room?.id || '__new__', sender_type: 'user', sender_name: 'You', content: payload.content, attachments: attachments.map((att) => ({ id: att.id, name: att.name, mime: att.mime, size: att.size, kind: att.kind })), created_at: new Date().toISOString() };
  state.pending.push(pending);
  state.draft = '';
  state.pendingAttachments = [];
  state.mention = null;
  const input = $('mInput');
  if (input) { input.value = ''; autoGrow(input); }
  renderPendingAttachments();
  renderMentionMenu();
  state.scrollToBottomOnNext = true;
  renderChatMessages();
  renderComposerState();
  try {
    const result = await command('chat', payload, 60000, requestId);
    state.pending = state.pending.filter((item) => item.request_id !== requestId);
    if (result?.room_id && !state.activeRoomId) {
      state.activeRoomId = result.room_id;
      saveStored(ROOM_KEY, state.activeRoomId);
    }
    requestSnapshot(false);
    if (state.screen === 'chat') { renderChatScreen($('mScreen')); }
  } catch (err) {
    state.pending = state.pending.filter((item) => item.request_id !== requestId);
    if (!state.draft) state.draft = content;
    if (!state.pendingAttachments.length) state.pendingAttachments = attachments;
    renderComposer();
    showError(err?.message || String(err));
  }
}

function insertMention(agent) {
  const input = $('mInput');
  if (!input || !state.mention) return;
  const value = input.value || '';
  const cursor = input.selectionStart ?? value.length;
  const next = `${value.slice(0, state.mention.start)}@${agent.name} ${value.slice(cursor)}`;
  input.value = next;
  state.draft = next;
  const nextCursor = state.mention.start + agent.name.length + 2;
  state.mention = null;
  input.focus();
  input.setSelectionRange(nextCursor, nextCursor);
  autoGrow(input);
  renderMentionMenu();
  renderComposerState();
}

async function viewAttachment(attachmentId) {
  openModal({ title: 'در حال دریافت پیوست…', html: '<div class="m-modal-loading">پیوست از دسکتاپ دریافت می‌شود…</div>' });
  try {
    const result = await command('get_attachment', { attachment_id: attachmentId }, 60000);
    const att = result.attachment || {};
    const bytes = Uint8Array.from(atob(result.data_base64 || ''), (ch) => ch.charCodeAt(0));
    const blob = new Blob([bytes], { type: att.mime || 'application/octet-stream' });
    const url = URL.createObjectURL(blob);
    state.attachmentPreview = { url, name: att.name, kind: att.kind, mime: att.mime };
    let body = '';
    if (att.kind === 'image') body = `<img class="m-att-preview-img" src="${url}" alt="${escapeHtml(att.name)}" />`;
    else if (att.kind === 'pdf') body = `<iframe class="m-att-preview-frame" src="${url}" title="${escapeHtml(att.name)}"></iframe>`;
    else if (att.kind === 'audio') body = `<audio controls src="${url}" style="width:100%"></audio>`;
    else if (att.kind === 'video') body = `<video controls src="${url}" style="width:100%;max-height:60vh"></video>`;
    else if (/^text\/|json|xml|javascript/.test(att.mime || '') || /\.(md|txt|py|js|ts|json|csv|log)$/i.test(att.name || '')) body = `<pre class="m-file-preview" dir="auto">${escapeHtml(await blob.text())}</pre>`;
    else body = `<div class="m-empty">پیش‌نمایش این نوع فایل در گوشی ممکن نیست؛ می‌توانی دانلودش کنی.</div>`;
    openModal({
      title: att.name || 'پیوست',
      wide: true,
      html: `<div class="m-att-preview-top"><small>${escapeHtml(att.mime || '')} · ${formatBytes(att.size)}</small><a class="m-btn primary" href="${url}" download="${escapeHtml(att.name || 'file')}">⬇ دانلود</a></div>${body}`,
    });
  } catch (err) {
    openModal({ title: 'پیوست', html: `<div class="m-alert">${escapeHtml(err?.message || String(err))}</div>` });
  }
}

async function downloadAttachment(attachmentId) {
  try {
    const result = await command('get_attachment', { attachment_id: attachmentId }, 60000);
    const att = result.attachment || {};
    const bytes = Uint8Array.from(atob(result.data_base64 || ''), (ch) => ch.charCodeAt(0));
    const url = URL.createObjectURL(new Blob([bytes], { type: att.mime || 'application/octet-stream' }));
    const a = document.createElement('a');
    a.href = url; a.download = att.name || 'download'; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    flash('پیوست دانلود شد.');
  } catch (err) {
    showError(err?.message || String(err));
  }
}

async function openFilePreview(projectId, path) {
  openModal({ title: path, wide: true, html: '<div class="m-modal-loading">در حال خواندن فایل…</div>' });
  try {
    const result = await command('get_file', { project_id: projectId, path }, 30000);
    openModal({
      title: `${result.path} · ${formatBytes(result.size)}`,
      wide: true,
      html: `${result.truncated ? '<div class="m-alert">فایل بزرگ است؛ بخش ابتدایی نمایش داده شد.</div>' : ''}<pre class="m-file-preview" dir="auto">${escapeHtml(result.content || '')}</pre>`,
    });
  } catch (err) {
    openModal({ title: path, wide: true, html: `<div class="m-alert">${escapeHtml(err?.message || String(err))}</div>` });
  }
}

function renderSheet() {
  const node = $('mSheet');
  if (!node) return;
  if (!state.sheetOpen) { node.innerHTML = ''; return; }
  const perm = 'Notification' in window ? Notification.permission : 'unsupported';
  const settings = state.settings || {};
  node.innerHTML = `
    <div class="m-sheet-backdrop" data-act="close-sheet"></div>
    <div class="m-sheet" role="dialog" aria-label="تنظیمات">
      <button type="button" class="m-icon-btn m-sheet-close" data-act="close-sheet" aria-label="بستن تنظیمات">✕</button>
      <div class="m-sheet-handle"></div>
      <h3>اتصال</h3>
      <div class="m-kv"><span>دسکتاپ</span><strong>${escapeHtml(state.pairing?.label || 'NeuroForge Studio')}</strong></div>
      <div class="m-kv"><span>دستگاه</span><strong>${escapeHtml(deviceName())} · ${escapeHtml(deviceId().slice(-6))}</strong></div>
      <div class="m-kv"><span>رله</span><strong>${escapeHtml(state.status)}${state.desktopOnline ? ' · دسکتاپ آنلاین' : ''}</strong></div>
      <div class="m-kv"><span>موتور</span><strong>NeuroForge ${escapeHtml(state.snapshot?.studio?.neuroforge_version || '')} · Studio ${escapeHtml(state.snapshot?.studio?.version || '')}</strong></div>
      <div class="m-kv"><span>رمزنگاری</span><strong>AES-256-GCM · کلید فقط روی دو دستگاه</strong></div>
      <form id="mSettingsForm">
        <h3>رفتار Studio</h3>
        <label class="m-check"><input type="checkbox" name="memory_mode" ${settings.memory_mode !== false ? 'checked' : ''} /> حالت حافظهٔ بلندمدت فعال باشد</label>
        <label class="m-check"><input type="checkbox" name="faith_love_layer" ${settings.faith_love_layer !== false ? 'checked' : ''} /> لایهٔ ارزش‌ها (صداقت، شفقت، احترام) فعال باشد</label>
        <label class="m-check"><input type="checkbox" name="infinity_use_model" ${settings.infinity_use_model !== false ? 'checked' : ''} /> Infinity Learning از مدل استفاده کند</label>
        ${fieldHtml('فاصلهٔ چرخهٔ Infinity (ثانیه)', `<input name="infinity_interval" type="number" min="1" max="3600" value="${escapeHtml(String(settings.infinity_interval ?? 45))}" />`)}
        <button type="submit" class="m-sheet-btn primary">ذخیرهٔ تنظیمات</button>
      </form>
      <h3>اعلان‌ها</h3>
      <p class="m-sheet-note">برای هشدار پاسخ‌های جدید و خطاهای اجرا. روی اندروید این صفحه را به صفحهٔ اصلی اضافه کن تا اعلان‌ها مطمئن‌تر باشند.</p>
      <button type="button" class="m-sheet-btn" data-act="notify" ${perm === 'granted' ? 'disabled' : ''}>${perm === 'granted' ? 'اعلان‌ها فعال است ✓' : perm === 'unsupported' ? 'اعلان پشتیبانی نمی‌شود' : 'فعال‌کردن اعلان‌ها'}</button>
      <h3>داده و نشست</h3>
      <button type="button" class="m-sheet-btn" data-act="refresh">به‌روزرسانی کامل workspace</button>
      <button type="button" class="m-sheet-btn danger" data-act="forget">فراموش‌کردن این گوشی (خروج)</button>
      <p class="m-sheet-note">با خروج، کلید جفت‌سازی از این گوشی پاک می‌شود؛ داده‌ها روی دسکتاپ باقی می‌مانند. تا وقتی از دسکتاپ حذف نکنی، نشست روی این گوشی می‌ماند.</p>
    </div>`;
}

function enableNotifications() {
  if (!('Notification' in window)) { showError('این مرورگر اعلان را پشتیبانی نمی‌کند.'); return; }
  Notification.requestPermission().then((permission) => {
    renderHeader(); renderSheet();
    if (permission === 'granted') notify('اعلان‌ها فعال شد', 'از این پس پاسخ‌ها و خطاهای مهم را روی گوشی می‌بینی.', true);
    else showError('اجازهٔ اعلان داده نشد. از تنظیمات مرورگر می‌توانی فعال کنی.');
  }).catch((err) => showError(err?.message || String(err)));
}

function signOut() {
  state.pairing = null;
  cachedKey = null;
  state.sheetOpen = false;
  state.modal = null;
  saveStored(PAIR_KEY, '');
  try { state.client?.end(true); } catch { /* ignore */ }
  state.client = null;
  state.booted = false;
  renderAll();
}

function toggleVoiceInput() {
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition) { showError('ورودی صوتی در این مرورگر نیست؛ از میکروفون کیبورد یا دسکتاپ استفاده کن.'); return; }
  if (state.recording && state.recognition) {
    try { state.recognition.stop(); } catch { /* ignore */ }
    state.recording = false;
    renderComposer();
    return;
  }
  try {
    const recognition = new Recognition();
    state.recognition = recognition;
    recognition.lang = 'fa-IR';
    recognition.interimResults = false;
    recognition.continuous = false;
    recognition.onresult = (event) => {
      const transcript = Array.from(event.results || []).map((item) => item[0]?.transcript || '').join(' ').trim();
      if (transcript) { state.draft = transcript; const input = $('mInput'); if (input) { input.value = transcript; autoGrow(input); } renderComposerState(); }
    };
    recognition.onerror = (event) => {
      state.recording = false;
      showError(event?.error === 'network' ? 'تشخیص گفتار مرورگر به سرویس شبکه نیاز دارد و در اینجا در دسترس نیست.' : `خطای ورودی صوتی: ${event?.error || 'نامشخص'}`);
      renderComposer();
    };
    recognition.onend = () => { state.recording = false; renderComposer(); };
    state.recording = true;
    renderComposer();
    recognition.start();
  } catch (err) {
    state.recording = false;
    showError(err?.message || String(err));
    renderComposer();
  }
}

function refreshScreenAfterModal() {
  if (state.screen === 'chat') renderChatScreen($('mScreen'));
  else renderScreen();
}

// ---------------------------------------------------------------- event handlers
async function handleActionClick(event) {
  const target = event.target.closest('[data-act], [data-nav]');
  if (!target) return;
  if (target.dataset.nav) {
    navigate(target.dataset.nav);
    return;
  }
  const act = target.dataset.act;
  if (!act) return;
  const dataset = target.dataset;
  try {
    switch (act) {
      case 'refresh':
        requestSnapshot(true);
        flash('در حال به‌روزرسانی…');
        break;
      case 'notify': enableNotifications(); break;
      case 'settings': state.sheetOpen = true; renderSheet(); break;
      case 'close-sheet': state.sheetOpen = false; renderSheet(); break;
      case 'reconnect': state.error = ''; connect(); break;
      case 'clear-error': state.error = ''; renderStatusStrip(); break;
      case 'modal-close': closeModalFromBackdrop(target); break;
      case 'forget': signOut(); break;
      case 'quick': await sendChat(dataset.text || target.textContent || ''); break;
      case 'select-agent': selectAgent(dataset.agentId); break;
      case 'open-room': openRoomChat(dataset.roomId); break;
      case 'agent-chat': selectAgent(dataset.agentId); break;
      case 'chat-goal': state.goalProjectId = dataset.projectId || state.selectedProjectId; navigate('goals'); break;
      case 'chat-files': state.fileProjectId = dataset.projectId || state.selectedProjectId; navigate('files'); break;
      case 'history-older': await loadOlderMessages(); break;
      case 'send': await sendChat(); break;
      case 'mic': toggleVoiceInput(); break;
      case 'composer-attach': $('mFileInput')?.click(); break;
      case 'composer-mention': {
        const input = $('mInput'); if (!input) break;
        const pos = input.selectionStart ?? input.value.length;
        const next = `${input.value.slice(0, pos)}@${input.value.slice(pos)}`;
        input.value = next; state.draft = next; input.focus();
        const cur = pos + 1; input.setSelectionRange(cur, cur);
        updateMentionFromInput(next, cur); renderComposerState();
        break;
      }
      case 'mention-pick': {
        const agent = state.agents.find((item) => item.id === dataset.agentId);
        if (agent) insertMention(agent);
        break;
      }
      case 'remove-pending-att':
        state.pendingAttachments = state.pendingAttachments.filter((item) => item.id !== dataset.attId);
        renderPendingAttachments(); renderComposerState();
        break;
      case 'att-view': await viewAttachment(dataset.attId); break;
      case 'att-download': await downloadAttachment(dataset.attId); break;
      case 'new-agent': openAgentModal(null, dataset.parentId || ''); break;
      case 'edit-agent': openAgentModal(state.agents.find((item) => item.id === dataset.agentId)); break;
      case 'agent-toggle': await runAction('agent_action', { agent_id: dataset.agentId, agent_action: dataset.subaction || 'pause' }); break;
      case 'delete-agent': {
        const agent = state.agents.find((item) => item.id === dataset.agentId);
        if (agent) openConfirm({ title: 'حذف ایجنت؟', submitLabel: 'حذف ایجنت', message: `ایجنت <strong>${escapeHtml(agent.name)}</strong> حذف شود؟ گفتگوهای قبلی در دیتابیس می‌مانند و کارن حذف نمی‌شود.`, onConfirm: async () => { await runAction('delete_agent', { agent_id: agent.id }, { closeModal: false }); } });
        break;
      }
      case 'new-project': openProjectModal(); break;
      case 'new-room': openRoomModal(null, dataset.projectId || ''); break;
      case 'edit-room': openRoomModal(state.rooms.get(dataset.roomId)); break;
      case 'delete-room': {
        const room = state.rooms.get(dataset.roomId);
        if (room) openConfirm({ title: 'حذف روم چت؟', submitLabel: 'حذف روم', message: `روم <strong>${escapeHtml(room.name)}</strong> و پیام‌ها و پیوست‌های آن حذف می‌شوند. فایل‌های پروژه روی دیسک دست‌نخورده می‌مانند.`, onConfirm: async () => { await runAction('delete_room', { room_id: room.id, confirm_name: room.name }, { closeModal: false }); } });
        break;
      }
      case 'project-files': state.fileProjectId = dataset.projectId || ''; navigate('files'); break;
      case 'project-goal': state.goalProjectId = dataset.projectId || ''; navigate('goals'); break;
      case 'toggle-folder':
        state.expandedFolders[dataset.folder] = state.expandedFolders[dataset.folder] === false;
        renderScreen();
        break;
      case 'file-open': await openFilePreview(state.fileProjectId, dataset.path); break;
      case 'task-tab': state.taskTab = dataset.tab || 'runs'; renderScreen(); break;
      case 'run-toggle': state.expandedRuns[dataset.runId] = !state.expandedRuns[dataset.runId]; renderScreen(); break;
      case 'run-cancel': await runAction('cancel_run', { run_id: dataset.runId }); break;
      case 'new-task': openTaskModal(); break;
      case 'edit-task': openTaskModal(state.tasks.find((item) => item.id === dataset.taskId)); break;
      case 'delete-task': {
        const task = state.tasks.find((item) => item.id === dataset.taskId);
        if (task) openConfirm({ title: 'حذف تسک؟', submitLabel: 'حذف', message: `تسک <strong>${escapeHtml(task.title)}</strong> حذف شود؟`, onConfirm: async () => { await runAction('delete_task', { task_id: task.id }, { closeModal: false }); } });
        break;
      }
      case 'new-goal': openGoalModal(dataset.projectId || state.goalProjectId); break;
      case 'goal-pause': await runAction('goal_pause', { project_id: dataset.projectId || state.goalProjectId }); break;
      case 'goal-resume': await runAction('goal_resume', { project_id: dataset.projectId || state.goalProjectId }); break;
      case 'goal-stop': await runAction('goal_stop', { project_id: dataset.projectId || state.goalProjectId }); break;
      case 'new-schedule': openScheduleModal(); break;
      case 'edit-schedule': openScheduleModal(state.schedules.find((job) => job.id === dataset.jobId)); break;
      case 'schedule-run': await runAction('schedule_run', { job_id: dataset.jobId }); break;
      case 'schedule-pause': await runAction('schedule_pause', { job_id: dataset.jobId }); break;
      case 'schedule-resume': await runAction('schedule_resume', { job_id: dataset.jobId }); break;
      case 'delete-schedule': {
        const job = state.schedules.find((item) => item.id === dataset.jobId);
        if (job) openConfirm({ title: 'حذف زمان‌بندی؟', submitLabel: 'حذف', message: `زمان‌بندی <strong>${escapeHtml(job.name)}</strong> حذف شود؟`, onConfirm: async () => { await runAction('delete_schedule', { job_id: job.id }, { closeModal: false }); } });
        break;
      }
      case 'new-memory': openMemoryModal(); break;
      case 'delete-memory': {
        const entry = state.memory.find((item) => item.id === dataset.entryId);
        if (entry) openConfirm({ title: 'حذف یادداشت؟', submitLabel: 'حذف', message: `یادداشت <strong>${escapeHtml(entry.title)}</strong> از حافظه حذف شود؟`, onConfirm: async () => { await runAction('delete_memory', { entry_id: entry.id }, { closeModal: false }); } });
        break;
      }
      case 'new-reference': openReferenceModal(); break;
      case 'reference-reindex': await runAction('reference_reindex', { source_id: dataset.sourceId }); break;
      case 'reference-delete': {
        const ref = state.references.find((item) => item.id === dataset.sourceId);
        if (ref) openConfirm({ title: 'حذف مرجع؟', submitLabel: 'حذف', message: `مرجع <strong>${escapeHtml(ref.title)}</strong> و index آن حذف شود؟`, onConfirm: async () => { await runAction('reference_delete', { source_id: ref.id }, { closeModal: false }); } });
        break;
      }
      case 'new-provider': openProviderModal(); break;
      case 'provider-test': await runAction('provider_test', { provider_id: dataset.providerId }, { silent: false }); break;
      case 'provider-set-key': {
        const provider = state.providers.find((item) => item.id === dataset.providerId);
        if (provider) openProviderKeyModal(provider);
        break;
      }
      case 'set-karen-brain': {
        const provider = state.providers.find((item) => item.id === dataset.providerId);
        if (provider) openSetKarenBrainModal(provider);
        break;
      }
      case 'delete-provider': {
        const provider = state.providers.find((item) => item.id === dataset.providerId);
        if (provider) openConfirm({ title: 'حذف پرووایدر؟', submitLabel: 'حذف', message: `پرووایدر <strong>${escapeHtml(provider.name)}</strong> حذف شود؟ اگر ایجنتی از آن استفاده کند ممکن است متوقف شود.`, onConfirm: async () => { await runAction('provider_delete', { provider_id: provider.id }, { closeModal: false }); } });
        break;
      }
      case 'new-connector': openConnectorModal(); break;
      case 'edit-connector': openConnectorModal(state.integrations.items.find((item) => item.id === dataset.integrationId)); break;
      case 'connector-action': await runAction('connector_action', { integration_id: dataset.integrationId, subaction: dataset.subaction || 'test' }, { silent: false }); break;
      case 'delete-connector': {
        const item = state.integrations.items.find((entry) => entry.id === dataset.integrationId);
        if (item) openConfirm({ title: 'حذف اتصال؟', submitLabel: 'حذف', message: `اتصال <strong>${escapeHtml(item.name)}</strong> حذف شود؟`, onConfirm: async () => { await runAction('connector_delete', { integration_id: item.id }, { closeModal: false }); } });
        break;
      }
      case 'run-workflow': await runAction('run_workflow', { workflow_id: dataset.workflowId }, { silent: false }); break;
      case 'run-benchmark': await runAction('run_benchmark', { project_id: dataset.projectId, runs: 2, label: 'Mobile benchmark' }, { silent: false }); break;
      case 'approval-decide': await runAction('approval_decide', { approval_id: dataset.approvalId, decision: dataset.decision || 'deny', note: 'از اپ موبایل' }); break;
      case 'infinity-action': await runAction('infinity_action', { project_id: dataset.projectId || state.goalProjectId, subaction: dataset.subaction || 'status' }, { silent: false }); break;
      case 'browser-open': {
        const input = $('mBrowserUrl');
        const url = String(input?.value || '').trim();
        if (!/^https?:\/\//i.test(url)) throw new Error('نشانی کامل با http:// یا https:// وارد کن.');
        await runAction('browser_open', { url });
        break;
      }
      default: break;
    }
  } catch (err) {
    showError(err?.message || String(err));
  }
}

async function handleRootChange(event) {
  const target = event.target;
  if (!target) return;
  if (target.id === 'mFileInput') {
    await uploadChatFiles(Array.from(target.files || []));
    target.value = '';
    return;
  }
  const change = target.dataset?.change;
  if (!change) return;
  const value = target.value || '';
  try {
    if (change === 'file-project') { state.fileProjectId = value; renderScreen(); }
    else if (change === 'task-filter') { state.taskFilterProject = value; renderScreen(); }
    else if (change === 'goal-project') { state.goalProjectId = value; renderScreen(); }
    else if (change === 'activity-filter') { state.activityFilterProject = value; renderScreen(); }
    else if (change === 'schedule-project') { state.scheduleProjectId = value; renderScreen(); }
    else if (change === 'memory-project') { state.memoryProjectId = value; renderScreen(); }
    else if (change === 'task-status') {
      await command('update_task', { task_id: target.dataset.taskId, status: value });
      requestSnapshot(false);
      renderScreen();
    }
  } catch (err) { showError(err?.message || String(err)); }
}

function handleRootInput(event) {
  const target = event.target;
  if (!target) return;
  if (target.id === 'mInput') {
    state.draft = target.value;
    autoGrow(target);
    updateMentionFromInput(target.value, target.selectionStart ?? target.value.length);
    renderComposerState();
  } else if (target.id === 'mMoreSearch') {
    state.moreQuery = target.value;
    const pos = target.value.length;
    if (state.screen === 'more') {
      renderScreen();
      requestAnimationFrame(() => { const input = $('mMoreSearch'); if (input) { input.focus(); input.setSelectionRange(pos, pos); } });
    }
  }
}

function handleRootSubmit(event) {
  const form = event.target;
  if (!form) return;
  if (form.id === 'mModalForm') { void handleModalSubmit(event); return; }
  if (form.classList.contains('m-question-form')) {
    event.preventDefault();
    const interactionId = form.getAttribute('data-interaction-form');
    const input = form.querySelector('input[name="answer"]');
    const answer = input ? input.value.trim() : '';
    if (!answer || !interactionId) return;
    respondInteraction(interactionId, { response: answer });
    return;
  }
  if (form.id === 'mSettingsForm') {
    event.preventDefault();
    const payload = {
      memory_mode: Boolean(form.querySelector('[name="memory_mode"]')?.checked),
      faith_love_layer: Boolean(form.querySelector('[name="faith_love_layer"]')?.checked),
      infinity_use_model: Boolean(form.querySelector('[name="infinity_use_model"]')?.checked),
      infinity_interval: Math.max(1, Number(form.querySelector('[name="infinity_interval"]')?.value) || 45),
    };
    command('update_settings', payload).then((result) => {
      if (result?.snapshot) applySnapshot(result.snapshot);
      state.sheetOpen = false; renderSheet(); flash('تنظیمات ذخیره شد.');
    }).catch((err) => showError(err?.message || String(err)));
  }
}

async function respondInteraction(id, body) {
  if (!state.interactions.some((item) => item.id === id && item.status === 'waiting')) {
    renderChatMessages(); requestSnapshot(true); return;
  }
  const previous = state.interactions;
  state.interactions = state.interactions.filter((item) => item.id !== id);
  renderChatMessages();
  try {
    const result = await command('respond_interaction', { interaction_id: id, ...body });
    if (!result?.accepted || result.interaction?.status !== 'waiting') state.interactions = state.interactions.filter((item) => item.id !== id);
    requestSnapshot(false);
  } catch (err) {
    state.interactions = previous;
    renderChatMessages();
    showError(err?.message || String(err));
  }
}

function handleKeydown(event) {
  const target = event.target;
  if (target?.id !== 'mInput') return;
  const candidates = mentionCandidates();
  if (state.mention && candidates.length) {
    if (event.key === 'ArrowDown') { event.preventDefault(); state.mention.index = (state.mention.index + 1) % candidates.length; renderMentionMenu(); return; }
    if (event.key === 'ArrowUp') { event.preventDefault(); state.mention.index = (state.mention.index - 1 + candidates.length) % candidates.length; renderMentionMenu(); return; }
    if (event.key === 'Enter' || event.key === 'Tab') { event.preventDefault(); insertMention(candidates[state.mention.index] || candidates[0]); return; }
    if (event.key === 'Escape') { event.preventDefault(); state.mention = null; renderMentionMenu(); return; }
  }
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    void sendChat();
  }
}

function handleRootPaste(event) {
  const target = event.target;
  if (target?.id !== 'mInput' || !event.clipboardData) return;
  const files = Array.from(event.clipboardData.items || [])
    .filter((item) => item.kind === 'file' && String(item.type || '').startsWith('image/'))
    .map((item) => item.getAsFile())
    .filter(Boolean)
    .map((file, index) => new File([file], file.name && file.name.includes('.') && !/^image\./i.test(file.name) ? file.name : `pasted-${Date.now()}-${index + 1}.${file.type.includes('jpeg') ? 'jpg' : 'png'}`, { type: file.type || 'image/png' }));
  if (!files.length) return;
  event.preventDefault();
  void uploadChatFiles(files);
}

function bindShellEvents() {
  const root = $('app');
  if (root.dataset.bound === '1') return;
  root.dataset.bound = '1';
  root.addEventListener('click', (event) => { void handleActionClick(event); });
  root.addEventListener('input', handleRootInput);
  root.addEventListener('change', (event) => { void handleRootChange(event); });
  root.addEventListener('submit', handleRootSubmit);
  root.addEventListener('keydown', handleKeydown);
  root.addEventListener('paste', handleRootPaste);
}

// ---------------------------------------------------------------- boot
async function boot() {
  const pairedFromHash = consumePairFragment();
  state.pairing = state.pairing || loadPairing();
  if (pairedFromHash) {
    saveStored(ROOM_KEY, '');
    state.activeRoomId = '';
    state.screen = 'chat';
  }
  state.activeRoomId = loadStored(ROOM_KEY, '');
  state.selectedProjectId = loadStored(PROJECT_KEY, '');
  if ('serviceWorker' in navigator) {
    try { navigator.serviceWorker.register('./sw.js').catch(() => undefined); } catch { /* ignore */ }
  }
  renderAll();
  if (state.pairing) connect();
  bindShellEvents();
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && state.pairing && state.client?.connected) requestSnapshot(false);
  });
  window.addEventListener('hashchange', () => {
    if (consumePairFragment()) {
      state.revoked = false; state.booted = false; state.activeRoomId = ''; state.screen = 'chat';
      saveStored(ROOM_KEY, '');
      renderAll(); connect();
    }
  });
}

void boot();
