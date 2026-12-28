import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { get, wsUrl } from '../lib/api';
import { buildRunAlert, playCompletionChime, runAlertForTransition } from '../lib/runAlerts';
import type { Agent, Dashboard, PageId, Project, Provider, Room, TimelineEvent } from '../lib/types';

interface ToastItem {
  id: number;
  message: string;
  kind: 'info' | 'ok' | 'error';
}

interface StudioContextValue {
  page: PageId;
  setPage: (page: PageId) => void;
  projects: Project[];
  selectedProjectId: string;
  setSelectedProjectId: (id: string) => void;
  selectedProject: Project | null;
  refreshProjects: () => Promise<void>;
  agents: Agent[];
  refreshAgents: () => Promise<void>;
  directRooms: Room[];
  refreshDirectRooms: () => Promise<void>;
  upsertDirectRoom: (room: Room) => void;
  providers: Provider[];
  refreshProviders: () => Promise<void>;
  dashboard: Dashboard | null;
  refreshDashboard: () => Promise<void>;
  timeline: TimelineEvent[];
  refreshTimeline: () => Promise<void>;
  connected: boolean;
  toasts: ToastItem[];
  notify: (message: string, kind?: 'info' | 'ok' | 'error') => void;
  dismissToast: (id: number) => void;
  pendingRoomId: string | null;
  pendingAgentId: string | null;
  openRoom: (roomId: string, projectId?: string) => void;
  openAgent: (agentId: string, projectId?: string) => void;
  clearPendingRoom: () => void;
  clearPendingAgent: () => void;
  browserUrl: string;
  openBrowser: (url: string) => void;
  refreshCore: () => Promise<void>;
}

const StudioContext = createContext<StudioContextValue | null>(null);

export function useStudio(): StudioContextValue {
  const context = useContext(StudioContext);
  if (!context) throw new Error('useStudio must be used inside StudioProvider');
  return context;
}

export function useStudioEvent(handler: (event: { type: string; payload: any; at?: string }) => void): void {
  const ref = useRef(handler);
  ref.current = handler;
  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent).detail;
      if (detail) ref.current(detail);
    };
    window.addEventListener('studio:event', listener);
    return () => window.removeEventListener('studio:event', listener);
  }, []);
}

export function StudioProvider({ children }: { children: ReactNode }) {
  const [page, setPageState] = useState<PageId>(() => {
    const saved = window.localStorage.getItem('nf.studio.page') as PageId | null;
    if (saved === 'chat' || saved === 'dashboard' || !saved) return 'workspace';
    return saved;
  });
  const [pendingAgentId, setPendingAgentId] = useState<string | null>(null);
  const [browserUrl, setBrowserUrl] = useState<string>(() => window.localStorage.getItem('nf.v2.browser_url') || '');
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectIdState] = useState<string>(() => window.localStorage.getItem('nf.studio.project') || '');
  const [agents, setAgents] = useState<Agent[]>([]);
  const [directRooms, setDirectRooms] = useState<Room[]>([]);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [timeline, setTimeline] = useState<TimelineEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [pendingRoomId, setPendingRoomId] = useState<string | null>(null);
  const toastSeq = useRef(0);
  const runStatusRef = useRef(new Map<string, string>());
  const notifiedRunsRef = useRef(new Set<string>());

  const setPage = useCallback((next: PageId) => {
    setPageState(next);
    window.localStorage.setItem('nf.studio.page', next);
  }, []);

  const setSelectedProjectId = useCallback((id: string) => {
    setSelectedProjectIdState(id);
    window.localStorage.setItem('nf.studio.project', id);
  }, []);

  const notify = useCallback((message: string, kind: 'info' | 'ok' | 'error' = 'info') => {
    const id = ++toastSeq.current;
    setToasts((items) => [...items, { id, message, kind }]);
    window.setTimeout(() => setToasts((items) => items.filter((item) => item.id !== id)), kind === 'error' ? 6500 : 4200);
  }, []);

  const dismissToast = useCallback((id: number) => setToasts((items) => items.filter((item) => item.id !== id)), []);

  // When a real run finishes, notify on Windows (with the OS notification sound) and play a short chime.
  // quick status answers and runs paused for user input never trigger the alert; response follow-ups create a new run.
  useEffect(() => {
    const listener = (event: Event) => {
      const detail = (event as CustomEvent).detail as { type?: string; payload?: any } | undefined;
      if (!detail || detail.type !== 'run.updated') return;
      const run = detail.payload?.run;
      const runId = String(run?.id || '');
      if (!runId) return;
      const previous = runStatusRef.current.get(runId);
      const next = String(run?.status || '');
      runStatusRef.current.set(runId, next);
      const alertKind = runAlertForTransition(previous, next);
      if (!alertKind || String(run?.kind || '') === 'quick') return;
      const key = `${runId}:${next}`;
      if (notifiedRunsRef.current.has(key)) return;
      notifiedRunsRef.current.add(key);
      const language = document.documentElement.lang || 'fa';
      const alert = buildRunAlert({ title: String(run?.title || '') }, alertKind, language);
      notify(alert.toast, alertKind === 'completed' ? 'ok' : 'error');
      playCompletionChime(alertKind);
      try {
        void window.studio?.notifyRunComplete?.({
          runId,
          kind: alertKind,
          title: alert.title,
          body: alert.body,
          roomId: String(run?.room_id || ''),
          projectId: String(run?.project_id || ''),
        });
      } catch {
        // Desktop notification is best-effort; the in-app toast and chime still fire.
      }
    };
    window.addEventListener('studio:event', listener);
    return () => window.removeEventListener('studio:event', listener);
  }, [notify]);

  const refreshProjects = useCallback(async () => {
    try {
      const list = await get<Project[]>('/api/projects');
      setProjects(list);
      setSelectedProjectIdState((current) => {
        if (current && list.some((project) => project.id === current)) return current;
        const stored = window.localStorage.getItem('nf.studio.project') || '';
        if (stored && list.some((project) => project.id === stored)) return stored;
        return list[0]?.id || '';
      });
    } catch {
      // The topbar/connection indicator and page errors surface backend problems.
    }
  }, []);

  const refreshAgents = useCallback(async () => {
    try {
      setAgents(await get<Agent[]>('/api/agents'));
    } catch {
      // ignore transient refresh errors
    }
  }, []);

  // Personal chats are global: one per agent, served by the backend outside every project.
  const refreshDirectRooms = useCallback(async () => {
    try {
      setDirectRooms(await get<Room[]>('/api/direct-rooms'));
    } catch {
      // ignore transient refresh errors
    }
  }, []);

  // Put a personal chat into the list right away (the backend response of POST /api/agents/{id}/room), so the
  // chat can open without waiting for a second round trip; refreshDirectRooms() then reconciles in the background.
  const upsertDirectRoom = useCallback((room: Room) => {
    setDirectRooms((current) => {
      const rest = current.filter((item) => item.id !== room.id);
      return [...rest, room].sort((left, right) => String(left.name || '').localeCompare(String(right.name || '')));
    });
  }, []);

  const refreshProviders = useCallback(async () => {
    try {
      setProviders(await get<Provider[]>('/api/providers'));
    } catch {
      // ignore transient refresh errors
    }
  }, []);

  const refreshDashboard = useCallback(async () => {
    try {
      setDashboard(await get<Dashboard>('/api/dashboard'));
    } catch {
      // ignore transient refresh errors
    }
  }, []);

  const refreshTimeline = useCallback(async () => {
    try {
      setTimeline(await get<TimelineEvent[]>('/api/timeline?limit=200'));
    } catch {
      // ignore transient refresh errors
    }
  }, []);

  const refreshCore = useCallback(async () => {
    await Promise.allSettled([refreshProjects(), refreshAgents(), refreshProviders(), refreshDashboard(), refreshTimeline(), refreshDirectRooms()]);
  }, [refreshProjects, refreshAgents, refreshProviders, refreshDashboard, refreshTimeline, refreshDirectRooms]);

  useEffect(() => {
    void refreshCore();
  }, [refreshCore]);

  useEffect(() => {
    if (!selectedProjectId) return;
    window.localStorage.setItem('nf.studio.project', selectedProjectId);
  }, [selectedProjectId]);

  // WebSocket connection with reconnect and event fan-out.
  useEffect(() => {
    let closed = false;
    let socket: WebSocket | null = null;
    let retry: number | undefined;
    let ping: number | undefined;

    // While agents work, events arrive many times per second. Firing an immediate request for every event used to
    // saturate the backend and the browser's connection pool (pages and chats stopped loading). Coalesce each kind of
    // refresh: at most one request per kind per window, plus one trailing refresh when more events arrived meanwhile.
    const timers = new Map<string, number>();
    const running = new Set<string>();
    const again = new Set<string>();
    const schedule = (kind: string, run: () => Promise<void>, delay: number) => {
      if (running.has(kind)) {
        again.add(kind);
        return;
      }
      if (timers.has(kind)) return;
      timers.set(
        kind,
        window.setTimeout(() => {
          timers.delete(kind);
          running.add(kind);
          void Promise.resolve(run())
            .catch(() => undefined)
            .finally(() => {
              running.delete(kind);
              if (again.delete(kind) && !closed) schedule(kind, run, 250);
            });
        }, delay),
      );
    };

    const refreshForEvent = (event: { type: string; payload: any }) => {
      const type = event.type;
      if (type === 'timeline' || type === 'message.created' || type === 'agent.reply') {
        schedule('timeline', refreshTimeline, 700);
      }
      if (type === 'message.created' || type === 'dispatch.error') {
        schedule('agents', refreshAgents, 450);
        schedule('directRooms', refreshDirectRooms, 1000);
      }
      if (type === 'agents.changed' || type === 'agent.reply') {
        schedule('agents', refreshAgents, 350);
        schedule('dashboard', refreshDashboard, 1400);
        schedule('directRooms', refreshDirectRooms, 1000);
      }
      if (type === 'projects.changed' || type === 'rooms.changed' || type === 'interaction.created' || type === 'interaction.updated') {
        schedule('projects', refreshProjects, 400);
        schedule('dashboard', refreshDashboard, 1400);
        schedule('directRooms', refreshDirectRooms, 1000);
      }
      if (type === 'run.updated' || type === 'message.created' || type === 'agent.retry') {
        schedule('dashboard', refreshDashboard, 1400);
      }
      if (type === 'providers.changed' || type === 'audit.created' || type === 'approvals.changed' || type === 'karen.brain_updated') {
        schedule('providers', refreshProviders, 500);
        schedule('agents', refreshAgents, 400);
        schedule('dashboard', refreshDashboard, 1400);
      }
      if (type === 'timeline') {
        const timelineType = event.payload?.type || '';
        if (timelineType.startsWith('project.') || timelineType.startsWith('approval.')) {
          schedule('dashboard', refreshDashboard, 1400);
          schedule('projects', refreshProjects, 400);
        }
      }
    };

    const connect = () => {
      if (closed) return;
      try {
        socket = new WebSocket(wsUrl());
      } catch {
        retry = window.setTimeout(connect, 2000);
        return;
      }
      socket.onopen = () => {
        setConnected(true);
        ping = window.setInterval(() => {
          if (socket?.readyState === WebSocket.OPEN) socket.send('ping');
        }, 20000);
      };
      socket.onmessage = (message) => {
        try {
          const event = JSON.parse(message.data);
          if (!event || !event.type) return;
          window.dispatchEvent(new CustomEvent('studio:event', { detail: event }));
          if (event.type !== 'hello' && event.type !== 'pong') refreshForEvent(event);
        } catch {
          // ignore malformed event
        }
      };
      socket.onclose = () => {
        setConnected(false);
        if (ping) window.clearInterval(ping);
        if (!closed) retry = window.setTimeout(connect, 2000);
      };
      socket.onerror = () => {
        setConnected(false);
      };
    };

    connect();
    return () => {
      closed = true;
      if (retry) window.clearTimeout(retry);
      if (ping) window.clearInterval(ping);
      timers.forEach((timer) => window.clearTimeout(timer));
      timers.clear();
      socket?.close();
    };
  }, [refreshTimeline, refreshAgents, refreshDashboard, refreshProjects, refreshProviders, refreshDirectRooms]);

  const selectedProject = useMemo(
    () => projects.find((project) => project.id === selectedProjectId) || null,
    [projects, selectedProjectId],
  );

  const openRoom = useCallback(
    (roomId: string, projectId?: string) => {
      setPendingAgentId(null);
      if (projectId) setSelectedProjectId(projectId);
      setPendingRoomId(roomId);
      setPage('workspace');
    },
    [setPage, setSelectedProjectId],
  );

  const openAgent = useCallback(
    (agentId: string, projectId?: string) => {
      setPendingRoomId(null);
      if (projectId) setSelectedProjectId(projectId);
      setPendingAgentId(agentId);
      setPage('workspace');
    },
    [setPage, setSelectedProjectId],
  );

  const clearPendingRoom = useCallback(() => setPendingRoomId(null), []);
  const clearPendingAgent = useCallback(() => setPendingAgentId(null), []);

  const openBrowser = useCallback(
    (url: string) => {
      const safe = /^https?:\/\//i.test(String(url || '').trim()) ? String(url).trim() : '';
      setBrowserUrl(safe);
      try {
        if (safe) window.localStorage.setItem('nf.v2.browser_url', safe);
        else window.localStorage.removeItem('nf.v2.browser_url');
      } catch {
        /* ignore */
      }
      setPage('browser');
    },
    [setPage],
  );

  const value: StudioContextValue = {
    page,
    setPage,
    projects,
    selectedProjectId,
    setSelectedProjectId,
    selectedProject,
    refreshProjects,
    agents,
    refreshAgents,
    directRooms,
    refreshDirectRooms,
    upsertDirectRoom,
    providers,
    refreshProviders,
    dashboard,
    refreshDashboard,
    timeline,
    refreshTimeline,
    connected,
    toasts,
    notify,
    dismissToast,
    pendingRoomId,
    pendingAgentId,
    openRoom,
    openAgent,
    clearPendingRoom,
    clearPendingAgent,
    browserUrl,
    openBrowser,
    refreshCore,
  };

  return <StudioContext.Provider value={value}>{children}</StudioContext.Provider>;
}
