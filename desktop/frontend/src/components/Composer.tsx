import { useEffect, useRef, useState } from 'react';
import { Loader2, Mic, Paperclip, Send, Square, Volume2, VolumeX, X } from 'lucide-react';
import { formatError, post } from '../lib/api';
import type { Attachment, Message } from '../lib/types';
import type { useVoice } from '../hooks/useVoice';
import { formatBytes } from './Attachments';
import { Button } from './ui';

type VoiceController = ReturnType<typeof useVoice>;

export function Composer({
  roomId,
  voice,
  language,
  onLanguageChange,
  autoSpeak,
  onAutoSpeakChange,
  recipientId = 'all',
  voiceRecipientId,
  placeholder = 'Type a message, attach any file, or use the microphone…',
  dark = false,
  onSent,
  autoSendVoice = true,
}: {
  roomId: string;
  voice: VoiceController;
  language: string;
  onLanguageChange: (language: string) => void;
  autoSpeak: boolean;
  onAutoSpeakChange: (value: boolean) => void;
  recipientId?: string;
  voiceRecipientId?: string;
  placeholder?: string;
  dark?: boolean;
  onSent?: (message: Message) => void;
  autoSendVoice?: boolean;
}) {
  const [text, setText] = useState('');
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [uploading, setUploading] = useState(false);
  const [sending, setSending] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [localError, setLocalError] = useState('');
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const handledAutoRef = useRef(0);

  useEffect(() => {
    setText('');
    setAttachments([]);
    setLocalError('');
  }, [roomId]);

  useEffect(() => {
    const event = voice.autoComplete;
    if (!event || event.owner !== 'composer' || event.id === handledAutoRef.current) return;
    handledAutoRef.current = event.id;
    if (autoSendVoice) {
      void send(event.text, voiceRecipientId || recipientId);
    } else {
      setText((current) => (current ? `${current} ${event.text}` : event.text));
    }
    voice.clearAutoComplete();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [voice.autoComplete, autoSendVoice, voiceRecipientId, recipientId]);

  const adjustHeight = () => {
    const node = inputRef.current;
    if (!node) return;
    node.style.height = 'auto';
    node.style.height = `${Math.min(170, Math.max(24, node.scrollHeight))}px`;
  };

  const uploadFiles = async (files: File[]) => {
    if (!files.length) return;
    setUploading(true);
    setLocalError('');
    try {
      const uploaded: Attachment[] = [];
      for (const file of files) {
        const form = new FormData();
        form.append('file', file, file.name);
        const record = await post<Attachment>(`/api/rooms/${roomId}/attachments`, form);
        uploaded.push(record);
      }
      setAttachments((current) => [...current, ...uploaded]);
    } catch (err) {
      setLocalError(formatError(err));
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const send = async (overrideText?: string, targetRecipientId?: string) => {
    const content = (overrideText ?? text).trim();
    if (!content && attachments.length === 0) return false;
    if (sending) return false;
    setSending(true);
    setLocalError('');
    try {
      const body: Record<string, any> = {
        content: content || `Shared ${attachments.length} attachment(s).`,
        recipient_id: targetRecipientId || recipientId || 'all',
        attachment_ids: attachments.map((item) => item.id),
      };
      const message = await post<Message>(`/api/rooms/${roomId}/messages`, body);
      setText('');
      setAttachments([]);
      if (inputRef.current) inputRef.current.style.height = 'auto';
      onSent?.(message);
      return true;
    } catch (err) {
      setLocalError(formatError(err));
      return false;
    } finally {
      setSending(false);
    }
  };

  const handleMic = async () => {
    if (voice.recording) {
      const transcript = await voice.stopRecording();
      if (transcript) {
        if (autoSendVoice) {
          await send(transcript, voiceRecipientId || recipientId);
        } else {
          setText((current) => (current ? `${current} ${transcript}` : transcript));
        }
      }
      return;
    }
    if (voice.speaking) voice.stopSpeaking();
    await voice.startRecording('composer');
  };

  const errorText = localError || voice.error;

  return (
    <div
      className={`nf-composer ${dark ? 'dark' : ''} ${dragging ? 'dragging' : ''}`}
      onDragOver={(event) => {
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => {
        event.preventDefault();
        setDragging(false);
        void uploadFiles(Array.from(event.dataTransfer.files || []));
      }}
    >
      {attachments.length > 0 && (
        <div className="nf-composer-attachments">
          {attachments.map((item) => (
            <span className="nf-pending-attachment" key={item.id}>
              <Paperclip size={12} /> <span className="truncate">{item.name}</span> <small>{formatBytes(item.size)}</small>
              <button type="button" aria-label={`Remove ${item.name}`} onClick={() => setAttachments((current) => current.filter((entry) => entry.id !== item.id))}><X size={12} /></button>
            </span>
          ))}
        </div>
      )}
      {errorText && (
        <div className="nf-composer-error" role="alert">
          <span>{errorText}</span>
          <button type="button" onClick={() => { setLocalError(''); voice.clearError(); }} aria-label="Dismiss voice or upload error"><X size={12} /></button>
        </div>
      )}
      <div className="nf-composer-box">
        <textarea
          ref={inputRef}
          className="nf-composer-input"
          value={voice.recording ? voice.interimText : text}
          rows={1}
          dir="auto"
          placeholder={voice.recording ? 'در حال شنیدن… حرف بزنید، متن همین‌جا تایپ می‌شود' : placeholder}
          aria-label="Message"
          readOnly={voice.recording}
          onChange={(event) => {
            setText(event.target.value);
            adjustHeight();
          }}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              void send();
            }
          }}
        />
        <div className="nf-composer-tools">
          <button type="button" className="nf-icon-btn" onClick={() => fileRef.current?.click()} disabled={uploading} aria-label="Attach files" title="Attach any file">
            {uploading ? <Loader2 size={17} className="spin" /> : <Paperclip size={17} />}
          </button>
          <input ref={fileRef} type="file" multiple hidden onChange={(event) => void uploadFiles(Array.from(event.target.files || []))} />
          <button
            type="button"
            className={`nf-icon-btn nf-mic-btn ${voice.recording ? 'recording' : ''} ${voice.transcribing ? 'busy' : ''}`}
            onClick={() => void handleMic()}
            disabled={voice.transcribing}
            aria-label={voice.recording ? 'Stop recording and transcribe' : 'Start voice input'}
            title={voice.recording ? 'Stop and transcribe' : 'Talk to the room'}
          >
            {voice.transcribing ? <Loader2 size={17} className="spin" /> : voice.recording ? <Square size={15} /> : <Mic size={17} />}
            {voice.recording && <span className="nf-mic-timer">{voice.recordingSeconds}s</span>}
          </button>
          <div className="nf-lang-toggle" role="group" aria-label="Speech language">
            <button type="button" className={language === 'fa' ? 'active' : ''} onClick={() => onLanguageChange('fa')} title="فارسی">فا</button>
            <button type="button" className={language === 'en' ? 'active' : ''} onClick={() => onLanguageChange('en')} title="English">EN</button>
          </div>
          <button type="button" className={`nf-icon-btn ${autoSpeak ? 'active' : ''}`} onClick={() => { onAutoSpeakChange(!autoSpeak); if (autoSpeak) voice.stopSpeaking(); }} aria-label={autoSpeak ? 'Turn spoken replies off' : 'Turn spoken replies on'} title={autoSpeak ? 'Spoken replies are on' : 'Spoken replies are off'}>
            {autoSpeak ? <Volume2 size={17} /> : <VolumeX size={17} />}
          </button>
          <Button variant="accent" size="sm" className="nf-send-btn" loading={sending} disabled={(!text.trim() && attachments.length === 0) || uploading || voice.recording} onClick={() => void send()} aria-label="Send message">
            <Send size={15} />
          </Button>
        </div>
      </div>
      <div className="nf-composer-hint">
        {voice.recording
          ? `ضبط زنده… ${voice.recordingSeconds}s · ${voice.silenceRemaining !== null && voice.silenceRemaining !== undefined ? `ارسال خودکار بعد از ${voice.silenceRemaining} ثانیه سکوت` : 'با سکوت خودکار ارسال می‌شود'} · برای پایان زودتر دکمهٔ میکروفون را بزنید`
          : voice.transcribing
            ? 'در حال تبدیل گفتار به متن…'
            : 'Enter to send · Shift+Enter for a new line · voice auto-sends after 4s silence'}
      </div>
    </div>
  );
}
