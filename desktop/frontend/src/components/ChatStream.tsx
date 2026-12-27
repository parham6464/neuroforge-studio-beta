import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, Bot, Brain, Check, Copy, History, Loader2, RefreshCw, Sparkles, Square, Volume2 } from 'lucide-react';
import { get } from '../lib/api';
import { formatWhen } from '../lib/format';
import type { Agent, Interaction, Message, Run } from '../lib/types';
import { useStudioEvent } from '../state/StudioContext';
import { AgentAvatar } from './AgentAvatar';
import { AttachmentList } from './Attachments';
import { InteractionCard } from './InteractionCard';
import { MarkdownView } from './MarkdownView';
import { MemoryViewer } from './MemoryViewer';
import { RunPlanCard } from './RunPlanCard';
import { TaskPanel } from './TaskPanel';

const AVATAR_TONES = ['blue', 'violet', 'teal', 'amber', 'rose', 'cyan', 'slate'];

function toneFor(name: string): string {
  let hash = 0;
  for (let i = 0; i < name.length; i += 1) hash = (hash * 31 + name.charCodeAt(i)) >>> 0;
  return AVATAR_TONES[hash % AVATAR_TONES.length];
}

function agentLabel(agents: Agent[], id?: string | null): string {
  if (!id || id === 'all') return '';
  return agents.find((agent) => agent.id === id)?.name || id;
}

export function ThinkingIndicator({ label, run, dark = false }: { label: string; run?: Run | null; dark?: boolean }) {
  const [expanded, setExpanded] = useState(false);
  const tasks = run?.tasks || [];
  const activeTask = tasks.find((task) => task.status === 'in_progress') || tasks.find((task) => task.status === 'todo') || null;
  return (
    <div className={`nf-thinking ${dark ? 'dark' : ''}`}>
      <button type="button" className="nf-thinking-pill" onClick={() => setExpanded((value) => !value)} aria-expanded={expanded} aria-label="Show what the agent is doing">
        <span className="nf-thinking-spark"><Sparkles size={14} /></span>
        <span className="nf-shimmer-text">{label}</span>
        {run && <span className="nf-thinking-pct">{run.progress}%</span>}
        <span className="nf-thinking-lines" aria-hidden="true"><i /><i /><i /></span>
      </button>
      <div className="nf-thinking-bar" aria-hidden="true"><span /></div>
      {activeTask && (
        <div className="nf-thinking-now" aria-live="polite">
          <Loader2 size={13} className="spin" aria-hidden="true" />
          <span className="nf-thinking-now-title">{activeTask.title}</span>
          {activeTask.detail && <span className="nf-thinking-now-detail">{activeTask.detail}</span>}
        </div>
      )}
      {expanded && (
        <div className="nf-thinking-panel">
          {run ? <TaskPanel run={run} dense dark={dark} title="What is happening now" /> : <div className="nf-tasks-empty dark">Waiting for the first status update…</div>}
        </div>
      )}
    </div>
  );
}

export function TeamActivityCard({ run, dark = false }: { run: Run; dark?: boolean }) {
  const team = (run.meta || {}).team_orchestration;
  const assignments: any[] = Array.isArray(team?.assignments) ? team.assignments : [];
  if (!team || assignments.length === 0) return null;
  const done = assignments.filter((item) => item.status === 'done').length;
  const failed = assignments.filter((item) => item.status === 'failed').length;
  const cancelled = assignments.filter((item) => ['cancelled', 'stopped'].includes(String(item.status || item.task_status || ''))).length;
  const activeCount = Math.max(0, assignments.length - done - failed - cancelled);
  const runActive = ['running', 'waiting_input', 'queued'].includes(String(run.status || ''));
  const running = runActive && cancelled < assignments.length;
  const headline = running
    ? `تیم در حال کار موازی است — ${activeCount || assignments.length} ایجنت فعال`
    : cancelled === assignments.length
      ? 'اجرای تیم متوقف شد'
      : failed
        ? `اجرای تیم تمام شد — ${failed} بخش ناموفق`
        : 'اجرای تیم کامل شد';
  return (
    <div className={`nf-team-card ${dark ? 'dark' : ''} ${running ? 'running' : 'finished'}`} data-testid="team-activity-card" data-team-status={running ? 'running' : 'finished'}>
      <div className="nf-team-card-head">
        <span className="nf-team-card-icon" aria-hidden="true">👥</span>
        <strong className="grow">{headline}</strong>
        <span className="nf-team-card-count">{done}/{assignments.length} تمام شد</span>
      </div>
      <div className="nf-team-card-rows" role="list" aria-label="Team members and live tasks">
        {assignments.map((item) => {
          const st = String(item.status || item.task_status || 'in_progress');
          return (
            <div className={`nf-team-card-row status-${st}`} key={item.agent_id || item.agent_name} role="listitem" data-agent-id={item.agent_id || ''}>
              <span className={`nf-team-card-dot ${st}`} aria-hidden="true" />
              <strong>{item.agent_name}</strong>
              <small className="nf-team-card-role">{item.role || ''}</small>
              <span className="grow nf-team-card-task">{item.task || ''}</span>
              <span className={`nf-team-card-state ${st}`}>{st === 'done' ? 'تمام شد' : st === 'failed' ? 'ناموفق' : ['cancelled', 'stopped'].includes(st) ? 'متوقف شد' : 'در حال کار…'}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function ChatStream({
  messages,
  agents,
  runs = [],
  roomId,
  speakingId = null,
  onSpeak,
  onStopSpeak,
  dark = false,
  busy = false,
  busyLabel = 'Thinking…',
  compact = false,
  onAgentContextMenu,
  hasMoreMessages = false,
  loadingOlder = false,
  onLoadOlder,
}: {
  messages: Message[];
  agents: Agent[];
  runs?: Run[];
  roomId?: string;
  speakingId?: string | null;
  onSpeak?: (message: Message) => void;
  onStopSpeak?: () => void;
  dark?: boolean;
  busy?: boolean;
  busyLabel?: string;
  compact?: boolean;
  onAgentContextMenu?: (agentId: string, x: number, y: number) => void;
  hasMoreMessages?: boolean;
  loadingOlder?: boolean;
  onLoadOlder?: () => void;
}) {
  const scrollerRef = useRef<HTMLDivElement>(null);
  const [interactions, setInteractions] = useState<Record<string, Interaction>>({});
  const [copiedId, setCopiedId] = useState('');
  const [memoryOpen, setMemoryOpen] = useState(false);
  const pendingScrollRef = useRef<{ height: number; top: number } | null>(null);
  const programmaticScrollRef = useRef(false);
  const lastRoomRef = useRef<string>('');
  const prevCountRef = useRef(0);
  const prevFirstRef = useRef('');
  const prevInteractionsRef = useRef(0);
  const messageSignature = useMemo(() => messages.map((item) => item.id).join('|'), [messages]);
  const activeRun = useMemo(() => runs.find((run) => run.status === 'running' || run.status === 'waiting_input') || runs[0] || null, [runs]);
  const runsByTrigger = useMemo(() => {
    const map = new Map<string, Run>();
    for (const run of runs) {
      if (!run.trigger_message_id) continue;
      const existing = map.get(run.trigger_message_id);
      if (!existing || String(run.created_at || '') > String(existing.created_at || '')) {
        map.set(run.trigger_message_id, run);
      }
    }
    return map;
  }, [runs]);

  useEffect(() => {
    if (!roomId) {
      setInteractions({});
      return;
    }
    let cancelled = false;
    get<Interaction[]>(`/api/interactions?room_id=${encodeURIComponent(roomId)}&limit=80`)
      .then((list) => {
        if (cancelled) return;
        const next: Record<string, Interaction> = {};
        for (const item of list) next[item.id] = item;
        setInteractions(next);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [roomId, messageSignature]);

  useStudioEvent((event) => {
    if (!['interaction.created', 'interaction.updated'].includes(event.type) || !roomId) return;
    const updated = event.payload?.interaction as Interaction | undefined;
    if (!updated || updated.room_id !== roomId) return;
    setInteractions((current) => ({ ...current, [updated.id]: updated }));
    if (updated.status !== 'waiting') {
      get<Interaction[]>(`/api/interactions?room_id=${encodeURIComponent(roomId)}&limit=80`).then((list) => {
        const next: Record<string, Interaction> = {};
        for (const item of list) next[item.id] = item;
        setInteractions(next);
      }).catch(() => undefined);
    }
  });

  // Programmatic scrolls must jump straight to their target and must never be mistaken for the user
  // scrolling to the top (which would auto-load older messages and pull the view back up).
  const scrollToPosition = (node: HTMLDivElement, top: number) => {
    programmaticScrollRef.current = true;
    node.scrollTop = top;
    window.requestAnimationFrame(() => {
      programmaticScrollRef.current = false;
    });
  };

  useLayoutEffect(() => {
    const node = scrollerRef.current;
    if (!node) return;
    const currentRoom = roomId || '';
    const firstId = messages[0]?.id || '';
    const count = messages.length;
    const previousCount = prevCountRef.current;
    const previousFirst = prevFirstRef.current;
    const interactionCount = Object.keys(interactions).length;
    if (lastRoomRef.current !== currentRoom) {
      lastRoomRef.current = currentRoom;
      pendingScrollRef.current = null;
      scrollToPosition(node, node.scrollHeight);
    } else if (pendingScrollRef.current && count > previousCount && firstId !== previousFirst) {
      scrollToPosition(node, node.scrollHeight - pendingScrollRef.current.height + pendingScrollRef.current.top);
      pendingScrollRef.current = null;
    } else if (count !== previousCount || busy || interactionCount !== prevInteractionsRef.current) {
      const nearBottom = node.scrollHeight - node.scrollTop - node.clientHeight < 220;
      if (nearBottom || count > previousCount) scrollToPosition(node, node.scrollHeight);
    }
    prevCountRef.current = count;
    prevFirstRef.current = firstId;
    prevInteractionsRef.current = interactionCount;
  }, [messages, busy, interactions, roomId]);

  const handleScroll = () => {
    const node = scrollerRef.current;
    if (!node || programmaticScrollRef.current || !hasMoreMessages || loadingOlder || !onLoadOlder) return;
    if (node.scrollTop <= 110) {
      pendingScrollRef.current = { height: node.scrollHeight, top: node.scrollTop };
      onLoadOlder();
    }
  };

  const copyMessage = async (message: Message) => {
    try {
      await navigator.clipboard.writeText(String(message.content || ''));
      setCopiedId(message.id);
      window.setTimeout(() => setCopiedId((current) => (current === message.id ? '' : current)), 1800);
    } catch {
      /* clipboard may be unavailable in some browsers */
    }
  };

  const renderedInteractions = new Set<string>();

  return (
    <div ref={scrollerRef} onScroll={handleScroll} className={`nf-chatstream ${dark ? 'dark' : ''} ${compact ? 'compact' : ''}`} role="log" aria-live="polite" aria-label="Conversation">
      {(hasMoreMessages || loadingOlder) && (
        <div className="nf-history-top">
          <button type="button" className="nf-history-load-btn" onClick={() => { const node = scrollerRef.current; if (node && onLoadOlder && !loadingOlder) { pendingScrollRef.current = { height: node.scrollHeight, top: node.scrollTop }; onLoadOlder(); } }} disabled={loadingOlder}>
            {loadingOlder ? <Loader2 size={13} className="spin" /> : <History size={13} />}
            {loadingOlder ? 'در حال بارگذاری پیام‌های قدیمی‌تر…' : 'بارگذاری پیام‌های قدیمی‌تر'}
          </button>
        </div>
      )}
      {!hasMoreMessages && messages.length > 0 && <div className="nf-history-start">شروع این گفتگو</div>}
      {messages.length === 0 && !busy && (
        <div className="nf-chat-empty">
          <div className="nf-chat-empty-orb"><Bot size={22} /></div>
          <strong>Start the conversation</strong>
          <span>Karen and your agents are ready. Write a message, use @ to mention a teammate, paste an image, or use the microphone.</span>
        </div>
      )}
      {messages.map((message) => {
        const isUser = message.sender_type === 'user';
        const agent = agents.find((item) => item.id === message.sender_id);
        const isKaren = Boolean(agent?.super_agent) || message.sender_id === 'agt_karen';
        const isPeer = message.kind === 'peer_message' || message.kind === 'handoff';
        const artifact = message.artifact || {};
        const evidence = artifact.evidence || {};
        const ok = artifact.ok !== false;
        const memoryActivity = artifact.action === 'memory-saved' ? { label: 'Memory saved', cls: 'memory' }
          : artifact.action === 'memory-searched' ? { label: 'Memory checked', cls: 'memory' }
            : artifact.action === 'memory-failed' ? { label: 'Memory failed', cls: 'memory failed' } : null;
        const activityMeta =
          artifact.action === 'team-dispatch' ? { label: 'تقسیم کار تیمی', cls: 'team' }
            : artifact.action === 'team-worker-start' ? { label: 'شروع کار تیمی', cls: 'worker' }
              : artifact.action === 'team-worker-done' ? { label: 'بخش تیمی تمام شد', cls: 'done' }
                : artifact.action === 'team-worker-failed' ? { label: 'بخش تیمی ناموفق', cls: 'failed' }
                  : artifact.action === 'team-supervision' ? { label: ok ? 'نظارت کارن' : 'هشدار نظارت کارن', cls: ok ? 'team' : 'failed' }
                    : artifact.action === 'subagent-dispatch' ? { label: 'Subagent شروع شد', cls: 'subagent' }
                : artifact.action === 'subagent-result' ? { label: ok ? 'Subagent تمام شد' : 'Subagent ناموفق', cls: ok ? 'done' : 'failed' }
                  : artifact.action === 'side-addition-ack' ? { label: 'افزوده به تسک فعال', cls: 'team' }
                    : memoryActivity;
        const recipient = agentLabel(agents, message.recipient_id);
        const embeddedInteractions: Interaction[] = [];
        const evidenceInteractions = Array.isArray(evidence.interactions) ? evidence.interactions : [];
        for (const stub of evidenceInteractions) {
          const id = stub?.id;
          if (!id || renderedInteractions.has(id)) continue;
          const full = interactions[id];
          if (full) {
            embeddedInteractions.push(full);
            continue;
          }
          if (stub.kind || stub.prompt) {
            embeddedInteractions.push({
              id,
              run_id: null,
              room_id: roomId || null,
              agent_id: message.sender_id || null,
              kind: stub.kind || 'question',
              title: stub.title || 'Question',
              prompt: stub.prompt || '',
              url: stub.url || '',
              options: [],
              action: {},
              status: stub.status || 'waiting',
              response: '',
              created_at: message.created_at,
            });
            renderedInteractions.add(id);
          }
        }
        for (const item of embeddedInteractions) renderedInteractions.add(item.id);
        const speakerActive = speakingId === message.id;
        const isCode = /^```/.test(message.content || '');
        const triggerRun = runsByTrigger.get(message.id);
        return (
          <Fragment key={message.id}>
          <div
            className={`nf-msg-row ${isUser ? 'user' : 'agent'} ${isKaren ? 'karen' : ''} ${isPeer ? 'peer' : ''} ${activityMeta ? 'activity-row' : ''} ${ok ? '' : 'failed'}`}
            data-message-id={message.id}
            data-message-kind={message.kind}
            onContextMenu={!isUser && onAgentContextMenu && message.sender_id ? (event) => { event.preventDefault(); onAgentContextMenu(message.sender_id as string, event.clientX, event.clientY); } : undefined}
            title={!isUser && onAgentContextMenu && message.sender_id ? 'راست‌کلیک: تغییر مدل این ایجنت' : undefined}
          >
            {!isUser && (
              <AgentAvatar
                agent={agent || { name: message.sender_name, super_agent: isKaren }}
                size="md"
                working={agent?.status === 'working'}
              />
            )}
            <div className={`nf-msg ${isUser ? 'user' : 'agent'} ${!isUser && !ok ? 'is-error-reply' : ''}`}>
              {!isUser && (
                <div className="nf-msg-head">
                  <strong>{message.sender_name}</strong>
                  {isKaren && <span className="nf-msg-role super">Super Agent</span>}
                  {agent && !isKaren && <span className="nf-msg-role">{agent.role}</span>}
                  {activityMeta && (memoryActivity ? (
                    <button type="button" className={`nf-msg-activity ${activityMeta.cls} clickable`} onClick={() => setMemoryOpen(true)} title="View memory / مشاهدهٔ حافظه‌ها">
                      <Brain size={11} aria-hidden="true" /> {activityMeta.label}
                    </button>
                  ) : (
                    <span className={`nf-msg-activity ${activityMeta.cls}`}>{activityMeta.label}</span>
                  ))}
                  {recipient && <span className="nf-msg-route">→ {recipient}</span>}
                  {isPeer && <span className={`nf-msg-kind ${message.kind}`}>{message.kind === 'handoff' ? 'handoff' : 'agent chat'}</span>}
                  {message.kind === 'report' && <span className="nf-msg-kind report">گزارش</span>}
                  {!ok && <span className="nf-msg-kind failed">ناموفق</span>}
                  <time className="nf-msg-time">{formatWhen(message.created_at)}</time>
                </div>
              )}
              {!isUser && !ok && (
                <div className="nf-reply-alert" role="status">
                  <AlertTriangle size={13} aria-hidden="true" />
                  <span>این مرحله کامل نشد</span>
                </div>
              )}
              <div className={`nf-msg-body ${isCode ? 'code' : ''} ${!isUser && ok ? 'nf-reply-readable' : ''}`}>
                {isCode ? <pre className="nf-msg-pre mono" dir="ltr">{message.content}</pre> : <MarkdownView text={message.content} />}
              </div>
              <AttachmentList attachments={message.attachments} tone={dark ? 'dark' : 'light'} />
              {!isUser && evidence?.neuroforge_advisory?.ok && (
                <div className="nf-msg-meta">
                  <span className="nf-pill-soft">NeuroForge ✓ {evidence.neuroforge_advisory.mode || 'advisory'}</span>
                  {evidence.attempts > 1 && <span className="nf-pill-soft">تلاش دوباره: {evidence.attempts} بار</span>}
                  {evidence.context_metrics?.tokens_estimate && <span className="nf-pill-soft">≈ {evidence.context_metrics.tokens_estimate} توکن زمینه</span>}
                </div>
              )}
              {!isUser && (
                <div className="nf-msg-actions">
                  {onSpeak && String(message.content || '').trim() && (speakerActive ? (
                    <button type="button" className="nf-msg-action" onClick={onStopSpeak} aria-label="Stop speaking this message"><Square size={12} /> Stop</button>
                  ) : (
                    <button type="button" className="nf-msg-action" onClick={() => onSpeak(message)} aria-label="Read this message aloud"><Volume2 size={12} /> Listen</button>
                  ))}
                  {String(message.content || '').trim() && (
                    <button type="button" className="nf-msg-action" onClick={() => void copyMessage(message)} aria-label={copiedId === message.id ? 'Copied' : 'Copy this message'}>
                      {copiedId === message.id ? <Check size={12} /> : <Copy size={12} />} {copiedId === message.id ? 'کپی شد' : 'کپی'}
                    </button>
                  )}
                </div>
              )}
              {embeddedInteractions.map((item) => (
                <InteractionCard key={item.id} initial={item} dark={dark} />
              ))}
            </div>
            {isUser && <div className="nf-avatar user" aria-hidden="true">You</div>}
          </div>
          {isUser && triggerRun && <><RunPlanCard run={triggerRun} dark={dark} /><TeamActivityCard run={triggerRun} dark={dark} /></>}
          </Fragment>
        );
      })}
      {Object.values(interactions).filter((item) => item.status === 'waiting' && !renderedInteractions.has(item.id)).map((item) => (
        <div className="nf-msg-row agent" key={`waiting-${item.id}`}>
          <div className="nf-avatar tone-amber" aria-hidden="true"><RefreshCw size={14} /></div>
          <div className="nf-msg agent"><InteractionCard initial={item} dark={dark} /></div>
        </div>
      ))}
      {busy && <ThinkingIndicator label={busyLabel} run={activeRun} dark={dark} />}
      {memoryOpen && <MemoryViewer open={memoryOpen} onClose={() => setMemoryOpen(false)} />}
    </div>
  );
}
