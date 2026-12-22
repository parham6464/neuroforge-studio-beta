import mqtt from 'mqtt';
import './styles.css';

const PAIR_KEY = 'nf.mobile.pairing.v1';
const DEVICE_KEY = 'nf.mobile.device.v1';
const ROOM_KEY = 'nf.mobile.room.v1';
const AGENT_KEY = 'nf.mobile.agent.v1';
const enc = new TextEncoder();
const dec = new TextDecoder();

const state = {
  pairing: null,
  client: null,
  status: 'idle',
  error: '',
  revoked: false,
  desktopOnline: false,
  snapshot: null,
  rooms: new Map(),
  agents: [],
  projects: [],
  runs: [],
  interactions: [],
  activeRoomId: '',
  activeAgentId: 'agt_karen',
  retryNote: null,
  draft: '',
  pending: [],
  sheetOpen: false,
  recording: false,
  recognition: null,
  voiceLang: 'fa-IR',
  lastSnapshotRequest: 0,
  booted: false,
};

const $ = (id) => document.getElementById(id);

function b64urlEncode(bytes) {
  let binary = '';
  const arr = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  for (let i = 0; i < arr.length; i += 1) binary += String.fromCharCode(arr[i]);
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function b64urlDecode(text) {
  const padded = text.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (text.length % 4)) % 4);
  const binary = atob(padded);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
}

function fmtText(value) {
  let text = escapeHtml(value || '');
  text = text.replace(/```([\s\S]*?)```/g, (_m, code) => `<pre>${code}</pre>`);
  text = text.replace(/`([^`]+)`/g, '<code>$1</code>');
  text = text.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  return text.replace(/\n/g, '<br>');
}

function fmtTime(value) {
  try {
    return new Date(value).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  } catch {
    return '';
  }
}

function snippet(text, limit = 120) {
  const clean = String(text || '').replace(/\s+/g, ' ').trim();
  return clean.length > limit ? `${clean.slice(0, limit - 1)}…` : clean;
}

function loadStored(key, fallback = '') {
  try {
    const raw = localStorage.getItem(key);
    return raw ? raw : fallback;
  } catch {
    return fallback;
  }
}

function saveStored(key, value) {
  try {
    if (value === null || value === undefined || value === '') localStorage.removeItem(key);
    else localStorage.setItem(key, value);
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
  } catch (err) {
    state.error = 'The pairing link is invalid or incomplete. Generate a fresh QR code on the desktop.';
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
    state.error = 'Encryption failed: ' + (err?.message || err);
    renderAll();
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
  if ('Notification' in window && Notification.permission === 'granted') {
    // Notifications are already enabled from a previous session.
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
    state.error = 'Could not start relay connection: ' + (err?.message || err);
    renderAll();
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
  state.client.on('error', (err) => {
    state.error = 'Relay error: ' + (err?.message || 'connection failed');
    renderStatusStrip();
  });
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

async function sendCommand(action, extra = {}) {
  const request_id = 'r-' + Math.random().toString(16).slice(2, 10);
  const ok = await publishEncrypted({ type: 'command', device_id: deviceId(), device_name: deviceName(), request_id, action, ...extra });
  return ok ? request_id : '';
}

function notify(title, body, urgent = false) {
  try {
    if (state.activeSheetAwake) return;
    if (!('Notification' in window) || Notification.permission !== 'granted') return;
    if (!document.hidden && document.visibilityState === 'visible' && !urgent) return;
    const options = { body: snippet(body, 180), icon: './icons/icon-192.png', badge: './icons/icon-192.png', tag: urgent ? 'nf-error' : 'nf-chat', renotify: true };
    if (navigator.serviceWorker?.ready) {
      navigator.serviceWorker.ready.then((registration) => registration.showNotification(title, options)).catch(() => undefined);
    } else {
      new Notification(title, options);
    }
  } catch { /* notifications are best-effort */ }
}

// ------------------------------------------------------------------ state ops
function applySnapshot(snapshot) {
  if (!snapshot) return;
  state.snapshot = snapshot;
  state.agents = snapshot.agents || [];
  state.projects = snapshot.projects || [];
  state.runs = snapshot.runs || [];
  state.interactions = (snapshot.interactions || []).filter((item) => item && item.status === 'waiting');
  const nextRooms = new Map();
  for (const room of snapshot.rooms || []) {
    const existing = state.rooms.get(room.id);
    const messages = new Map();
    for (const message of room.messages || []) messages.set(message.id, message);
    if (existing && existing.messages) {
      for (const message of existing.messages) if (!messages.has(message.id)) messages.set(message.id, message);
    }
    nextRooms.set(room.id, { ...room, messages: Array.from(messages.values()).sort((a, b) => String(a.created_at).localeCompare(String(b.created_at))) });
  }
  // Keep locally-known rooms that are not yet in the snapshot (e.g. brand-new direct chats).
  for (const [id, room] of state.rooms) if (!nextRooms.has(id) && String(id).startsWith('__')) nextRooms.set(id, room);
  state.rooms = nextRooms;
  if (!state.activeRoomId || !state.rooms.has(state.activeRoomId)) {
    const directKaren = Array.from(state.rooms.values()).find((room) => room.name === 'Direct: Karen');
    state.activeRoomId = directKaren ? directKaren.id : (Array.from(state.rooms.values())[0]?.id || '');
    saveStored(ROOM_KEY, state.activeRoomId);
  }
  const savedAgent = loadStored(AGENT_KEY, 'agt_karen');
  state.activeAgentId = state.agents.some((agent) => agent.id === savedAgent) ? savedAgent : (state.agents.find((agent) => agent.super_agent)?.id || 'agt_karen');
  state.pending = [];
  state.desktopOnline = true;
  if (state.status !== 'online') state.status = 'online';
  renderAll();
}

function activeRoom() {
  return state.rooms.get(state.activeRoomId) || null;
}

function currentAgent() {
  return state.agents.find((agent) => agent.id === state.activeAgentId) || state.agents[0] || null;
}

function currentRun() {
  const roomId = state.activeRoomId;
  const roomRuns = state.runs.filter((run) => !roomId || run.room_id === roomId);
  return roomRuns.find((run) => run.status === 'running' || run.status === 'waiting_input') || roomRuns[0] || null;
}

function upsertMessage(message) {
  if (!message || !message.id) return;
  let room = state.rooms.get(message.room_id);
  if (!room) {
    const agent = state.agents.find((item) => item.id === message.sender_id);
    room = { id: message.room_id, name: agent ? `Direct: ${agent.name}` : 'Chat', project_id: message.project_id || null, project_name: '', kind: 'personal', category: 'Direct', agent_ids: agent ? [agent.id] : [], messages: [] };
    state.rooms.set(room.id, room);
  }
  if (!room.messages) room.messages = [];
  const index = room.messages.findIndex((item) => item.id === message.id);
  if (index >= 0) room.messages[index] = { ...room.messages[index], ...message };
  else room.messages.push(message);
  room.messages.sort((a, b) => String(a.created_at).localeCompare(String(b.created_at)));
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
        // The phone may have connected before the desktop (or its earlier hello
        // was missed while the desktop was offline). Re-announce once per
        // short window and ask for a fresh encrypted snapshot.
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
      state.pending = [];
      applySnapshot(data.snapshot);
      break;
    case 'snapshot':
      applySnapshot(data.snapshot);
      break;
    case 'ack': {
      const result = data.result || {};
      if (result.accepted && result.room_id && String(result.room_id).startsWith('room_')) {
        if (!state.activeRoomId || !state.rooms.has(state.activeRoomId) || result.action === 'chat' && !state.activeRoom()) {
          state.activeRoomId = result.room_id;
          saveStored(ROOM_KEY, state.activeRoomId);
        }
      }
      if (result.action === 'respond_interaction' && result.interaction?.id) {
        // A resolved or already-answered interaction must never linger as a card.
        if (!result.accepted || result.interaction.status !== 'waiting') {
          state.interactions = state.interactions.filter((item) => item.id !== result.interaction.id);
        }
      }
      state.pending = state.pending.slice(1);
      renderMessages();
      renderComposerState();
      requestSnapshot(true);
      break;
    }
    case 'error':
      state.error = String(data.error || 'Unknown error').replace(/^(?:ValueError|KeyError|RuntimeError):\s*/, '');
      if (String(data.error || '').toLowerCase().includes('revoked')) {
        enterRevokedState();
        renderAll();
        break;
      }
      renderAll();
      notify('NeuroForge error', state.error, true);
      break;
    case 'revoked':
      // Revocation notices are targeted at one device on the shared pairing topic.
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
      const isAgent = message.sender_type === 'agent';
      if (isAgent && message.sender_name !== 'Reference Learning') {
        notify(message.sender_name || 'NeuroForge agent', message.content || 'New reply', false);
      }
      renderMessages();
      renderAgentsList();
      break;
    }
    case 'run.updated': {
      const run = payload.run;
      if (!run) break;
      const idx = state.runs.findIndex((item) => item.id === run.id);
      if (idx >= 0) state.runs[idx] = run;
      else state.runs.unshift(run);
      state.runs = state.runs.slice(0, 12);
      if (run.status === 'failed' && run.meta?.last_retry) notify('Run failed', run.summary || 'A model run stopped after errors', true);
      renderTasks();
      break;
    }
    case 'agent.retry': {
      state.retryNote = payload;
      renderTasks();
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
          notify('Needs your input', interaction.title || interaction.prompt || 'Interaction waiting', false);
        } else {
          state.interactions = state.interactions.filter((item) => item.id !== interaction.id);
        }
      }
      renderMessages();
      break;
    }
    case 'agents.changed':
    case 'rooms.changed':
    case 'mobile.changed':
      requestSnapshot(false);
      break;
    default:
      break;
  }
}

// ------------------------------------------------------------------ sending
async function sendChat(textOverride) {
  const content = (textOverride ?? state.draft).trim();
  if (!content) return;
  if (!state.client || !state.client.connected) {
    state.error = 'Not connected to the desktop right now. Wait for the relay to reconnect.';
    renderStatusStrip();
    return;
  }
  const agent = currentAgent();
  const agentId = agent?.id || 'agt_karen';
  const room = activeRoom();
  const payload = { agent_id: agentId, content, device_id: deviceId() };
  const projectId = room?.project_id || state.projects[0]?.id || '';
  if (projectId) payload.project_id = projectId;
  if (room && (room.kind === 'personal' || (room.agent_ids || []).includes(agentId))) payload.room_id = room.id;
  state.draft = '';
  state.pending.push({ id: 'tmp-' + Date.now(), room_id: state.activeRoomId || '__new__', sender_type: 'user', sender_name: 'You', content, created_at: new Date().toISOString() });
  state.error = '';
  const input = $('mInput');
  if (input) { input.value = ''; autoGrow(input); }
  renderMessages();
  renderComposerState();
  const req = await sendCommand('chat', payload);
  if (!req) {
    state.pending = state.pending.filter((item) => item.content !== content);
    state.error = 'Could not send the encrypted command. Check the connection.';
    renderAll();
  }
}

async function respondInteraction(id, body) {
  // Ignore taps on a card that is no longer live (resolved on desktop or already sent).
  if (!state.interactions.some((item) => item.id === id && item.status === 'waiting')) {
    renderMessages();
    requestSnapshot(true);
    return;
  }
  const req = await sendCommand('respond_interaction', { interaction_id: id, ...body });
  if (!req) {
    state.error = 'Could not send the answer. Check the connection and try again.';
    renderStatusStrip();
    return;
  }
  state.interactions = state.interactions.filter((item) => item.id !== id);
  renderMessages();
}

function selectAgent(agentId) {
  state.activeAgentId = agentId;
  saveStored(AGENT_KEY, agentId);
  const room = Array.from(state.rooms.values()).find((item) => Array.isArray(item.agent_ids) && item.agent_ids.length === 1 && item.agent_ids[0] === agentId && String(item.name).startsWith('Direct'));
  state.activeRoomId = room ? room.id : '';
  saveStored(ROOM_KEY, state.activeRoomId);
  renderAll();
  scrollToBottom();
}

function selectRoom(roomId) {
  state.activeRoomId = roomId;
  saveStored(ROOM_KEY, roomId);
  const room = state.rooms.get(roomId);
  if (room && (room.agent_ids || []).length === 1) {
    state.activeAgentId = room.agent_ids[0];
    saveStored(AGENT_KEY, state.activeAgentId);
  }
  renderAll();
  scrollToBottom();
}

// ------------------------------------------------------------------ rendering
function renderAll() {
  const root = $('app');
  if (state.revoked) {
    renderRevoked(root);
    return;
  }
  if (!state.pairing) {
    renderNoPairing(root);
    return;
  }
  if (!state.booted || !$('mShell')) {
    root.innerHTML = `
      <div class="m-app" id="mShell">
        <header class="m-header" id="mHeader"></header>
        <div id="mStatus"></div>
        <div class="m-scroll" id="mScroll">
          <div id="mAgents"></div>
          <div id="mTasks"></div>
          <div id="mIntro"></div>
          <div class="m-messages" id="mMessages"></div>
        </div>
        <div class="m-composer" id="mComposer"></div>
        <div id="mSheet"></div>
      </div>`;
    state.booted = true;
    bindShellEvents();
  }
  renderHeader();
  renderStatusStrip();
  renderAgentsList();
  renderTasks();
  renderMessages();
  renderComposer();
  renderSheet();
}

function renderNoPairing(root) {
  state.booted = false;
  root.innerHTML = `
    <div class="m-gate">
      <div class="m-gate-orb"><span>K</span></div>
      <h1>NeuroForge Mobile</h1>
      <p class="m-gate-lead">Open <strong>NeuroForge Studio Beta</strong> on your computer, go to <strong>Mobile</strong>, and scan the QR code with your phone camera.</p>
      <div class="m-gate-card">
        <strong>Why scan a QR code?</strong>
        <span>It pairs this phone with your desktop using a one-time-display 256-bit key. Later you just open this app; you stay logged in while your computer is on and online.</span>
      </div>
      ${state.error ? `<div class="m-alert">${escapeHtml(state.error)}</div>` : ''}
      <div class="m-gate-foot">End-to-end encrypted commands · AES-256-GCM · Your messages are executed locally by Studio and Karen.</div>
    </div>`;
}

function renderRevoked(root) {
  state.booted = false;
  root.innerHTML = `
    <div class="m-gate">
      <div class="m-gate-orb revoked"><span>!</span></div>
      <h1>Pairing revoked</h1>
      <p class="m-gate-lead">This phone was removed from NeuroForge Studio Beta, or the desktop rotated its pairing key.</p>
      <div class="m-gate-card"><strong>Pair again</strong><span>On your computer open Studio → Mobile and scan the new QR code. Your chats stay safely on the desktop.</span></div>
    </div>`;
}

function renderHeader() {
  const node = $('mHeader');
  if (!node) return;
  const online = state.status === 'online' && state.desktopOnline;
  const label = online ? 'Connected' : state.status === 'connecting' ? 'Connecting…' : 'Offline';
  const perm = 'Notification' in window ? Notification.permission : 'unsupported';
  node.innerHTML = `
    <div class="m-brand">
      <div class="m-logo">NF<span>•</span></div>
      <div><strong>NeuroForge</strong><small>${escapeHtml(state.pairing?.label || 'Studio')} · Mobile</small></div>
    </div>
    <div class="m-header-right">
      <span class="m-online ${online ? 'on' : 'off'}"><i></i>${label}</span>
      <button type="button" class="m-icon-btn" data-action="notify" title="Notifications" aria-label="Enable notifications">${perm === 'granted' ? '🔔' : '🔕'}</button>
      <button type="button" class="m-icon-btn" data-action="sheet" title="Settings" aria-label="Open settings">⚙︎</button>
    </div>`;
}

function renderStatusStrip() {
  const node = $('mStatus');
  if (!node) return;
  const messages = [];
  if (state.status !== 'online') messages.push('Connecting to the encrypted relay…');
  else if (!state.desktopOnline) messages.push('Relay connected. Waiting for NeuroForge Studio Beta on the computer…');
  if (state.error) messages.push(state.error);
  node.innerHTML = messages.length ? `<div class="m-status-strip">${escapeHtml(messages[0])}<button type="button" data-action="reconnect" aria-label="Reconnect">Retry</button></div>` : '';
}

function renderAgentsList() {
  const node = $('mAgents');
  if (!node) return;
  const agents = state.agents.length ? state.agents : [{ id: 'agt_karen', name: 'Karen', role: 'Super Agent', status: 'idle', super_agent: true }];
  node.innerHTML = `
    <div class="m-agent-strip" role="tablist" aria-label="Choose agent">
      ${agents.filter((agent) => !agent.id?.startsWith('agt_workflow')).map((agent) => `
        <button type="button" role="tab" aria-selected="${agent.id === state.activeAgentId}" class="m-agent-chip ${agent.id === state.activeAgentId ? 'active' : ''} ${agent.super_agent ? 'super' : ''}" data-agent-id="${escapeHtml(agent.id)}">
          <span class="m-agent-dot ${agent.status === 'working' ? 'working' : ''}"></span>
          <strong>${agent.super_agent ? '♛ ' : ''}${escapeHtml(agent.name)}</strong>
          <small>${escapeHtml(agent.status === 'working' ? 'working' : agent.super_agent ? 'Super Agent' : agent.role || 'Agent')}</small>
        </button>`).join('')}
    </div>`;
}

function renderTasks() {
  const node = $('mTasks');
  if (!node) return;
  const run = currentRun();
  if (!run) { node.innerHTML = ''; return; }
  const counts = run.task_counts || { total: run.tasks?.length || 0, done: 0 };
  const inProgress = (run.tasks || []).find((task) => task.status === 'in_progress') || (run.tasks || [])[0];
  const retry = state.retryNote;
  node.innerHTML = `
    <div class="m-task-card ${run.status === 'failed' ? 'failed' : run.status === 'waiting_input' ? 'waiting' : ''}">
      <div class="m-task-head">
        <span class="m-task-label">${run.status === 'running' ? 'Working now' : run.status === 'waiting_input' ? 'Waiting for you' : run.status === 'failed' ? 'Run failed' : 'Latest run'}</span>
        <strong>${run.progress ?? 0}%</strong>
      </div>
      <div class="m-progress"><span style="width:${Math.max(0, Math.min(100, run.progress || 0))}%"></span></div>
      <div class="m-task-sub">${counts.done}/${counts.total} tasks done${inProgress ? ` · ${escapeHtml(inProgress.title)}` : ''}${run.status === 'running' && retry ? ` · retrying ${retry.attempt}/${retry.max_retries || 30}` : ''}</div>
    </div>`;
}

function renderMessages() {
  const node = $('mMessages');
  const intro = $('mIntro');
  if (!node) return;
  const room = activeRoom();
  const agent = currentAgent();
  const messages = room ? [...(room.messages || [])] : [];
  const pending = state.pending.filter((item) => (room ? item.room_id === room.id : true));
  if (intro) {
    intro.innerHTML = messages.length === 0 && pending.length === 0 ? `
      <div class="m-welcome">
        <div class="m-welcome-orb">K</div>
        <h2>${agent?.super_agent ? 'سلام! من کارن هستم' : escapeHtml(agent?.name || 'NeuroForge')}</h2>
        <p>${agent?.super_agent ? 'پیام بده یا از میکروفون استفاده کن. دستورها روی کامپیوتر تو اجرا می‌شوند و NeuroForge همیشه همراه پاسخ‌هاست.' : 'Send a task. NeuroForge advisory analysis runs automatically.'}</p>
        <div class="m-quick-row">
          <button type="button" data-quick="وضعیت همه ایجنت‌ها و کارها را بگو">وضعیت تیم</button>
          <button type="button" data-quick="فایل‌های پروژه را نشان بده">فایل‌های پروژه</button>
          <button type="button" data-quick="پروژه را تحلیل کن">تحلیل پروژه</button>
        </div>
      </div>` : '';
  }
  const waiting = state.interactions.filter((item) => item.status === 'waiting' && (!room || !item.room_id || item.room_id === room.id));
  const cardsHtml = waiting.map((item) => `<div class="m-interaction-wrap">${interactionHtml(item)}</div>`);
  const rows = messages.map((message) => messageHtml(message)).join('');
  node.innerHTML = rows + pending.map((item) => messageHtml({ ...item, pending: true })).join('') + cardsHtml.join('');
  requestAnimationFrame(scrollToBottom);
}

function messageHtml(message) {
  const isUser = message.sender_type === 'user';
  const isSystem = message.sender_type === 'system';
  const artifact = message.artifact || {};
  const failed = artifact.ok === false;
  const isPeer = message.kind === 'peer_message' || message.kind === 'handoff';
  if (isSystem) {
    return `<div class="m-sys-msg">${fmtText(message.content)}</div>`;
  }
  return `
    <div class="m-msg ${isUser ? 'user' : 'agent'} ${failed ? 'failed' : ''} ${isPeer ? 'peer' : ''} ${message.pending ? 'pending' : ''}" data-message-id="${escapeHtml(message.id)}">
      ${!isUser ? `<div class="m-msg-head"><strong>${escapeHtml(message.sender_name)}</strong>${isPeer ? `<span class="m-tag">${message.kind === 'handoff' ? 'handoff' : 'agent chat'}</span>` : ''}${failed ? '<span class="m-tag failed">failed</span>' : ''}<time>${fmtTime(message.created_at)}</time></div>` : ''}
      <div class="m-bubble">${fmtText(message.content)}</div>
      ${message.pending ? '<div class="m-msg-pending">Sending securely…</div>' : ''}
    </div>`;
}

function interactionHtml(item) {
  const waiting = item.status === 'waiting';
  const kindLabel = item.kind === 'approval' ? 'Permission needed' : item.kind === 'login' ? 'Connection needed' : 'Question';
  let body = '';
  if (waiting && item.kind === 'question') {
    body = `<form class="m-question-form" data-interaction-form="${escapeHtml(item.id)}"><input class="m-question-input" name="answer" placeholder="Type your answer…" autocomplete="off" /><button type="submit">Send</button></form>`;
  } else if (waiting && item.kind === 'login') {
    body = `<div class="m-interaction-actions"><button type="button" class="primary" data-interaction-action="done" data-interaction="${escapeHtml(item.id)}">Done — I logged in</button><button type="button" data-interaction-action="cancel" data-interaction="${escapeHtml(item.id)}">Cancel</button></div>`;
  } else if (waiting && item.kind === 'approval') {
    body = `<div class="m-interaction-actions"><button type="button" class="primary" data-interaction-action="approve" data-interaction="${escapeHtml(item.id)}">Approve &amp; run</button><button type="button" data-interaction-action="deny" data-interaction="${escapeHtml(item.id)}">Deny</button></div>`;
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

function renderComposer() {
  const node = $('mComposer');
  if (!node) return;
  const speech = 'webkitSpeechRecognition' in window || 'SpeechRecognition' in window;
  const placeholder = `Message ${currentAgent()?.super_agent ? 'Karen' : currentAgent()?.name || 'agent'}…`;
  let input = $('mInput');
  if (!input) {
    node.innerHTML = `
      <div class="m-composer-box">
        <button type="button" class="m-mic" data-action="mic" aria-label="Voice input"></button>
        <textarea id="mInput" rows="1" aria-label="Message"></textarea>
        <button type="button" class="m-send" id="mSend" data-action="send" aria-label="Send message">➤</button>
      </div>
      <div class="m-composer-hint">NeuroForge always on · end-to-end encrypted · replies are text + task progress</div>`;
    input = $('mInput');
    if (input) {
      input.addEventListener('input', () => { state.draft = input.value; autoGrow(input); renderComposerState(); });
      input.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent?.isComposing) {
          event.preventDefault();
          void sendChat();
        }
      });
    }
  }
  const mic = node.querySelector('.m-mic');
  if (mic) {
    mic.classList.toggle('recording', state.recording);
    mic.setAttribute('aria-label', state.recording ? 'Stop recording' : 'Voice input');
    mic.title = speech ? 'Voice input' : 'Voice input is not available in this browser';
    mic.textContent = state.recording ? '■' : '🎙';
  }
  if (input) {
    input.placeholder = placeholder;
    if (document.activeElement !== input && input.value !== state.draft) input.value = state.draft;
    autoGrow(input);
  }
  renderComposerState();
}

function renderComposerState() {
  const send = $('mSend');
  if (send) send.disabled = !state.draft.trim() || !(state.client && state.client.connected);
}

function autoGrow(node) {
  node.style.height = 'auto';
  node.style.height = Math.min(120, Math.max(22, node.scrollHeight)) + 'px';
}

function renderSheet() {
  const node = $('mSheet');
  if (!node) return;
  if (!state.sheetOpen) { node.innerHTML = ''; return; }
  const perm = 'Notification' in window ? Notification.permission : 'unsupported';
  node.innerHTML = `
    <div class="m-sheet-backdrop" data-action="close-sheet"></div>
    <div class="m-sheet" role="dialog" aria-label="Settings">
      <div class="m-sheet-handle"></div>
      <h3>Connection</h3>
      <div class="m-kv"><span>Desktop</span><strong>${escapeHtml(state.pairing?.label || 'NeuroForge Studio Beta')}</strong></div>
      <div class="m-kv"><span>Device</span><strong>${escapeHtml(deviceName())} · ${escapeHtml(deviceId().slice(-6))}</strong></div>
      <div class="m-kv"><span>Relay</span><strong>${escapeHtml(state.status)}${state.desktopOnline ? ' · desktop online' : ''}</strong></div>
      <div class="m-kv"><span>Encryption</span><strong>AES-256-GCM · key only on your devices</strong></div>
      <h3>Notifications</h3>
      <p class="m-sheet-note">Get alerts for new agent replies and failed runs. On Android, install this page to your home screen for reliable background notifications.</p>
      <button type="button" class="m-sheet-btn" data-action="notify" ${perm === 'granted' ? 'disabled' : ''}>${perm === 'granted' ? 'Notifications enabled ✓' : perm === 'unsupported' ? 'Notifications not supported' : 'Enable notifications'}</button>
      <h3>Data &amp; session</h3>
      <button type="button" class="m-sheet-btn" data-action="refresh">Refresh workspace snapshot</button>
      <button type="button" class="m-sheet-btn danger" data-action="forget">Forget this phone (sign out)</button>
      <p class="m-sheet-note">Forgetting clears the pairing key from this phone. You stay signed in forever until you sign out, revoke this device on the desktop, or rotate the pairing key.</p>
    </div>`;
}

function scrollToBottom() {
  const scroll = $('mScroll');
  if (scroll) scroll.scrollTop = scroll.scrollHeight;
}

// ------------------------------------------------------------------ events
function bindShellEvents() {
  const root = $('app');
  if (root.dataset.bound === '1') return;
  root.dataset.bound = '1';
  root.addEventListener('click', (event) => {
    const target = event.target.closest('[data-action], [data-agent-id], [data-quick], [data-interaction-action]');
    if (!target) return;
    const action = target.getAttribute('data-action');
    const agentId = target.getAttribute('data-agent-id');
    const quick = target.getAttribute('data-quick');
    const interactionId = target.getAttribute('data-interaction');
    const interactionAction = target.getAttribute('data-interaction-action');
    if (agentId) { selectAgent(agentId); return; }
    if (quick) { void sendChat(quick); return; }
    if (interactionAction && interactionId) {
      event.preventDefault();
      void respondInteraction(interactionId, interactionAction === 'approve' ? { decision: 'approve' } : interactionAction === 'deny' ? { decision: 'deny' } : { decision: interactionAction });
      return;
    }
    if (action === 'send') { event.preventDefault(); void sendChat(); return; }
    if (action === 'sheet') { state.sheetOpen = true; renderSheet(); return; }
    if (action === 'close-sheet') { state.sheetOpen = false; renderSheet(); return; }
    if (action === 'reconnect') { state.error = ''; connect(); return; }
    if (action === 'refresh') { requestSnapshot(true); return; }
    if (action === 'forget') { signOut(); return; }
    if (action === 'notify') { void enableNotifications(); return; }
    if (action === 'mic') { toggleVoiceInput(); return; }
  });
  root.addEventListener('submit', (event) => {
    const form = event.target.closest('[data-interaction-form]');
    if (!form) return;
    event.preventDefault();
    const input = form.querySelector('input[name="answer"]');
    const answer = input ? input.value.trim() : '';
    if (!answer) return;
    void respondInteraction(form.getAttribute('data-interaction-form'), { response: answer });
  });
}

function signOut() {
  state.pairing = null;
  cachedKey = null;
  state.sheetOpen = false;
  saveStored(PAIR_KEY, '');
  try { state.client?.end(true); } catch { /* ignore */ }
  state.client = null;
  state.booted = false;
  renderAll();
}

async function enableNotifications() {
  if (!('Notification' in window)) {
    state.error = 'Notifications are not supported in this browser.';
    renderStatusStrip();
    return;
  }
  try {
    const permission = await Notification.requestPermission();
    if (permission === 'granted') {
      notify('Notifications enabled', 'You will be alerted about new agent replies and failed runs.', true);
    } else {
      state.error = 'Notification permission was not granted. You can enable it in browser settings.';
      renderStatusStrip();
    }
  } catch (err) {
    state.error = 'Could not request notification permission: ' + (err?.message || err);
    renderStatusStrip();
  }
  renderHeader();
  renderSheet();
  renderAll();
}

function toggleVoiceInput() {
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition) {
    state.error = 'Voice input is not available in this browser. Use the keyboard or the desktop app.';
    renderStatusStrip();
    return;
  }
  if (state.recording && state.recognition) {
    try { state.recognition.stop(); } catch { /* ignore */ }
    state.recording = false;
    renderComposer();
    return;
  }
  try {
    const recognition = new Recognition();
    state.recognition = recognition;
    recognition.lang = state.voiceLang;
    recognition.interimResults = false;
    recognition.continuous = false;
    recognition.onresult = (event) => {
      const transcript = Array.from(event.results || []).map((item) => item[0]?.transcript || '').join(' ').trim();
      if (transcript) { state.draft = transcript; const input = $('mInput'); if (input) { input.value = transcript; autoGrow(input); } renderComposerState(); }
    };
    recognition.onerror = (event) => {
      state.recording = false;
      state.error = event?.error === 'network' ? 'Browser speech recognition needs its network service (not available here). Type below or use Karen on the desktop.' : `Voice input error: ${event?.error || 'unknown'}`;
      renderComposer();
      renderStatusStrip();
    };
    recognition.onend = () => { state.recording = false; renderComposer(); };
    state.recording = true;
    renderComposer();
    recognition.start();
  } catch (err) {
    state.recording = false;
    state.error = 'Voice input could not start: ' + (err?.message || err);
    renderComposer();
    renderStatusStrip();
  }
}

// ------------------------------------------------------------------ boot
async function boot() {
  const pairedFromHash = consumePairFragment();
  state.pairing = state.pairing || loadPairing();
  if (pairedFromHash) {
    saveStored(ROOM_KEY, '');
    state.activeRoomId = '';
  }
  state.activeRoomId = loadStored(ROOM_KEY, '');
  if ('serviceWorker' in navigator) {
    try { navigator.serviceWorker.register('./sw.js').catch(() => undefined); } catch { /* ignore */ }
  }
  renderAll();
  if (state.pairing) connect();
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && state.pairing && state.client?.connected) requestSnapshot(false);
  });
  window.addEventListener('hashchange', () => {
    if (consumePairFragment()) { state.revoked = false; state.booted = false; state.activeRoomId = ''; saveStored(ROOM_KEY, ''); renderAll(); connect(); }
  });
}

void boot();
