import { useCallback, useEffect, useState } from 'react';
import { BookOpen, Brain, ChevronDown, ChevronUp, Loader2, RefreshCw, Search } from 'lucide-react';
import { formatError, get } from '../lib/api';
import { formatWhen } from '../lib/format';
import { Badge, Button, Modal } from './ui';
import { useI18n } from '../lib/i18n';

interface StudioMemoryRow {
  id: string;
  kind?: string;
  title?: string;
  content?: string;
  tags?: string[];
  shared?: boolean;
  created_at?: string;
  project_name?: string;
}

interface NeuroforgeDoc {
  id: string;
  title: string;
  kind: string;
  date: string;
  body: string;
  relative: string;
  project_name?: string;
  project_id?: string;
}

interface MemoryOverview {
  ok: boolean;
  query: string;
  memory_mode: boolean;
  studio: StudioMemoryRow[];
  neuroforge: NeuroforgeDoc[];
  counts: { studio: number; neuroforge: number; total: number };
  note?: string;
}

export function MemoryViewer({ open, onClose, projectId }: { open: boolean; onClose: () => void; projectId?: string }) {
  const { t } = useI18n();
  const [query, setQuery] = useState('');
  const [data, setData] = useState<MemoryOverview | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});

  const load = useCallback(
    async (q: string) => {
      setBusy(true);
      try {
        const params = new URLSearchParams();
        if (q.trim()) params.set('q', q.trim());
        if (projectId) params.set('project_id', projectId);
        setData(await get<MemoryOverview>(`/api/memory/overview?${params.toString()}`));
        setError('');
      } catch (err) {
        setError(formatError(err));
      } finally {
        setBusy(false);
      }
    },
    [projectId],
  );

  useEffect(() => {
    if (!open) return;
    const timer = window.setTimeout(() => void load(query), 140);
    return () => window.clearTimeout(timer);
  }, [open, query, load]);

  const toggle = (key: string) => setExpanded((current) => ({ ...current, [key]: !current[key] }));
  const docKey = (doc: NeuroforgeDoc) => `nf-${doc.project_id || ''}-${doc.relative}`;

  return (
    <Modal
      open={open}
      onClose={onClose}
      wide
      title={t('memory_title')}
      footer={<Button onClick={onClose}>{t('memory_close')}</Button>}
    >
      <div className="nf-memory-viewer" data-testid="memory-viewer">
        <div className="row-wrap nf-memory-viewer-bar">
          <Brain size={16} color="var(--accent)" />
          <Search size={14} color="var(--muted)" />
          <input
            className="input grow"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={t('memory_search_ph')}
            aria-label="Search memory"
            data-testid="memory-viewer-search"
            style={{ minWidth: 200 }}
          />
          <Badge tone="neutral">{data ? `${data.counts.total} · ${data.counts.studio} studio + ${data.counts.neuroforge} NeuroForge` : '…'}</Badge>
          <Button size="sm" onClick={() => void load(query)} disabled={busy} aria-label="Refresh memory">
            {busy ? <Loader2 size={13} className="spin" /> : <RefreshCw size={13} />}             {t('memory_refresh')}
          </Button>
        </div>
        {data && (
          <div className="nf-memory-viewer-meta text-xs text-muted">
            Memory mode: <strong>{data.memory_mode ? 'on' : 'off'}</strong> · Studio vault: <strong>{data.counts.studio}</strong> · NeuroForge memory docs (.neuroforge/memory): <strong>{data.counts.neuroforge}</strong>
            {data.note ? ` · ${data.note}` : ''}
          </div>
        )}
        {error && <div className="nf-reply-alert" role="alert">{error}</div>}

        <section className="nf-memory-section" data-testid="memory-viewer-neuroforge">
          <h3 className="nf-memory-heading"><BookOpen size={14} /> NeuroForge memory — حافظهٔ ذخیره‌شده توسط ایجنت‌ها (ADR / درس‌ها / جلسه‌ها / یادداشت‌ها)</h3>
          {data && data.neuroforge.length === 0 ? (
            <p className="text-sm text-muted">{query ? 'موردی در حافظهٔ NeuroForge با این جستجو پیدا نشد.' : 'هنوز سند NeuroForge memory در .neuroforge/memory پروژه‌ها ذخیره نشده است. وقتی ایجنت تصمیم یا یادداشتی را در memory ذخیره کند، همین‌جا نمایش داده می‌شود.'}</p>
          ) : (
            <div className="nf-memory-list">
              {data?.neuroforge.map((doc) => {
                const key = docKey(doc);
                const isOpen = Boolean(expanded[key]);
                return (
                  <article className="nf-memory-card" key={key} data-testid="memory-neuroforge-card">
                    <div className="row-between" style={{ alignItems: 'flex-start', gap: 10 }}>
                      <div style={{ minWidth: 0 }}>
                        <div className="row-wrap" style={{ marginBottom: 4 }}>
                          <Badge tone="info">{doc.kind || 'memory'}</Badge>
                          <Badge tone="outline">{doc.id}</Badge>
                          {doc.project_name && <span className="text-xs text-muted">{doc.project_name}</span>}
                          {doc.date && <span className="text-xs text-muted">{doc.date}</span>}
                        </div>
                        <strong className="nf-memory-title">{doc.title}</strong>
                      </div>
                      <Button size="sm" variant="ghost" onClick={() => toggle(key)} aria-expanded={isOpen} aria-label={`Toggle ${doc.title}`}>
                        {isOpen ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                      </Button>
                    </div>
                    <p className={`text-sm break nf-memory-body ${isOpen ? 'open' : 'clamped'}`} style={{ whiteSpace: 'pre-wrap' }}>{doc.body || '—'}</p>
                    <div className="text-xs text-muted mono">{doc.relative}</div>
                  </article>
                );
              })}
            </div>
          )}
        </section>

        <section className="nf-memory-section" data-testid="memory-viewer-studio">
          <h3 className="nf-memory-heading"><Brain size={14} /> Studio vault — حافظهٔ داخلی Studio</h3>
          {data && data.studio.length === 0 ? (
            <p className="text-sm text-muted">{query ? 'موردی در Studio vault با این جستجو پیدا نشد.' : 'هنوز موردی در Studio vault ثبت نشده است.'}</p>
          ) : (
            <div className="nf-memory-list">
              {data?.studio.map((entry) => (
                <article className="nf-memory-card" key={entry.id} data-testid="memory-studio-card">
                  <div className="row-wrap" style={{ marginBottom: 4 }}>
                    <Badge tone={entry.kind === 'decision' ? 'accent' : entry.kind === 'failure' ? 'danger' : entry.kind === 'architecture' ? 'info' : 'neutral'}>{entry.kind || 'note'}</Badge>
                    {entry.shared && <Badge tone="ok">Shared</Badge>}
                    {entry.project_name && <span className="text-xs text-muted">{entry.project_name}</span>}
                    {entry.created_at && <span className="text-xs text-muted">{formatWhen(entry.created_at)}</span>}
                  </div>
                  <strong className="nf-memory-title">{entry.title || 'Memory'}</strong>
                  <p className="text-sm break" style={{ whiteSpace: 'pre-wrap', margin: '6px 0' }}>{entry.content || ''}</p>
                  {(entry.tags || []).length > 0 && <div className="row-wrap">{(entry.tags || []).map((tag) => <Badge key={tag} tone="outline">#{tag}</Badge>)}</div>}
                </article>
              ))}
            </div>
          )}
        </section>
      </div>
    </Modal>
  );
}
