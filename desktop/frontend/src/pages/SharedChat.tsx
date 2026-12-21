import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  FileCode2,
  GitPullRequestArrow,
  Hash,
  MessageSquarePlus,
  MessagesSquare,
  Paperclip,
  Plus,
  Send,
  Settings2,
  Users,
} from 'lucide-react';
import { formatError, get, patch, post } from '../lib/api';
import { formatWhen, initials } from '../lib/format';
import type { Message, Room } from '../lib/types';
import { useStudio, useStudioEvent } from '../state/StudioContext';
import { Badge, Button, CopyButton, EmptyState, ErrorNotice, Field, Modal, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { MarkdownView } from '../components/MarkdownView';

const CATEGORY_SUGGESTIONS = ['Engineering', 'Backend', 'Frontend', 'Database', 'Security', 'Research', 'UI/UX Review', 'Debugging', 'Performance', 'Automations', 'Direct'];

export function SharedChatPage() {
  const { selectedProject, selectedProjectId, agents, pendingRoomId, clearPendingRoom, openRoom, notify, refreshAgents } = useStudio();
  const [rooms, setRooms] = useState<Room[]>([]);
  const [roomsLoading, setRoomsLoading] = useState(false);
  const [selectedRoomId, setSelectedRoomId] = useState('');
  const [messages, setMessages] = useState<Message[]>([]);
  const [messagesLoading, setMessagesLoading] = useState(false);
  const [draft, setDraft] = useState('');
  const [recipientId, setRecipientId] = useState('all');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const [awaitingSince, setAwaitingSince] = useState<number | null>(null);
  const [newRoomOpen, setNewRoomOpen] = useState(false);
  const [roomForm, setRoomForm] = useState({ name: '', kind: 'team', category: 'Engineering', description: '', linked_files: '', auto_dispatch: true, agent_ids: ['agt_core', 'agt_reviewer', 'agt_scout'] });
  const [createBusy, setCreateBusy] = useState(false);
  const [createError, setCreateError] = useState('');
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsForm, setSettingsForm] = useState({ name: '', kind: 'team', category: 'Engineering', description: '', auto_dispatch: true, agent_ids: [] as string[], add_files: '' });
  const [settingsBusy, setSettingsBusy] = useState(false);
  const [reviewFor, setReviewFor] = useState<Message | null>(null);
  const [reviewerId, setReviewerId] = useState('');
  const [reviewNote, setReviewNote] = useState('');
  const [reviewBusy, setReviewBusy] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);

  const selectedRoom = rooms.find((room) => room.id === selectedRoomId) || null;
  const rootAgents = agents.filter((agent) => !agent.parent_agent_id);
  const workingAgents = (selectedRoom?.agents || []).filter((agent) => agent.status === 'working');

  const loadRooms = async () => {
    if (!selectedProjectId) {
      setRooms([]);
      return;
    }
    setRoomsLoading(true);
    try {
      const list = await get<Room[]>(`/api/projects/${selectedProjectId}/rooms`);
      setRooms(list);
      setSelectedRoomId((current) => {
        if (current && list.some((room) => room.id === current)) return current;
        if (pendingRoomId && list.some((room) => room.id === pendingRoomId)) return pendingRoomId;
        return list[0]?.id || '';
      });
    } catch (err) {
      setError(formatError(err));
    } finally {
      setRoomsLoading(false);
    }
  };

  const loadMessages = async (roomId: string) => {
    if (!roomId) {
      setMessages([]);
      return;
    }
    try {
      const list = await get<Message[]>(`/api/rooms/${roomId}/messages?limit=300`);
      setMessages(list);
    } catch (err) {
      setError(formatError(err));
    }
  };

  const refreshRoom = async (roomId: string) => {
    try {
      const room = await get<Room>(`/api/rooms/${roomId}`);
      setRooms((items) => items.map((item) => (item.id === roomId ? room : item)));
    } catch {
      // ignore a transient refresh failure
    }
  };

  useEffect(() => {
    setSelectedRoomId('');
    setMessages([]);
    setError('');
    void loadRooms();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedProjectId]);

  useEffect(() => {
    if (pendingRoomId && rooms.some((room) => room.id === pendingRoomId)) {
      setSelectedRoomId(pendingRoomId);
      clearPendingRoom();
    }
  }, [pendingRoomId, rooms, clearPendingRoom]);

  useEffect(() => {
    if (!selectedRoomId) return;
    setMessagesLoading(true);
    setRecipientId('all');
    void loadMessages(selectedRoomId).finally(() => setMessagesLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedRoomId]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages.length, workingAgents.length]);

  // Fallback refresh if the WebSocket event is delayed, and stop awaiting when agents are idle.
  useEffect(() => {
    if (awaitingSince === null || !selectedRoomId) return;
    const timer = window.setInterval(() => {
      void loadMessages(selectedRoomId);
      void refreshRoom(selectedRoomId);
      void refreshAgents();
      if (Date.now() - awaitingSince > 35000) setAwaitingSince(null);
    }, 2200);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [awaitingSince, selectedRoomId]);

  useEffect(() => {
    if (awaitingSince === null) return;
    if (messages.length && messages[messages.length - 1].sender_type === 'agent' && workingAgents.length === 0) {
      const timer = window.setTimeout(() => setAwaitingSince(null), 1600);
      return () => window.clearTimeout(timer);
    }
  }, [messages, workingAgents.length, awaitingSince]);

  useStudioEvent((event) => {
    if (event.type === 'message.created' && event.payload?.room_id === selectedRoomId) {
      void loadMessages(selectedRoomId);
      setRooms((items) => items.map((room) => room.id === selectedRoomId ? { ...room, message_count: (room.message_count || 0) + 1, last_message_at: event.payload.created_at } : room));
    }
    if (event.type === 'agents.changed' && selectedRoomId) {
      void refreshRoom(selectedRoomId);
    }
    if ((event.type === 'rooms.changed' || event.type === 'timeline') && selectedProjectId) {
      if (event.type === 'rooms.changed' || (event.payload?.project_id === selectedProjectId && String(event.payload?.type || '').startsWith('room.'))) {
        void loadRooms();
      }
    }
  });

  const groupedRooms = useMemo(() => {
    const map = new Map<string, Room[]>();
    for (const room of rooms) {
      const key = room.category || 'Uncategorized';
      if (!map.has(key)) map.set(key, []);
      map.get(key)!.push(room);
    }
    return Array.from(map.entries()).sort(([a], [b]) => a.localeCompare(b));
  }, [rooms]);

  const sendMessage = async () => {
    const content = draft.trim();
    if (!content || !selectedRoom || sending) return;
    setSending(true);
    setError('');
    try {
      const message = await post<Message>(`/api/rooms/${selectedRoom.id}/messages`, { content, recipient_id: recipientId, kind: 'message' });
      setMessages((items) => [...items, message]);
      setDraft('');
      setAwaitingSince(Date.now());
      void refreshRoom(selectedRoom.id);
      void refreshAgents();
    } catch (err) {
      setError(formatError(err));
    } finally {
      setSending(false);
    }
  };

  const createRoom = async () => {
    if (!selectedProjectId) return;
    setCreateBusy(true);
    setCreateError('');
    try {
      const files = roomForm.linked_files.split(/[,\n]/).map((item) => item.trim()).filter(Boolean);
      const room = await post<Room>(`/api/projects/${selectedProjectId}/rooms`, {
        name: roomForm.name,
        kind: roomForm.kind,
        category: roomForm.category,
        description: roomForm.description,
        linked_files: files,
        auto_dispatch: roomForm.auto_dispatch,
        agent_ids: roomForm.agent_ids,
      });
      await loadRooms();
      setSelectedRoomId(room.id);
      setNewRoomOpen(false);
      setRoomForm({ name: '', kind: 'team', category: 'Engineering', description: '', linked_files: '', auto_dispatch: true, agent_ids: ['agt_core', 'agt_reviewer', 'agt_scout'] });
      notify(`Room created: ${room.name}`, 'ok');
    } catch (err) {
      setCreateError(formatError(err));
    } finally {
      setCreateBusy(false);
    }
  };

  const openSettings = () => {
    if (!selectedRoom) return;
    setSettingsForm({
      name: selectedRoom.name,
      kind: selectedRoom.kind,
      category: selectedRoom.category,
      description: selectedRoom.description,
      auto_dispatch: selectedRoom.auto_dispatch,
      agent_ids: selectedRoom.agents.map((agent) => agent.id),
      add_files: '',
    });
    setSettingsOpen(true);
  };

  const saveSettings = async () => {
    if (!selectedRoom) return;
    setSettingsBusy(true);
    try {
      await patch<Room>(`/api/rooms/${selectedRoom.id}`, {
        name: settingsForm.name,
        kind: settingsForm.kind,
        category: settingsForm.category,
        description: settingsForm.description,
        auto_dispatch: settingsForm.auto_dispatch,
      });
      await post<Room>(`/api/rooms/${selectedRoom.id}/agents`, { agent_ids: settingsForm.agent_ids });
      const files = settingsForm.add_files.split(/[,\n]/).map((item) => item.trim()).filter(Boolean);
      if (files.length) await post<Room>(`/api/rooms/${selectedRoom.id}/files`, { files });
      await loadRooms();
      await refreshRoom(selectedRoom.id);
      setSettingsOpen(false);
      notify('Room settings saved.', 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setSettingsBusy(false);
    }
  };

  const openReview = (message: Message) => {
    const available = (selectedRoom?.agents || []).filter((agent) => agent.id !== message.sender_id);
    setReviewerId(available[0]?.id || '');
    setReviewNote('');
    setReviewFor(message);
  };

  const submitReview = async () => {
    if (!selectedRoom || !reviewFor || !reviewerId) return;
    setReviewBusy(true);
    try {
      await post(`/api/rooms/${selectedRoom.id}/review`, { message_id: reviewFor.id, reviewer_agent_id: reviewerId, note: reviewNote });
      setReviewFor(null);
      setAwaitingSince(Date.now());
      notify('Review requested from another agent.', 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setReviewBusy(false);
    }
  };

  if (!selectedProject) {
    return (
      <div className="page">
        <PageHeader title="Shared chat" description="Categorized rooms where your agents and you share messages, artifacts, evidence and decisions." />
        <EmptyState icon={<MessagesSquare size={22} />} title="Open a project to start a room" description="Rooms belong to a project workspace. Select or add a project first." />
      </div>
    );
  }

  return (
    <div className="page">
      <PageHeader
        title="Shared chat"
        description="One shared communication bus across agents and models. Messages carry a sender, recipient, kind and optional artifact; agents reply with real evidence, not simulated status."
        actions={
          <Button variant="primary" onClick={() => { setCreateError(''); setNewRoomOpen(true); }}>
            <MessageSquarePlus size={14} /> New room
          </Button>
        }
      />
      {error && <ErrorNotice message={error} onDismiss={() => setError('')} />}

      <div className="chat-layout">
        <aside className="room-list" aria-label="Project rooms">
          <div className="row-between" style={{ padding: '2px 4px 4px' }}>
            <span className="eyebrow">Rooms · {selectedProject.name}</span>
            <Button size="sm" variant="ghost" onClick={() => { setCreateError(''); setNewRoomOpen(true); }} aria-label="New room"><Plus size={14} /></Button>
          </div>
          {roomsLoading && !rooms.length && <Spinner label="Loading rooms" />}
          {!roomsLoading && !rooms.length && (
            <div className="card-sub" style={{ padding: '8px 4px' }}>
              No rooms yet. Create a team room to talk to NeuroForge Core, Reviewer and Scout together.
            </div>
          )}
          {groupedRooms.map(([category, categoryRooms]) => (
            <div key={category}>
              <div className="room-group-title">{category}</div>
              {categoryRooms.map((room) => {
                const staleCount = room.linked_files.filter((file) => file.stale).length;
                return (
                  <button key={room.id} className={`room-item ${room.id === selectedRoomId ? 'active' : ''}`} onClick={() => setSelectedRoomId(room.id)}>
                    <div className="room-item-name">
                      <Hash size={12} />
                      <span className="truncate grow">{room.name}</span>
                      {staleCount > 0 && <AlertTriangle size={12} color="var(--amber)" aria-label="Stale file context" />}
                    </div>
                    <div className="room-item-meta">
                      <span>{room.kind}</span>
                      <span>·</span>
                      <span>{room.agents.length} agent{room.agents.length === 1 ? '' : 's'}</span>
                      <span>·</span>
                      <span>{room.message_count ?? 0}</span>
                      {room.last_message_at && <><span>·</span><span>{formatWhen(room.last_message_at)}</span></>}
                    </div>
                  </button>
                );
              })}
            </div>
          ))}
        </aside>

        <section className="chat-panel" aria-label="Room conversation">
          {!selectedRoom ? (
            <div style={{ padding: 24 }}>
              <EmptyState
                icon={<Users size={22} />}
                title="Create the first room"
                description="A team room lets NeuroForge Core, Reviewer, Scout and any external agents you add work on the same conversation."
                action={<Button variant="accent" onClick={() => setNewRoomOpen(true)}><MessageSquarePlus size={14} /> New team room</Button>}
              />
            </div>
          ) : (
            <>
              <div className="chat-head">
                <div className="row-between" style={{ alignItems: 'flex-start' }}>
                  <div className="grow">
                    <h2 className="chat-head-title">
                      {selectedRoom.name}
                      <Badge tone={selectedRoom.kind === 'team' ? 'accent' : selectedRoom.kind === 'task' ? 'info' : 'neutral'}>{selectedRoom.kind}</Badge>
                      <Badge tone="outline">{selectedRoom.category}</Badge>
                    </h2>
                    <div className="chat-head-sub">
                      {selectedRoom.description && <span>{selectedRoom.description}</span>}
                      {selectedRoom.agents.map((agent) => (
                        <span key={agent.id} className="badge badge-neutral" title={`${agent.role} · ${agent.engine} · ${agent.model}`}>
                          <span className={`status-dot ${agent.status}`} /> {agent.name}
                        </span>
                      ))}
                      {!selectedRoom.agents.length && <span>No agents assigned yet. Use Room settings to add some.</span>}
                      {!selectedRoom.auto_dispatch && <Badge tone="warn">auto-dispatch off</Badge>}
                    </div>
                    {selectedRoom.linked_files.length > 0 && (
                      <div className="row-wrap" style={{ marginTop: 6 }}>
                        {selectedRoom.linked_files.map((file) => (
                          <span className="file-chip" key={file.path} title={file.stale ? 'The file changed after it was linked; context may be stale.' : 'Linked file context is current.'}>
                            <FileCode2 size={11} />
                            {file.path}
                            {file.stale && <Badge tone="warn">stale</Badge>}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                  <Button size="sm" onClick={openSettings}><Settings2 size={13} /> Room settings</Button>
                </div>
              </div>
              {selectedRoom.linked_files.some((file) => file.stale) && (
                <div className="banner banner-warn" style={{ margin: '9px 13px 0' }}>
                  <AlertTriangle size={14} style={{ flexShrink: 0, marginTop: 1 }} />
                  <span>One or more linked files changed after they were attached. The room context may be stale; re-link files in Room settings or start a fresh task room.</span>
                </div>
              )}

              <div className="chat-messages" aria-live="polite">
                {messagesLoading && !messages.length && <Spinner label="Loading conversation" />}
                {!messagesLoading && !messages.length && (
                  <EmptyState
                    icon={<Users size={20} />}
                    title="Start the conversation"
                    description={
                      selectedRoom.agents.length
                        ? 'Send a message to the room. Each active agent uses its own real engine: built-in NeuroForge roles run plan, security or architecture analysis; HTTP/CLI agents use their configured provider.'
                        : 'Assign at least one agent in Room settings, then send a message.'
                    }
                  />
                )}
                {messages.map((message) => {
                  const artifact = message.artifact || {};
                  const otherAgents = selectedRoom.agents.filter((agent) => agent.id !== message.sender_id);
                  return (
                    <div className={`msg ${message.sender_type === 'user' ? 'user' : 'agent'}`} key={message.id}>
                      <div className={`msg-avatar ${message.sender_type === 'user' ? 'user' : 'agent'}`}>{initials(message.sender_name)}</div>
                      <div className="msg-body">
                        <div className="msg-meta">
                          <span className="msg-sender">{message.sender_name}</span>
                          <Badge tone="outline">{message.kind}</Badge>
                          <span>→ {message.recipient_id === 'all' ? 'room' : message.recipient_id === 'agt_core' ? 'NeuroForge Core' : message.recipient_id === 'agt_reviewer' ? 'NeuroForge Reviewer' : message.recipient_id === 'agt_scout' ? 'NeuroForge Scout' : 'agent'}</span>
                          <span title={message.created_at}>{formatWhen(message.created_at)}</span>
                          {artifact.action && (
                            <Badge tone={artifact.ok ? 'ok' : 'danger'}>
                              {artifact.action} · {artifact.ok ? 'ok' : 'failed'}
                            </Badge>
                          )}
                        </div>
                        <MarkdownView text={message.content} />
                        <div className="msg-actions">
                          {artifact.evidence?.duration_ms !== undefined && (
                            <span className="text-xs text-muted">engine time {Math.round(Number(artifact.evidence.duration_ms) / 100) / 10}s</span>
                          )}
                          {message.sender_type === 'agent' && otherAgents.length > 0 && (
                            <Button size="sm" variant="ghost" onClick={() => openReview(message)}>
                              <GitPullRequestArrow size={12} /> Request cross-agent review
                            </Button>
                          )}
                          <CopyButton text={message.content} label="Copy" />
                        </div>
                      </div>
                    </div>
                  );
                })}
                <div ref={endRef} />
              </div>

              <div className="chat-composer">
                {workingAgents.length > 0 && (
                  <div className="typing-line">
                    <span className="status-dot working" /> {workingAgents.map((agent) => agent.name).join(', ')} working with their real engine...
                  </div>
                )}
                <div className="row-wrap" style={{ marginBottom: 7 }}>
                  <label className="text-xs text-muted" htmlFor="chat-recipient">Send to</label>
                  <select id="chat-recipient" className="select" style={{ width: 'auto', maxWidth: 240 }} value={recipientId} onChange={(event) => setRecipientId(event.target.value)}>
                    <option value="all">All active agents in room</option>
                    {selectedRoom.agents.map((agent) => (
                      <option key={agent.id} value={agent.id}>{agent.name} ({agent.role})</option>
                    ))}
                  </select>
                  <span className="text-xs text-muted">
                    {selectedRoom.agents.length > 0 ? 'Every reply is stored in the session event log.' : 'Assign agents in Room settings to get replies.'}
                  </span>
                </div>
                <textarea
                  className="textarea"
                  value={draft}
                  onChange={(event) => setDraft(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
                      event.preventDefault();
                      void sendMessage();
                    }
                  }}
                  placeholder="Write a message for the room... Try: Plan a safe fix for the calculation bug.  (Ctrl+Enter to send)"
                  aria-label="Message"
                />
                <div className="row-between" style={{ marginTop: 7 }}>
                  <span className="text-xs text-muted">
                    <Paperclip size={11} style={{ display: 'inline', marginRight: 3 }} />
                    Messages carry sender, recipient, kind and artifact metadata on the shared bus.
                  </span>
                  <Button variant="accent" onClick={() => void sendMessage()} loading={sending} disabled={!draft.trim() || !selectedRoom.agents.length}>
                    <Send size={14} /> Send
                  </Button>
                </div>
              </div>
            </>
          )}
        </section>
      </div>

      <Modal
        open={newRoomOpen}
        onClose={() => !createBusy && setNewRoomOpen(false)}
        title="Create a room"
        wide
        footer={
          <>
            <Button onClick={() => setNewRoomOpen(false)} disabled={createBusy}>Cancel</Button>
            <Button variant="accent" onClick={() => void createRoom()} loading={createBusy} disabled={!roomForm.name.trim()}>Create room</Button>
          </>
        }
      >
        <ErrorNotice message={createError} onDismiss={() => setCreateError('')} />
        <div className="form-row">
          <Field label="Room name">
            <input className="input" value={roomForm.name} onChange={(event) => setRoomForm({ ...roomForm, name: event.target.value })} placeholder="Payments & transactions" autoFocus />
          </Field>
          <Field label="Category" hint="Rooms are grouped under their category in the sidebar.">
            <input className="input" list="room-categories" value={roomForm.category} onChange={(event) => setRoomForm({ ...roomForm, category: event.target.value })} />
            <datalist id="room-categories">{CATEGORY_SUGGESTIONS.map((item) => <option key={item} value={item} />)}</datalist>
          </Field>
        </div>
        <div className="form-row">
          <Field label="Room type" hint="Personal: you and one agent. Team: several agents collaborate. Task: focused mission.">
            <select className="select" value={roomForm.kind} onChange={(event) => setRoomForm({ ...roomForm, kind: event.target.value })}>
              <option value="team">Team room</option>
              <option value="personal">Personal room</option>
              <option value="task">Task room</option>
            </select>
          </Field>
          <Field label="Links / files (optional)" hint="Comma or newline separated paths relative to the project root. Context becomes stale when a file changes.">
            <input className="input" value={roomForm.linked_files} onChange={(event) => setRoomForm({ ...roomForm, linked_files: event.target.value })} placeholder="src/payments/views.py, README.md" />
          </Field>
        </div>
        <Field label="Description (optional)">
          <input className="input" value={roomForm.description} onChange={(event) => setRoomForm({ ...roomForm, description: event.target.value })} placeholder="What is this room for?" />
        </Field>
        <Field label="Agents in this room">
          <div className="grid-2">
            {rootAgents.map((agent) => (
              <label className="checkbox-row" key={agent.id}>
                <input
                  type="checkbox"
                  checked={roomForm.agent_ids.includes(agent.id)}
                  onChange={(event) => {
                    const next = event.target.checked ? [...roomForm.agent_ids, agent.id] : roomForm.agent_ids.filter((id) => id !== agent.id);
                    setRoomForm({ ...roomForm, agent_ids: next });
                  }}
                />
                <span><strong>{agent.name}</strong> <span className="text-muted">· {agent.role} · {agent.engine}</span></span>
              </label>
            ))}
          </div>
        </Field>
        <label className="checkbox-row">
          <input type="checkbox" checked={roomForm.auto_dispatch} onChange={(event) => setRoomForm({ ...roomForm, auto_dispatch: event.target.checked })} />
          Auto-dispatch new messages to active room agents
        </label>
      </Modal>

      <Modal
        open={settingsOpen}
        onClose={() => !settingsBusy && setSettingsOpen(false)}
        title={selectedRoom ? `Room settings · ${selectedRoom.name}` : 'Room settings'}
        wide
        footer={
          <>
            <Button onClick={() => setSettingsOpen(false)} disabled={settingsBusy}>Cancel</Button>
            <Button variant="accent" onClick={() => void saveSettings()} loading={settingsBusy}>Save room</Button>
          </>
        }
      >
        <div className="form-row">
          <Field label="Name"><input className="input" value={settingsForm.name} onChange={(event) => setSettingsForm({ ...settingsForm, name: event.target.value })} /></Field>
          <Field label="Category"><input className="input" list="room-categories-settings" value={settingsForm.category} onChange={(event) => setSettingsForm({ ...settingsForm, category: event.target.value })} /><datalist id="room-categories-settings">{CATEGORY_SUGGESTIONS.map((item) => <option key={item} value={item} />)}</datalist></Field>
        </div>
        <div className="form-row">
          <Field label="Room type">
            <select className="select" value={settingsForm.kind} onChange={(event) => setSettingsForm({ ...settingsForm, kind: event.target.value })}>
              <option value="team">Team room</option>
              <option value="personal">Personal room</option>
              <option value="task">Task room</option>
            </select>
          </Field>
          <Field label="Description"><input className="input" value={settingsForm.description} onChange={(event) => setSettingsForm({ ...settingsForm, description: event.target.value })} /></Field>
        </div>
        <Field label="Agents in this room">
          <div className="grid-2">
            {rootAgents.map((agent) => (
              <label className="checkbox-row" key={agent.id}>
                <input
                  type="checkbox"
                  checked={settingsForm.agent_ids.includes(agent.id)}
                  onChange={(event) => {
                    const next = event.target.checked ? [...settingsForm.agent_ids, agent.id] : settingsForm.agent_ids.filter((id) => id !== agent.id);
                    setSettingsForm({ ...settingsForm, agent_ids: next });
                  }}
                />
                <span><strong>{agent.name}</strong> <span className="text-muted">· {agent.role}</span></span>
              </label>
            ))}
          </div>
        </Field>
        <Field label="Add linked files" hint="Comma or newline separated paths relative to the project root. Existing links stay attached.">
          <input className="input" value={settingsForm.add_files} onChange={(event) => setSettingsForm({ ...settingsForm, add_files: event.target.value })} placeholder="src/app.py, tests/test_app.py" />
        </Field>
        <label className="checkbox-row">
          <input type="checkbox" checked={settingsForm.auto_dispatch} onChange={(event) => setSettingsForm({ ...settingsForm, auto_dispatch: event.target.checked })} />
          Auto-dispatch new messages to active room agents
        </label>
      </Modal>

      <Modal
        open={Boolean(reviewFor)}
        onClose={() => !reviewBusy && setReviewFor(null)}
        title="Request cross-agent review"
        footer={
          <>
            <Button onClick={() => setReviewFor(null)} disabled={reviewBusy}>Cancel</Button>
            <Button variant="accent" onClick={() => void submitReview()} loading={reviewBusy} disabled={!reviewerId}>Request review</Button>
          </>
        }
      >
        <p className="text-sm" style={{ marginTop: 0 }}>
          Ask another agent in this room to independently review <strong>{reviewFor?.sender_name}</strong>&apos;s {reviewFor?.kind}. The review request and reply are kept on the shared communication bus with their evidence.
        </p>
        <Field label="Reviewer agent">
          <select className="select" value={reviewerId} onChange={(event) => setReviewerId(event.target.value)}>
            {(selectedRoom?.agents || []).filter((agent) => agent.id !== reviewFor?.sender_id).map((agent) => (
              <option key={agent.id} value={agent.id}>{agent.name} ({agent.role})</option>
            ))}
          </select>
        </Field>
        <Field label="Review focus (optional)">
          <textarea className="textarea" value={reviewNote} onChange={(event) => setReviewNote(event.target.value)} placeholder="Check security evidence and call out missing tests." />
        </Field>
      </Modal>
    </div>
  );
}
