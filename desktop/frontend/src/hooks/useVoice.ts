import { useCallback, useEffect, useRef, useState } from 'react';
import { formatError, get, post, TOKEN } from '../lib/api';
import type { VoiceStatus } from '../lib/types';

/** Strip markdown / directives so speech sounds natural. */
export function speechText(input: string): string {
  return (input || '')
    .replace(/```[\s\S]*?```/g, ' code block. ')
    .replace(/\[\[[^\]]+\]\]/g, ' ')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/[`*_>#~|]/g, '')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 2200);
}

type SpeakOptions = {
  language?: string;
  voice?: string;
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
  const clean = speechText(text);
  if (!clean) return false;
  stopAllSpeech();
  const token = ++speakToken;
  const language = (options.language || 'fa').toLowerCase().startsWith('en') ? 'en' : 'fa';
  options.onStart?.();
  try {
    const response = await fetch('/api/voice/tts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Studio-Token': TOKEN },
      body: JSON.stringify({ text: clean, language, voice: options.voice || '' }),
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
        // Autoplay blocked or decoding failure: fall back to system speech.
        finish();
      });
      // Some environments do not emit ended for very short clips.
      window.setTimeout(finish, Math.min(120000, 6000 + clean.length * 90));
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
    const ok = browserFallbackSpeak(clean, language, token, options.onEnd);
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

export function useVoice(defaults: { language?: string; voice?: string } = {}) {
  const [status, setStatus] = useState<VoiceStatus | null>(null);
  const [recording, setRecording] = useState(false);
  const [recordingSeconds, setRecordingSeconds] = useState(0);
  const [transcribing, setTranscribing] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [error, setError] = useState('');
  const languageRef = useRef(defaults.language || 'fa');
  const voiceRef = useRef(defaults.voice || '');
  languageRef.current = defaults.language || 'fa';
  voiceRef.current = defaults.voice || '';

  const recorderRef = useRef<{
    stream: MediaStream;
    context: AudioContext;
    source: MediaStreamAudioSourceNode;
    processor: ScriptProcessorNode;
    sink: GainNode;
    buffers: Float32Array[];
    sampleRate: number;
  } | null>(null);
  const timerRef = useRef<number | undefined>(undefined);
  const mountedRef = useRef(true);

  const refreshStatus = useCallback(async () => {
    try {
      const next = await get<VoiceStatus>('/api/voice/status');
      if (mountedRef.current) setStatus(next);
      return next;
    } catch {
      return null;
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    void refreshStatus();
    return () => {
      mountedRef.current = false;
      if (timerRef.current) window.clearInterval(timerRef.current);
      const rec = recorderRef.current;
      if (rec) {
        try {
          rec.processor.disconnect();
          rec.source.disconnect();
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

  const speak = useCallback(async (text: string, options: { language?: string; voice?: string } = {}) => {
    const language = options.language || languageRef.current;
    const voice = options.voice ?? voiceRef.current;
    return speakNeural(text, {
      language,
      voice,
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

  const stopRecording = useCallback(async (): Promise<string | null> => {
    const rec = recorderRef.current;
    if (!rec) return null;
    recorderRef.current = null;
    setRecording(false);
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
    const total = rec.buffers.reduce((sum, item) => sum + item.length, 0);
    const merged = new Float32Array(total);
    let offset = 0;
    for (const chunk of rec.buffers) {
      merged.set(chunk, offset);
      offset += chunk.length;
    }
    if (total < 1600) {
      setError('Recording was too short. Tap the microphone and speak for a moment.');
      return null;
    }
    const wav = encodeWav(resampleTo16k(merged, rec.sampleRate));
    setTranscribing(true);
    setError('');
    try {
      const form = new FormData();
      form.append('file', wav, 'recording.wav');
      form.append('language', languageRef.current === 'en' ? 'en' : 'fa');
      const result = await post<{ ok: boolean; text: string; empty?: boolean }>('/api/voice/transcribe', form);
      setTranscribing(false);
      if (!result.text) {
        setError('No speech was recognized. Try again closer to the microphone.');
        return null;
      }
      return result.text;
    } catch (err) {
      setTranscribing(false);
      setError(formatError(err));
      void refreshStatus();
      return null;
    }
  }, [refreshStatus]);

  const startRecording = useCallback(async () => {
    if (recorderRef.current) return;
    setError('');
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
      const buffers: Float32Array[] = [];
      processor.onaudioprocess = (event) => {
        const channel = event.inputBuffer.getChannelData(0);
        buffers.push(new Float32Array(channel));
      };
      source.connect(processor);
      processor.connect(sink);
      sink.connect(context.destination);
      recorderRef.current = { stream, context, source, processor, sink, buffers, sampleRate: context.sampleRate };
      setRecording(true);
      setRecordingSeconds(0);
      const startedAt = Date.now();
      if (timerRef.current) window.clearInterval(timerRef.current);
      timerRef.current = window.setInterval(() => setRecordingSeconds(Math.floor((Date.now() - startedAt) / 1000)), 250);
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
    clearError: () => setError(''),
    startRecording,
    stopRecording,
    toggleRecording,
    speak,
    stopSpeaking,
  };
}
