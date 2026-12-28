import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Bot,
  ChevronDown,
  ChevronRight,
  Crown,
  FileCode2,
  Folder,
  FolderOpen,
  FolderPlus,
  Infinity as InfinityIcon,
  Menu,
  MessageSquarePlus,
  Network,
  PanelRight,
  Pencil,
  Plus,
  Search,
  Send,
  Square,
  Target,
  Trash2,
  Users,
  X,
} from 'lucide-react';
import { del, formatError, get, patch, post } from '../lib/api';
import { formatWhen, initials } from '../lib/format';
import type { Agent, Message, Project, Room, Run } from '../lib/types';
import { useStudio, useStudioEvent } from '../state/StudioContext';
import { LanguageSwitcher, useI18n } from '../lib/i18n';
import { AgentContextMenu } from '../components/AgentModelMenu';
import { AgentAvatar } from '../components/AgentAvatar';
import { ChatStream } from '../components/ChatStream';
import { Composer } from '../components/Composer';
import { FileTree } from '../components/FileTree';
import { InfinityModal } from '../components/InfinityModal';
import { GoalModal } from '../components/GoalModal';
import { Logo } from '../components/Logo';
import { TaskPanel } from '../components/TaskPanel';
import { UsageWidget } from '../components/UsageWidget';
import { Button, ErrorNotice, Field, Modal, Spinner } from '../components/ui';
import { useVoice } from '../hooks/useVoice';

const MESSAGE_PAGE_SIZE = 30;

type WorkspaceTab = { id: string; roomId: string; label: string; projectName?: string };
type InspectorTab = 'agents' | 'tasks' | 'files';
type SidebarTab = 'agents' | 'projects';
type ToastKind = 'info' | 'ok' | 'error';

const SUGGESTIONS = [
  { label: 'پروژه را تحلیل کن', hint: 'NeuroForge architecture scan' },
  { label: 'وضعیت تیم را بگو', hint: 'What every agent is doing' },
  { label: 'فایل‌های پروژه را نشان بده', hint: 'Files across the active project' },
  { label: 'یک ایجنت بساز به اسم Tester با نقش تست', hint: 'Karen creates an agent' },
];

function roomIcon(kind: string) {
  if (kind === 'personal') return <MessageSquarePlus size={13} />;
  if (kind === 'task') return <FileCode2 size={13} />;
  return <Users size={13} />;
}

function statusClass(status: string): string {
  if (status === 'working') return 'working';
  if (status === 'paused' || status === 'waiting') return 'waiting';
  if (status === 'failed' || status === 'offline' || status === 'disabled') return 'failed';
  return 'idle';
}

export function WorkspacePage() {
  const studio = useStudio();
  const { t } = useI18n();
  const {
    projects,
    selectedProjectId,
    setSelectedProjectId,
    agents,
    refreshAgents,
    directRooms,
    refreshDirectRooms,
    upsertDirectRoom,
    refreshProjects,
    pendingRoomId,
    pendingAgentId,
    clearPendingRoom,
    clearPendingAgent,
    openRoom,
    notify,
    setPage,
    connected,
    openBrowser,
  } = studio;

  const [roomsByProject, setRoomsByProject] = useState<Record<string, Room[]>>({});
  const [expandedProjects, setExpandedProjects] = useState<Record<string, boolean>>({});
  const [openTabs, setOpenTabs] = useState<WorkspaceTab[]>(() => {
    try {
      const raw = window.localStorage.getItem('nf.v2.tabs');
      return raw ? (JSON.parse(raw) as WorkspaceTab[]) : [];
    } catch {
      return [];
    }
  });
  const [activeRoomId, setActiveRoomIdState] = useState<string>(() => window.localStorage.getItem('nf.v2.room') || '');
  const [messages, setMessages] = useState<Message[]>([]);
  const [loadedMessagesRoomId, setLoadedMessagesRoomId] = useState('');
  const [runs, setRuns] = useState<Run[]>([]);
  const [loadingRoom, setLoadingRoom] = useState(false);
  const [agentMenu, setAgentMenu] = useState<{ agentId: string; x: number; y: number } | null>(null);
  const [selectedAgentId, setSelectedAgentId] = useState('');
  const [expandedAgents, setExpandedAgents] = useState<Record<string, boolean>>({});
  const [optimisticAgent, setOptimisticAgent] = useState<{ agent: Agent; projectId: string } | null>(null);
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('agents');
  const [openRunIds, setOpenRunIds] = useState<Record<string, boolean>>({});
  const [sidebarTab, setSidebarTab] = useState<SidebarTab>(() => (window.localStorage.getItem('nf.v2.sidebar_tab') === 'agents' ? 'agents' : 'projects'));
  const [sidebarQuery, setSidebarQuery] = useState('');
  const [treeOpen, setTreeOpen] = useState(false);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [roomDeleteTarget, setRoomDeleteTarget] = useState<Room | null>(null);
  const [deletingRoom, setDeletingRoom] = useState(false);
  const [hasMoreMessages, setHasMoreMessages] = useState(false);
  const [loadingOlderMessages, setLoadingOlderMessages] = useState(false);
  const [roomModal, setRoomModal] = useState<{ projectId: string } | null>(null);
  const [infinityModal, setInfinityModal] = useState<{ id: string; name: string } | null>(null);
  const [infinityStatus, setInfinityStatus] = useState<Record<string, string>>({});
  const [goalModal, setGoalModal] = useState<{ id: string; name: string } | null>(null);
  const [goalStatus, setGoalStatus] = useState<Record<string, string>>({});
  const [roomForm, setRoomForm] = useState({ name: '', kind: 'team', category: 'General', agent_ids: ['agt_karen'] as string[] });
  const [roomBusy, setRoomBusy] = useState(false);
  const [roomError, setRoomError] = useState('');
  const [roomEditTarget, setRoomEditTarget] = useState<Room | null>(null);
  const [roomEditForm, setRoomEditForm] = useState({ name: '', kind: 'team', category: 'General', agent_ids: [] as string[] });
  const [roomEditBusy, setRoomEditBusy] = useState(false);
  const [roomEditError, setRoomEditError] = useState('');
  const [renameTarget, setRenameTarget] = useState<{ id: string; name: string } | null>(null);
  const [renameValue, setRenameValue] = useState('');
  const [renameBusy, setRenameBusy] = useState(false);
  const [renameError, setRenameError] = useState('');
  const [welcomeText, setWelcomeText] = useState('');
  const [welcomeBusy, setWelcomeBusy] = useState(false);
  const [projectFiles, setProjectFiles] = useState<Array<{ path: string; size: number; dir: string }>>([]);
  const [filesLoading, setFilesLoading] = useState(false);
  const [filePreview, setFilePreview] = useState<{ path: string; content: string; size: number; truncated: boolean } | null>(null);
  const [filePreviewBusy, setFilePreviewBusy] = useState(false);
  const [language, setLanguage] = useState<string>(() => window.localStorage.getItem('nf.v2.voice_lang') || 'fa');
  const [autoSpeak, setAutoSpeak] = useState<boolean>(() => window.localStorage.getItem('nf.v2.auto_speak') !== 'off');
  const [speakingId, setSpeakingId] = useState<string | null>(null);
  const spokenIdsRef = useRef<Set<string>>(new Set());
  const speechQueueRef = useRef<Array<{ id: string; text: string }>>([]);
  const speechRunningRef = useRef(false);
  const lastRoomRef = useRef('');
  const loadedMessagesRef = useRef('');
  const refreshTimerRef = useRef<number | undefined>(undefined);
  const handledWelcomeAutoRef = useRef(0);

  const setActiveRoom = useCallback((roomId: string) => {
    setActiveRoomIdState(roomId);
    try {
      if (roomId) window.localStorage.setItem('nf.v2.room', roomId);
      else window.localStorage.removeItem('nf.v2.room');
    } catch {
      /* ignore */
    }
  }, []);

  const persistTabs = useCallback((tabs: WorkspaceTab[]) => {
    setOpenTabs(tabs);
    try {
      window.localStorage.setItem('nf.v2.tabs', JSON.stringify(tabs.slice(-8)));
    } catch {
      /* ignore */
    }
  }, []);

  const directRoomIds = useMemo(() => new Set(directRooms.map((room) => room.id)), [directRooms]);
  const allRooms = useMemo(() => {
    const byId = new Map<string, Room>();
    for (const room of Object.values(roomsByProject).flat()) byId.set(room.id, room);
    for (const room of directRooms) byId.set(room.id, room);
    return Array.from(byId.values());
  }, [roomsByProject, directRooms]);
  const recentRooms = useMemo(
    () => [...allRooms].sort((a, b) => String(b.last_message_at || b.created_at || '').localeCompare(String(a.last_message_at || a.created_at || ''))).slice(0, 6),
    [allRooms],
  );
  const activeRoom = useMemo(() => allRooms.find((room) => room.id === activeRoomId) || null, [allRooms, activeRoomId]);
  const activeProject = useMemo(() => projects.find((project) => project.id === (activeRoom?.project_id || selectedProjectId)) || null, [projects, activeRoom?.project_id, selectedProjectId]);
  const voice = useVoice({
    language,
    voice: language === 'en' ? 'en-US-AriaNeural' : 'fa-IR-DilaraNeural',
    hints: `${activeProject?.name || ''} ${activeRoom?.name || ''} ${selectedProjectId && projects.find((p) => p.id === selectedProjectId)?.name || ''}`,
  });

  const loadRooms = useCallback(async (projectId: string) => {
    try {
      const rooms = await get<Room[]>(`/api/projects/${projectId}/rooms`);
      setRoomsByProject((current) => ({ ...current, [projectId]: rooms }));
    } catch {
      /* transient */
    }
  }, []);

  const loadInfinityStatuses = useCallback(async () => {
    const entries = await Promise.all(projects.map(async (project) => {
      try {
        const result = await get<{ run: { status: string } | null }>(`/api/projects/${project.id}/infinity`);
        return [project.id, result.run?.status || 'idle'] as const;
      } catch {
        return [project.id, 'idle'] as const;
      }
    }));
    setInfinityStatus(Object.fromEntries(entries));
  }, [projects]);

  const loadGoalStatuses = useCallback(async () => {
    const entries = await Promise.all(projects.map(async (project) => {
      try {
        const result = await get<{ goal: { status: string } | null }>(`/api/projects/${project.id}/goal`);
        return [project.id, result.goal?.status || 'idle'] as const;
      } catch {
        return [project.id, 'idle'] as const;
      }
    }));
    setGoalStatus(Object.fromEntries(entries));
  }, [projects]);

  const loadAllRooms = useCallback(async () => {
    await Promise.all(projects.map((project) => loadRooms(project.id)));
  }, [projects, loadRooms]);

  useEffect(() => {
    void loadAllRooms();
    void loadInfinityStatuses();
    void loadGoalStatuses();
    if (projects.length) {
      setExpandedProjects((current) => {
        if (Object.keys(current).length) return current;
        const next: Record<string, boolean> = {};
        for (const project of projects) next[project.id] = project.id === selectedProjectId || projects.length <= 2;
        return next;
      });
    }
  }, [projects, loadAllRooms, loadInfinityStatuses, loadGoalStatuses, selectedProjectId]);

  const addTabForRoom = useCallback(
    (room: Room) => {
      const tab: WorkspaceTab = { id: room.id, roomId: room.id, label: room.name, projectName: directRoomIds.has(room.id) ? 'چت شخصی' : room.project_name };
      setOpenTabs((current) => {
        const existing = current.filter((item) => item.roomId !== room.id);
        const next = [...existing, tab].slice(-8);
        try {
          window.localStorage.setItem('nf.v2.tabs', JSON.stringify(next));
        } catch {
          /* ignore */
        }
        return next;
      });
    },
    [directRoomIds],
  );

  const activateRoom = useCallback(
    async (room: Room, options: { addTab?: boolean; revealAgent?: boolean } = {}) => {
      setActiveRoom(room.id);
      const isDirect = directRoomIds.has(room.id);
      if (!isDirect) {
        setSelectedProjectId(room.project_id);
        setExpandedProjects((current) => ({ ...current, [room.project_id]: true }));
      }
      if (options.addTab !== false) addTabForRoom(room);
      setTreeOpen(false);
      setOptimisticAgent(null);
      if (room.kind === 'personal' && room.agents.length === 1) {
        const agentId = room.agents[0].id;
        setSelectedAgentId(agentId);
        setExpandedAgents((current) => ({ ...current, [agentId]: true }));
        // Only the explicit agent-chat entry points reveal the Agents sidebar; clicking a project room in
        // the Projects tree must stay in the Projects tab and open that room's chat.
        if (options.revealAgent) {
          setSidebarTab('agents');
          try { window.localStorage.setItem('nf.v2.sidebar_tab', 'agents'); } catch { /* ignore */ }
        }
      } else {
        setSelectedAgentId('');
      }
    },
    [addTabForRoom, directRoomIds, setActiveRoom, setSelectedProjectId],
  );

  const ensureAgentRoom = useCallback(
    async (agentId: string): Promise<Room | null> => {
      try {
        // Personal chats are global: the backend returns the agent's single personal room, outside every project.
        const room = await post<Room>(`/api/agents/${agentId}/room`, {});
        upsertDirectRoom(room);
        void refreshDirectRooms();
        return room;
      } catch (err) {
        notify(formatError(err), 'error');
        return null;
      }
    },
    [notify, refreshDirectRooms, upsertDirectRoom],
  );

  const openAgentRoom = useCallback(
    async (agentId: string) => {
      const agent = agents.find((item) => item.id === agentId);
      if (!agent) return;
      setSelectedAgentId(agentId);
      setExpandedAgents((current) => ({ ...current, [agentId]: true }));
      const cached = directRooms.find((room) => room.agents.length === 1 && room.agents[0]?.id === agentId);
      if (cached) {
        setOptimisticAgent(null);
        void activateRoom(cached, { revealAgent: true });
        return;
      }
      setOptimisticAgent({ agent, projectId: '' });
      try {
        const room = await post<Room>(`/api/agents/${agentId}/room`, {});
        upsertDirectRoom(room);
        void refreshDirectRooms();
        await activateRoom(room, { revealAgent: true });
        setOptimisticAgent(null);
      } catch (err) {
        setOptimisticAgent(null);
        notify(formatError(err), 'error');
      }
    },
    [activateRoom, agents, directRooms, notify, refreshDirectRooms, upsertDirectRoom],
  );

  const openRoomById = useCallback(async (roomId: string): Promise<boolean> => {
    let room = allRooms.find((item) => item.id === roomId);
    if (!room) {
      // The room list can be stale while work is running; fetch it instead of silently doing nothing.
      for (const project of projects) {
        const rooms = await get<Room[]>(`/api/projects/${project.id}/rooms`).catch(() => [] as Room[]);
        setRoomsByProject((current) => ({ ...current, [project.id]: rooms }));
        const match = rooms.find((item) => item.id === roomId);
        if (match) {
          room = match;
          break;
        }
      }
    }
    if (!room) {
      notify('این گفتگو پیدا نشد؛ فهرست گفتگوها را تازه کن.', 'error');
      return false;
    }
    await activateRoom(room);
    return true;
  }, [activateRoom, allRooms, notify, projects]);

  // Handle requests from the rail / other pages (open a room or an agent chat).
  // The room must open even when live events change state mid-flight: a previous version cancelled the
  // in-flight attempt on any rooms/projects update, so during active work the click did nothing.
  const pendingRoomRef = useRef<string | null>(null);
  useEffect(() => {
    pendingRoomRef.current = pendingRoomId;
  }, [pendingRoomId]);
  useEffect(() => {
    if (!pendingRoomId) return;
    const roomId = pendingRoomId;
    void (async () => {
      await openRoomById(roomId);
      if (pendingRoomRef.current === roomId) clearPendingRoom();
    })();
  }, [pendingRoomId, openRoomById, clearPendingRoom]);

  useEffect(() => {
    if (!pendingAgentId) return;
    const agentId = pendingAgentId;
    clearPendingAgent();
    void openAgentRoom(agentId);
  }, [pendingAgentId, clearPendingAgent, openAgentRoom]);

  // If the stored active room was deleted elsewhere, return to the welcome screen.
  useEffect(() => {
    if (!activeRoomId) return;
    if (Object.keys(roomsByProject).length === 0) return;
    if (!allRooms.some((room) => room.id === activeRoomId)) {
      setActiveRoom('');
      setOpenTabs((current) => current.filter((tab) => tab.roomId !== activeRoomId));
    }
  }, [activeRoomId, allRooms, roomsByProject, setActiveRoom]);

  const loadMessages = useCallback(async (roomId: string, announceNew = false, options: { before?: string; replace?: boolean; older?: boolean } = {}) => {
    try {
      const query = `/api/rooms/${roomId}/messages?limit=${MESSAGE_PAGE_SIZE}${options.before ? `&before=${encodeURIComponent(options.before)}` : ''}`;
      const list = await get<Message[]>(query);
      if (lastRoomRef.current !== roomId) return;
      // While opening/switching a room, existing history is never spoken aloud.
      const canAnnounce = announceNew && loadedMessagesRef.current === roomId;
      if (!canAnnounce) {
        for (const item of list) {
          if (item.sender_type === 'agent') spokenIdsRef.current.add(item.id);
        }
      }
      if (options.older) {
        setMessages((current) => {
          const seen = new Set(current.map((item) => item.id));
          const older = list.filter((item) => !seen.has(item.id));
          return [...older, ...current];
        });
        setHasMoreMessages(list.length >= MESSAGE_PAGE_SIZE);
        return;
      }
      if (options.replace || loadedMessagesRef.current !== roomId) {
        loadedMessagesRef.current = roomId;
        setLoadedMessagesRoomId(roomId);
        setMessages(list);
        setHasMoreMessages(list.length >= MESSAGE_PAGE_SIZE);
        return;
      }
      // Merge the latest page into existing (possibly older-loaded) history.
      setMessages((current) => {
        const byId = new Map(current.map((item) => [item.id, item]));
        for (const item of list) byId.set(item.id, item);
        return Array.from(byId.values()).sort((a, b) => String(a.created_at).localeCompare(String(b.created_at)) || String(a.id).localeCompare(String(b.id)));
      });
      if (!options.before && list.length < MESSAGE_PAGE_SIZE) setHasMoreMessages(false);
    } catch {
      /* keep current view on transient errors */
    }
  }, []);

  const loadOlderMessages = useCallback(async () => {
    const roomId = lastRoomRef.current;
    if (!roomId || loadingOlderMessages) return;
    const earliest = messages[0]?.id;
    if (!earliest || !hasMoreMessages) return;
    setLoadingOlderMessages(true);
    try {
      await loadMessages(roomId, false, { before: earliest, older: true });
    } finally {
      setLoadingOlderMessages(false);
    }
  }, [hasMoreMessages, loadMessages, loadingOlderMessages, messages]);

  const loadRuns = useCallback(async (roomId: string) => {
    try {
      const list = await get<Run[]>(`/api/runs?room_id=${encodeURIComponent(roomId)}&limit=20`);
      setRuns(list);
    } catch {
      /* ignore */
    }
  }, []);

  const loadFiles = useCallback(async (projectId: string) => {
    setFilesLoading(true);
    try {
      const result = await get<{ files: Array<{ path: string; size: number; dir: string }> }>(`/api/projects/${projectId}/files?limit=250`);
      setProjectFiles(result.files || []);
    } catch {
      setProjectFiles([]);
    } finally {
      setFilesLoading(false);
    }
  }, []);

  // On room switch: fetch messages, runs and files. Existing history starts silent.
  useEffect(() => {
    if (!activeRoomId) {
      setMessages([]);
      setLoadedMessagesRoomId('');
      loadedMessagesRef.current = '';
      setRuns([]);
      lastRoomRef.current = '';
      setHasMoreMessages(false);
      setLoadingOlderMessages(false);
      return;
    }
    let cancelled = false;
    setLoadingRoom(true);
    lastRoomRef.current = activeRoomId;
    loadedMessagesRef.current = '';
    setLoadedMessagesRoomId('');
    setMessages([]);
    setRuns([]);
    setHasMoreMessages(false);
    setLoadingOlderMessages(false);
    spokenIdsRef.current = new Set();
    speechQueueRef.current = [];
    voice.stopSpeaking();
    setSpeakingId(null);
    Promise.all([loadMessages(activeRoomId, false), loadRuns(activeRoomId)])
      .then(() => {
        if (!cancelled) setLoadingRoom(false);
      })
      .catch(() => setLoadingRoom(false));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeRoomId, loadMessages, loadRuns]);

  useEffect(() => {
    if (!activeProject) {
      setProjectFiles([]);
      return;
    }
    void loadFiles(activeProject.id);
    // Refresh the add-tab label in case project names changed.
    setOpenTabs((current) => {
      let changed = false;
      const next = current.map((tab) => {
        const room = allRooms.find((item) => item.id === tab.roomId);
        if (room && (tab.label !== room.name || tab.projectName !== room.project_name)) {
          changed = true;
          return { ...tab, label: room.name, projectName: room.project_name };
        }
        return tab;
      });
      return changed ? next : current;
    });
  }, [activeProject, allRooms, loadFiles]);

  const scheduleRefresh = useCallback(() => {
    if (!lastRoomRef.current) return;
    if (refreshTimerRef.current) window.clearTimeout(refreshTimerRef.current);
    refreshTimerRef.current = window.setTimeout(() => {
      const roomId = lastRoomRef.current;
      if (!roomId) return;
      void loadMessages(roomId, true);
      void loadRuns(roomId);
    }, 140);
  }, [loadMessages, loadRuns]);

  useStudioEvent((event) => {
    const type = event.type;
    const payload = event.payload || {};
    if (type === 'rooms.changed' || type === 'projects.changed') {
      void refreshProjects();
      if (payload.project_id) void loadRooms(payload.project_id);
      else void loadAllRooms();
      void loadInfinityStatuses();
      void loadGoalStatuses();
      return;
    }
    if (type === 'infinity.updated') {
      const updated = payload.run;
      if (updated?.project_id) setInfinityStatus((current) => ({ ...current, [updated.project_id]: updated.status }));
      return;
    }
    if (type === 'goal.updated') {
      const updated = payload.goal;
      if (updated?.project_id) setGoalStatus((current) => ({ ...current, [updated.project_id]: updated.status }));
      return;
    }
    if (['message.created', 'agent.reply', 'run.updated', 'agent.retry', 'interaction.created', 'interaction.updated'].includes(type)) {
      const roomId = payload.message?.room_id || payload.run?.room_id || payload.room_id;
      if (!roomId || roomId === lastRoomRef.current) {
        scheduleRefresh();
      }
    }
    if (type === 'message.created' && payload.message?.artifact?.evidence?.browser_url) {
      // Karen can open a page in the built-in browser on the user's behalf.
      const url = payload.message.artifact.evidence.browser_url as string;
      openBrowser(url);
    }
  });

  // Default right panel to Tasks while a run is active and the user hasn't chosen a tab.
  const roomRuns = useMemo(() => runs.filter((run) => run.room_id === activeRoomId), [runs, activeRoomId]);
  const activeRun = useMemo(() => roomRuns.find((run) => run.status === 'running' || run.status === 'waiting_input') || roomRuns.find((run) => run.status === 'queued') || roomRuns[0] || null, [roomRuns]);
  const orderedRuns = useMemo(() => (activeRun ? [activeRun, ...roomRuns.filter((run) => run.id !== activeRun.id)] : roomRuns), [activeRun, roomRuns]);
  const busy = Boolean(activeRun && activeRun.status === 'running' && Date.now() - new Date(activeRun.updated_at || activeRun.created_at).getTime() < 15 * 60 * 1000);
  const [stoppingRunId, setStoppingRunId] = useState('');
  const liveRun = useMemo(() => roomRuns.find((run) => ['running', 'waiting_input', 'queued'].includes(run.status)) || null, [roomRuns]);
  const stopActiveRun = async () => {
    const stopTarget = liveRun || activeRun;
    if (!stopTarget || stopTarget.status !== 'running' || stoppingRunId) return;
    setStoppingRunId(stopTarget.id);
    try {
      await post(`/api/runs/${stopTarget.id}/cancel`, {});
      notify('کار در حال اجرا متوقف شد', 'ok');
      scheduleRefresh();
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setStoppingRunId('');
    }
  };
  const targetAgent = useMemo(() => {
    if (!activeRoom) return null;
    const lastUser = [...messages].reverse().find((message) => message.sender_type === 'user');
    const recipient = lastUser?.recipient_id && lastUser.recipient_id !== 'all' ? lastUser.recipient_id : activeRoom.agents[0]?.id;
    return agents.find((agent) => agent.id === recipient) || activeRoom.agents[0] || null;
  }, [activeRoom, messages, agents]);
  const busyLabel = targetAgent ? (targetAgent.super_agent ? 'کارن در حال انجام کار است…' : `${targetAgent.name} is working…`) : 'تیم در حال کار است…';

  const toggleAutoSpeak = (value: boolean) => {
    setAutoSpeak(value);
    try {
      window.localStorage.setItem('nf.v2.auto_speak', value ? 'on' : 'off');
    } catch {
      /* ignore */
    }
    if (!value) voice.stopSpeaking();
  };

  const changeLanguage = (next: string) => {
    setLanguage(next);
    try {
      window.localStorage.setItem('nf.v2.voice_lang', next);
    } catch {
      /* ignore */
    }
  };

  // Auto-speak only the new reply of the addressed agent; never replay room history.
  const queueAutoSpeech = useCallback((items: Array<{ id: string; text: string }>) => {
    if (!items.length) return;
    speechQueueRef.current.push(...items);
    if (speechRunningRef.current) return;
    speechRunningRef.current = true;
    (async () => {
      while (speechQueueRef.current.length) {
        const next = speechQueueRef.current.shift();
        if (!next) break;
        const detected = /[\u0600-\u06FF]/.test(next.text) ? 'fa' : 'en';
        setSpeakingId(next.id);
        await voice.speak(next.text, { language: detected, voice: detected === 'en' ? 'en-US-AriaNeural' : 'fa-IR-DilaraNeural', concise: true });
        setSpeakingId((current) => (current === next.id ? null : current));
      }
      speechRunningRef.current = false;
    })().catch(() => {
      speechRunningRef.current = false;
    });
  }, [voice]);

  useEffect(() => {
    if (!autoSpeak || !activeRoom || loadedMessagesRoomId !== activeRoomId) return;
    const fresh = messages.filter((message) => message.room_id === activeRoomId && message.sender_type === 'agent' && !spokenIdsRef.current.has(message.id));
    if (!fresh.length) return;
    for (const message of fresh) spokenIdsRef.current.add(message.id);
    const speakable = fresh.filter((message) => {
      if ((message.artifact?.ok) === false) return false;
      if ((message.kind || 'message') !== 'message') return false;
      if (!String(message.content || '').trim()) return false;
      if (message.sender_id && agents.find((agent) => agent.id === message.sender_id)?.internal) return false;
      if (targetAgent?.id && message.sender_id && message.sender_id !== targetAgent.id) return false;
      return true;
    });
    if (speakable.length) {
      const main = speakable[speakable.length - 1];
      queueAutoSpeech([{ id: main.id, text: main.content }]);
    }
  }, [messages, loadedMessagesRoomId, activeRoomId, autoSpeak, activeRoom, agents, targetAgent, queueAutoSpeech]);

  const handleSpeak = async (message: Message) => {
    if (speakingId === message.id && voice.speaking) {
      voice.stopSpeaking();
      setSpeakingId(null);
      return;
    }
    speechQueueRef.current = [];
    const detected = /[\u0600-\u06FF]/.test(message.content || '') ? 'fa' : 'en';
    setSpeakingId(message.id);
    await voice.speak(message.content, { language: detected, voice: detected === 'en' ? 'en-US-AriaNeural' : 'fa-IR-DilaraNeural', concise: true });
    setSpeakingId((current) => (current === message.id ? null : current));
  };

  const sendWelcome = async (override?: string) => {
    const content = (override ?? welcomeText).trim();
    if (!content || welcomeBusy) return;
    setWelcomeBusy(true);
    try {
      const room = await ensureAgentRoom('agt_karen');
      if (!room) return;
      setWelcomeText('');
      await activateRoom(room);
      await post(`/api/rooms/${room.id}/messages`, { content, recipient_id: 'agt_karen' });
      await loadMessages(room.id, true);
      await loadRuns(room.id);
      void refreshAgents();
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setWelcomeBusy(false);
    }
  };

  const welcomeMic = async () => {
    if (voice.recording) {
      const transcript = await voice.stopRecording();
      if (transcript) {
        setWelcomeText(transcript);
        await sendWelcome(transcript);
      }
      return;
    }
    if (voice.speaking) voice.stopSpeaking();
    await voice.startRecording('welcome');
  };

  useEffect(() => {
    const event = voice.autoComplete;
    if (!event || event.owner !== 'welcome' || event.id === handledWelcomeAutoRef.current) return;
    handledWelcomeAutoRef.current = event.id;
    setWelcomeText(event.text);
    void sendWelcome(event.text);
    voice.clearAutoComplete();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [voice.autoComplete]);

  const closeTab = (roomId: string) => {
    const next = openTabs.filter((tab) => tab.roomId !== roomId);
    persistTabs(next);
    if (activeRoomId === roomId) {
      if (next.length) void openRoomById(next[next.length - 1].roomId);
      else setActiveRoom('');
    }
  };

  const openNewRoomModal = (projectId: string) => {
    setRoomError('');
    setRoomForm({ name: '', kind: 'team', category: 'General', agent_ids: ['agt_karen'] });
    setRoomModal({ projectId });
  };

  const openEditRoomModal = (room: Room) => {
    setRoomEditError('');
    setRoomEditForm({
      name: room.name,
      kind: room.kind,
      category: room.category || 'General',
      agent_ids: (room.agents || []).map((agent) => agent.id),
    });
    setRoomEditTarget(room);
  };

  const saveRoomEdit = async () => {
    if (!roomEditTarget) return;
    const nextName = roomEditForm.name.trim();
    if (!nextName) {
      setRoomEditError('نام اتاق نمی‌تواند خالی باشد.');
      return;
    }
    setRoomEditBusy(true);
    setRoomEditError('');
    try {
      await patch<Room>(`/api/rooms/${roomEditTarget.id}`, {
        name: nextName,
        kind: roomEditForm.kind,
        category: roomEditForm.category.trim() || 'General',
      });
      const updated = await post<Room>(`/api/rooms/${roomEditTarget.id}/agents`, { agent_ids: roomEditForm.agent_ids });
      await loadRooms(roomEditTarget.project_id);
      setRoomEditTarget(null);
      notify(`اتاق «${roomEditTarget.name}» با نام «${updated.name}» ذخیره شد.`, 'ok');
    } catch (err) {
      setRoomEditError(formatError(err));
    } finally {
      setRoomEditBusy(false);
    }
  };

  const saveRename = async () => {
    if (!renameTarget) return;
    const next = renameValue.trim();
    if (!next) {
      setRenameError('نام پروژه نمی‌تواند خالی باشد.');
      return;
    }
    setRenameBusy(true);
    setRenameError('');
    try {
      const updated = await patch<Project>(`/api/projects/${renameTarget.id}`, { name: next });
      await refreshProjects();
      notify(`نام پروژه از «${renameTarget.name}» به «${updated.name}» تغییر کرد.`, 'ok');
      setRenameTarget(null);
    } catch (err) {
      setRenameError(formatError(err));
    } finally {
      setRenameBusy(false);
    }
  };

  const createRoom = async () => {
    if (!roomModal) return;
    if (!roomForm.name.trim()) {
      setRoomError('Room name is required.');
      return;
    }
    setRoomBusy(true);
    setRoomError('');
    try {
      const room = await post<Room>(`/api/projects/${roomModal.projectId}/rooms`, {
        name: roomForm.name.trim(),
        kind: roomForm.kind,
        category: roomForm.category.trim() || 'General',
        agent_ids: roomForm.agent_ids,
      });
      await loadRooms(roomModal.projectId);
      setRoomModal(null);
      await activateRoom(room);
      notify(`Room created: ${room.name}`, 'ok');
    } catch (err) {
      setRoomError(formatError(err));
    } finally {
      setRoomBusy(false);
    }
  };

  const openFilePreview = async (path: string) => {
    if (!activeProject) return;
    setFilePreviewBusy(true);
    try {
      const result = await get<{ path: string; content: string; size: number; truncated: boolean }>(`/api/projects/${activeProject.id}/file?path=${encodeURIComponent(path)}`);
      setFilePreview(result);
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setFilePreviewBusy(false);
    }
  };

  const agentList = useMemo(() => agents.filter((agent) => !agent.parent_agent_id && !agent.internal), [agents]);
  // The inspector follows the selected room: show that room's roster (Karen included only if she is a member).
  // With no open room (welcome screen) it still shows the full team.
  const activeRoomAgents = useMemo(() => {
    if (!activeRoom) return agentList;
    const memberIds = new Set((activeRoom.agents || []).map((agent) => agent.id));
    return agentList.filter((agent) => memberIds.has(agent.id));
  }, [activeRoom, agentList]);
  const selectedModelForUsage = targetAgent?.super_agent ? { providerId: targetAgent.brain_provider_id || '', model: targetAgent.brain_model || '' } : { providerId: targetAgent?.provider_id || '', model: targetAgent?.model || '' };

  const switchSidebarTab = (next: SidebarTab) => {
    setSidebarTab(next);
    try {
      window.localStorage.setItem('nf.v2.sidebar_tab', next);
    } catch {
      /* ignore */
    }
  };

  const deleteRoom = async () => {
    if (!roomDeleteTarget || deletingRoom) return;
    const target = roomDeleteTarget;
    setDeletingRoom(true);
    try {
      await del(`/api/rooms/${target.id}`);
      const nextTabs = openTabs.filter((tab) => tab.roomId !== target.id);
      persistTabs(nextTabs);
      setRoomsByProject((current) => ({ ...current, [target.project_id]: (current[target.project_id] || []).filter((room) => room.id !== target.id) }));
      if (activeRoomId === target.id) {
        const nextRoom = nextTabs.length ? allRooms.find((room) => room.id === nextTabs[nextTabs.length - 1].roomId) || null : null;
        if (nextRoom) await activateRoom(nextRoom);
        else setActiveRoom('');
      }
      setRoomDeleteTarget(null);
      notify(`روم «${target.name}» حذف شد.`, 'ok');
      await loadRooms(target.project_id);
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setDeletingRoom(false);
    }
  };

  const normalizedQuery = sidebarQuery.trim().toLowerCase();
  const isPersonalRoom = (room: Room) => directRoomIds.has(room.id) || room.kind === 'personal' || room.category === 'Direct';
  // Personal chats come from the backend's global list: one room per agent, outside every project.
  const allDirectRooms = [...directRooms].sort((a, b) => a.name.localeCompare(b.name, 'fa'));
  const visibleDirectRooms = normalizedQuery ? allDirectRooms.filter((room) => `${room.name} ${(room.agents || []).map((item) => item.name).join(' ')}`.toLowerCase().includes(normalizedQuery)) : allDirectRooms;
  const filteredAgents = agentList.filter((agent) => !normalizedQuery || `${agent.name} ${agent.role} ${agent.model || ''} ${agent.engine}`.toLowerCase().includes(normalizedQuery));
  const filteredProjects = projects.filter((project) => {
    if (!normalizedQuery) return true;
    if (`${project.name} ${project.path || ''} ${project.category || ''}`.toLowerCase().includes(normalizedQuery)) return true;
    return (roomsByProject[project.id] || []).some((room) => !isPersonalRoom(room) && `${room.name} ${room.category || ''}`.toLowerCase().includes(normalizedQuery));
  });

  return (
    <div className="ws">
      {(treeOpen || inspectorOpen) && <div className="ws-backdrop" onClick={() => { setTreeOpen(false); setInspectorOpen(false); }} />}
      {/* Left: projects and rooms */}
      <aside className={`ws-tree ${treeOpen ? 'open' : ''}`} aria-label="Projects and rooms">
        <div className="ws-tree-head">
          <div className="ws-brand-row">
            <Logo size={28} />
            <div>
              <strong>NeuroForge Studio Beta</strong>
              <small>AI Engineering Workspace</small>
            </div>
            <span className="grow" />
            <button type="button" className="nf-icon-btn ws-head-new-agent" onClick={() => { setTreeOpen(false); setPage('agents'); }} title="ساخت ایجنت جدید" aria-label="ساخت ایجنت جدید"><Plus size={15} /></button>
            <button type="button" className="nf-icon-btn" onClick={() => { setTreeOpen(false); setPage('projects'); }} title="Open or create a project" aria-label="Open or create a project"><FolderPlus size={16} /></button>
          </div>
        </div>
        <div className="ws-side-tabs" role="tablist" aria-label="Agents and Projects">
          <button type="button" role="tab" aria-selected={sidebarTab === 'agents'} className={sidebarTab === 'agents' ? 'active' : ''} onClick={() => switchSidebarTab('agents')}>
            <Users size={14} /> {t('ws_tab_agents')} <span>{agentList.length}</span>
          </button>
          <button type="button" role="tab" aria-selected={sidebarTab === 'projects'} className={sidebarTab === 'projects' ? 'active' : ''} onClick={() => switchSidebarTab('projects')}>
            <Folder size={14} /> {t('ws_tab_projects')} <span>{projects.length}</span>
          </button>
        </div>
        <div className="ws-side-search">
          <Search size={13} aria-hidden="true" />
          <input
            type="search"
            value={sidebarQuery}
            onChange={(event) => setSidebarQuery(event.target.value)}
            placeholder={sidebarTab === 'agents' ? t('ws_filter_agents') : t('ws_filter_projects')}
            aria-label={sidebarTab === 'agents' ? t('ws_filter_agents') : t('ws_filter_projects')}
          />
          {sidebarQuery && <button type="button" onClick={() => setSidebarQuery('')} aria-label="پاک‌کردن جستجو"><X size={12} /></button>}
        </div>
        <div className="ws-tree-scroll">
          {sidebarTab === 'agents' ? (
            <>
              <div className="ws-tree-label">
                <span>{t('ws_label_agents')}</span>
                <button type="button" className="ws-label-action" onClick={() => { setTreeOpen(false); setPage('agents'); }}><Plus size={12} /> {t('ws_new_agent')}</button>
              </div>
              {filteredAgents.length === 0 && (
                <div className="ws-tree-empty compact"><Bot size={18} /><span>ایجنتـی با این جستجو پیدا نشد.</span></div>
              )}
              <div className="ws-agent-cards" aria-label="ایجنت‌ها و چت شخصی">
                {filteredAgents.map((agent) => {
                  const active = selectedAgentId === agent.id || activeRoom?.name === `Direct: ${agent.name}` || (activeRoom?.kind === 'personal' && activeRoom.agents.some((item) => item.id === agent.id));
                  const children = filteredAgents.filter((item) => item.parent_agent_id === agent.id && !item.internal);
                  const allChildren = agents.filter((item) => item.parent_agent_id === agent.id && !item.internal);
                  const childrenCount = allChildren.length;
                  const working = agent.status === 'working';
                  const folderOpen = expandedAgents[agent.id] ?? (active || Boolean(agent.super_agent));
                  const personalRoom = directRooms.find((room) => room.agents.length === 1 && room.agents[0]?.id === agent.id);
                  return (
                    <div key={agent.id} className={`ws-agent-folder ${folderOpen ? 'open' : ''} ${active ? 'active' : ''}`} data-agent-folder={agent.id}>
                      <div className="ws-agent-folder-head">
                        <button
                          type="button"
                          className="ws-agent-folder-toggle"
                          onClick={() => setExpandedAgents((current) => ({ ...current, [agent.id]: !folderOpen }))}
                          aria-label={`${folderOpen ? 'بستن' : 'باز کردن'} پوشه ${agent.name}`}
                          aria-expanded={folderOpen}
                          title={folderOpen ? 'بستن پوشهٔ ایجنت' : 'نمایش چت شخصی و زیرمجموعه‌ها'}
                        >
                          <ChevronRight size={13} />
                        </button>
                        <button
                          type="button"
                          className={`ws-agent-card ${active ? 'active' : ''} ${agent.super_agent ? 'super' : ''} ${working ? 'working' : ''}`}
                          onClick={() => void openAgentRoom(agent.id)}
                          title={`صفحه چت اختصاصی ${agent.name}`}
                          onContextMenu={(event) => { event.preventDefault(); setAgentMenu({ agentId: agent.id, x: event.clientX, y: event.clientY }); }}
                  data-agent-card={agent.id}
                        >
                          <AgentAvatar agent={agent} size="sm" working={working} />
                          <span className="grow ws-agent-card-text">
                            <strong>{agent.name} {childrenCount > 0 && <small className="ws-subagent-count">{childrenCount} subagent</small>}</strong>
                            <small>{agent.role} · {agent.model || agent.engine}</small>
                          </span>
                          <span className={`ws-agent-state-dot ${working ? 'working' : agent.status}`} title={working ? 'در حال کار' : agent.status} />
                        </button>
                      </div>
                      {folderOpen && (
                        <div className="ws-agent-folder-body">
                          <button
                            type="button"
                            className={`ws-agent-chat-link ws-agent-personal-chat ${personalRoom?.id === activeRoomId ? 'active' : ''}`}
                            onClick={() => void openAgentRoom(agent.id)}
                            data-agent-personal-chat={agent.id}
                          >
                            <MessageSquarePlus size={12} /> چت شخصی {agent.name}
                            {working && <span className="ws-agent-live-tag">در حال کار…</span>}
                          </button>
                          {children.length > 0 && (
                            <div className="ws-agent-folder-children">
                              <span className="ws-agent-folder-label">زیرمجموعه‌ها</span>
                              {children.map((child) => (
                                <button
                                  type="button"
                                  key={child.id}
                                  className="ws-agent-chat-link ws-agent-child-chat"
                                  onClick={() => void openAgentRoom(child.id)}
                                  data-agent-personal-chat={child.id}
                                >
                                  <AgentAvatar agent={child} size="xs" working={child.status === 'working'} />
                                  <span className="truncate">چت {child.name}</span>
                                  <small>{child.status === 'working' ? 'در حال کار' : child.role}</small>
                                </button>
                              ))}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
              {recentRooms.length > 0 && (
                <>
                  <div className="ws-tree-label ws-recent-label"><span>گفتگوهای اخیر</span></div>
                  <div className="ws-recent-list">
                    {recentRooms.filter((room) => !normalizedQuery || `${room.name} ${room.project_name || ''}`.toLowerCase().includes(normalizedQuery)).map((room) => (
                      <button type="button" key={`recent-${room.id}`} className={`ws-recent-row ${room.id === activeRoomId ? 'active' : ''}`} onClick={() => void activateRoom(room)} title={`${room.project_name || ''} / ${room.name}`}>
                        <span className="ws-recent-icon">{roomIcon(room.kind)}</span>
                        <span className="grow"><strong className="truncate">{room.name}</strong><small className="truncate">{directRoomIds.has(room.id) ? 'چت شخصی' : room.project_name || room.category}</small></span>
                        <small className="ws-recent-time">{formatWhen(room.last_message_at || room.created_at)}</small>
                      </button>
                    ))}
                  </div>
                </>
              )}
            </>
          ) : (
            <>
              <div className="ws-tree-label"><span>پروژه‌ها</span><button type="button" onClick={() => { setTreeOpen(false); setPage('projects'); }} aria-label="Open another project"><Plus size={14} /></button></div>
              {projects.length === 0 && (
                <div className="ws-tree-empty">
                  <Folder size={20} />
                  <span>No project opened yet.</span>
                  <button type="button" className="nf-mini-link" onClick={() => { setTreeOpen(false); setPage('projects'); }}>Open a folder</button>
                </div>
              )}
              {projects.length > 0 && filteredProjects.length === 0 && (
                <div className="ws-tree-empty compact"><Folder size={18} /><span>پروژه یا اتاقی با این جستجو پیدا نشد.</span></div>
              )}
              {filteredProjects.map((project) => {
                const expanded = expandedProjects[project.id] ?? true;
                const rooms = (roomsByProject[project.id] || []).filter((room) => !isPersonalRoom(room));
                const visibleRooms = normalizedQuery ? rooms.filter((room) => `${room.name} ${room.category || ''} ${project.name}`.toLowerCase().includes(normalizedQuery)) : rooms;
                const categories = Array.from(new Set(visibleRooms.map((room) => room.category || 'General')));
                return (
                  <div className="ws-project" key={project.id}>
                    <div className={`ws-project-row ${project.id === activeProject?.id ? 'current' : ''}`}>
                      <button type="button" className="ws-project-toggle" onClick={() => setExpandedProjects((current) => ({ ...current, [project.id]: !expanded }))} aria-expanded={expanded} aria-label={`Toggle ${project.name}`}>
                        {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                        <FolderOpen size={15} />
                        <span className="truncate">{project.name}</span>
                      </button>
                      <button
                        type="button"
                        className="nf-mini-icon ws-graph-btn"
                        onClick={() => { setSelectedProjectId(project.id); setPage('graph'); }}
                        title={`گراف علّی ${project.name} — ساخت و نمایش گراف وابستگی‌ها`}
                        aria-label={`Causal graph for ${project.name}`}
                        data-project-graph={project.id}
                      ><Network size={14} /></button>
                      <button
                        type="button"
                        className={`nf-mini-icon ws-goal-btn ${['running', 'pausing', 'stopping'].includes(goalStatus[project.id] || '') ? 'running' : ''}`}
                        onClick={() => setGoalModal({ id: project.id, name: project.name })}
                        title={`حالت هدف برای ${project.name}${['running', 'pausing', 'stopping'].includes(goalStatus[project.id] || '') ? ' · در حال اجرا' : ''}`}
                        aria-label={`Goal Mode for ${project.name}`}
                      ><Target size={14} /></button>
                      <button
                        type="button"
                        className={`nf-mini-icon ws-infinity-btn ${['running', 'stopping'].includes(infinityStatus[project.id] || '') ? 'running' : ''}`}
                        onClick={() => setInfinityModal({ id: project.id, name: project.name })}
                        title={`Infinity Learning for ${project.name}${['running', 'stopping'].includes(infinityStatus[project.id] || '') ? ' · running' : ''}`}
                        aria-label={`Infinity Learning for ${project.name}`}
                      ><InfinityIcon size={14} /></button>
                      <button type="button" className="nf-mini-icon" onClick={() => openNewRoomModal(project.id)} title={`New room in ${project.name}`} aria-label={`New room in ${project.name}`}><Plus size={13} /></button>
                      <button
                        type="button"
                        className="nf-mini-icon ws-project-rename-btn"
                        onClick={() => { setRenameError(''); setRenameValue(project.name); setRenameTarget({ id: project.id, name: project.name }); }}
                        title={`تغییر نام پروژه ${project.name}`}
                        aria-label={`Rename ${project.name}`}
                        data-project-rename={project.id}
                      ><Pencil size={13} /></button>
                    </div>
                    {expanded && (
                      <div className="ws-project-rooms">
                        {visibleRooms.length === 0 && <div className="ws-room-empty">No rooms yet. Use + to create one.</div>}
                        {categories.map((category) => (
                          <div key={category} className={`ws-category ${category === 'Direct' ? 'ws-direct-list' : ''}`}>
                            <div className="ws-category-title">{category}</div>
                            {visibleRooms.filter((room) => (room.category || 'General') === category).map((room) => (
                              <div className={`ws-room-line ${room.id === activeRoomId ? 'active' : ''}`} key={room.id}>
                                <button
                                  type="button"
                                  className={`ws-room-row ${room.id === activeRoomId ? 'active' : ''}`}
                                  onClick={() => void activateRoom(room)}
                                  title={`${room.name} · ${room.kind}`}
                                >
                                  {roomIcon(room.kind)}
                                  <span className="truncate">{room.name}</span>
                                  {(room.message_count || 0) > 0 && <small>{room.message_count}</small>}
                                </button>
                                <button type="button" className="ws-room-edit" onClick={(event) => { event.stopPropagation(); openEditRoomModal(room); }} title={`ویرایش روم ${room.name}`} aria-label={`ویرایش روم ${room.name}`} data-room-edit={room.id}><Pencil size={12} /></button>
                                <button type="button" className="ws-room-delete" onClick={(event) => { event.stopPropagation(); setRoomDeleteTarget(room); }} title={`حذف روم ${room.name}`} aria-label={`حذف روم ${room.name}`}><Trash2 size={12} /></button>
                              </div>
                            ))}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
              {visibleDirectRooms.length > 0 && (
                <div className="ws-direct-section" data-testid="ws-direct-chats">
                  <div className="ws-tree-label"><span>{t('ws_direct_chats')}</span></div>
                  <div className="ws-direct-rooms">
                    {visibleDirectRooms.map((room) => (
                      <div className={`ws-room-line ${room.id === activeRoomId ? 'active' : ''}`} key={`direct-${room.id}`}>
                        <button
                          type="button"
                          className={`ws-room-row ws-direct-room-row ${room.id === activeRoomId ? 'active' : ''}`}
                          onClick={() => void activateRoom(room)}
                          title={`${room.name} · personal`}
                          data-direct-room={room.agents?.[0]?.id || room.name}
                        >
                          <MessageSquarePlus size={13} />
                          <span className="truncate">{room.name}</span>
                          {(room.message_count || 0) > 0 && <small>{room.message_count}</small>}
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
        <div className="ws-tree-foot">
          <span className={`nf-live-dot ${connected ? '' : 'off'}`} />
          <span>{connected ? 'Local runtime live' : 'Reconnecting…'}</span>
          <span className="ws-foot-sep">·</span>
          <span>NeuroForge always on</span>
        </div>
      </aside>

      {/* Center: tabs + chat / welcome */}
      <section className="ws-main">
        <header className="ws-topbar">
          <button type="button" className="nf-icon-btn ws-mobile-only" onClick={() => setTreeOpen(true)} aria-label="Open projects panel"><Menu size={18} /></button>
          <div className="ws-tabs" role="tablist" aria-label="Open chats">
            {openTabs.length === 0 && <span className="ws-breadcrumb">{activeRoom ? `${activeRoom.project_name} / ${activeRoom.category} / ${activeRoom.name}` : t('page_workspace')}</span>}
            {openTabs.map((tab) => (
              <button
                type="button"
                key={tab.roomId}
                role="tab"
                aria-selected={tab.roomId === activeRoomId}
                className={`ws-tab ${tab.roomId === activeRoomId ? 'active' : ''}`}
                onClick={() => void openRoomById(tab.roomId)}
              >
                <span className="truncate">{tab.projectName ? `${tab.projectName} / ` : ''}{tab.label}</span>
                <span
                  role="button"
                  tabIndex={0}
                  className="ws-tab-close"
                  aria-label={`Close ${tab.label}`}
                  onClick={(event) => {
                    event.stopPropagation();
                    closeTab(tab.roomId);
                  }}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' || event.key === ' ') {
                      event.preventDefault();
                      event.stopPropagation();
                      closeTab(tab.roomId);
                    }
                  }}
                ><X size={12} /></span>
              </button>
            ))}
            <button type="button" className="nf-icon-btn" onClick={() => openNewRoomModal(activeProject?.id || selectedProjectId || projects[0]?.id || '')} disabled={!projects.length} aria-label="New room" title="New room"><Plus size={15} /></button>
          </div>
          <div className="ws-topbar-right">
            <LanguageSwitcher />
            <UsageWidget roomId={activeRoomId || undefined} providerId={selectedModelForUsage.providerId} model={selectedModelForUsage.model} />
            <button type="button" className="nf-icon-btn ws-inspector-toggle" onClick={() => setInspectorOpen((value) => !value)} aria-label="Toggle agents and tasks panel"><PanelRight size={17} /></button>
          </div>
        </header>

        {activeRoom ? (
          <>
            <div
              className="ws-chat-head"
              onContextMenu={targetAgent ? (event) => { event.preventDefault(); setAgentMenu({ agentId: targetAgent.id, x: event.clientX, y: event.clientY }); } : undefined}
              title={targetAgent ? 'راست‌کلیک: تغییر مدل ایجنت این گفت‌وگو' : undefined}
              data-agent-chat={activeRoom.kind === 'personal' && activeRoom.agents.length === 1 ? activeRoom.agents[0].id : undefined}
            >
              <div className="ws-chat-title">
                <AgentAvatar agent={activeRoom.agents[0] || { name: activeRoom.name }} size="md" working={activeRoom.agents[0]?.status === 'working'} showStatus={Boolean(activeRoom.agents[0])} />
                <div>
                  <strong>{activeRoom.kind === 'personal' && activeRoom.agents.length === 1 ? `چت اختصاصی ${activeRoom.agents[0].name}` : activeRoom.name}</strong>
                  <small>
                    {activeRoom.agents[0]?.role ? `${activeRoom.agents[0].role} · ` : ''}
                    {directRoomIds.has(activeRoom.id) ? 'چت شخصی' : `${activeRoom.project_name} · ${activeRoom.agents.length === 1 ? 'چت شخصی' : `${activeRoom.agents.length} agents`}`}
                    {activeRoom.agents[0]?.status === 'working' && <span className="agent-live-label"> · در حال کار…</span>}
                  </small>
                </div>
              </div>
              <div className="ws-chat-head-actions">
                {liveRun?.status === 'running' && (
                  <button type="button" className="nf-run-stop-btn" onClick={() => void stopActiveRun()} disabled={stoppingRunId === liveRun.id} aria-label="توقف کار در حال اجرا" title="توقف فوری کار در حال اجرا">
                    <Square size={10} fill="currentColor" /> توقف
                  </button>
                )}
                {liveRun && <span className={`nf-run-chip status-${liveRun.status}`}>{liveRun.status === 'running' ? 'در حال انجام' : liveRun.status === 'waiting_input' ? 'منتظر جواب' : 'در حال بررسی'} · {liveRun.progress}%</span>}
                <button type="button" className="nf-mini-link" onClick={() => activeProject && setGoalModal({ id: activeProject.id, name: activeProject.name })}>حالت هدف</button>
                <button type="button" className="nf-mini-link" onClick={() => setInspectorTab('tasks')}>کارها</button>
                <button type="button" className="nf-mini-icon ws-room-edit-head" onClick={() => openEditRoomModal(activeRoom)} title="ویرایش روم" aria-label={`ویرایش روم ${activeRoom.name}`} data-room-edit-head={activeRoom.id}><Pencil size={13} /></button>
                <button type="button" className="nf-mini-icon ws-room-delete-head" onClick={() => setRoomDeleteTarget(activeRoom)} title={`حذف روم ${activeRoom.name}`} aria-label={`حذف روم ${activeRoom.name}`}><Trash2 size={13} /></button>
              </div>
            </div>
            <div className="ws-chat-body">
              {(loadingRoom || loadedMessagesRoomId !== activeRoomId) && messages.length === 0 ? (
                <div className="ws-loading"><Spinner label="Loading conversation…" /></div>
              ) : (
                <ChatStream
                  messages={messages}
                  agents={agents}
                  runs={roomRuns}
                  roomId={activeRoomId}
                  speakingId={speakingId}
                  onSpeak={(message) => void handleSpeak(message)}
                  onStopSpeak={() => { voice.stopSpeaking(); setSpeakingId(null); }}
                  onAgentContextMenu={(agentId, x, y) => setAgentMenu({ agentId, x, y })}
                  busy={busy}
                  busyLabel={busyLabel}
                  hasMoreMessages={hasMoreMessages}
                  loadingOlder={loadingOlderMessages}
                  onLoadOlder={() => void loadOlderMessages()}
                />
              )}
            </div>
            <div className="ws-composer-wrap">
              <Composer
                roomId={activeRoomId}
                voice={voice}
                language={language}
                onLanguageChange={changeLanguage}
                autoSpeak={autoSpeak}
                onAutoSpeakChange={toggleAutoSpeak}
                recipientId={activeRoom.agents.length === 1 ? activeRoom.agents[0].id : 'all'}
                voiceRecipientId={targetAgent?.id || activeRoom.agents[0]?.id || 'all'}
                agents={activeRoomAgents}
                onSent={() => {
                  scheduleRefresh();
                  void refreshAgents();
                }}
              />
            </div>
          </>
        ) : optimisticAgent ? (
          <div className="ws-agent-optimistic" data-agent-optimistic={optimisticAgent.agent.id}>
            <AgentAvatar agent={optimisticAgent.agent} size="xl" working />
            <div>
              <strong>چت اختصاصی {optimisticAgent.agent.name}</strong>
              <div style={{ fontSize: 12, opacity: 0.7, marginTop: 4 }}>{optimisticAgent.agent.role} · در حال باز کردن گفت‌وگو…</div>
            </div>
            <Spinner label="در حال باز کردن چت ایجنت…" />
          </div>
        ) : (
          <div className="ws-welcome">
            <div className="ws-welcome-inner">
              <Logo size={58} className="ws-welcome-logo" />
              <h1>NeuroForge Studio Beta</h1>
              <p className="ws-welcome-sub">AI Engineering Workspace · NeuroForge is always on</p>
              <div className="ws-suggestion-row">
                {SUGGESTIONS.map((item) => (
                  <button type="button" key={item.label} className="ws-suggestion" onClick={() => void sendWelcome(item.label)} title={item.hint} disabled={welcomeBusy}>
                    {item.label}
                  </button>
                ))}
              </div>
              <div className="ws-welcome-composer">
                <textarea
                  className="nf-composer-input"
                  rows={2}
                  dir="auto"
                  value={voice.recording ? voice.interimText : welcomeText}
                  placeholder={voice.recording ? 'در حال شنیدن… متن همین‌جا تایپ می‌شود' : 'Ask Karen or any agent… (typed message or voice)'}
                  aria-label="Message Karen"
                  readOnly={voice.recording}
                  onChange={(event) => setWelcomeText(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                      event.preventDefault();
                      void sendWelcome();
                    }
                  }}
                />
                <div className="ws-welcome-tools">
                  <button type="button" className="nf-icon-btn" onClick={() => { if (projects.length) { const room = ensureAgentRoom('agt_karen'); void room.then((r) => { if (r) { void activateRoom(r); notify('Karen room opened. Attach any file from the chat composer.', 'info'); } }); } }} title="Open Karen room to attach files" aria-label="Open Karen room to attach files"><FolderPlus size={17} /></button>
                  <button type="button" className={`nf-icon-btn nf-mic-btn ${voice.recording ? 'recording' : ''} ${voice.transcribing ? 'busy' : ''}`} onClick={() => void welcomeMic()} disabled={voice.transcribing} aria-label={voice.recording ? 'Stop recording and send' : 'Talk to Karen'}>
                    {voice.recording ? <X size={16} /> : <Bot size={17} />}
                  </button>
                  <span className="grow" />
                  <Button variant="accent" loading={welcomeBusy} disabled={!welcomeText.trim() || voice.recording} onClick={() => void sendWelcome()}><Send size={15} /> Send to Karen</Button>
                </div>
              </div>
              {voice.error && <div className="nf-composer-error" role="alert"><span>{voice.error}</span><button type="button" onClick={voice.clearError}><X size={12} /></button></div>}
              <div className="ws-welcome-foot">Everything runs through NeuroForge advisory analysis. Karen can build files, projects, agents and reports for you.<br /><span className="ws-values-line">ایمان · عشق · دقت — Faith · Love · Rigor</span></div>
            </div>
          </div>
        )}
      </section>

      {/* Right: agents, tasks, files */}
      <aside className={`ws-inspector ${inspectorOpen ? 'open' : ''}`} aria-label="Agents, tasks and files">
        <div className="ws-inspector-tabs" role="tablist">
          {(['agents', 'tasks', 'files'] as InspectorTab[]).map((tab) => (
            <button type="button" key={tab} role="tab" aria-selected={inspectorTab === tab} className={inspectorTab === tab ? 'active' : ''} onClick={() => setInspectorTab(tab)}>
              {tab === 'agents' ? 'Agents' : tab === 'tasks' ? 'Tasks' : 'Files'}
              {tab === 'agents' && <span data-testid="inspector-agents-count">{activeRoomAgents.length}</span>}
              {tab === 'tasks' && liveRun && <span>{liveRun.progress}%</span>}
            </button>
          ))}
        </div>
        <div className="ws-inspector-scroll">
          {inspectorTab === 'agents' && (
            <>
              <div className="ws-inspector-section-head">
                <span className="ws-inspector-heading">
                  <strong>Active Agents</strong>
                  <span className="ws-inspector-count" data-testid="active-agents-count">{activeRoomAgents.length}</span>
                </span>
                <button type="button" className="nf-mini-link" onClick={() => setPage('agents')}>Manage</button>
              </div>
              <div className="ws-inspector-scope" data-testid="active-agents-scope">
                {activeRoom ? `Room: ${activeRoom.name}` : 'All agents'}
              </div>
              <div className="ws-agent-list" data-room-agents={activeRoom ? activeRoom.id : 'all'}>
                {activeRoomAgents.map((agent) => (
                  <button
                    type="button"
                    key={agent.id}
                    className={`ws-agent-row ${agent.super_agent ? 'super' : ''}`}
                    data-agent-row={agent.id}
                    onClick={() => void openAgentRoom(agent.id)}
                    onContextMenu={(event) => { event.preventDefault(); setAgentMenu({ agentId: agent.id, x: event.clientX, y: event.clientY }); }}
                    title={agent.super_agent ? 'Talk to Karen · راست‌کلیک: تغییر مدل' : `Talk to ${agent.name} · راست‌کلیک: تغییر مدل`}
                  >
                    <AgentAvatar
                      agent={agent}
                      size="sm"
                      working={agent.status === 'working'}
                      showStatus
                    />
                    <span className="grow ws-agent-text">
                      <strong>{agent.name}</strong>
                      <small>{agent.super_agent ? `Karen · ${agent.brain_model || 'no model'}` : `${agent.role} · ${agent.model || agent.engine}`}</small>
                    </span>
                    <span className={`ws-agent-status ${statusClass(agent.status)}`}><i /> {agent.status === 'working' ? 'Working' : agent.status === 'idle' ? 'Idle' : agent.status}</span>
                  </button>
                ))}
                {activeRoom && activeRoomAgents.length === 0 && (
                  <div className="ws-inspector-empty" data-testid="active-agents-empty">No agents in this room yet. Use the room edit button to add agents.</div>
                )}
              </div>
              <div className="ws-inspector-section-head" style={{ marginTop: 16 }}>
                <strong>Project Files</strong>
                <span className="row-wrap">
                  <button type="button" className="nf-mini-link" onClick={() => activeProject && void loadFiles(activeProject.id)}>Refresh</button>
                  <button type="button" className="nf-mini-link" onClick={() => setInspectorTab('files')}>All files</button>
                </span>
              </div>
              <div className="ws-file-list ws-file-tree-compact">
                <FileTree files={projectFiles} onOpen={(path) => void openFilePreview(path)} activePath={filePreview?.path} compact loading={filesLoading} />
              </div>
            </>
          )}
          {inspectorTab === 'tasks' && (
            <div className="ws-run-prompt-list">
              {orderedRuns.length === 0 && <TaskPanel run={null} />}
              {orderedRuns.slice(0, 8).map((run, index) => {
                const doneTodos = (run.todos || []).filter((todo) => todo.status === 'done').length;
                const runOpen = openRunIds[run.id] ?? (run.id === activeRun?.id || index === 0);
                return (
                  <details
                    className={`ws-run-prompt ${run.id === activeRun?.id ? 'active' : ''} status-${run.status}`}
                    key={run.id}
                    open={runOpen}
                    onToggle={(event) => {
                      const nextOpen = (event.currentTarget as HTMLDetailsElement).open;
                      setOpenRunIds((current) => (current[run.id] === nextOpen ? current : { ...current, [run.id]: nextOpen }));
                    }}
                  >
                    <summary className="ws-run-prompt-head">
                      <span className="ws-run-prompt-dot" aria-hidden="true" />
                      <span className="grow">
                        <strong className="truncate">{run.title || 'این نوبت'}</strong>
                        <small>
                          {run.status === 'running' ? 'در حال انجام' : run.status === 'queued' ? 'در صف اجرا' : run.status === 'completed' ? 'تمام شد' : run.status === 'failed' ? 'ناموفق' : run.status === 'waiting_input' ? 'منتظر جواب' : run.status === 'cancelled' ? 'متوقف شد' : run.status}
                          {' · '}todo {doneTodos}/{(run.todos || []).length}
                          {' · '}{formatWhen(run.created_at)}
                        </small>
                      </span>
                      <span className="nf-run-prompt-pct">{['running', 'waiting_input', 'queued'].includes(run.status) ? `${run.progress}%` : run.status === 'completed' ? '✓' : `${run.progress}%`}</span>
                    </summary>
                    <TaskPanel run={run} title="todo و مراحل این پرامپت" />
                  </details>
                );
              })}
              {orderedRuns.length > 8 && <div className="ws-inspector-empty">نمایش ۸ نوبت آخر از {orderedRuns.length} نوبت این اتاق.</div>}
            </div>
          )}
          {inspectorTab === 'files' && (
            <div className="ws-file-list ws-file-tree-panel">
              <div className="ws-inspector-section-head">
                <strong>Project Files{activeProject ? ` · ${activeProject.name}` : ''}</strong>
                <button type="button" className="nf-mini-link" onClick={() => activeProject && void loadFiles(activeProject.id)}>Refresh</button>
              </div>
              <FileTree files={projectFiles} onOpen={(path) => void openFilePreview(path)} activePath={filePreview?.path} loading={filesLoading} />
            </div>
          )}
        </div>
        <div className="ws-inspector-foot">
          <button type="button" className="nf-mini-link" onClick={() => setPage('hub')}>Model backends</button>
          <span>·</span>
          <button type="button" className="nf-mini-link" onClick={() => setPage('operations')}>Operations view</button>
        </div>
      </aside>

      <Modal
        open={Boolean(roomModal)}
        onClose={() => !roomBusy && setRoomModal(null)}
        title="New room"
        footer={
          <>
            <Button onClick={() => setRoomModal(null)} disabled={roomBusy}>Cancel</Button>
            <Button variant="accent" onClick={() => void createRoom()} loading={roomBusy}>Create room</Button>
          </>
        }
      >
        <ErrorNotice message={roomError} onDismiss={() => setRoomError('')} />
        <Field label="Room name"><input className="input" value={roomForm.name} onChange={(event) => setRoomForm({ ...roomForm, name: event.target.value })} placeholder="API Development" autoFocus /></Field>
        <div className="form-row">
          <Field label="Kind">
            <select className="select" value={roomForm.kind} onChange={(event) => setRoomForm({ ...roomForm, kind: event.target.value })}>
              <option value="team">Team</option>
              <option value="personal">Personal</option>
              <option value="task">Task</option>
            </select>
          </Field>
          <Field label="Category"><input className="input" value={roomForm.category} onChange={(event) => setRoomForm({ ...roomForm, category: event.target.value })} placeholder="Backend" /></Field>
        </div>
        <Field label="Agents in this room" hint="All agents automatically use NeuroForge. Karen can read and join any room even when not listed here.">
          <div className="ws-agent-picker">
            {agentList.map((agent) => {
              const checked = roomForm.agent_ids.includes(agent.id);
              return (
                <label key={agent.id} className={`ws-agent-choice ${checked ? 'checked' : ''}`} data-agent-id={agent.id}>
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={(event) => setRoomForm((current) => ({
                      ...current,
                      agent_ids: event.target.checked ? [...current.agent_ids, agent.id] : current.agent_ids.filter((id) => id !== agent.id),
                    }))}
                  />
                  <span>{agent.super_agent ? <Crown size={12} /> : <Bot size={12} />} {agent.name}</span>
                  <small>{agent.role}</small>
                </label>
              );
            })}
          </div>
        </Field>
        {roomModal && !projects.some((project) => project.id === roomModal.projectId) && <div className="banner banner-info">Open a project folder first, then create rooms in it.</div>}
      </Modal>

      <Modal
        open={Boolean(roomEditTarget)}
        onClose={() => { if (!roomEditBusy) setRoomEditTarget(null); }}
        title="ویرایش اتاق"
        footer={
          <>
            <Button onClick={() => setRoomEditTarget(null)} disabled={roomEditBusy}>انصراف</Button>
            <Button variant="accent" onClick={() => void saveRoomEdit()} loading={roomEditBusy} data-testid="room-edit-save">ذخیرهٔ تغییرات</Button>
          </>
        }
      >
        <ErrorNotice message={roomEditError} onDismiss={() => setRoomEditError('')} />
        <Field label="نام اتاق">
          <input className="input" value={roomEditForm.name} onChange={(event) => setRoomEditForm({ ...roomEditForm, name: event.target.value })} autoFocus data-testid="room-edit-name" onKeyDown={(event) => { if (event.key === 'Enter') void saveRoomEdit(); }} />
        </Field>
        <div className="form-row">
          <Field label="نوع اتاق">
            <select className="select" value={roomEditForm.kind} onChange={(event) => setRoomEditForm({ ...roomEditForm, kind: event.target.value })}>
              <option value="team">تیمی</option>
              <option value="personal">شخصی</option>
              <option value="task">تسک</option>
            </select>
          </Field>
          <Field label="دسته‌بندی"><input className="input" value={roomEditForm.category} onChange={(event) => setRoomEditForm({ ...roomEditForm, category: event.target.value })} placeholder="General" data-testid="room-edit-category" /></Field>
        </div>
        <Field label="ایجنت‌های این اتاق" hint="تیک ایجنت‌ها را برای کم یا زیاد کردن اعضای اتاق بزن. کارن همیشه می‌تواند در اتاق‌ها حاضر شود.">
          <div className="ws-agent-picker">
            {agentList.map((agent) => {
              const checked = roomEditForm.agent_ids.includes(agent.id);
              return (
                <label key={agent.id} className={`ws-agent-choice ${checked ? 'checked' : ''}`} data-agent-id={agent.id}>
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={(event) => setRoomEditForm((current) => ({
                      ...current,
                      agent_ids: event.target.checked ? [...current.agent_ids, agent.id] : current.agent_ids.filter((id) => id !== agent.id),
                    }))}
                  />
                  <span>{agent.super_agent ? <Crown size={12} /> : <Bot size={12} />} {agent.name}</span>
                  <small>{agent.role}</small>
                </label>
              );
            })}
          </div>
        </Field>
      </Modal>

      <Modal
        open={Boolean(roomDeleteTarget)}
        onClose={() => { if (!deletingRoom) setRoomDeleteTarget(null); }}
        title="حذف روم چت؟"
        footer={
          <>
            <Button onClick={() => setRoomDeleteTarget(null)} disabled={deletingRoom}>انصراف</Button>
            <Button variant="danger" onClick={() => void deleteRoom()} loading={deletingRoom}><Trash2 size={14} /> حذف روم</Button>
          </>
        }
      >
        <p className="text-sm" style={{ marginTop: 0 }}>
          روم <strong>{roomDeleteTarget?.name}</strong> و پیام‌ها، تسک‌های اجرا و پیوست‌های همان روم از دیتابیس Studio حذف می‌شوند. فایل‌های پروژه روی دیسک دست‌نخورده می‌مانند. این کار قابل بازگشت نیست.
        </p>
      </Modal>

      <Modal
        open={Boolean(renameTarget)}
        onClose={() => { if (!renameBusy) setRenameTarget(null); }}
        title="تغییر نام پروژه"
        footer={
          <>
            <Button onClick={() => setRenameTarget(null)} disabled={renameBusy}>انصراف</Button>
            <Button variant="accent" onClick={() => void saveRename()} loading={renameBusy} data-testid="project-rename-save">ذخیرهٔ نام</Button>
          </>
        }
      >
        <ErrorNotice message={renameError} onDismiss={() => setRenameError('')} />
        <Field label="نام جدید" hint="فقط نام نمایشی عوض می‌شود؛ پوشهٔ پروژه روی دیسک دست‌نخورده می‌ماند.">
          <input className="input" value={renameValue} onChange={(event) => setRenameValue(event.target.value)} autoFocus data-testid="project-rename-input" onKeyDown={(event) => { if (event.key === 'Enter') void saveRename(); }} />
        </Field>
      </Modal>

      {agentMenu && <AgentContextMenu agentId={agentMenu.agentId} x={agentMenu.x} y={agentMenu.y} onClose={() => setAgentMenu(null)} />}

      <InfinityModal projectId={infinityModal?.id || null} projectName={infinityModal?.name} onClose={() => { setInfinityModal(null); void loadInfinityStatuses(); }} />
      <GoalModal projectId={goalModal?.id || null} projectName={goalModal?.name} onClose={() => { setGoalModal(null); void loadGoalStatuses(); }} />

      <Modal open={Boolean(filePreview) || filePreviewBusy} onClose={() => { setFilePreview(null); setFilePreviewBusy(false); }} title={filePreview ? `File · ${filePreview.path}` : 'Opening file…'} wide>
        {filePreviewBusy && <Spinner label="Reading file…" />}
        {filePreview && (
          <>
            <div className="row-wrap" style={{ marginBottom: 8 }}><span className="badge badge-neutral">{filePreview.size} bytes</span>{filePreview.truncated && <span className="badge badge-warn">Preview truncated to 200 KB</span>}</div>
            <pre className="nf-file-preview mono">{filePreview.content}</pre>
          </>
        )}
      </Modal>
    </div>
  );
}
