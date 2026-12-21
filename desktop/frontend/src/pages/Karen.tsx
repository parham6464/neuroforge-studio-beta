import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Brain, Crown, Maximize2, Mic, MicOff, Minimize2, Radio, Settings2, Square, Volume2, VolumeX, X } from 'lucide-react';
import { formatError, get, post } from '../lib/api';
import type { KarenInfo, Message, Room, Run } from '../lib/types';
import { useStudio, useStudioEvent } from '../state/StudioContext';
import { usePageFullscreen } from '../hooks/usePageFullscreen';
import { AgentContextMenu } from '../components/AgentModelMenu';
import { ChatStream } from '../components/ChatStream';
import { Composer } from '../components/Composer';
import { useVoice } from '../hooks/useVoice';

const KAREN_CHIPS = [
  'وضعیت همه ایجنت‌ها و کارها را بگو',
  'فایل‌های پروژه را نشان بده',
  'پروژه را تحلیل کن',
  'حافظهٔ پروژه را نشان بده',
];

export function KarenPage() {
  const { selectedProjectId, selectedProject, agents, refreshAgents, notify, setPage, connected } = useStudio();
  const fullscreen = usePageFullscreen();
  const [info, setInfo] = useState<KarenInfo | null>(null);
  const [room, setRoom] = useState<Room | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [language, setLanguage] = useState('fa');
  const [autoSpeak, setAutoSpeak] = useState(true);
  const [voiceName, setVoiceName] = useState('fa-IR-DilaraNeural');
  const [speakingId, setSpeakingId] = useState<string | null>(null);
  const [agentMenu, setAgentMenu] = useState<{ agentId: string; x: number; y: number } | null>(null);
  const [pageHidden, setPageHidden] = useState(false);
  const spokenRef = useRef<Set<string>>(new Set());
  const queueRef = useRef<Array<{ id: string; text: string }>>([]);
  const queueRunningRef = useRef(false);
  const refreshTimerRef = useRef<number | undefined>(undefined);
  const handledKarenAutoRef = useRef(0);
  const loadedRoomRef = useRef('');
  const roomRef = useRef<Room | null>(null);
  roomRef.current = room;

  const voice = useVoice({ language, voice: voiceName, hints: selectedProject?.name || '' });

  const refreshInfo = useCallback(async () => {
    try {
      setInfo(await get<KarenInfo>('/api/karen'));
    } catch {
      /* ignore */
    }
  }, []);

  const ensureRoom = useCallback(async (): Promise<Room | null> => {
    try {
      const created = await post<Room>('/api/agents/agt_karen/room', { project_id: selectedProjectId || undefined });
      setRoom(created);
      roomRef.current = created;
      return created;
    } catch (err) {
      notify(formatError(err), 'error');
      return null;
    }
  }, [notify, selectedProjectId]);

  const loadMessages = useCallback(async (roomId: string, announceNew = false) => {
    try {
      const list = await get<Message[]>(`/api/rooms/${roomId}/messages?limit=300`);
      if (roomRef.current?.id !== roomId) return;
      const canAnnounce = announceNew && loadedRoomRef.current === roomId;
      if (!canAnnounce) {
        for (const item of list) {
          if (item.sender_type === 'agent') spokenRef.current.add(item.id);
        }
      }
      loadedRoomRef.current = roomId;
      setMessages(list);
    } catch {
      /* ignore */
    }
  }, []);

  const loadRuns = useCallback(async (roomId: string) => {
    try {
      setRuns(await get<Run[]>(`/api/runs?room_id=${encodeURIComponent(roomId)}&limit=12`));
    } catch {
      /* ignore */
    }
  }, []);

  useEffect(() => {
    void refreshInfo();
    const onVisibility = () => setPageHidden(document.hidden);
    document.addEventListener('visibilitychange', onVisibility);
    return () => document.removeEventListener('visibilitychange', onVisibility);
  }, [refreshInfo]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const current = await ensureRoom();
      if (!cancelled && current) {
        spokenRef.current = new Set();
        loadedRoomRef.current = '';
        await Promise.all([loadMessages(current.id, false), loadRuns(current.id)]);
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const scheduleRefresh = useCallback(() => {
    const roomId = roomRef.current?.id;
    if (!roomId) return;
    if (refreshTimerRef.current) window.clearTimeout(refreshTimerRef.current);
    refreshTimerRef.current = window.setTimeout(() => {
      if (roomRef.current?.id) {
        void loadMessages(roomRef.current.id, true);
        void loadRuns(roomRef.current.id);
      }
      void refreshInfo();
      void refreshAgents();
    }, 140);
  }, [loadMessages, loadRuns, refreshAgents, refreshInfo]);

  useStudioEvent((event) => {
    if (['message.created', 'agent.reply', 'run.updated', 'agent.retry', 'interaction.created', 'interaction.updated', 'agents.changed'].includes(event.type)) {
      const payload = event.payload || {};
      const roomId = payload.message?.room_id || payload.run?.room_id || payload.room_id || payload.agent?.id;
      if (event.type === 'agents.changed' && payload.agent?.id !== 'agt_karen' && !roomRef.current) return;
      if (roomId && roomRef.current && roomId !== roomRef.current.id && event.type !== 'agents.changed') return;
      scheduleRefresh();
    }
  });

  const roomRuns = useMemo(() => runs.filter((run) => run.room_id === room?.id), [runs, room?.id]);
  const activeRun = useMemo(() => roomRuns.find((run) => run.status === 'running' || run.status === 'waiting_input') || roomRuns[0] || null, [roomRuns]);
  const busy = Boolean(activeRun && activeRun.status === 'running' && Date.now() - new Date(activeRun.updated_at || activeRun.created_at).getTime() < 15 * 60 * 1000);
  const hudState = voice.recording ? 'listening' : voice.transcribing ? 'processing' : busy ? 'thinking' : voice.speaking ? 'speaking' : 'idle';
  const stopActiveRun = async () => {
    if (!activeRun || activeRun.status !== 'running') return;
    try {
      await post(`/api/runs/${activeRun.id}/cancel`, {});
      notify('کار در حال اجرا متوقف شد', 'ok');
      scheduleRefresh();
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };
  const stateLabel: Record<string, string> = {
    listening: 'در حال شنیدن…',
    processing: 'در حال تبدیل گفتار…',
    thinking: 'در حال فکر کردن…',
    speaking: 'در حال صحبت…',
    idle: 'آماده‌ام',
  };

  const toggleAutoSpeak = (value: boolean) => {
    setAutoSpeak(value);
    if (!value) voice.stopSpeaking();
  };

  const queueSpeech = useCallback((items: Array<{ id: string; text: string }>) => {
    if (!items.length || !autoSpeak) return;
    queueRef.current.push(...items);
    if (queueRunningRef.current) return;
    queueRunningRef.current = true;
    (async () => {
      while (queueRef.current.length) {
        const next = queueRef.current.shift();
        if (!next) break;
        const detected = /[\u0600-\u06FF]/.test(next.text) ? 'fa' : 'en';
        setSpeakingId(next.id);
        await voice.speak(next.text, { language: detected, voice: detected === 'fa' ? voiceName : 'en-US-AriaNeural', concise: true });
        setSpeakingId((current) => (current === next.id ? null : current));
      }
      queueRunningRef.current = false;
    })().catch(() => {
      queueRunningRef.current = false;
    });
  }, [autoSpeak, voice, voiceName]);

  useEffect(() => {
    if (!room) return;
    const fresh = messages.filter((message) => message.sender_type === 'agent' && !spokenRef.current.has(message.id));
    if (!fresh.length) return;
    for (const message of fresh) spokenRef.current.add(message.id);
    if (!autoSpeak) return;
    const speakable = fresh.filter((message) => (message.kind || 'message') === 'message' && (message.artifact?.ok) !== false && message.sender_id === 'agt_karen' && String(message.content || '').trim());
    if (speakable.length) {
      const main = speakable[speakable.length - 1];
      queueSpeech([{ id: main.id, text: main.content }]);
    }
  }, [messages, room, autoSpeak, queueSpeech]);

  const sendText = async (content: string) => {
    const text = content.trim();
    if (!text) return;
    let current = roomRef.current;
    if (!current) current = await ensureRoom();
    if (!current) return;
    try {
      await post(`/api/rooms/${current.id}/messages`, { content: text, recipient_id: 'agt_karen' });
      scheduleRefresh();
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  useEffect(() => {
    const event = voice.autoComplete;
    if (!event || event.owner !== 'karen' || event.id === handledKarenAutoRef.current) return;
    handledKarenAutoRef.current = event.id;
    void sendText(event.text);
    voice.clearAutoComplete();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [voice.autoComplete]);

  const centerMic = async () => {
    if (voice.recording) {
      const transcript = await voice.stopRecording();
      if (transcript) await sendText(transcript);
      return;
    }
    if (voice.speaking) voice.stopSpeaking();
    await voice.startRecording('karen');
  };

  const handleSpeak = async (message: Message) => {
    if (speakingId === message.id && voice.speaking) {
      voice.stopSpeaking();
      setSpeakingId(null);
      return;
    }
    queueRef.current = [];
    const detected = /[\u0600-\u06FF]/.test(message.content || '') ? 'fa' : 'en';
    setSpeakingId(message.id);
    await voice.speak(message.content, { language: detected, voice: detected === 'fa' ? voiceName : 'en-US-AriaNeural', concise: true });
    setSpeakingId((current) => (current === message.id ? null : current));
  };

  const brainReady = Boolean(info?.brain?.ready);
  const brainText = brainReady ? `${info?.brain.provider_name} · ${info?.brain.model}` : 'No model connected yet';

  return (
    <div className={`karen-page state-${hudState} ${pageHidden ? 'paused' : ''} ${fullscreen.fullscreen ? 'nf-page-fullscreen' : ''}`}>
      <div className="karen-grid-bg" aria-hidden="true" />
      <header className="karen-topbar" onContextMenu={(event) => { event.preventDefault(); setAgentMenu({ agentId: 'agt_karen', x: event.clientX, y: event.clientY }); }} title="راست‌کلیک: تغییر مدل کارن">
        <div className="karen-brand">
          <span className="karen-brand-mark"><Crown size={15} /></span>
          <div>
            <strong>KAREN</strong>
            <small>SUPER AGENT · CHIEF OF STAFF · NEUROFORGE ALWAYS ON · FAITH · LOVE · RIGOR</small>
          </div>
        </div>
        <div className="karen-topbar-right">
          <span className={`karen-live ${connected ? '' : 'off'}`}><i /> {connected ? 'LOCAL RUNTIME LIVE' : 'RECONNECTING'}</span>
          <button type="button" className="karen-brain-chip" onClick={() => setPage('hub')} title="Change Karen's model in AI Hub">
            <Brain size={13} /> {brainText} <Settings2 size={12} />
          </button>
          <button type="button" className="karen-fullscreen-btn" onClick={fullscreen.toggle} aria-label={fullscreen.fullscreen ? 'Exit fullscreen' : 'Enter fullscreen'} title={fullscreen.fullscreen ? 'خروج از تمام‌صفحه (Esc)' : 'تمام‌صفحه'}>
            {fullscreen.fullscreen ? <Minimize2 size={14} /> : <Maximize2 size={14} />} {fullscreen.fullscreen ? 'خروج' : 'تمام‌صفحه'}
          </button>
        </div>
      </header>

      <div className="karen-layout">
        <section className="karen-stage" aria-label="Karen voice interface">
          <div className="karen-stage-head">
            <span className="karen-label">NEURAL CORE</span>
            <span className={`karen-state-pill state-${hudState}`}><i /> {stateLabel[hudState]}</span>
          </div>
          <div className="karen-core-wrap" onContextMenu={(event) => { event.preventDefault(); setAgentMenu({ agentId: 'agt_karen', x: event.clientX, y: event.clientY }); }} title="راست‌کلیک: تغییر مدل کارن">
          <div className={`karen-core state-${hudState}`} aria-hidden={hudState === 'idle'}>
            <svg className="karen-rings" viewBox="0 0 420 420" role="presentation">
              <defs>
                <linearGradient id="karen-cyan" x1="0" y1="0" x2="1" y2="1">
                  <stop offset="0" stopColor="#4be8ff" />
                  <stop offset="0.5" stopColor="#35b7ff" />
                  <stop offset="1" stopColor="#7b6cff" />
                </linearGradient>
                <radialGradient id="karen-core-grad" cx="50%" cy="42%" r="65%">
                  <stop offset="0" stopColor="#d8fbff" />
                  <stop offset="0.35" stopColor="#57d8ff" />
                  <stop offset="0.72" stopColor="#3756ff" />
                  <stop offset="1" stopColor="#151c66" />
                </radialGradient>
              </defs>
              <g className="ring ring-outer">
                <circle cx="210" cy="210" r="188" fill="none" stroke="rgba(92,220,255,0.22)" strokeWidth="1" />
                <circle cx="210" cy="210" r="188" fill="none" stroke="url(#karen-cyan)" strokeWidth="2" strokeDasharray="64 520" strokeLinecap="round" />
                <circle cx="210" cy="210" r="170" fill="none" stroke="rgba(92,220,255,0.16)" strokeWidth="6" strokeDasharray="2 14" />
              </g>
              <g className="ring ring-mid">
                <circle cx="210" cy="210" r="140" fill="none" stroke="rgba(255,184,77,0.22)" strokeWidth="1.5" />
                <circle cx="210" cy="210" r="140" fill="none" stroke="#ffb84d" strokeWidth="2.5" strokeDasharray="30 120 12 240" strokeLinecap="round" />
                <circle cx="210" cy="210" r="122" fill="none" stroke="rgba(92,220,255,0.3)" strokeWidth="1" strokeDasharray="1 9" />
              </g>
              <g className="ring ring-inner">
                <circle cx="210" cy="210" r="96" fill="rgba(15,30,70,0.45)" stroke="url(#karen-cyan)" strokeWidth="2.5" />
                <circle cx="210" cy="210" r="88" fill="none" stroke="rgba(255,255,255,0.1)" strokeWidth="1" />
              </g>
              <g className="ring-ticks" stroke="rgba(155,230,255,0.55)" strokeWidth="2" strokeLinecap="round">
                <path d="M210 10v14M210 396v14M10 210h14M396 210h14" />
                <path d="M68 68l10 10M342 68l-10 10M68 352l10-10M342 352l-10-10" />
              </g>
              <circle className="core-glow" cx="210" cy="210" r="76" fill="url(#karen-core-grad)" />
              <circle className="core-ring" cx="210" cy="210" r="64" fill="none" stroke="rgba(255,255,255,0.35)" strokeWidth="1" />
              <text x="210" y="203" textAnchor="middle" className="core-letter">K</text>
              <text x="210" y="229" textAnchor="middle" className="core-sub">KAREN</text>
            </svg>
            <div className="karen-wave" aria-hidden="true">
              {Array.from({ length: 26 }).map((_, index) => <span key={index} style={{ ['--i' as any]: index }} />)}
            </div>
          </div>
          </div>

          <div className="karen-mic-row">
            <button
              type="button"
              className={`karen-mic ${voice.recording ? 'recording' : ''}`}
              onClick={() => void centerMic()}
              disabled={voice.transcribing}
              aria-label={voice.recording ? 'Stop recording' : 'Talk to Karen'}
            >
              <span className="karen-mic-pulse" aria-hidden="true" />
              {voice.recording ? <Square size={20} /> : <Mic size={22} />}
            </button>
            <div className="karen-mic-copy">
              <strong>{voice.recording ? `ضبط زنده ${voice.recordingSeconds} ثانیه · ${voice.silenceRemaining ?? 4} ثانیه تا ارسال` : voice.transcribing ? 'در حال تبدیل گفتار به متن…' : 'برای صحبت با کارن بزن'}</strong>
              <small>فارسی و انگلیسی · رونویسی زندهٔ محلی · ارسال خودکار پس از ۴ ثانیه سکوت</small>
            </div>
            <button type="button" className={`karen-voice-toggle ${autoSpeak ? 'on' : ''}`} onClick={() => toggleAutoSpeak(!autoSpeak)} title="Spoken replies">
              {autoSpeak ? <Volume2 size={15} /> : <VolumeX size={15} />} {autoSpeak ? 'Voice on' : 'Voice off'}
            </button>
            {voice.speaking && <button type="button" className="karen-stop" onClick={() => { voice.stopSpeaking(); setSpeakingId(null); }}><Square size={13} /> Stop speaking</button>}
          </div>

          <div className="karen-voice-pick">
            <label htmlFor="karen-voice">صدای کارن</label>
            <select id="karen-voice" value={voiceName} onChange={(event) => { const next = event.target.value; setVoiceName(next); setLanguage(next.startsWith('fa') ? 'fa' : 'en'); }}>
              <option value="fa-IR-DilaraNeural">دیلارا · دخترانه فارسی (پیش‌فرض)</option>
              <option value="en-US-AriaNeural">Aria · female English</option>
              <option value="en-US-AvaNeural">Ava · female English</option>
              <option value="en-US-EmmaNeural">Emma · female English</option>
              <option value="en-GB-SoniaNeural">Sonia · female British</option>
              <option value="fa-IR-FaridNeural">فرید · مردانه فارسی</option>
            </select>
          </div>

          <div className="karen-chips">
            {KAREN_CHIPS.map((chip) => (
              <button type="button" key={chip} className="karen-chip" onClick={() => void sendText(chip)} disabled={busy || voice.recording}>{chip}</button>
            ))}
          </div>

          {voice.error && <div className="karen-error" role="alert"><span>{voice.error}</span><button type="button" onClick={voice.clearError} aria-label="Dismiss voice error"><X size={13} /></button></div>}
          {!brainReady && <div className="karen-warning"><Radio size={13} /> {info?.brain.reason || 'Connect a model so Karen can answer freely.'} Direct tool commands still work.</div>}

          <div className="karen-stage-foot">
            <span><Crown size={12} /> Access: all rooms · all project files · all agents · creates agents, projects and providers · with faith, love and rigor</span>
            <span className="karen-run-actions">
              {activeRun ? `Run ${activeRun.progress}% · ${activeRun.status}` : 'No active run'}
              {activeRun?.status === 'running' && (
                <button type="button" className="nf-run-stop-btn dark" onClick={() => void stopActiveRun()} aria-label="توقف کار کارن" title="توقف فوری کار در حال اجرا">
                  <Square size={10} fill="currentColor" /> توقف
                </button>
              )}
            </span>
          </div>
        </section>

        <section className="karen-side" aria-label="Karen conversation">
          <div className="karen-side-head">
            <div>
              <strong>Live transcript</strong>
              <small>Voice and text stay in sync in both directions.</small>
            </div>
            <span className="karen-side-badge"><MicOff size={12} /> Web Speech not required</span>
          </div>
          <div className="karen-transcript">
            <ChatStream
              messages={messages}
              agents={agents}
              runs={roomRuns}
              roomId={room?.id}
              speakingId={speakingId}
              onSpeak={(message) => void handleSpeak(message)}
              onStopSpeak={() => { voice.stopSpeaking(); setSpeakingId(null); }}
              onAgentContextMenu={(agentId, x, y) => setAgentMenu({ agentId, x, y })}
              dark
              busy={busy}
              busyLabel={hudState === 'thinking' ? 'کارن در حال انجام کار است…' : 'Karen is working…'}
              compact
            />
          </div>
          {room && (
            <div className="karen-composer">
              <Composer
                roomId={room.id}
                voice={voice}
                language={language}
                onLanguageChange={(next) => { setLanguage(next); if (next === 'en' && voiceName.startsWith('fa')) setVoiceName('en-US-AriaNeural'); if (next === 'fa' && !voiceName.startsWith('fa')) setVoiceName('fa-IR-DilaraNeural'); }}
                autoSpeak={autoSpeak}
                onAutoSpeakChange={toggleAutoSpeak}
                recipientId="agt_karen"
                placeholder="با کارن حرف بزن یا بنویس…"
                dark
                onSent={() => scheduleRefresh()}
              />
            </div>
          )}
        </section>
      </div>
      {agentMenu && <AgentContextMenu agentId={agentMenu.agentId} x={agentMenu.x} y={agentMenu.y} onClose={() => setAgentMenu(null)} />}
    </div>
  );
}
