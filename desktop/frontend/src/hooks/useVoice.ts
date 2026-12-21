import { useCallback, useEffect, useRef, useState } from 'react';
import { formatError, get, post, TOKEN } from '../lib/api';
import type { VoiceStatus } from '../lib/types';

/** Strip markdown / directives so speech sounds natural. */
export function speechText(input: string): string {
  return (input || '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/```[\s\S]*$/g, ' ')
    .replace(/\[\[[^\]]+\]\]/g, ' ')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/https?:\/\/\S+/g, ' ')
    .replace(/[`*_>#~|]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

type SpeakOptions = {
  language?: string;
  voice?: string;
  concise?: boolean;
  onStart?: () => void;
  onEnd?: () => void;
};

let currentAudio: HTMLAudioElement | null = null;
let currentAudioUrl = '';
let speakToken = 0;

export function stopAllSpeech(): void {
  speakToken += 1;
  if (currentAudio) {
    try {
      currentAudio.pause();
      currentAudio.src = '';
    } catch {
      /* ignore */
    }
    currentAudio = null;
  }
  if (currentAudioUrl) {
    try {
      URL.revokeObjectURL(currentAudioUrl);
    } catch {
      /* ignore */
    }
    currentAudioUrl = '';
  }
  try {
    window.speechSynthesis?.cancel();
  } catch {
    /* ignore */
  }
}

function fallbackSpeechGist(text: string, limit = 320): string {
  const clean = speechText(text);
  if (!clean) return '';
  if (clean.length <= limit) return clean;
  const first = clean.slice(0, limit - 1);
  return `${first.slice(0, Math.max(20, first.lastIndexOf(' ')))}…`;
}

function browserFallbackSpeak(text: string, language: string, token: number, onEnd?: () => void): boolean {
  try {
    const synth = window.speechSynthesis;
    if (!synth || typeof SpeechSynthesisUtterance === 'undefined') return false;
    const utterance = new SpeechSynthesisUtterance(text);
    const prefix = language === 'fa' ? 'fa' : 'en';
    const voices = synth.getVoices();
    const match = voices.find((v) => v.lang.toLowerCase().startsWith(prefix) && /female|zira|dilara|aria|ava/i.test(v.name)) || voices.find((v) => v.lang.toLowerCase().startsWith(prefix));
    if (match) utterance.voice = match;
    utterance.lang = language === 'fa' ? 'fa-IR' : 'en-US';
    utterance.onend = () => {
      if (token === speakToken) onEnd?.();
    };
    utterance.onerror = () => {
      if (token === speakToken) onEnd?.();
    };
    synth.speak(utterance);
    return true;
  } catch {
    return false;
  }
}

export async function speakNeural(text: string, options: SpeakOptions = {}): Promise<boolean> {
  const raw = String(text || '').trim();
  if (!raw) return false;
  const clean = speechText(raw) || raw.slice(0, 1200);
  const concise = options.concise !== false;
  stopAllSpeech();
  const token = ++speakToken;
  const language = (options.language || 'fa').toLowerCase().startsWith('en') ? 'en' : 'fa';
  options.onStart?.();
  try {
    const response = await fetch('/api/voice/tts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Studio-Token': TOKEN },
      body: JSON.stringify({ text: raw.slice(0, 12000), language, voice: options.voice || '', concise, emotion: 'auto' }),
    });
    if (!response.ok) throw new Error(`TTS HTTP ${response.status}`);
    const blob = await response.blob();
    if (token !== speakToken) return false;
    const url = URL.createObjectURL(blob);
    currentAudioUrl = url;
    const audio = new Audio(url);
    currentAudio = audio;
    await new Promise<void>((resolve) => {
      let done = false;
      const finish = () => {
        if (done) return;
        done = true;
        resolve();
      };
      audio.onended = finish;
      audio.onerror = finish;
      audio.play().catch(() => {
        // Autoplay blocked or decoding failure: finish so the caller can move on.
        finish();
      });
      // Guard for environments that never emit ended.
      window.setTimeout(finish, 30000);
    });
    if (token !== speakToken) return false;
    if (currentAudio === audio) {
      currentAudio = null;
      try {
        URL.revokeObjectURL(url);
      } catch {
        /* ignore */
      }
      if (currentAudioUrl === url) currentAudioUrl = '';
      options.onEnd?.();
      return true;
    }
    return false;
  } catch {
    if (token !== speakToken) return false;
    const spoken = concise ? fallbackSpeechGist(clean) : clean.slice(0, 2200);
    const ok = browserFallbackSpeak(spoken || 'The full details are in the chat.', language, token, options.onEnd);
    if (!ok) options.onEnd?.();
    return ok;
  }
}

function resampleTo16k(samples: Float32Array, inputRate: number): Float32Array {
  if (inputRate === 16000) return samples;
  const ratio = 16000 / inputRate;
  const output = new Float32Array(Math.max(1, Math.floor(samples.length * ratio)));
  for (let i = 0; i < output.length; i += 1) {
    const position = i / ratio;
    const index = Math.floor(position);
    const next = Math.min(samples.length - 1, index + 1);
    const fraction = position - index;
    output[i] = samples[index] * (1 - fraction) + samples[next] * fraction;
  }
  return output;
}

function encodePcm16(samples: Float32Array): ArrayBuffer {
  const buffer = new ArrayBuffer(samples.length * 2);
  const view = new DataView(buffer);
  for (let i = 0; i < samples.length; i += 1) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return buffer;
}

function encodeWav(samples: Float32Array): Blob {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const writeString = (offset: number, text: string) => {
    for (let i = 0; i < text.length; i += 1) view.setUint8(offset + i, text.charCodeAt(i));
  };
  writeString(0, 'RIFF');
  view.setUint32(4, 36 + samples.length * 2, true);
  writeString(8, 'WAVE');
  writeString(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, 16000, true);
  view.setUint32(28, 32000, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeString(36, 'data');
  view.setUint32(40, samples.length * 2, true);
  let offset = 44;
  for (let i = 0; i < samples.length; i += 1) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    offset += 2;
  }
  return new Blob([view], { type: 'audio/wav' });
}

function streamUrl(language: string, hints: string): string {
  const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
  const params = new URLSearchParams({ token: TOKEN, language, hints: hints.slice(0, 500) });
  return `${proto}://${window.location.host}/api/voice/stream?${params.toString()}`;
}

type RecorderState = {
  stream: MediaStream;
  context: AudioContext;
  source: MediaStreamAudioSourceNode;
  processor: ScriptProcessorNode;
  sink: GainNode;
  buffers: Float32Array[];
  sampleRate: number;
  language: string;
  hints: string;
  owner: string;
  startedAt: number;
  ws: WebSocket | null;
  wsFailed: boolean;
  finalResolver: ((text: string | null) => void) | null;
};

export type VoiceAutoComplete = { id: number; text: string; owner: string };

export function useVoice(defaults: { language?: string; voice?: string; hints?: string } = {}, options: { silenceTimeoutMs?: number } = {}) {
  const [status, setStatus] = useState<VoiceStatus | null>(null);
  const [recording, setRecording] = useState(false);
  const [recordingSeconds, setRecordingSeconds] = useState(0);
  const [transcribing, setTranscribing] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [error, setError] = useState('');
  const [interimText, setInterimText] = useState('');
  const [silenceRemaining, setSilenceRemaining] = useState<number | null>(null);
  const [autoComplete, setAutoComplete] = useState<VoiceAutoComplete | null>(null);
  const languageRef = useRef(defaults.language || 'fa');
  const voiceRef = useRef(defaults.voice || '');
  const hintsRef = useRef(defaults.hints || '');
  const silenceTimeoutRef = useRef(options.silenceTimeoutMs || 4000);
  languageRef.current = defaults.language || 'fa';
  voiceRef.current = defaults.voice || '';
  hintsRef.current = defaults.hints || '';
  silenceTimeoutRef.current = options.silenceTimeoutMs || 4000;

  const recorderRef = useRef<RecorderState | null>(null);
  const vadRef = useRef({ hasSpeech: false, lastVoiceAt: 0, noiseFloor: 0.004 });
  const timerRef = useRef<number | undefined>(undefined);
  const mountedRef = useRef(true);
  const stoppingRef = useRef(false);
  const autoSeqRef = useRef(0);
  const finishRef = useRef<(opts?: { auto?: boolean }) => Promise<string | null>>(async () => null);

  const refreshStatus = useCallback(async () => {
    try {
      const next = await get<VoiceStatus>('/api/voice/status');
      if (mountedRef.current) setStatus(next);
      return next;
    } catch {
      return null;
    }
  }, []);

  const stopRecording = useCallback(async (opts: { auto?: boolean } = {}): Promise<string | null> => {
    const rec = recorderRef.current;
    if (!rec) {
      stoppingRef.current = false;
      return null;
    }
    recorderRef.current = null;
    stoppingRef.current = false;
    setRecording(false);
    setSilenceRemaining(null);
    if (timerRef.current) window.clearInterval(timerRef.current);
    try {
      rec.processor.disconnect();
      rec.source.disconnect();
      rec.sink.disconnect();
      rec.stream.getTracks().forEach((track) => track.stop());
      await rec.context.close().catch(() => undefined);
    } catch {
      /* ignore */
    }

    const ws = rec.ws;
    const wsOpen = Boolean(ws && ws.readyState === WebSocket.OPEN && !rec.wsFailed);
    let streamText: string | null = null;
    if (wsOpen && ws) {
      setTranscribing(true);
      streamText = await new Promise<string | null>((resolve) => {
        let done = false;
        const finish = (value: string | null) => {
          if (done) return;
          done = true;
          window.clearTimeout(timeout);
          rec.finalResolver = null;
          resolve(value);
        };
        let timeout = window.setTimeout(() => finish(null), 2600);
        rec.finalResolver = finish;
        try {
          ws.send('end');
        } catch {
          finish(null);
        }
      });
    }
    if (ws) {
      try {
        if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) ws.close();
      } catch {
        /* ignore */
      }
    }

    const total = rec.buffers.reduce((sum, item) => sum + item.length, 0);
    if (total < 1600) {
      setTranscribing(false);
      setInterimText('');
      if (!opts.auto) setError('Recording was too short. Tap the microphone and speak for a moment.');
      return null;
    }

    setTranscribing(true);
    setError('');
    let text = (streamText || '').trim();
    try {
      if (!text) {
        const merged = new Float32Array(total);
        let offset = 0;
        for (const chunk of rec.buffers) {
          merged.set(chunk, offset);
          offset += chunk.length;
        }
        const wav = encodeWav(resampleTo16k(merged, rec.sampleRate));
        const form = new FormData();
        form.append('file', wav, 'recording.wav');
        form.append('language', rec.language);
        form.append('hints', rec.hints);
        const result = await post<{ ok: boolean; text: string; empty?: boolean }>('/api/voice/transcribe', form);
        text = String(result.text || '').trim();
      }
      setTranscribing(false);
      setInterimText('');
      if (!text) {
        setError('No speech was recognized. Try again closer to the microphone.');
        return null;
      }
      if (opts.auto) {
        autoSeqRef.current += 1;
        setAutoComplete({ id: autoSeqRef.current, text, owner: rec.owner });
      }
      return text;
    } catch (err) {
      setTranscribing(false);
      setInterimText('');
      setError(formatError(err));
      void refreshStatus();
      return null;
    }
  }, [refreshStatus]);

  finishRef.current = stopRecording;

  useEffect(() => {
    mountedRef.current = true;
    void refreshStatus();
    return () => {
      mountedRef.current = false;
      if (timerRef.current) window.clearInterval(timerRef.current);
      const rec = recorderRef.current;
      if (rec) {
        try {
          rec.ws?.close();
          rec.processor.disconnect();
          rec.source.disconnect();
          rec.sink.disconnect();
          rec.stream.getTracks().forEach((track) => track.stop());
          void rec.context.close();
        } catch {
          /* ignore */
        }
        recorderRef.current = null;
      }
      stopAllSpeech();
    };
  }, [refreshStatus]);

  const speak = useCallback(async (text: string, options: { language?: string; voice?: string; concise?: boolean } = {}) => {
    const language = options.language || languageRef.current;
    const voice = options.voice ?? voiceRef.current;
    return speakNeural(text, {
      language,
      voice,
      concise: options.concise,
      onStart: () => {
        if (mountedRef.current) setSpeaking(true);
      },
      onEnd: () => {
        if (mountedRef.current) setSpeaking(false);
      },
    });
  }, []);

  const stopSpeaking = useCallback(() => {
    stopAllSpeech();
    setSpeaking(false);
  }, []);

  const startRecording = useCallback(async (owner = 'default') => {
    if (recorderRef.current) return;
    if (stoppingRef.current) return;
    setError('');
    setInterimText('');
    setSilenceRemaining(null);
    try {
      if (!navigator.mediaDevices?.getUserMedia) {
        setError('Microphone capture is not available in this window.');
        return;
      }
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      const AudioContextCtor = window.AudioContext || (window as any).webkitAudioContext;
      const context: AudioContext = new AudioContextCtor({ sampleRate: 16000 });
      const source = context.createMediaStreamSource(stream);
      const processor = context.createScriptProcessor(4096, 1, 1);
      const sink = context.createGain();
      sink.gain.value = 0;
      const language = languageRef.current === 'en' ? 'en' : 'fa';
      const hints = hintsRef.current || '';
      let ws: WebSocket | null = null;
      let wsFailed = false;
      try {
        ws = new WebSocket(streamUrl(language, hints));
        ws.binaryType = 'arraybuffer';
      } catch {
        wsFailed = true;
      }
      const rec: RecorderState = {
        stream,
        context,
        source,
        processor,
        sink,
        buffers: [],
        sampleRate: context.sampleRate,
        language,
        hints,
        owner,
        startedAt: Date.now(),
        ws,
        wsFailed,
        finalResolver: null,
      };
      if (ws) {
        ws.onmessage = (event) => {
          try {
            const data = JSON.parse(String(event.data || '{}'));
            if (data.type === 'partial') {
              if (recorderRef.current === rec) setInterimText(String(data.text || ''));
            } else if (data.type === 'final') {
              const resolve = rec.finalResolver;
              rec.finalResolver = null;
              if (resolve) resolve(String(data.text || ''));
            } else if (data.type === 'error') {
              rec.wsFailed = true;
              const resolve = rec.finalResolver;
              rec.finalResolver = null;
              if (resolve) resolve(null);
            }
          } catch {
            /* ignore malformed partial */
          }
        };
        ws.onerror = () => {
          rec.wsFailed = true;
          const resolve = rec.finalResolver;
          rec.finalResolver = null;
          if (resolve) resolve(null);
        };
        ws.onclose = () => {
          const resolve = rec.finalResolver;
          rec.finalResolver = null;
          if (resolve) resolve(null);
        };
      }
      vadRef.current = { hasSpeech: false, lastVoiceAt: Date.now(), noiseFloor: 0.004 };
      processor.onaudioprocess = (event) => {
        if (recorderRef.current !== rec) return;
        const channel = event.inputBuffer.getChannelData(0);
        const copy = new Float32Array(channel);
        rec.buffers.push(copy);
        let energy = 0;
        for (let i = 0; i < copy.length; i += 1) energy += copy[i] * copy[i];
        const rms = Math.sqrt(energy / Math.max(1, copy.length));
        const vad = vadRef.current;
        const threshold = Math.max(0.01, vad.noiseFloor * 2.8);
        if (rms > threshold) {
          vad.hasSpeech = true;
          vad.lastVoiceAt = Date.now();
        } else if (!vad.hasSpeech) {
          vad.noiseFloor = Math.max(0.002, vad.noiseFloor * 0.92 + rms * 0.08);
        }
        if (rec.ws && rec.ws.readyState === WebSocket.OPEN && !rec.wsFailed) {
          try {
            const pcm = encodePcm16(resampleTo16k(copy, rec.sampleRate));
            if (pcm.byteLength && rec.ws.bufferedAmount < 1_000_000) rec.ws.send(pcm);
          } catch {
            rec.wsFailed = true;
          }
        }
      };
      source.connect(processor);
      processor.connect(sink);
      sink.connect(context.destination);
      recorderRef.current = rec;
      stoppingRef.current = false;
      setRecording(true);
      setRecordingSeconds(0);
      setSilenceRemaining(Math.ceil((silenceTimeoutRef.current || 4000) / 1000));
      const startedAt = Date.now();
      if (timerRef.current) window.clearInterval(timerRef.current);
      timerRef.current = window.setInterval(() => {
        if (recorderRef.current !== rec) return;
        const nowMs = Date.now();
        setRecordingSeconds(Math.floor((nowMs - startedAt) / 1000));
        const vad = vadRef.current;
        const timeout = Math.max(1500, silenceTimeoutRef.current || 4000);
        if (vad.hasSpeech) {
          const silentFor = nowMs - vad.lastVoiceAt;
          setSilenceRemaining(Math.max(0, Math.ceil(Math.max(0, timeout - silentFor) / 1000)));
          if (silentFor >= timeout && !stoppingRef.current) {
            stoppingRef.current = true;
            void finishRef.current({ auto: true });
          }
        } else {
          setSilenceRemaining(Math.max(0, Math.ceil(timeout / 1000)));
        }
      }, 200);
    } catch (err: any) {
      setError(`Microphone unavailable: ${err?.name === 'NotAllowedError' ? 'permission was denied' : err?.message || 'unknown error'}`);
    }
  }, []);

  const toggleRecording = useCallback(async (): Promise<string | null> => {
    if (recorderRef.current) return stopRecording();
    await startRecording();
    return null;
  }, [startRecording, stopRecording]);

  return {
    status,
    refreshStatus,
    recording,
    recordingSeconds,
    transcribing,
    speaking,
    error,
    interimText,
    silenceRemaining,
    autoComplete,
    clearError: () => setError(''),
    clearAutoComplete: () => setAutoComplete(null),
    startRecording,
    stopRecording,
    toggleRecording,
    speak,
    stopSpeaking,
  };
}
