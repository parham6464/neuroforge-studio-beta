import { type ButtonHTMLAttributes, type HTMLAttributes, type ReactNode, useEffect, useRef, useState } from 'react';
import { AlertTriangle, Check, Copy, Loader2, X } from 'lucide-react';

export function Card({ children, className = '', ...rest }: HTMLAttributes<HTMLDivElement>) {
  return <div className={`card ${className}`} {...rest}>{children}</div>;
}

type Variant = 'default' | 'primary' | 'accent' | 'danger' | 'ghost';

export function Button({
  variant = 'default',
  size = 'md',
  loading = false,
  className = '',
  children,
  disabled,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  size?: 'sm' | 'md';
  loading?: boolean;
}) {
  const variantClass =
    variant === 'primary'
      ? 'btn-primary'
      : variant === 'accent'
        ? 'btn-accent'
        : variant === 'danger'
          ? 'btn-danger'
          : variant === 'ghost'
            ? 'btn-ghost'
            : '';
  return (
    <button
      type="button"
      className={`btn ${variantClass} ${size === 'sm' ? 'btn-sm' : ''} ${className}`}
      disabled={disabled || loading}
      {...rest}
    >
      {loading && <Loader2 size={14} className="spin" aria-hidden="true" />}
      {children}
    </button>
  );
}

type Tone = 'neutral' | 'ok' | 'warn' | 'danger' | 'info' | 'accent' | 'outline';

export function Badge({ tone = 'neutral', children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return (
    <span className={`badge badge-${tone}`} title={title}>
      {children}
    </span>
  );
}

export function statusTone(status?: string): Tone {
  switch ((status || '').toLowerCase()) {
    case 'available':
    case 'ok':
    case 'idle':
    case 'done':
    case 'completed':
    case 'approved':
    case 'applied':
    case 'passed':
    case 'publish':
      return 'ok';
    case 'working':
    case 'pending':
    case 'review':
    case 'in_progress':
    case 'unknown':
    case 'paused':
    case 'waiting':
    case 'completed_with_errors':
      return 'warn';
    case 'unavailable':
    case 'failed':
    case 'error':
    case 'denied':
    case 'blocked':
    case 'offline':
    case 'disabled':
      return 'danger';
    default:
      return 'neutral';
  }
}

export function StatusBadge({ status }: { status?: string }) {
  return (
    <Badge tone={statusTone(status)}>
      <span className={`status-dot ${(status || '').toLowerCase()}`} />
      {status || 'unknown'}
    </Badge>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="row text-muted text-sm" role="status">
      <Loader2 size={15} className="spin" aria-hidden="true" /> {label || 'Loading...'}
    </span>
  );
}

export function ErrorNotice({ message, onDismiss }: { message: string; onDismiss?: () => void }) {
  if (!message) return null;
  return (
    <div className="banner banner-danger" role="alert">
      <AlertTriangle size={15} style={{ flexShrink: 0, marginTop: 1 }} />
      <span className="grow break">{message}</span>
      {onDismiss && (
        <button className="btn-ghost btn-icon" onClick={onDismiss} aria-label="Dismiss error" style={{ border: 0, background: 'transparent', color: 'inherit' }}>
          <X size={14} />
        </button>
      )}
    </div>
  );
}

export function EmptyState({
  icon,
  title,
  description,
  action,
}: {
  icon?: ReactNode;
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      {icon && <div className="empty-icon">{icon}</div>}
      <h3 className="empty-title">{title}</h3>
      {description && <p className="empty-desc">{description}</p>}
      {action}
    </div>
  );
}

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description?: string;
  actions?: ReactNode;
}) {
  return (
    <div className="page-head">
      <div>
        <h1 className="page-title">{title}</h1>
        {description && <p className="page-desc">{description}</p>}
      </div>
      {actions && <div className="head-actions">{actions}</div>}
    </div>
  );
}

export function Modal({
  open,
  title,
  onClose,
  children,
  footer,
  wide = false,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  wide?: boolean;
}) {
  const panelRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  // Only react to open/close. Pages pass a new inline onClose on every keystroke;
  // depending on it here used to move focus to the X button after each key.
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onCloseRef.current();
    };
    window.addEventListener('keydown', onKey);
    const timer = window.setTimeout(() => {
      const panel = panelRef.current;
      if (!panel) return;
      const active = document.activeElement as HTMLElement | null;
      if (active && panel.contains(active) && active.matches('input, textarea, select, [contenteditable="true"]')) return;
      const preferred =
        panel.querySelector<HTMLElement>('input[autofocus], textarea[autofocus], select[autofocus]') ||
        panel.querySelector<HTMLElement>('.modal-body input:not([type="hidden"]):not([disabled]), .modal-body textarea:not([disabled]), .modal-body select:not([disabled])') ||
        closeRef.current ||
        panel;
      preferred?.focus({ preventScroll: true });
    }, 0);
    return () => {
      window.removeEventListener('keydown', onKey);
      window.clearTimeout(timer);
    };
  }, [open]);
  if (!open) return null;
  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onCloseRef.current()}>
      <div ref={panelRef} tabIndex={-1} className={`modal-panel ${wide ? 'wide' : ''}`} role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-head">
          <h2 className="modal-title">{title}</h2>
          <button ref={closeRef} type="button" className="btn btn-sm btn-ghost btn-icon" onClick={() => onCloseRef.current()} aria-label="Close dialog">
            <X size={16} />
          </button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  );
}

export function CopyButton({ text, label = 'Copy', className = '' }: { text: string; label?: string; className?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <Button
      size="sm"
      className={className}
      title="Copy to clipboard"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
        } catch {
          const area = document.createElement('textarea');
          area.value = text;
          document.body.appendChild(area);
          area.select();
          document.execCommand('copy');
          area.remove();
        }
        setCopied(true);
        window.setTimeout(() => setCopied(false), 1600);
      }}
    >
      {copied ? <Check size={13} /> : <Copy size={13} />}
      {copied ? 'Copied' : label}
    </Button>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <div className="field">
      <label>{label}</label>
      {children}
      {hint && <span className="hint">{hint}</span>}
    </div>
  );
}

export function CapabilityPill({ label, enabled, title }: { label: string; enabled: boolean; title?: string }) {
  return (
    <span className={`badge ${enabled ? 'badge-accent' : 'badge-outline'}`} title={title || (enabled ? 'Reported available' : 'Not reported available')}>
      <span className={`status-dot ${enabled ? 'done' : ''}`} style={{ width: 5, height: 5 }} />
      {label}
    </span>
  );
}
