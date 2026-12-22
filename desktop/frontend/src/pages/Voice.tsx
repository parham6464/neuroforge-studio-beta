import { useEffect, useMemo, useState } from 'react';
import { CheckCircle2, Headphones, Languages, Mic, Play, Square, Volume2 } from 'lucide-react';
import { PageHeader, Badge, Button, Field } from '../components/ui';
import { useVoice } from '../hooks/useVoice';
import { useStudio } from '../state/StudioContext';

export function VoicePage() {
  const { notify } = useStudio();
  const [language, setLanguage] = useState('fa');
  const [voiceId, setVoiceId] = useState('fa-IR-DilaraNeural');
  const [text, setText] = useState('سلام، من کارن هستم؛ دستیار هوشمند NeuroForge Studio Beta. چطور می‌توانم کمکتان کنم؟');
  const [transcript, setTranscript] = useState('');
  const voice = useVoice({ language, voice: voiceId });
  const status = voice.status;

  useEffect(() => {
    if (voice.error) notify(voice.error, 'error');
  }, [voice.error, notify]);

  useEffect(() => {
    const event = voice.autoComplete;
    if (event && event.owner === 'voice') {
      setTranscript(event.text);
      voice.clearAutoComplete();
    }
  }, [voice.autoComplete]);

  const voices = useMemo(() => status?.tts?.voices || [], [status]);
  const models = status?.stt?.models || {};
  const ready = status?.stt?.ready_languages || [];

  const speechTest = async () => {
    if (!text.trim()) return;
    await voice.speak(text, { language, voice: voiceId, concise: false });
  };

  const micTest = async () => {
    if (voice.recording) {
      const result = await voice.stopRecording();
      if (result) setTranscript(result);
      return;
    }
    if (voice.speaking) voice.stopSpeaking();
    await voice.startRecording('voice');
  };

  return (
    <div className="page nf-voice-page">
      <PageHeader
        title="Voice Studio"
        description="Local Persian/English speech recognition with Vosk and neural replies with Edge voices. The same voice controls live beside every chat room and inside Karen."
        actions={<Badge tone={ready.length ? 'ok' : 'warn'}>{ready.length ? `STT ready: ${ready.join(', ')}` : 'Speech model preparing…'}</Badge>}
      />

      <div className="grid-2">
        <section className="card nf-voice-card">
          <div className="nf-voice-card-head"><span className="nf-voice-icon"><Volume2 size={18} /></span><div><h2>Text to speech</h2><p>Expressive neural Persian/English voices with automatic mood prosody (warm, cheerful, empathetic or serious) and system-voice fallback.</p></div></div>
          <Field label="Voice">
            <select className="select" value={voiceId} onChange={(event) => { const next = event.target.value; setVoiceId(next); setLanguage(next.startsWith('fa') ? 'fa' : 'en'); }}>
              {voices.length === 0 && <option value={voiceId}>{voiceId}</option>}
              {voices.map((item) => <option key={item.id} value={item.id}>{item.label} · {item.id}</option>)}
            </select>
          </Field>
          <Field label="Sample text">
            <textarea className="input" rows={3} value={text} onChange={(event) => setText(event.target.value)} dir="auto" />
          </Field>
          <div className="row-wrap">
            <Button variant="accent" onClick={() => void speechTest()} disabled={voice.speaking}><Play size={14} /> Speak sample</Button>
            <Button onClick={() => voice.stopSpeaking()} disabled={!voice.speaking}><Square size={14} /> Stop speaking</Button>
            <span className="text-xs text-muted">{voice.speaking ? 'Playing audio…' : 'Ready'}</span>
          </div>
        </section>

        <section className="card nf-voice-card">
          <div className="nf-voice-card-head"><span className="nf-voice-icon"><Mic size={18} /></span><div><h2>Local speech recognition</h2><p>Streams audio live to local Vosk so words appear in the transcript while you speak. Recording auto-finishes after 4 seconds of silence.</p></div></div>
          <div className="nf-voice-lang-row">
            <Languages size={15} />
            <label><input type="radio" name="voice-lang" checked={language === 'fa'} onChange={() => { setLanguage('fa'); setVoiceId('fa-IR-DilaraNeural'); }} /> فارسی</label>
            <label><input type="radio" name="voice-lang" checked={language === 'en'} onChange={() => { setLanguage('en'); setVoiceId('en-US-AriaNeural'); }} /> English</label>
          </div>
          <div className="nf-voice-mic-zone">
            <button type="button" className={`nf-voice-mic ${voice.recording ? 'recording' : ''}`} onClick={() => void micTest()} disabled={voice.transcribing} aria-label={voice.recording ? 'Stop and transcribe' : 'Start recording'}>
              {voice.recording ? <Square size={22} /> : <Mic size={24} />}
            </button>
            <div>
              <strong>{voice.recording ? `ضبط زنده… ${voice.recordingSeconds}s · ${voice.silenceRemaining ?? 4} ثانیه تا پایان خودکار` : voice.transcribing ? 'در حال تبدیل گفتار…' : 'برای ضبط نمونه بزن'}</strong>
              <small>{voice.recording ? 'متن هم‌زمان پایین نوشته می‌شود؛ با ۴ ثانیه سکوت یا دکمهٔ میکروفون تمام می‌شود.' : 'چند ثانیه واضح صحبت کن؛ تشخیص محلی Vosk است.'}</small>
            </div>
          </div>
          {voice.recording && (
            <div className="nf-voice-transcript live"><small>متن زنده</small><p dir="auto">{voice.interimText || 'در حال شنیدن…'}</p></div>
          )}
          {transcript && <div className="nf-voice-transcript"><small>Transcript</small><p dir="auto">{transcript}</p></div>}
        </section>
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <h2 className="card-title">Voice engines &amp; models</h2>
        <p className="card-sub">Status is reported honestly from the local runtime. Chat replies are always shown as text and spoken audio together; the microphone never stops you from typing.</p>
        <div className="nf-voice-status-grid">
          {(['fa', 'en'] as const).map((lang) => {
            const model = models[lang];
            return (
              <div className="nf-voice-model-card" key={lang}>
                <span className="nf-voice-flag">{lang === 'fa' ? 'فارسی' : 'English'}</span>
                <strong>{model?.installed ? <><CheckCircle2 size={14} /> Vosk model ready</> : model?.downloading ? `Downloading… ${model.progress}%` : 'Model not downloaded yet'}</strong>
                <small className="mono break">{model?.path || model?.error || 'Models download automatically on first use.'}</small>
              </div>
            );
          })}
          <div className="nf-voice-model-card">
            <span className="nf-voice-flag"><Headphones size={13} /> TTS</span>
            <strong>{status?.tts?.available ? <><CheckCircle2 size={14} /> Edge neural voices</> : 'Browser speech synthesis fallback'}</strong>
            <small>{status?.tts?.note || 'Voice list loads from the backend.'}</small>
          </div>
        </div>
        <p className="card-sub" style={{ marginTop: 10 }}>Chat rooms and Karen use the same engines. Web Speech recognition is intentionally not required because Electron cannot reach Google's speech service reliably (the “Speech recognition: network” error).</p>
      </div>
    </div>
  );
}
