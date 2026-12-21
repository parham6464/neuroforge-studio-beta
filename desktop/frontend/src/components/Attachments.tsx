import { Download, FileText, Film, Music, Paperclip } from 'lucide-react';
import { withToken } from '../lib/api';
import type { Attachment } from '../lib/types';

export function formatBytes(size: number): string {
  if (!Number.isFinite(size) || size <= 0) return '0 B';
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(2)} MB`;
}

export function AttachmentList({ attachments, tone = 'light' }: { attachments?: Attachment[]; tone?: 'light' | 'dark' }) {
  if (!attachments || attachments.length === 0) return null;
  return (
    <div className={`nf-attachments nf-attachments-${tone}`}>
      {attachments.map((att) => {
        const media = withToken(att.url);
        const download = withToken(att.download_url || `${att.url}?download=1`);
        if (att.kind === 'image') {
          return (
            <a key={att.id} href={download} target="_blank" rel="noreferrer" className="nf-attachment-image" title={`${att.name} · ${formatBytes(att.size)}`}>
              <img src={media} alt={att.name} loading="lazy" />
              <span className="nf-attachment-caption">{att.name}</span>
            </a>
          );
        }
        if (att.kind === 'audio') {
          return (
            <div key={att.id} className="nf-attachment-audio">
              <span className="nf-attachment-name"><Music size={13} /> {att.name}</span>
              <audio controls preload="none" src={media} />
            </div>
          );
        }
        if (att.kind === 'video') {
          return (
            <div key={att.id} className="nf-attachment-video">
              <video controls preload="metadata" src={media} />
              <span className="nf-attachment-caption"><Film size={12} /> {att.name} · {formatBytes(att.size)}</span>
            </div>
          );
        }
        const Icon = att.kind === 'pdf' ? FileText : Paperclip;
        return (
          <a key={att.id} href={download} target="_blank" rel="noreferrer" className="nf-attachment-file" title={`Download ${att.name}`}>
            <span className="nf-attachment-icon"><Icon size={16} /></span>
            <span className="nf-attachment-meta">
              <strong>{att.name}</strong>
              <small>{att.kind === 'pdf' ? 'PDF' : (att.mime || 'file')} · {formatBytes(att.size)}</small>
            </span>
            <Download size={14} />
          </a>
        );
      })}
    </div>
  );
}
