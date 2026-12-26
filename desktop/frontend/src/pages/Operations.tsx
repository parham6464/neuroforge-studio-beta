import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Activity, Bot, ChevronRight, Crown, ExternalLink, FolderOpen, LayoutGrid, Plus, Terminal, Users, X } from 'lucide-react';
import { formatError, get } from '../lib/api';
import { formatDateTime } from '../lib/format';
import type { GoalRun, Message, Room, Run } from '../lib/types';
import { useStudio, useStudioEvent } from '../state/StudioContext';
import { TaskPanel } from '../components/TaskPanel';

function shortTime(value?: string): string {
  if (!value) return '--:--';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '--:--';
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

function agentColor(name: string): string {
  const tones = ['cyan', 'violet', 'green', 'amber', 'rose', 'blue'];
  let hash = 0;
  for (let i = 0; i < name.length; i += 1) hash = (hash * 33 + name.charCodeAt(i)) >>> 0;
  return tones[hash % tones.length];
}

function truncateClean(text: string, limit = 420): string {
  const clean = String(text || '').replace(/\r/g, '').trim();
  return clean.length > limit ? `${clean.slice(0, limit - 1)}…` : clean;
}

function paneStatus(goal: GoalRun | undefined, run: Run | undefined): { tone: string; text: string } {
  const goalActive = Boolean(goal && ['running', 'pausing', 'stopping'].includes(goal.status));
  if (run?.status === 'running') return { tone: 'running', text: `running ${run.progress}%` };
  if (run?.status === 'queued') return { tone: 'running', text: 'starting…' };
  if (goalActive && goal) return { tone: 'running', text: `goal · attempt ${goal.iteration}` };
  if (goal && goal.status === 'blocked') return { tone: 'failed', text: 'goal blocked' };
  if (goal && goal.status === 'paused') return { tone: 'waiting_input', text: 'goal paused' };
  if (goal && goal.status === 'achieved') return { tone: 'completed', text: 'goal achieved' };
  if (run) return { tone: run.status, text: run.status === 'waiting_input' ? 'needs you' : run.status };
  return { tone: 'idle', text: 'idle' };
}

function taskTone(status: string): 'done' | 'failed' | 'active' | 'todo' {
  if (status === 'done') return 'done';
  if (status === 'failed' || status === 'cancelled') return 'failed';
  if (status === 'in_progress') return 'active';
  return 'todo';
}

export function OperationsPage() {
  const { projects, agents, selectedProjectId, setSelectedProjectId, setPage, openRoom, connected, refreshAgents } = useStudio();
  const [roomsByProject, setRoomsByProject] = useState<Record<string, Room[]>>({});
  const [paneIds, setPaneIds] = useState<string[]>([]);
  const [focusedRoomId, setFocusedRoomId] = useState('');
  const [messagesByRoom, setMessagesByRoom] = useState<Record<string, Message[]>>({});
  const [runs, setRuns] = useState<Run[]>([]);
  const [goals, setGoals] = useState<GoalRun[]>([]);
  const [inspectorTab, setInspectorTab] = useState<'agents' | 'tasks'>('agents');
  const [error, setError] = useState('');
  const [mobile, setMobile] = useState<{ relay?: { connected?: boolean }; devices?: Array<{ revoked?: number | boolean }> } | null>(null);
  const refreshTimerRef = useRef<number | undefined>(undefined);
  const activeProjectId = selectedProjectId || projects[0]?.id || '';
  const activeProject = projects.find((project) => project.id === activeProjectId) || null;

  const loadProject = useCallback(async (projectId: string) => {
    const [roomsResult, runsResult, goalsResult] = await Promise.allSettled([
      get<Room[]>(`/api/projects/${projectId}/rooms`),
      get<Run[]>(`/api/runs?project_id=${encodeURIComponent(projectId)}&limit=40`),
      get<GoalRun[]>(`/api/goals?project_id=${encodeURIComponent(projectId)}&limit=20`),
    ]);
    if (roomsResult.status === 'fulfilled') {
      const rooms = roomsResult.value;
      setRoomsByProject((current) => ({ ...current, [projectId]: rooms }));
    } else {
      setError(formatError(roomsResult.reason));
    }
    if (runsResult.status === 'fulfilled' && goalsResult.status === 'fulfilled') {
      // Publish runs and goals in one React batch so a finished Goal run never flashes as plain "completed" before its goal status loads.
      const nextRuns = runsResult.value;
      const nextGoals = goalsResult.value;
      setRuns(nextRuns);
      setGoals(nextGoals);
    } else {
      if (runsResult.status === 'fulfilled') setRuns(runsResult.value);
      if (goalsResult.status === 'fulfilled') setGoals(goalsResult.value);
    }
  }, []);

  const loadMessagesFor = useCallback(async (roomIds: string[]) => {
    const pairs = await Promise.all(roomIds.map(async (roomId) => {
      try {
        const list = await get<Message[]>(`/api/rooms/${roomId}/messages?limit=40`);
        return [roomId, list] as const;
      } catch {
        return [roomId, [] as Message[]] as const;
      }
    }));
    setMessagesByRoom((current) => {
      const next = { ...current };
      for (const [roomId, list] of pairs) next[roomId] = list;
      return next;
    });
  }, []);

  useEffect(() => {
    if (!activeProjectId) return;
    void loadProject(activeProjectId);
    void refreshAgents();
    get<typeof mobile>('/api/mobile').then(setMobile).catch(() => undefined);
  }, [activeProjectId, loadProject, refreshAgents]);

  const rooms = roomsByProject[activeProjectId] || [];

  useEffect(() => {
    const existing = new Set(rooms.map((room) => room.id));
    setPaneIds((current) => {
      const kept = current.filter((id) => existing.has(id));
      if (kept.length > 0) return kept;
      return [...rooms].sort((a, b) => String(b.last_message_at || '').localeCompare(String(a.last_message_at || ''))).slice(0, 4).map((room) => room.id);
    });
    setFocusedRoomId((current) => (current && existing.has(current) ? current : rooms[0]?.id || ''));
  }, [rooms]);

  useEffect(() => {
    if (paneIds.length) void loadMessagesFor(paneIds);
  }, [paneIds, loadMessagesFor]);

  const scheduleRefresh = useCallback(() => {
    if (refreshTimerRef.current) window.clearTimeout(refreshTimerRef.current);
    refreshTimerRef.current = window.setTimeout(() => {
      if (activeProjectId) void loadProject(activeProjectId);
      if (paneIds.length) void loadMessagesFor(paneIds);
      // Agent states must follow live events too; without this the inspector kept showing stale idle/working.
      void refreshAgents();
      get<typeof mobile>('/api/mobile').then(setMobile).catch(() => undefined);
    }, 180);
  }, [activeProjectId, loadProject, loadMessagesFor, paneIds, refreshAgents]);

  useStudioEvent((event) => {
    if (['message.created', 'agent.reply', 'run.updated', 'goal.updated', 'agent.retry', 'agents.changed', 'rooms.changed', 'projects.changed', 'mobile.changed', 'interaction.updated'].includes(event.type)) {
      scheduleRefresh();
    }
  });

  useEffect(() => () => {
    if (refreshTimerRef.current) window.clearTimeout(refreshTimerRef.current);
  }, []);

  const togglePane = (roomId: string) => {
    setPaneIds((current) => {
      if (current.includes(roomId)) {
        const next = current.filter((id) => id !== roomId);
        if (focusedRoomId === roomId) setFocusedRoomId(next[0] || '');
        return next;
      }
      const next = current.length >= 4 ? [...current.slice(1), roomId] : [...current, roomId];
      setFocusedRoomId(roomId);
      return next;
    });
  };

  const paneRooms = useMemo(() => paneIds.map((id) => rooms.find((room) => room.id === id)).filter(Boolean) as Room[], [paneIds, rooms]);
  const focusedRoom = rooms.find((room) => room.id === focusedRoomId) || paneRooms[0] || null;
  const activeRun = useMemo(() => runs.find((run) => run.status === 'running' || run.status === 'queued' || run.status === 'waiting_input') || runs[0] || null, [runs]);
  const liveRuns = useMemo(() => runs.filter((run) => run.status === 'running' || run.status === 'queued'), [runs]);
  const rootAgents = useMemo(() => agents.filter((agent) => !agent.parent_agent_id), [agents]);
  const activeDeviceCount = useMemo(() => (mobile?.devices || []).filter((device) => !device.revoked).length, [mobile]);
  const runByRoom = useMemo(() => {
    const map: Record<string, Run> = {};
    for (const run of runs) if (run.room_id && !map[run.room_id]) map[run.room_id] = run;
    return map;
  }, [runs]);
  const goalByRoom = useMemo(() => {
    const map: Record<string, GoalRun> = {};
    for (const goal of goals) if (goal.room_id && !map[goal.room_id]) map[goal.room_id] = goal;
    return map;
  }, [goals]);

  return (
    <div className="ops-page">
      <header className="ops-topbar">
        <div className="ops-brand">
          <span className="ops-brand-mark"><Terminal size={16} /></span>
          <div>
            <strong>NEUROFORGE <span>//</span> OPERATIONS</strong>
            <small>local · 127.0.0.1 · live terminal grid</small>
          </div>
        </div>
        <nav className="ops-nav" aria-label="Operations navigation">
          <button type="button" className="active"><LayoutGrid size={14} /> Terminal grid</button>
          <button type="button" onClick={() => setPage('karen')}><Crown size={14} /> Karen HUD</button>
          <button type="button" onClick={() => setPage('workspace')}><ExternalLink size={14} /> Light workspace</button>
        </nav>
        <div className="ops-top-right">
          <span className={`ops-live ${connected ? '' : 'off'}`}><i /> {connected ? 'LOCAL · LIVE' : 'RECONNECTING'}</span>
          <span className="ops-chip">{activeDeviceCount} mobile device{activeDeviceCount === 1 ? '' : 's'}</span>
          <span className="ops-chip">{rootAgents.length} agents</span>
        </div>
      </header>

      <div className="ops-body">
        <aside className="ops-workspaces" aria-label="Workspaces and rooms">
          <div className="ops-col-title">WORKSPACES <button type="button" onClick={() => setPage('projects')} aria-label="Open or add a project"><Plus size={13} /></button></div>
          {projects.length === 0 && <div className="ops-empty-small">No project yet. Open a folder to start.</div>}
          {projects.map((project) => {
            const projectRooms = roomsByProject[project.id] || [];
            const active = project.id === activeProjectId;
            return (
              <div className={`ops-workspace ${active ? 'active' : ''}`} key={project.id}>
                <button type="button" className="ops-workspace-row" onClick={() => { setSelectedProjectId(project.id); setPaneIds([]); setFocusedRoomId(''); }}>
                  <span className="ops-ws-dot" />
                  <span className="grow"><strong>{project.name}</strong><small>{project.path}</small></span>
                  <ChevronRight size={13} />
                </button>
                {active && (
                  <div className="ops-workspace-rooms">
                    {rooms.length === 0 && <div className="ops-empty-small">No rooms in this project.</div>}
                    {rooms.map((room) => {
                      const pinned = paneIds.includes(room.id);
                      const run = runByRoom[room.id];
                      return (
                        <div className={`ops-room-row ${room.id === focusedRoomId ? 'focused' : ''} ${pinned ? 'pinned' : ''}`} key={room.id}>
                          <button type="button" className="ops-room-main" onClick={() => { setFocusedRoomId(room.id); if (!pinned) togglePane(room.id); }}>
                            <span className={`ops-room-icon kind-${room.kind}`} />
                            <span className="grow"><strong>{room.name}</strong><small>{room.category} · {room.agents.length} agents{run && run.status === 'running' ? ` · ${run.progress}%` : ''}</small></span>
                          </button>
                          <button type="button" className="ops-room-pin" onClick={() => togglePane(room.id)} title={pinned ? 'Remove from terminal grid' : 'Pin in terminal grid'} aria-label={pinned ? `Unpin ${room.name}` : `Pin ${room.name}`}>{pinned ? <X size={12} /> : <Plus size={12} />}</button>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
          <button type="button" className="ops-add-workspace" onClick={() => setPage('projects')}><Plus size={14} /> Open / add a workspace</button>
          <div className="ops-workspace-help">
            <strong>How it works</strong>
            <p>Every pane is a real Studio room. Agents share evidence inside the room, including peer handoffs. Use the light workspace for attachments, voice and file previews.</p>
          </div>
        </aside>

        <main className="ops-center">
          <div className="ops-center-head">
            <div className="ops-path">
              <strong>{activeProject?.name || 'No project'}</strong>
              <span>/</span>
              <span>{focusedRoom?.category || 'Workspace'}</span>
              <span>/</span>
              <span>{focusedRoom?.name || `${paneRooms.length} pane(s)`}</span>
            </div>
            <div className="ops-center-actions">
              {focusedRoom && <button type="button" className="ops-ghost-btn" onClick={() => openRoom(focusedRoom.id)}><ExternalLink size={13} /> Open in light chat</button>}
              {activeProject && <span className="ops-chip"><Plus size={12} /> {rooms.length} room{rooms.length === 1 ? '' : 's'}</span>}
            </div>
          </div>
          {error && <div className="ops-error">{error}</div>}
          <div className={`ops-live-strip ${liveRuns.length ? 'on' : 'idle'}`} data-live-strip data-live-count={liveRuns.length}>
            {liveRuns.length === 0 ? (
              <span><i className="ops-live-dot" /> No live work right now — every agent is idle.</span>
            ) : (
              liveRuns.map((run) => (
                <span className="ops-live-chip" key={run.id} data-live-run={run.id}>
                  <i className="ops-live-dot on" />
                  <span className="truncate">{run.title || 'Chat turn'}</span>
                  <b>{run.status === 'queued' ? 'starting…' : `${run.progress}%`}</b>
                </span>
              ))
            )}
          </div>
          {!activeProject || paneRooms.length === 0 ? (
            <div className="ops-empty">
              <div className="ops-empty-icon"><Terminal size={26} /></div>
              <h2>No terminal panes yet</h2>
              <p>{projects.length === 0 ? 'Open a project folder first. Then create a room and its live agent terminal appears here automatically.' : 'This project has no rooms yet. Create one in the light workspace and pin it here.'}</p>
              <div className="ops-empty-actions">
                <button type="button" className="ops-primary-btn" onClick={() => setPage(projects.length ? 'workspace' : 'projects')}><FolderOpen size={14} /> {projects.length ? 'Go to light workspace' : 'Open a project folder'}</button>
                <button type="button" className="ops-ghost-btn" onClick={() => setPage('agents')}><Bot size={14} /> Agent control</button>
              </div>
            </div>
          ) : (
            <div className={`ops-panes count-${Math.min(4, paneRooms.length)}`}>
              {paneRooms.map((room) => {
                const msgs = messagesByRoom[room.id] || [];
                const run = runByRoom[room.id];
                const goal = goalByRoom[room.id];
                const goalActive = Boolean(goal && ['running', 'pausing', 'stopping'].includes(goal.status));
                const running = Boolean((run && (run.status === 'running' || run.status === 'queued')) || goalActive);
                const liveTasks = (run?.tasks || []).slice(-8);
                const activeTask = run?.tasks?.find((task) => task.status === 'in_progress') || run?.tasks?.slice(-1)[0];
                const statusPill = paneStatus(goal, run);
                const focused = room.id === focusedRoomId;
                return (
                  <article className={`ops-pane ${focused ? 'focused' : ''} ${running ? 'running' : ''}`} key={room.id} onClick={() => setFocusedRoomId(room.id)}>
                    <header className="ops-pane-head">
                      <div className="ops-pane-dots" aria-hidden="true"><i /><i /><i /></div>
                      <div className="ops-pane-title">
                        <strong>{room.name}</strong>
                        <small>{room.project_name} · {room.kind}</small>
                      </div>
                      <div className="ops-pane-status">
                        <span className={`ops-run-pill status-${statusPill.tone}`}>{statusPill.text}</span>
                      </div>
                      <div className="ops-pane-tools">
                        <button type="button" onClick={(event) => { event.stopPropagation(); togglePane(room.id); }} aria-label={`Remove ${room.name} pane`}><X size={13} /></button>
                      </div>
                    </header>
                    <div className="ops-terminal" role="log" aria-label={`${room.name} live transcript`}>
                      <div className="ops-terminal-banner">
                        <span>NEUROFORGE STUDIO // {room.project_name?.toUpperCase()} // {room.name.toUpperCase()}</span>
                        <span>{msgs.length} messages · {room.agents.length} agents</span>
                      </div>
                      <div className="ops-terminal-agents">
                        {room.agents.slice(0, 5).map((agent) => (
                          <span className={`ops-tag ${agent.super_agent ? 'super' : agentColor(agent.name)}`} key={agent.id}>{agent.super_agent ? <Crown size={10} /> : null}{agent.name} <i className={agent.status === 'working' || running ? 'working' : ''} /></span>
                        ))}
                      </div>
                      {msgs.length === 0 && !run && !goalActive && <div className="ops-terminal-line muted"><span className="ops-line-time">[{shortTime(room.created_at)}]</span> <span className="ops-line-text">room ready. Send a prompt from the light workspace to start this terminal.</span></div>}
                      {msgs.slice(-16).map((message) => {
                        const artifact = message.artifact || {};
                        const failed = artifact.ok === false;
                        const isPeer = message.kind === 'peer_message' || message.kind === 'handoff';
                        const isUser = message.sender_type === 'user';
                        return (
                          <div className={`ops-terminal-line ${isUser ? 'user' : 'agent'} ${failed ? 'failed' : ''} ${isPeer ? 'peer' : ''}`} key={message.id}>
                            <span className="ops-line-time">[{shortTime(message.created_at)}]</span>
                            <span className={`ops-line-sender ${isUser ? 'user' : agentColor(message.sender_name)}`}>{isUser ? 'you' : message.sender_name}</span>
                            {isPeer && <span className="ops-line-kind">{message.kind === 'handoff' ? 'handoff' : 'peer'}</span>}
                            {failed && <span className="ops-line-kind failed">failed</span>}
                            <div className="ops-line-text">{truncateClean(message.content)}</div>
                            {message.attachments && message.attachments.length > 0 && <div className="ops-line-files">attachments: {message.attachments.map((item) => item.name).join(', ')}</div>}
                          </div>
                        );
                      })}
                      {(run || goalActive) && (
                        <div className="ops-live-block" aria-label={`${room.name} live work`}>
                          <div className="ops-live-head">
                            <span><i className={`ops-live-dot ${running ? 'on' : ''}`} /> {goal ? `GOAL MODE${goalActive ? ` · ATTEMPT ${goal.iteration}` : ` · ${goal.status.toUpperCase()}`}` : 'LIVE WORK'} · {run?.progress || 0}%</span>
                            <span>{run?.title || goal?.title || 'Goal Mode'}</span>
                          </div>
                          <div className="ops-live-bar" aria-hidden="true"><span style={{ width: `${Math.max(0, Math.min(100, run?.progress ?? (goalActive ? 10 : 0)))}%` }} /></div>
                          {run && liveTasks.length > 0 && liveTasks.map((task) => (
                            <div className={`ops-terminal-line ops-live-task tone-${taskTone(task.status)}`} key={task.id}>
                              <span className="ops-line-time">[{shortTime(task.updated_at)}]</span>
                              <span className="ops-line-kind">{task.status === 'in_progress' ? 'working' : task.status === 'done' ? 'done' : task.status === 'failed' || task.status === 'cancelled' ? 'failed' : task.status}</span>
                              <div className="ops-line-text"><strong>{task.title}</strong>{task.detail ? ` — ${task.detail}` : ''}</div>
                            </div>
                          ))}
                          {run && liveTasks.length === 0 && <div className="ops-terminal-line muted"><span className="ops-line-text">Preparing the first live step…</span></div>}
                        </div>
                      )}
                      {running && (
                        <div className="ops-terminal-line thinking">
                          <span className="ops-line-time">[{shortTime(run?.updated_at)}]</span>
                          <span className="ops-line-sender cyan">system</span>
                          <div className="ops-line-text ops-typing">{activeTask ? `${activeTask.title}${activeTask.detail ? ` — ${activeTask.detail}` : ''}` : goalActive ? `Goal Mode attempt ${goal?.iteration || 0} is running…` : 'Working on the next step…'}<span className="ops-cursor" aria-hidden="true" /></div>
                        </div>
                      )}
                      <div className="ops-terminal-prompt">
                        <span className="ops-prompt-sign">$</span> <span>you@neuroforge</span>:<span className="cyan">~/{room.project_name}/{room.name}</span>$ <span className="ops-prompt-hint">use light workspace to send, attach files or talk by voice</span>
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </main>

        <aside className="ops-inspector" aria-label="Agents and tasks">
          <div className="ops-inspector-tabs">
            <button type="button" className={inspectorTab === 'agents' ? 'active' : ''} onClick={() => setInspectorTab('agents')}><Users size={14} /> Agents</button>
            <button type="button" className={inspectorTab === 'tasks' ? 'active' : ''} onClick={() => setInspectorTab('tasks')}><Activity size={14} /> Tasks {activeRun && ['running', 'waiting_input', 'queued'].includes(activeRun.status) && <span>{activeRun.progress}%</span>}</button>
          </div>
          <div className="ops-inspector-scroll">
            {inspectorTab === 'agents' && (
              <>
                <div className="ops-inspector-section-title">TEAM <span>{rootAgents.length}</span></div>
                <div className="ops-agent-list">
                  {rootAgents.map((agent) => (
                    <button type="button" key={agent.id} className="ops-agent-row" onClick={() => { const direct = rooms.find((room) => room.kind === 'personal' && room.agents.some((item) => item.id === agent.id) && room.name.toLowerCase().includes('direct')); if (direct) { setFocusedRoomId(direct.id); togglePane(direct.id); } else { setPage(agent.super_agent ? 'karen' : 'agents'); } }} title={`Open ${agent.name}`}>
                      <span className={`ops-agent-avatar ${agent.super_agent ? 'super' : agent.engine === 'neuroforge' ? 'blue' : 'violet'}`}>{agent.super_agent ? <Crown size={13} /> : agent.name.slice(0, 1).toUpperCase()}</span>
                      <span className="grow ops-agent-text">
                        <strong>{agent.name} {agent.super_agent && <em>SUPER</em>}</strong>
                        <small>{agent.status === 'working' && agent.current_task ? agent.current_task : `${agent.role} · ${agent.super_agent ? agent.brain_model || 'no model' : agent.model || agent.engine}`}</small>
                      </span>
                      <span className={`ops-agent-state ${agent.status}`}><i /> {agent.status}</span>
                    </button>
                  ))}
                </div>
                <div className="ops-inspector-section-title" style={{ marginTop: 16 }}>ROOMS <span>{rooms.length}</span></div>
                <div className="ops-mini-list">
                  {rooms.map((room) => (
                    <button type="button" key={room.id} className="ops-mini-row" onClick={() => { setFocusedRoomId(room.id); if (!paneIds.includes(room.id)) togglePane(room.id); }}>
                      <span className={`ops-room-icon kind-${room.kind}`} />
                      <span className="grow truncate">{room.name}</span>
                      <small>{room.agents.length}</small>
                    </button>
                  ))}
                </div>
              </>
            )}
            {inspectorTab === 'tasks' && (
              <>
                <div className="ops-inspector-section-title">ACTIVE RUN</div>
                <TaskPanel run={activeRun} dark dense title="Active task list" />
                <div className="ops-inspector-section-title" style={{ marginTop: 16 }}>RECENT RUNS</div>
                <div className="ops-run-list">
                  {runs.filter((run) => run.id !== activeRun?.id).map((run) => (
                    <div className="ops-run-item" key={run.id}>
                      <div className="row-between"><strong className="truncate">{run.title || 'Chat turn'}</strong><span>{run.progress}%</span></div>
                      <div className="ops-run-bar"><span style={{ width: `${run.progress}%` }} /></div>
                      <small>{run.status.replace('_', ' ')} · {run.tasks.length} tasks · {formatDateTime(run.created_at)}</small>
                    </div>
                  ))}
                  {runs.length === 0 && <div className="ops-empty-small">No runs yet in this project.</div>}
                </div>
              </>
            )}
          </div>
          <div className="ops-inspector-foot">
            <span><i className={connected ? 'on' : 'off'} /> WebSocket {connected ? 'connected' : 'reconnecting'}</span>
            <button type="button" onClick={() => setPage('mobile')}>Mobile</button>
          </div>
        </aside>
      </div>
      <footer className="ops-statusbar">
        <span><i className={connected ? 'on' : 'off'} /> LOCAL ENGINE {connected ? 'ONLINE' : 'OFFLINE'}</span>
        <span>NEUROFORGE ALWAYS-ON LAYER</span>
        <span>mobile relay: {mobile?.relay?.connected ? 'connected' : activeDeviceCount ? 'configured' : 'not paired'}</span>
        <span>model backends: {rootAgents.filter((agent) => !agent.super_agent && !agent.builtin).length + 1} active agent lanes</span>
        <span className="grow" />
        <span>workspace: {activeProject?.name || 'none'}</span>
      </footer>
    </div>
  );
}
