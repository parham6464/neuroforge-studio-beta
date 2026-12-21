import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Bot,
  Loader2,
  Mic,
  MicOff,
  Send,
  Square,
  Volume2,
  VolumeX,
} from 'lucide-react';
import { formatError, get, post } from '../lib/api';
import { formatDateTime } from '../lib/format';
import type { Message, VoiceStatus } from '../lib/types';
import { useStudio } from '../state/StudioContext';
import { Badge, Button, EmptyState, ErrorNotice, Field, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { MarkdownView } from '../components/MarkdownView';

interface VoiceTurn {
  id: string;
  role: 'user' | 'agent' | 'system';
  text: string;
  time: string;
  agentName?: string;
}

function stripMarkdown(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, ' code block omitted ')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/^\s*[-*#>]+\s*/gm, '')
    .replace(/\|/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

export function VoicePage() {
  const { agents, selectedProjectId, notify } = useStudio();
  const rootAgents = useMemo(() => agents.filter((agent) => !agent.parent_agent_id && agent.status !== 'disabled'), [agents]);
  const [status, setStatus] = useState<VoiceStatus | null>(null);
  const [statusError, setStatusError] = useState('');
  const [agentId, setAgentId] = useState('agt_core');
  const [language, setLanguage] = useState<'fa' | 'en'>('fa');
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
  const [voiceURI, setVoiceURI] = useState('');
  const [ttsEnabled, setTtsEnabled] = useState(true);
  const [providerId, setProviderId] = useState('');
  const [listening, setListening] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [interim, setInterim] = useState('');
  const [awaiting, setAwaiting] = useState(false);
  const [textInput, setTextInput] = useState('');
  const [turns, setTurns] = useState<VoiceTurn[]>([]);
  const [error, setError] = useState('');
  const logEndRef = useRef<HTMLDivElement>(null);
  const recognitionRef = useRef<any>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);

  const browserSpeechAvailable = typeof window !== 'undefined' && Boolean((window as any).SpeechRecognition || (window as any).webkitSpeechRecognition);
  const browserTtsAvailable = typeof window !== 'undefined' && 'speechSynthesis' in window;
  const mediaRecorderAvailable = typeof navigator !== 'undefined' && Boolean(navigator.mediaDevices?.getUserMedia) && typeof MediaRecorder !== 'undefined';
  const serverProviders = status?.server_transcription.providers || [];
  const usableServerProviders = serverProviders.filter((provider) => provider.usable);
  const canServerTranscribe = Boolean(status?.server_transcription.available);
  const sttAvailable = browserSpeechAvailable || (mediaRecorderAvailable && canServerTranscribe);

  const selectedAgent = rootAgents.find((agent) => agent.id === agentId) || rootAgents[0] || null;

  useEffect(() => {
    if (rootAgents.length && !rootAgents.some((agent) => agent.id === agentId)) {
      setAgentId(rootAgents[0].id);
    }
  }, [rootAgents, agentId]);

  useEffect(() => {
    get<VoiceStatus>('/api/voice/status')
      .then((data) => {
        setStatus(data);
        const usable = data.server_transcription.providers.find((provider) => provider.usable);
        setProviderId(usable?.id || data.server_transcription.providers[0]?.id || '');
      })
      .catch((err) => setStatusError(formatError(err)));
  }, []);

  useEffect(() => {
    if (!browserTtsAvailable) return;
    const loadVoices = () => {
      const list = window.speechSynthesis.getVoices();
      setVoices(list);
      setVoiceURI((current) => {
        if (current && list.some((voice) => voice.voiceURI === current)) return current;
        const prefix = language === 'fa' ? 'fa' : 'en';
        return list.find((voice) => voice.lang.toLowerCase().startsWith(prefix))?.voiceURI || list[0]?.voiceURI || '';
      });
    };
    loadVoices();
    window.speechSynthesis.onvoiceschanged = loadVoices;
    return () => {
      window.speechSynthesis.onvoiceschanged = null;
    };
  }, [language, browserTtsAvailable]);

  useEffect(() => {
    if (language === 'fa') setLanguage('fa');
    setVoiceURI((current) => {
      const prefix = language === 'fa' ? 'fa' : 'en';
      const preferred = voices.find((voice) => voice.lang.toLowerCase().startsWith(prefix))?.voiceURI;
      return preferred || current;
    });
  }, [language, voices]);

  useEffect(() => {
    logEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [turns.length, awaiting]);

  useEffect(() => {
    return () => {
      try { recognitionRef.current?.stop?.(); } catch { /* noop */ }
      try { recorderRef.current?.stop?.(); } catch { /* noop */ }
      streamRef.current?.getTracks().forEach((track) => track.stop());
      if (browserTtsAvailable) window.speechSynthesis.cancel();
    };
  }, [browserTtsAvailable]);

  const speak = useCallback((text: string) => {
    if (!ttsEnabled || !browserTtsAvailable) return;
    const clean = stripMarkdown(text);
    if (!clean) return;
    try {
      window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(clean.slice(0, 4500));
      utterance.lang = language === 'fa' ? 'fa-IR' : 'en-US';
      const voice = voices.find((item) => item.voiceURI === voiceURI);
      if (voice) utterance.voice = voice;
      window.speechSynthesis.speak(utterance);
    } catch {
      // Speech synthesis failure is non-fatal; text is always shown.
    }
  }, [ttsEnabled, browserTtsAvailable, language, voices, voiceURI]);

  const appendTurn = useCallback((role: VoiceTurn['role'], text: string, agentName?: string) => {
    setTurns((items) => [...items, { id: `${Date.now()}-${Math.random().toString(36).slice(2)}`, role, text, agentName, time: new Date().toISOString() }]);
  }, []);

  const sendTranscript = useCallback(async (raw: string) => {
    const text = raw.trim();
    if (!text || !selectedAgent || awaiting) return;
    setError('');
    appendTurn('user', text);
    if (!selectedProjectId) {
      setError('Open a project first so the agent has a real project folder to work on.');
      return;
    }
    setAwaiting(true);
    try {
      const response = await post('/api/agents/' + selectedAgent.id + '/message', { content: text, project_id: selectedProjectId });
      const roomId: string = response.room.id;
      const userMessageId: string = response.message.id;
      let reply: Message | null = null;
      for (let attempt = 0; attempt < 45; attempt += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 1100));
        const list = await get<Message[]>(`/api/rooms/${roomId}/messages?limit=60`);
        const userIndex = list.findIndex((message) => message.id === userMessageId);
        reply = list.slice(userIndex + 1).reverse().find((message) => message.sender_type === 'agent' && message.sender_id === selectedAgent.id && Boolean(message.content?.trim())) || null;
        if (reply) break;
        const currentAgent = agents.find((agent) => agent.id === selectedAgent.id);
        if (currentAgent && currentAgent.status === 'idle' && attempt > 3 && !reply) {
          // Agent may have replied before the first poll; keep polling briefly, then stop with honesty.
        }
      }
      if (!reply) {
        setError(`${selectedAgent.name} did not produce a reply within the wait window. Check the room or Timeline for its status.`);
        appendTurn('system', 'No reply was received in time; nothing was fabricated.');
      } else {
        appendTurn('agent', reply.content, selectedAgent.name);
        speak(reply.content);
      }
    } catch (err) {
      const message = formatError(err);
      setError(message);
      appendTurn('system', `Request failed: ${message}`);
    } finally {
      setAwaiting(false);
    }
  }, [selectedAgent, awaiting, selectedProjectId, agents, appendTurn, speak]);

  const finishRecognition = (finalText: string) => {
    setInterim('');
    setListening(false);
    const text = finalText.trim();
    if (text) {
      void sendTranscript(text);
    }
  };

  const startBrowserRecognition = () => {
    const Ctor = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!Ctor) return false;
    try {
      const recognition = new Ctor();
      recognition.lang = language === 'fa' ? 'fa-IR' : 'en-US';
      recognition.interimResults = true;
      recognition.continuous = false;
      recognition.maxAlternatives = 1;
      let finalText = '';
      recognition.onstart = () => {
        setListening(true);
        setInterim('');
        setError('');
      };
      recognition.onresult = (event: any) => {
        let interimText = '';
        for (let i = event.resultIndex; i < event.results.length; i += 1) {
          const transcript = event.results[i][0]?.transcript || '';
          if (event.results[i].isFinal) finalText += transcript;
          else interimText += transcript;
        }
        setInterim(interimText || finalText);
      };
      recognition.onerror = (event: any) => {
        if (event?.error !== 'aborted' && event?.error !== 'no-speech') {
          setError(`Speech recognition: ${event?.error || 'unknown error'}. You can type below instead.`);
        }
        setListening(false);
      };
      recognition.onend = () => {
        finishRecognition(finalText);
      };
      recognitionRef.current = recognition;
      recognition.start();
      return true;
    } catch (err) {
      setError(`Could not start speech recognition: ${formatError(err)}. Type below instead.`);
      setListening(false);
      return false;
    }
  };

  const startServerRecording = async () => {
    if (!mediaRecorderAvailable || !canServerTranscribe) {
      setError('No speech recognition or transcription provider is available. Configure an OpenAI-compatible audio provider in AI Hub, or type below.');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      chunksRef.current = [];
      const recorder = new MediaRecorder(stream);
      recorderRef.current = recorder;
      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size > 0) chunksRef.current.push(event.data);
      };
      recorder.onstop = async () => {
        stream.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
        setListening(false);
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || 'audio/webm' });
        if (!blob.size) return;
        if (!providerId) {
          setError('No transcription provider selected.');
          return;
        }
        setTranscribing(true);
        setError('');
        try {
          const form = new FormData();
          form.append('file', blob, 'recording.webm');
          form.append('provider_id', providerId);
          form.append('language', language);
          const result = await post('/api/voice/transcribe', form);
          if (result?.ok && result.text) {
            setInterim('');
            void sendTranscript(result.text);
          } else {
            setError(result?.error || 'Transcription returned no text.');
          }
        } catch (err) {
          setError(`Transcription failed: ${formatError(err)}`);
        } finally {
          setTranscribing(false);
        }
      };
      recorder.start();
      setListening(true);
      setInterim('');
      setError('');
    } catch (err) {
      setError(`Microphone unavailable: ${formatError(err)}. You can type below instead.`);
      setListening(false);
    }
  };

  const toggleListening = () => {
    if (transcribing) return;
    if (listening) {
      try { recognitionRef.current?.stop?.(); } catch { /* noop */ }
      try { if (recorderRef.current?.state === 'recording') recorderRef.current.stop(); } catch { /* noop */ }
      if (!recognitionRef.current) setListening(false);
      return;
    }
    if (browserSpeechAvailable) {
      startBrowserRecognition();
    } else {
      void startServerRecording();
    }
  };

  const submitText = () => {
    const value = textInput.trim();
    if (!value) return;
    setTextInput('');
    void sendTranscript(value);
  };

  const stopSpeaking = () => {
    if (browserTtsAvailable) window.speechSynthesis.cancel();
  };

  return (
    <div className="page">
      <PageHeader
        title="Voice Studio"
        description="Talk to any agent by voice or text, in Persian or English, and hear answers through an independent speech layer. If the selected agent supports native audio it can be used; otherwise Studio uses browser speech synthesis and reports speech recognition availability honestly."
        actions={
          <>
            {turns.length > 0 && <Button onClick={() => setTurns([])}>Clear conversation</Button>}
            <Button variant="ghost" onClick={stopSpeaking}><VolumeX size={14} /> Stop speaking</Button>
          </>
        }
      />
      {statusError && <ErrorNotice message={statusError} />}
      {error && <ErrorNotice message={error} onDismiss={() => setError('')} />}

      <div className="voice-grid">
        <div className="stack">
          <div className="card">
            <div className="section-head">
              <div>
                <h2 className="card-title">Voice session</h2>
                <p className="card-sub">Choose an agent and language. Speak or type; the real agent runs and its reply is shown and spoken.</p>
              </div>
              <Badge tone={browserTtsAvailable ? 'ok' : 'warn'}><Volume2 size={12} /> {browserTtsAvailable ? `${voices.length} system voices` : 'no system TTS'}</Badge>
            </div>
            <div className="form-row">
              <Field label="Agent">
                <select className="select" value={selectedAgent?.id || ''} onChange={(event) => setAgentId(event.target.value)} disabled={!rootAgents.length || awaiting}>
                  {rootAgents.map((agent) => <option key={agent.id} value={agent.id}>{agent.name} · {agent.role} ({agent.engine})</option>)}
                </select>
              </Field>
              <Field label="Language">
                <select className="select" value={language} onChange={(event) => setLanguage(event.target.value as 'fa' | 'en')}>
                  <option value="fa">فارسی (Persian)</option>
                  <option value="en">English</option>
                </select>
              </Field>
            </div>
            <div className="form-row">
              <Field label="Output voice" hint={browserTtsAvailable && voices.length === 0 ? 'The host reports no installed voices; text replies are still shown.' : 'System speech synthesis voice for the selected language.'}>
                <select className="select" value={voiceURI} onChange={(event) => setVoiceURI(event.target.value)} disabled={!voices.length}>
                  {!voices.length && <option value="">No system voices reported</option>}
                  {voices.map((voice) => <option key={voice.voiceURI} value={voice.voiceURI}>{voice.name} ({voice.lang})</option>)}
                </select>
              </Field>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 7, justifyContent: 'center' }}>
                <label className="checkbox-row">
                  <input type="checkbox" checked={ttsEnabled} onChange={(event) => setTtsEnabled(event.target.checked)} />
                  Speak agent replies automatically
                </label>
                <span className="text-xs text-muted">
                  Native provider audio: {status?.native_provider_audio || 'reported per provider.'}
                </span>
              </div>
            </div>

            {usableServerProviders.length > 0 && (
              <Field label="Server transcription provider" hint="Used if browser speech recognition is unavailable.">
                <select className="select" value={providerId} onChange={(event) => setProviderId(event.target.value)}>
                  {serverProviders.map((provider) => (
                    <option key={provider.id} value={provider.id} disabled={!provider.usable}>{provider.name} · {provider.usable ? 'ready' : 'not ready'}</option>
                  ))}
                </select>
              </Field>
            )}

            <div style={{ textAlign: 'center', marginTop: 8 }}>
              <button
                type="button"
                className={`mic-button ${listening ? 'recording' : ''}`}
                onClick={toggleListening}
                disabled={!sttAvailable || transcribing || awaiting}
                aria-label={listening ? 'Stop listening' : 'Start voice input'}
                title={!sttAvailable ? 'Speech recognition is unavailable in this host. Type below or configure an audio provider in AI Hub.' : 'Click to speak, click again to stop.'}
              >
                {transcribing || awaiting ? <Loader2 size={26} className="spin" /> : listening ? <MicOff size={28} /> : <Mic size={28} />}
                <span>{transcribing ? 'Transcribing' : awaiting ? 'Agent working' : listening ? 'Stop' : 'Push to talk'}</span>
              </button>
              {listening && (
                <div className="row" style={{ justifyContent: 'center', marginBottom: 8 }}>
                  <Button size="sm" variant="danger" onClick={toggleListening}><Square size={12} /> Stop and send</Button>
                </div>
              )}
              {(interim || listening) && (
                <div className="banner banner-info" style={{ textAlign: 'left' }}>
                  <Mic size={14} style={{ flexShrink: 0, marginTop: 1 }} />
                  <span>{interim || (browserSpeechAvailable ? 'Listening... speak now.' : 'Recording... click Stop and send when finished.')}</span>
                </div>
              )}
              <div className="row-wrap" style={{ justifyContent: 'center', marginTop: 6 }}>
                <Badge tone={browserSpeechAvailable ? 'ok' : 'outline'}>browser STT: {browserSpeechAvailable ? 'available' : 'unavailable'}</Badge>
                <Badge tone={mediaRecorderAvailable ? 'ok' : 'outline'}>recorder: {mediaRecorderAvailable ? 'available' : 'unavailable'}</Badge>
                <Badge tone={canServerTranscribe ? 'ok' : 'outline'}>server transcription: {canServerTranscribe ? 'configured' : 'not configured'}</Badge>
                <Badge tone={browserTtsAvailable ? 'ok' : 'outline'}>browser TTS: {browserTtsAvailable ? 'available' : 'unavailable'}</Badge>
              </div>
              {!sttAvailable && (
                <div className="banner banner-warn" style={{ textAlign: 'left', marginTop: 10, marginBottom: 0 }}>
                  <AlertTriangle size={14} style={{ flexShrink: 0, marginTop: 1 }} />
                  <span>
                    Speech-to-text is not available in this host right now. Type a message below; it is sent to the same agent and the reply can still be spoken. To enable server transcription, add an OpenAI-compatible provider with audio transcription in AI Hub and store its key in the OS vault.
                  </span>
                </div>
              )}
            </div>

            <hr className="divider" />
            <Field label="Type instead of speaking" hint="Works in every host, including when microphone or speech recognition is unavailable.">
              <div className="row" style={{ alignItems: 'flex-end' }}>
                <textarea
                  className="textarea grow"
                  style={{ minHeight: 48 }}
                  value={textInput}
                  onChange={(event) => setTextInput(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' && !event.shiftKey) {
                      event.preventDefault();
                      submitText();
                    }
                  }}
                  placeholder={language === 'fa' ? 'مثلاً: معماری این پروژه را تحلیل کن.' : 'Example: Analyze this project architecture.'}
                  aria-label="Text message for voice studio"
                  disabled={awaiting}
                />
                <Button variant="accent" onClick={submitText} loading={awaiting} disabled={!textInput.trim() || !selectedAgent}>
                  <Send size={14} /> Send
                </Button>
              </div>
            </Field>
            <div className="text-xs text-muted">
              Selected agent: <strong>{selectedAgent?.name || 'none'}</strong> · {selectedAgent?.engine} · status <strong>{selectedAgent?.status || 'unknown'}</strong>.
              {!selectedProjectId && ' Open a project first so the agent can run real tools.'}
            </div>
          </div>
        </div>

        <div className="card" style={{ minHeight: 360 }}>
          <div className="section-head">
            <div>
              <h2 className="card-title">Conversation</h2>
              <p className="card-sub">Transcript and replies with the selected agent. Audio is not stored.</p>
            </div>
            {awaiting && <Spinner label="Agent is working" />}
          </div>
          {!turns.length ? (
            <EmptyState
              icon={<Volume2 size={22} />}
              title="No voice turns yet"
              description={sttAvailable ? 'Press the microphone button and speak, or type a message. The agent reply appears here and is read aloud when a system voice is available.' : 'Speech input is unavailable in this host. Type a message on the left; the reply appears here and can be read aloud.'}
            />
          ) : (
            <div className="voice-log">
              {turns.map((turn) => (
                <div className={`voice-turn ${turn.role}`} key={turn.id}>
                  <div className="row-wrap" style={{ marginBottom: 4 }}>
                    <Badge tone={turn.role === 'user' ? 'info' : turn.role === 'agent' ? 'accent' : 'warn'}>
                      {turn.role === 'user' ? 'You' : turn.role === 'agent' ? (turn.agentName || 'Agent') : 'Studio'}
                    </Badge>
                    <span className="text-xs text-muted">{formatDateTime(turn.time)}</span>
                  </div>
                  {turn.role === 'agent' ? <MarkdownView text={turn.text} /> : <div className="text-sm break" style={{ whiteSpace: 'pre-wrap' }}>{turn.text}</div>}
                  {turn.role === 'agent' && ttsEnabled && browserTtsAvailable && (
                    <div className="row-wrap" style={{ marginTop: 6 }}>
                      <Button size="sm" variant="ghost" onClick={() => speak(turn.text)}><Volume2 size={12} /> Speak again</Button>
                    </div>
                  )}
                </div>
              ))}
              <div ref={logEndRef} />
            </div>
          )}
          <p className="card-sub" style={{ marginTop: 10 }}>{status?.browser_tts || 'Browser speech synthesis is used when available.'}</p>
        </div>
      </div>
    </div>
  );
}
