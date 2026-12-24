import { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { AlertTriangle, Download, FileText, Film, Loader2, Music, Paperclip, X, ZoomIn, ZoomOut } from 'lucide-react';
import { downloadFile, fetchBlobUrl, fetchTextFile, formatError, withToken } from '../lib/api';
import type { Attachment } from '../lib/types';
import { MarkdownView } from './MarkdownView';

export function formatBytes(size: number): string {
  if (!Number.isFinite(size) || size <= 0) return '0 B';
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(2)} MB`;
}

const TEXT_EXTENSIONS = new Set([
  'md', 'markdown', 'txt', 'log', 'json', 'csv', 'tsv', 'xml', 'yaml', 'yml', 'ini', 'cfg', 'conf', 'toml',
  'py', 'js', 'jsx', 'ts', 'tsx', 'css', 'html', 'htm', 'sql', 'sh', 'ps1', 'bat', 'cmd', 'mq5', 'mq4', 'mqh', 'set',
]);

function isMarkdown(att: Attachment): boolean {
  return /\.(md|markdown)$/i.test(att.name) || att.mime === 'text/markdown';
}

function isTextAttachment(att: Attachment): boolean {
  const mime = (att.mime || '').toLowerCase();
  const ext = (att.name.split('.').pop() || '').toLowerCase();
  return mime.startsWith('text/') || ['application/json', 'application/xml', 'application/javascript', 'application/x-yaml'].includes(mime) || TEXT_EXTENSIONS.has(ext);
}

function attachmentDownloadPath(att: Attachment): string {
  return att.download_url || `${att.url.replace(/\/$/, '')}/download`;
}

interface PreviewState {
  att: Attachment;
  loading: boolean;
  error?: string;
  text?: string;
  blobUrl?: string;
  zoomed?: boolean;
}

export function AttachmentList({ attachments, tone = 'light' }: { attachments?: Attachment[]; tone?: 'light' | 'dark' }) {
  const [preview, setPreview] = useState<PreviewState | null>(null);
  const [downloadingId, setDownloadingId] = useState('');
  const [actionError, setActionError] = useState('');

  useEffect(() => {
    return () => {
      if (preview?.blobUrl) URL.revokeObjectURL(preview.blobUrl);
    };
  }, [preview?.blobUrl]);

  useEffect(() => {
    if (!preview) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setPreview(null);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [preview]);

  if (!attachments || attachments.length === 0) return null;

  const download = async (att: Attachment) => {
    setDownloadingId(att.id);
    setActionError('');
    try {
      await downloadFile(attachmentDownloadPath(att), att.name);
    } catch (err) {
      setActionError(`دانلود «${att.name}» انجام نشد: ${formatError(err)}`);
    } finally {
      setDownloadingId('');
    }
  };

  const openPreview = async (att: Attachment) => {
    setActionError('');
    setPreview({ att, loading: true, zoomed: false });
    try {
      if (isTextAttachment(att)) {
        const text = await fetchTextFile(att.url);
        setPreview((current) => (current?.att.id === att.id ? { ...current, loading: false, text } : current));
        return;
      }
      if (['image', 'pdf', 'audio', 'video'].includes(att.kind)) {
        const blobUrl = await fetchBlobUrl(att.url);
        setPreview((current) => (current?.att.id === att.id ? { ...current, loading: false, blobUrl } : current));
        return;
      }
      setPreview((current) => (current?.att.id === att.id ? { ...current, loading: false } : current));
    } catch (err) {
      setPreview((current) => (current?.att.id === att.id ? { ...current, loading: false, error: formatError(err) } : current));
    }
  };

  const closePreview = () => {
    if (preview?.blobUrl) URL.revokeObjectURL(preview.blobUrl);
    setPreview(null);
  };

  const renderPreviewBody = () => {
    if (!preview) return null;
    if (preview.loading) {
      return (
        <div className="nf-att-preview-state">
          <Loader2 size={20} className="spin" />
          <span>در حال باز کردن فایل…</span>
        </div>
      );
    }
    if (preview.error) {
      return (
        <div className="nf-att-preview-state error" role="alert">
          <AlertTriangle size={18} />
          <span>{preview.error}</span>
          <button type="button" className="btn btn-sm btn-accent" onClick={() => void download(preview.att)}>دانلود فایل</button>
        </div>
      );
    }
    if (preview.text !== undefined) {
      return isMarkdown(preview.att) ? (
        <div className="nf-att-preview-md"><MarkdownView text={preview.text} /></div>
      ) : (
        <pre className="nf-att-preview-text mono" dir="ltr">{preview.text}</pre>
      );
    }
    if (preview.blobUrl && preview.att.kind === 'image') {
      return (
        <button
          type="button"
          className={`nf-att-preview-image-btn ${preview.zoomed ? 'zoomed' : ''}`}
          onClick={() => setPreview((current) => (current ? { ...current, zoomed: !current.zoomed } : current))}
          title={preview.zoomed ? 'برای کوچک‌کردن دوباره کلیک کن' : 'برای بزرگ‌نمایی کلیک کن'}
          aria-label={preview.zoomed ? 'کوچک‌کردن تصویر' : 'بزرگ‌نمایی تصویر'}
        >
          <img className="nf-att-preview-image" src={preview.blobUrl} alt={preview.att.name} />
        </button>
      );
    }
    if (preview.blobUrl && preview.att.kind === 'pdf') {
      return <iframe className="nf-att-preview-frame" src={preview.blobUrl} title={preview.att.name} />;
    }
    if (preview.blobUrl && preview.att.kind === 'audio') {
      return <audio className="nf-att-preview-audio" controls autoPlay src={preview.blobUrl} />;
    }
    if (preview.blobUrl && preview.att.kind === 'video') {
      return <video className="nf-att-preview-video" controls src={preview.blobUrl} />;
    }
    return (
      <div className="nf-att-preview-state">
        <FileText size={26} />
        <span>پیش‌نمایش داخل برنامه برای این نوع فایل ممکن نیست؛ می‌توانی همان‌جا دانلودش کنی.</span>
        <button type="button" className="btn btn-accent" onClick={() => void download(preview.att)}>دانلود فایل</button>
      </div>
    );
  };

  return (
    <>
      <div className={`nf-attachments nf-attachments-${tone}`}>
        {attachments.map((att) => {
          const media = withToken(att.url);
          if (att.kind === 'image') {
            return (
              <div key={att.id} className="nf-attachment-image">
                <button type="button" className="nf-attachment-media-btn" onClick={() => void openPreview(att)} aria-label={`باز کردن ${att.name}`} title={`${att.name} · ${formatBytes(att.size)}`}>
                  <img src={media} alt={att.name} loading="lazy" />
                </button>
                <div className="nf-attachment-caption">
                  <button type="button" className="nf-attachment-name-btn" onClick={() => void openPreview(att)} title={att.name}>{att.name}</button>
                  <button type="button" className="nf-attachment-mini-dl" onClick={() => void download(att)} disabled={downloadingId === att.id} aria-label={`دانلود ${att.name}`} title="دانلود">
                    {downloadingId === att.id ? <Loader2 size={12} className="spin" /> : <Download size={12} />}
                  </button>
                </div>
              </div>
            );
          }
          if (att.kind === 'audio') {
            return (
              <div key={att.id} className="nf-attachment-audio">
                <div className="nf-attachment-audio-head">
                  <span className="nf-attachment-name"><Music size={13} /> {att.name}</span>
                  <button type="button" className="nf-attachment-mini-dl" onClick={() => void download(att)} disabled={downloadingId === att.id} aria-label={`دانلود ${att.name}`} title="دانلود">
                    <Download size={12} />
                  </button>
                </div>
                <audio controls preload="none" src={media} />
              </div>
            );
          }
          if (att.kind === 'video') {
            return (
              <div key={att.id} className="nf-attachment-video">
                <video controls preload="metadata" src={media} />
                <span className="nf-attachment-caption"><Film size={12} /> {att.name} · {formatBytes(att.size)}
                  <button type="button" className="nf-attachment-mini-dl" onClick={() => void download(att)} disabled={downloadingId === att.id} aria-label={`دانلود ${att.name}`} title="دانلود"><Download size={12} /></button>
                </span>
              </div>
            );
          }
          const Icon = att.kind === 'pdf' ? FileText : Paperclip;
          return (
            <div key={att.id} className="nf-attachment-file">
              <button type="button" className="nf-attachment-main" onClick={() => void openPreview(att)} title={`باز کردن ${att.name}`}>
                <span className="nf-attachment-icon"><Icon size={16} /></span>
                <span className="nf-attachment-meta">
                  <strong>{att.name}</strong>
                  <small>{att.kind === 'pdf' ? 'PDF' : (att.mime || 'file')} · {formatBytes(att.size)}</small>
                </span>
              </button>
              <button type="button" className="nf-attachment-dl" onClick={() => void download(att)} disabled={downloadingId === att.id} aria-label={`دانلود ${att.name}`} title="دانلود">
                {downloadingId === att.id ? <Loader2 size={14} className="spin" /> : <Download size={14} />}
              </button>
            </div>
          );
        })}
      </div>
      {actionError && <div className="nf-attachment-error" role="alert">{actionError}</div>}
      {preview && createPortal(
        <div className="nf-att-preview-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) closePreview(); }}>
          <div className={`nf-att-preview-panel ${preview.zoomed ? 'zoomed' : ''}`} role="dialog" aria-modal="true" aria-label={`پیش‌نمایش ${preview.att.name}`}>
            <header className="nf-att-preview-head">
              <div className="grow">
                <strong>{preview.att.name}</strong>
                <small>{preview.att.kind === 'pdf' ? 'PDF' : (preview.att.mime || 'file')} · {formatBytes(preview.att.size)}</small>
              </div>
              {preview.att.kind === 'image' && preview.blobUrl && (
                <button type="button" className="btn btn-sm" onClick={() => setPreview((current) => (current ? { ...current, zoomed: !current.zoomed } : current))} aria-label={preview.zoomed ? 'کوچک‌کردن تصویر' : 'بزرگ‌نمایی تصویر'}>
                  {preview.zoomed ? <ZoomOut size={13} /> : <ZoomIn size={13} />} {preview.zoomed ? 'کوچک‌تر' : 'بزرگ‌تر'}
                </button>
              )}
              <button type="button" className="btn btn-sm btn-accent" onClick={() => void download(preview.att)} disabled={downloadingId === preview.att.id}>
                {downloadingId === preview.att.id ? <Loader2 size={13} className="spin" /> : <Download size={13} />} دانلود
              </button>
              <button type="button" className="btn btn-sm btn-ghost btn-icon" onClick={closePreview} aria-label="بستن پیش‌نمایش"><X size={16} /></button>
            </header>
            <div className="nf-att-preview-body">{renderPreviewBody()}</div>
          </div>
        </div>,
        document.body,
      )}
    </>
  );
}
