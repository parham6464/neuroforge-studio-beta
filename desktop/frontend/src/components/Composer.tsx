import { type ClipboardEvent, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { AtSign, Brain, Download, FileText, Film, Loader2, Mic, Paperclip, Play, Redo2, Send, Square, Undo2, Volume2, VolumeX, X, ZoomIn } from 'lucide-react';
import { downloadFile, formatError, post, withToken } from '../lib/api';
import type { Agent, Attachment, Message } from '../lib/types';
import type { useVoice } from '../hooks/useVoice';
import { formatBytes } from './Attachments';
import { Button } from './ui';
import { MemoryViewer } from './MemoryViewer';

type VoiceController = ReturnType<typeof useVoice>;

function pastedImageName(file: File, index: number): string {
  const mime = (file.type || 'image/png').toLowerCase();
  const ext = mime.includes('jpeg') ? 'jpg' : mime.includes('webp') ? 'webp' : mime.includes('gif') ? 'gif' : 'png';
  const raw = (file.name || '').trim();
  if (raw && raw.includes('.') && !/^image\.(png|jpe?g|webp|gif)$/i.test(raw)) return raw;
  return `pasted-image-${Date.now()}-${index + 1}.${ext}`;
}

export function Composer({
  roomId,
  voice,
  language,
  onLanguageChange,
  autoSpeak,
  onAutoSpeakChange,
  recipientId = 'all',
  voiceRecipientId,
  placeholder = 'Type a message, attach any file, or use the microphone.',
  dark = false,
  onSent,
  autoSendVoice = true,
  agents = [],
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
  agents?: Agent[];
}) {
  const [text, setText] = useState('');
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [uploading, setUploading] = useState(false);
  const [sending, setSending] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [localError, setLocalError] = useState('');
  const [undoCount, setUndoCount] = useState(0);
  const [redoCount, setRedoCount] = useState(0);
  const [mention, setMention] = useState<{ start: number; query: string; index: number } | null>(null);
  const [previewAttachment, setPreviewAttachment] = useState<Attachment | null>(null);
  const [memoryOpen, setMemoryOpen] = useState(false);
  const [previewZoom, setPreviewZoom] = useState(false);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const handledAutoRef = useRef(0);
  const historyRef = useRef<string[]>([]);
  const redoRef = useRef<string[]>([]);
  const textRef = useRef('');

  const syncHistoryState = () => {
    setUndoCount(historyRef.current.length);
    setRedoCount(redoRef.current.length);
  };

  const setTextWithHistory = (next: string, push = true) => {
    const current = textRef.current;
    if (push && next !== current) {
      if (historyRef.current[historyRef.current.length - 1] !== current) historyRef.current.push(current);
      if (historyRef.current.length > 200) historyRef.current = historyRef.current.slice(-200);
      redoRef.current = [];
    }
    textRef.current = next;
    setText(next);
    syncHistoryState();
  };

  useEffect(() => {
    setText('');
    textRef.current = '';
    setAttachments([]);
    setPreviewAttachment(null);
    setLocalError('');
    historyRef.current = [];
    redoRef.current = [];
    setMention(null);
    syncHistoryState();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [roomId]);

  useEffect(() => {
    const event = voice.autoComplete;
    if (!event || event.owner !== 'composer' || event.id === handledAutoRef.current) return;
    handledAutoRef.current = event.id;
    if (autoSendVoice) {
      void send(event.text, voiceRecipientId || recipientId);
    } else {
      setTextWithHistory(textRef.current ? `${textRef.current} ${event.text}` : event.text);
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
      for (let index = 0; index < files.length; index += 1) {
        const raw = files[index];
        const file = raw.type.startsWith('image/') && (!raw.name || /^image\.(png|jpe?g|webp|gif)$/i.test(raw.name) || !raw.name.includes('.'))
          ? new File([raw], pastedImageName(raw, index), { type: raw.type })
          : raw;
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
    const content = (overrideText ?? textRef.current).trim();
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
      setTextWithHistory('', false);
      historyRef.current = [];
      redoRef.current = [];
      setMention(null);
      syncHistoryState();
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

  const updateMentionFromInput = (value: string, cursor: number) => {
    const before = value.slice(0, cursor);
    const match = before.match(/(?:^|\s)@([\w\u0600-\u06FF-]*)$/);
    if (!match) {
      setMention(null);
      return;
    }
    setMention((current) => ({ start: cursor - match[1].length - 1, query: match[1], index: current?.query === match[1] ? Math.min(current.index, Math.max(0, mentionCandidates.length - 1)) : 0 }));
  };

  const mentionCandidates = useMemo(() => {
    if (!mention) return [];
    const query = mention.query.trim().toLowerCase();
    return agents
      .filter((agent) => !agent.internal)
      .filter((agent) => !query || agent.name.toLowerCase().includes(query) || String(agent.role || '').toLowerCase().includes(query) || String(agent.model || '').toLowerCase().includes(query))
      .slice(0, 7);
  }, [agents, mention]);

  const chooseMention = (agent: Agent) => {
    const node = inputRef.current;
    if (!node || !mention) return;
    const value = textRef.current;
    const cursor = node.selectionStart ?? value.length;
    const next = `${value.slice(0, mention.start)}@${agent.name} ${value.slice(cursor)}`;
    setTextWithHistory(next);
    setMention(null);
    const nextCursor = mention.start + agent.name.length + 2;
    window.requestAnimationFrame(() => {
      node.focus();
      node.setSelectionRange(nextCursor, nextCursor);
      adjustHeight();
    });
  };

  const undo = () => {
    if (!historyRef.current.length) return;
    const current = textRef.current;
    const previous = historyRef.current.pop() as string;
    redoRef.current.push(current);
    textRef.current = previous;
    setText(previous);
    syncHistoryState();
    window.requestAnimationFrame(() => {
      const node = inputRef.current;
      if (!node) return;
      node.focus();
      node.setSelectionRange(previous.length, previous.length);
      setMention(null);
      adjustHeight();
    });
  };

  const redo = () => {
    if (!redoRef.current.length) return;
    const current = textRef.current;
    const next = redoRef.current.pop() as string;
    historyRef.current.push(current);
    textRef.current = next;
    setText(next);
    syncHistoryState();
    window.requestAnimationFrame(() => {
      const node = inputRef.current;
      if (!node) return;
      node.focus();
      node.setSelectionRange(next.length, next.length);
      setMention(null);
      adjustHeight();
    });
  };

  const handlePaste = (event: ClipboardEvent<HTMLTextAreaElement>) => {
    const items = Array.from(event.clipboardData?.items || []);
    const imageFiles = items
      .filter((item) => item.kind === 'file' && String(item.type || '').startsWith('image/'))
      .map((item) => item.getAsFile())
      .filter((file): file is File => Boolean(file));
    if (!imageFiles.length) return;
    event.preventDefault();
    void uploadFiles(imageFiles.map((file, index) => new File([file], pastedImageName(file, index), { type: file.type || 'image/png' })));
  };

  const handleMic = async () => {
    if (voice.recording) {
      const transcript = await voice.stopRecording();
      if (transcript) {
        if (autoSendVoice) {
          await send(transcript, voiceRecipientId || recipientId);
        } else {
          setTextWithHistory(textRef.current ? `${textRef.current} ${transcript}` : transcript);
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
      {mention && mentionCandidates.length > 0 && (
        <div className="nf-mention-menu" role="listbox" aria-label="منشن ایجنت">
          <div className="nf-mention-head"><AtSign size={12} /> منشن ایجنت در چت <span>با کلیک یا Enter اضافه کن</span></div>
          {mentionCandidates.map((agent, index) => (
            <button
              type="button"
              role="option"
              aria-selected={index === mention.index}
              key={agent.id}
              className={`nf-mention-item ${index === mention.index ? 'active' : ''}`}
              onMouseDown={(event) => { event.preventDefault(); chooseMention(agent); }}
              onMouseEnter={() => setMention((current) => (current ? { ...current, index } : current))}
            >
              <span className="nf-mention-avatar">{agent.super_agent ? '♛' : agent.name.slice(0, 1).toUpperCase()}</span>
              <span className="grow"><strong>{agent.name}</strong><small>{agent.role} · {agent.model || agent.engine}</small></span>
              <span className={`nf-live-dot ${agent.status === 'working' ? '' : 'off'}`} />
            </button>
          ))}
        </div>
      )}
      {attachments.length > 0 && (
        <div className="nf-composer-attachments nf-pending-grid" data-testid="pending-attachments" aria-label={`${attachments.length} attachment(s) ready to send`}>
          {attachments.map((item) => {
            const mediaUrl = withToken(item.url);
            const kind = item.kind || (String(item.mime || '').startsWith('image/') ? 'image' : String(item.mime || '').startsWith('video/') ? 'video' : String(item.mime || '').startsWith('audio/') ? 'audio' : 'file');
            return (
              <div className={`nf-pending-card nf-pending-${kind}`} key={item.id} data-testid="pending-attachment-card" data-kind={kind} data-name={item.name}>
                <button
                  type="button"
                  className="nf-pending-preview"
                  title={`Open preview: ${item.name}`}
                  aria-label={`Preview ${item.name}`}
                  onClick={() => {
                    if (kind === 'image' || kind === 'video' || kind === 'audio') {
                      setPreviewZoom(false);
                      setPreviewAttachment(item);
                    } else {
                      window.open(mediaUrl, '_blank', 'noopener');
                    }
                  }}
                >
                  {kind === 'image' && <img src={mediaUrl} alt={item.name} loading="lazy" />}
                  {kind === 'video' && (
                    <>
                      <video src={mediaUrl} muted preload="metadata" />
                      <span className="nf-pending-play"><Play size={15} /></span>
                    </>
                  )}
                  {kind === 'audio' && <span className="nf-pending-file-icon"><Volume2 size={18} /></span>}
                  {kind === 'file' && <span className="nf-pending-file-icon">{/pdf$/i.test(item.name) ? <FileText size={18} /> : <Paperclip size={18} />}</span>}
                  {kind === 'image' && <span className="nf-pending-zoom"><ZoomIn size={12} /></span>}
                </button>
                <div className="nf-pending-meta">
                  <strong className="truncate" title={item.name}>{item.name}</strong>
                  <small>{kind.toUpperCase()} · {formatBytes(item.size)}</small>
                </div>
                <button
                  type="button"
                  className="nf-pending-remove"
                  aria-label={`Remove ${item.name}`}
                  title="Remove from message"
                  data-testid="pending-remove"
                  onClick={() => setAttachments((current) => current.filter((entry) => entry.id !== item.id))}
                >
                  <X size={13} />
                </button>
              </div>
            );
          })}
          <span className="nf-pending-count">{attachments.length} فایل آمادهٔ ارسال — قبل از Send بررسی کن</span>
        </div>
      )}
      {previewAttachment && createPortal(
        <div className="nf-att-preview-backdrop nf-pending-lightbox" role="presentation" data-testid="pending-lightbox" onMouseDown={(event) => { if (event.target === event.currentTarget) setPreviewAttachment(null); }}>
          <div className={`nf-att-preview-panel ${previewZoom ? 'zoomed' : ''}`} role="dialog" aria-modal="true" aria-label={`Attachment preview ${previewAttachment.name}`}>
            <header className="nf-att-preview-head">
              <div className="grow">
                <strong>{previewAttachment.name}</strong>
                <small>{(previewAttachment.mime || previewAttachment.kind || 'file')} · {formatBytes(previewAttachment.size)} — هنوز ارسال نشده</small>
              </div>
              {previewAttachment.kind === 'image' && (
                <button type="button" className="btn btn-sm" onClick={() => setPreviewZoom((value) => !value)} aria-label="Toggle zoom" data-testid="pending-lightbox-zoom"><ZoomIn size={13} /> {previewZoom ? 'کوچک‌تر' : 'بزرگ‌نمایی'}</button>
              )}
              <button type="button" className="btn btn-sm" onClick={() => void downloadFile(previewAttachment.download_url || `${previewAttachment.url.replace(/\/$/, '')}/download`, previewAttachment.name)}><Download size={13} /> دانلود</button>
              <button type="button" className="btn btn-sm btn-ghost btn-icon" onClick={() => setPreviewAttachment(null)} aria-label="Close preview"><X size={16} /></button>
            </header>
            <div className="nf-att-preview-body">
              {previewAttachment.kind === 'image' && (
                <button type="button" className={`nf-att-preview-image-btn ${previewZoom ? 'zoomed' : ''}`} onClick={() => setPreviewZoom((value) => !value)} title="Click to zoom"><img className="nf-att-preview-image" src={withToken(previewAttachment.url)} alt={previewAttachment.name} /></button>
              )}
              {previewAttachment.kind === 'video' && <video className="nf-att-preview-video" controls autoPlay src={withToken(previewAttachment.url)} />}
              {previewAttachment.kind === 'audio' && <audio className="nf-att-preview-audio" controls autoPlay src={withToken(previewAttachment.url)} />}
            </div>
          </div>
        </div>,
        document.body,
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
          placeholder={voice.recording ? 'در حال ضبط… دوباره بزن تا متوقف شود.' : placeholder}
          aria-label="Message"
          readOnly={voice.recording}
          onChange={(event) => {
            const next = event.target.value;
            setTextWithHistory(next);
            updateMentionFromInput(next, event.target.selectionStart ?? next.length);
            adjustHeight();
          }}
          onClick={(event) => updateMentionFromInput(textRef.current, event.currentTarget.selectionStart ?? 0)}
          onPaste={handlePaste}
          onKeyDown={(event) => {
            const mod = event.ctrlKey || event.metaKey;
            if (mod && event.key.toLowerCase() === 'z' && !event.shiftKey) {
              event.preventDefault();
              undo();
              return;
            }
            if (mod && (event.key.toLowerCase() === 'y' || (event.shiftKey && event.key.toLowerCase() === 'z'))) {
              event.preventDefault();
              redo();
              return;
            }
            if (mention && mentionCandidates.length) {
              if (event.key === 'ArrowDown') {
                event.preventDefault();
                setMention((current) => (current ? { ...current, index: (current.index + 1) % mentionCandidates.length } : current));
                return;
              }
              if (event.key === 'ArrowUp') {
                event.preventDefault();
                setMention((current) => (current ? { ...current, index: (current.index - 1 + mentionCandidates.length) % mentionCandidates.length } : current));
                return;
              }
              if (event.key === 'Enter' || event.key === 'Tab') {
                event.preventDefault();
                chooseMention(mentionCandidates[mention.index] || mentionCandidates[0]);
                return;
              }
              if (event.key === 'Escape') {
                event.preventDefault();
                setMention(null);
                return;
              }
            }
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              void send();
            }
          }}
        />
        <div className="nf-composer-tools">
          <button type="button" className="nf-icon-btn" onClick={() => fileRef.current?.click()} disabled={uploading} aria-label="Attach files" title="Attach any file (or paste an image with Ctrl+V)">
            {uploading ? <Loader2 size={17} className="spin" /> : <Paperclip size={17} />}
          </button>
          <input ref={fileRef} type="file" multiple hidden onChange={(event) => void uploadFiles(Array.from(event.target.files || []))} />
          <button
            type="button"
            className="nf-icon-btn"
            onClick={() => {
              const node = inputRef.current;
              if (!node) return;
              const start = node.selectionStart ?? textRef.current.length;
              const next = `${textRef.current.slice(0, start)}@${textRef.current.slice(start)}`;
              setTextWithHistory(next);
              node.focus();
              window.requestAnimationFrame(() => {
                const cursor = start + 1;
                node.setSelectionRange(cursor, cursor);
                updateMentionFromInput(next, cursor);
              });
            }}
            aria-label="Mention an agent"
            title="منشن ایجنت با @"
          >
            <AtSign size={16} />
          </button>
          <button type="button" className="nf-icon-btn" onClick={() => setMemoryOpen(true)} aria-label="Open memory viewer" title="مشاهدهٔ حافظه‌ها (Studio vault + NeuroForge memory)" data-testid="composer-memory-btn"><Brain size={16} /></button>
          <button type="button" className="nf-icon-btn" onClick={undo} disabled={!undoCount} aria-label="Undo typing (Ctrl+Z)" title="Undo (Ctrl+Z)"><Undo2 size={16} /></button>
          <button type="button" className="nf-icon-btn" onClick={redo} disabled={!redoCount} aria-label="Redo typing (Ctrl+Y)" title="Redo (Ctrl+Y)"><Redo2 size={16} /></button>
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
            <button type="button" className={language === 'fa' ? 'active' : ''} onClick={() => onLanguageChange('fa')} title="فارسی">FA</button>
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
      <MemoryViewer open={memoryOpen} onClose={() => setMemoryOpen(false)} />
      <div className="nf-composer-hint">
        {voice.recording
          ? `در حال ضبط… ${voice.recordingSeconds}s — دوباره بزن تا متوقف و ارسال شود${voice.silenceRemaining !== null && voice.silenceRemaining !== undefined ? ` · سکوت تا ارسال: ${voice.silenceRemaining} ثانیه` : ''}`
          : voice.transcribing
            ? 'در حال تبدیل صدا به متن…'
            : 'Enter ارسال · Shift+Enter خط جدید · @ منشن ایجنت · Ctrl+V چسباندن عکس · Ctrl+Z برگشت'}
      </div>
    </div>
  );
}
