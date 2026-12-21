import { useCallback, useEffect, useMemo, useState } from 'react';
import { Activity, RefreshCw } from 'lucide-react';
import { formatError, get } from '../lib/api';
import { formatDateTime } from '../lib/format';
import type { TimelineEvent } from '../lib/types';
import { useStudio, useStudioEvent } from '../state/StudioContext';
import { Badge, Button, EmptyState, ErrorNotice, PageHeader, Spinner } from '../components/ui';

function dotClass(type: string): string {
  if (type.startsWith('message') || type.startsWith('review')) return 'message';
  if (type.startsWith('agent') || type.startsWith('subagent') || type.startsWith('workflow')) return 'agent';
  if (type.startsWith('provider')) return 'provider';
  if (type.startsWith('change')) return 'change';
  if (type.startsWith('approval')) return 'approval';
  if (type.startsWith('benchmark')) return 'benchmark';
  return '';
}

function typeTone(type: string): 'neutral' | 'ok' | 'warn' | 'danger' | 'info' | 'accent' | 'outline' {
  if (type.includes('completed') || type.includes('restored') || type.includes('approved')) return 'ok';
  if (type.includes('created') || type.includes('registered')) return 'accent';
  if (type.includes('failed') || type.includes('denied') || type.includes('deleted')) return 'danger';
  if (type.includes('requested') || type.includes('pending')) return 'warn';
  if (type.startsWith('message') || type.startsWith('room')) return 'info';
  return 'neutral';
}

export function TimelinePage() {
  const { selectedProjectId, selectedProject } = useStudio();
  const [scope, setScope] = useState<'project' | 'all'>(selectedProjectId ? 'project' : 'all');
  const [typeFilter, setTypeFilter] = useState('');
  const [events, setEvents] = useState<TimelineEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const projectParam = scope === 'project' && selectedProjectId ? `&project_id=${encodeURIComponent(selectedProjectId)}` : '';
      const typeParam = typeFilter ? `&type=${encodeURIComponent(typeFilter)}` : '';
      setEvents(await get<TimelineEvent[]>(`/api/timeline?limit=300${projectParam}${typeParam}`));
      setError('');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setLoading(false);
    }
  }, [scope, selectedProjectId, typeFilter]);

  useEffect(() => {
    void load();
  }, [load]);

  useStudioEvent((event) => {
    if (event.type === 'timeline') {
      const item = event.payload as TimelineEvent;
      if (!item || !item.type) return;
      if (scope === 'project' && selectedProjectId && item.project_id !== selectedProjectId) return;
      if (typeFilter && item.type !== typeFilter) return;
      setEvents((current) => [...current.slice(-298), item]);
    }
  });

  const typeOptions = useMemo(() => {
    const set = new Set<string>();
    for (const event of events) set.add(event.type);
    return Array.from(set).sort();
  }, [events]);

  return (
    <div className="page">
      <PageHeader
        title="Engineering Timeline"
        description="A live, event-sourced view of what agents, tools and people actually did in this workspace. Nothing here dictates how an AI must work; it makes work inspectable and evidence traceable."
        actions={<Button onClick={() => void load()} loading={loading}><RefreshCw size={14} /> Refresh</Button>}
      />
      {error && <ErrorNotice message={error} onDismiss={() => setError('')} />}

      <div className="card" style={{ marginBottom: 14 }}>
        <div className="row-wrap">
          <label className="text-xs text-muted" htmlFor="timeline-scope">Scope</label>
          <select id="timeline-scope" className="select" style={{ width: 'auto' }} value={scope} onChange={(event) => setScope(event.target.value as 'project' | 'all')}>
            <option value="project" disabled={!selectedProjectId}>Selected project{selectedProject ? ` · ${selectedProject.name}` : ' (none)'}</option>
            <option value="all">All projects and global events</option>
          </select>
          <label className="text-xs text-muted" htmlFor="timeline-type">Event type</label>
          <select id="timeline-type" className="select" style={{ width: 'auto', maxWidth: 240 }} value={typeFilter} onChange={(event) => setTypeFilter(event.target.value)}>
            <option value="">All types</option>
            {(typeFilter && !typeOptions.includes(typeFilter) ? [typeFilter, ...typeOptions] : typeOptions).map((type) => <option key={type} value={type}>{type}</option>)}
          </select>
          <span className="text-xs text-muted" style={{ marginLeft: 'auto' }}>{events.length} event(s)</span>
        </div>
      </div>

      <div className="card">
        {loading && !events.length ? (
          <Spinner label="Loading timeline" />
        ) : !events.length ? (
          <EmptyState icon={<Activity size={22} />} title="No events match this filter" description="Create a room, send a message, run a workflow or test a provider. Events appear here in real time." />
        ) : (
          <div className="feed">
            {[...events].reverse().map((event) => {
              const payload = event.payload || {};
              const hasPayload = Object.keys(payload).length > 0;
              return (
                <div className="feed-item" key={`${event.id}-${event.created_at}`}>
                  <span className={`feed-dot ${dotClass(event.type)}`} />
                  <div className="grow">
                    <div className="row-wrap" style={{ gap: 6 }}>
                      <span className="feed-title">{event.title}</span>
                      <Badge tone={typeTone(event.type)}>{event.type}</Badge>
                    </div>
                    {event.detail && <div className="feed-detail">{event.detail}</div>}
                    {hasPayload && (
                      <details style={{ marginTop: 4 }}>
                        <summary className="text-xs text-muted" style={{ cursor: 'pointer' }}>Event payload</summary>
                        <pre className="code-block" style={{ marginTop: 5, maxHeight: 220 }}>{JSON.stringify(payload, null, 2)}</pre>
                      </details>
                    )}
                  </div>
                  <span className="feed-time" title={event.created_at}>{formatDateTime(event.created_at)}</span>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
