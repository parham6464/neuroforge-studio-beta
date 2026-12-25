import { useCallback, useEffect, useRef, useState } from 'react';
import { Archive, BookMarked, Download, Plus, Search, Trash2, Upload } from 'lucide-react';
import { del, downloadJson, formatError, get, post } from '../lib/api';
import { formatWhen } from '../lib/format';
import type { MemoryEntry } from '../lib/types';
import { useStudio } from '../state/StudioContext';
import { Badge, Button, EmptyState, ErrorNotice, Field, Modal, PageHeader } from '../components/ui';

const KINDS = ['decision', 'architecture', 'failure', 'preference', 'note'];

interface NeuroforgeMemoryDoc {
  id: string;
  title: string;
  kind: string;
  date: string;
  body: string;
  relative: string;
  project_id?: string;
  project_name?: string;
}

export function MemoryPage() {
  const { selectedProject, selectedProjectId, refreshProjects, setSelectedProjectId, notify } = useStudio();
  const [entries, setEntries] = useState<MemoryEntry[]>([]);
  const [nfDocs, setNfDocs] = useState<NeuroforgeMemoryDoc[]>([]);
  const [query, setQuery] = useState('');
  const [error, setError] = useState('');
  const [addOpen, setAddOpen] = useState(false);
  const [form, setForm] = useState({ kind: 'decision', title: '', content: '', tags: '', shared: false });
  const [busy, setBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    if (!selectedProjectId) {
      setEntries([]);
      setNfDocs([]);
      return;
    }
    try {
      const params = new URLSearchParams();
      if (query.trim()) params.set('q', query.trim());
      params.set('include_shared', '1');
      const [studioEntries, nfPayload] = await Promise.all([
        get<MemoryEntry[]>(`/api/projects/${selectedProjectId}/memory?${params.toString()}`),
        get<{ items: NeuroforgeMemoryDoc[] }>(`/api/projects/${selectedProjectId}/memory/neuroforge?${params.toString()}`),
      ]);
      setEntries(studioEntries);
      setNfDocs(nfPayload.items || []);
      setError('');
    } catch (err) {
      setError(formatError(err));
    }
  }, [selectedProjectId, query]);

  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 150);
    return () => window.clearTimeout(timer);
  }, [load]);

  const addMemory = async () => {
    if (!selectedProjectId) return;
    setBusy(true);
    try {
      if (!form.title.trim() || !form.content.trim()) throw new Error('Title and content are required.');
      await post(`/api/projects/${selectedProjectId}/memory`, {
        kind: form.kind,
        title: form.title.trim(),
        content: form.content.trim(),
        tags: form.tags.split(',').map((tag) => tag.trim()).filter(Boolean),
        shared: form.shared,
      });
      setForm({ kind: 'decision', title: '', content: '', tags: '', shared: false });
      setAddOpen(false);
      await load();
      notify(form.shared ? 'Saved to shared memory for all projects.' : 'Saved to the project vault.', 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  const removeMemory = async (entry: MemoryEntry) => {
    try {
      await del(`/api/memory/${entry.id}`);
      await load();
      notify('Memory entry removed.', 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  const exportProject = async () => {
    if (!selectedProjectId) return;
    try {
      const payload = await get(`/api/projects/${selectedProjectId}/export?full=true`);
      downloadJson(`${(selectedProject?.name || 'project').replace(/[^A-Za-z0-9_-]+/g, '-')}.nfproject`, payload);
      notify('Exported .nfproject manifest with engineering memory and chat bundle.', 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  const importFile = async (file: File) => {
    try {
      const payload = JSON.parse(await file.text());
      const result = await post('/api/projects/import', payload);
      await refreshProjects();
      setSelectedProjectId(result.project.id);
      notify(`Imported ${result.project.name} with ${result.rooms_created} room(s).`, 'ok');
      await load();
    } catch (err) {
      notify(`Import failed: ${formatError(err)}`, 'error');
    } finally {
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  if (!selectedProject) {
    return (
      <div className="page">
        <PageHeader title="Project Intelligence Vault" description="Engineering memory and portable project context stored independently from any repository or provider chat history." />
        <EmptyState icon={<BookMarked size={22} />} title="Open a project to use its vault" description="Decisions, architecture notes and lessons live per project in Studio's local database and export into the .nfproject file." />
      </div>
    );
  }

  return (
    <div className="page">
      <PageHeader
        title="Project Intelligence Vault"
        description={`Engineering decisions, architecture notes, past failures and preferences for ${selectedProject.name}, kept independently of any provider chat history. Shared entries are visible to agents in every project. The .nfproject manifest exports a portable copy with an optional full bundle.`}
        actions={
          <>
            <input ref={fileRef} type="file" accept=".nfproject,.json,application/json" style={{ display: 'none' }} onChange={(event) => { const file = event.target.files?.[0]; if (file) void importFile(file); }} />
            <Button onClick={() => fileRef.current?.click()}><Upload size={14} /> Import .nfproject</Button>
            <Button onClick={() => void exportProject()}><Download size={14} /> Export .nfproject</Button>
            <Button variant="primary" onClick={() => setAddOpen(true)}><Plus size={14} /> Add memory</Button>
          </>
        }
      />
      {error && <ErrorNotice message={error} onDismiss={() => setError('')} />}

      <div className="banner banner-info">
        <Archive size={15} style={{ flexShrink: 0, marginTop: 1 }} />
        <span>
          <strong>Independent from the repository:</strong> deleting or switching branches in Git never removes these entries. Export produces a <span className="mono">.nfproject</span> file (schema <span className="mono">nfproject/v1</span>) with project metadata, categorized rooms, linked files, tasks, workflows and memory; full export also carries chats and timeline events.
        </span>
      </div>

      <div className="card" style={{ marginBottom: 14 }}>
        <div className="row-wrap">
          <Search size={15} color="var(--muted)" />
          <input className="input grow" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search decisions, architecture notes, failures..." aria-label="Search project memory" style={{ minWidth: 220 }} />
          <Badge tone="neutral">{entries.length} entry(s)</Badge>
        </div>
      </div>

      <div className="card" style={{ marginBottom: 14 }} data-testid="memory-neuroforge-section">
        <div className="row-between" style={{ alignItems: 'center', marginBottom: 8, gap: 10, flexWrap: 'wrap' }}>
          <div>
            <strong>NeuroForge memory · حافظهٔ NeuroForge</strong>
            <div className="text-xs text-muted">Documents saved by chat agents through NeuroForge MCP (<span className="mono">record_decision</span> / memory tools) in <span className="mono">.neuroforge/memory</span> — ADRs, lessons, sessions and notes, shown read-only.</div>
          </div>
          <Badge tone="info">{nfDocs.length} doc(s)</Badge>
        </div>
        {!nfDocs.length ? (
          <p className="text-sm text-muted" style={{ margin: 0 }}>{query ? 'No NeuroForge memory documents match this search.' : 'No NeuroForge memory documents yet for this project. When an agent saves a decision or note to memory during chat it appears here automatically.'}</p>
        ) : (
          <div className="nf-memory-list" style={{ marginTop: 6 }}>
            {nfDocs.map((doc) => (
              <article className="nf-memory-card" key={`${doc.id}-${doc.relative}`} data-testid="memory-page-neuroforge-card">
                <div className="row-wrap" style={{ marginBottom: 4 }}>
                  <Badge tone="info">{doc.kind || 'memory'}</Badge>
                  <Badge tone="outline">{doc.id}</Badge>
                  {doc.date && <span className="text-xs text-muted">{doc.date}</span>}
                </div>
                <strong className="nf-memory-title">{doc.title}</strong>
                <p className="text-sm break" style={{ whiteSpace: 'pre-wrap', margin: '6px 0' }}>{doc.body || '—'}</p>
                <div className="text-xs text-muted mono">{doc.relative}</div>
              </article>
            ))}
          </div>
        )}
      </div>

      {!entries.length ? (
        <EmptyState
          icon={<BookMarked size={22} />}
          title={query ? 'No memory entries match your search' : 'The vault is empty'}
          description={query ? 'Try a different search term.' : 'Record a key decision, an architecture constraint or a past failure so future agents and teammates can reuse it.'}
          action={!query ? <Button variant="accent" onClick={() => setAddOpen(true)}>Add first memory</Button> : undefined}
        />
      ) : (
        <div className="grid-2">
          {entries.map((entry) => (
            <div className="card" key={entry.id}>
              <div className="row-between" style={{ alignItems: 'flex-start' }}>
                <div>
                  <div className="row-wrap" style={{ marginBottom: 4 }}>
                    <Badge tone={entry.kind === 'decision' ? 'accent' : entry.kind === 'failure' ? 'danger' : entry.kind === 'architecture' ? 'info' : 'neutral'}>{entry.kind}</Badge>
                    {entry.shared && <Badge tone="ok">Shared · همهٔ پروژه‌ها</Badge>}
                    <span className="text-xs text-muted">{formatWhen(entry.created_at)}</span>
                  </div>
                  <h2 className="card-title">{entry.title}</h2>
                </div>
                <Button size="sm" variant="ghost" onClick={() => void removeMemory(entry)} aria-label={`Delete ${entry.title}`}><Trash2 size={13} /></Button>
              </div>
              <p className="text-sm break" style={{ whiteSpace: 'pre-wrap', margin: '7px 0' }}>{entry.content}</p>
              {entry.tags.length > 0 && <div className="row-wrap">{entry.tags.map((tag) => <Badge key={tag} tone="outline">#{tag}</Badge>)}</div>}
            </div>
          ))}
        </div>
      )}

      <Modal
        open={addOpen}
        onClose={() => !busy && setAddOpen(false)}
        title="Add engineering memory"
        footer={
          <>
            <Button onClick={() => setAddOpen(false)} disabled={busy}>Cancel</Button>
            <Button variant="accent" onClick={() => void addMemory()} loading={busy} disabled={!form.title.trim() || !form.content.trim()}>Save memory</Button>
          </>
        }
      >
        <div className="form-row">
          <Field label="Kind">
            <select className="select" value={form.kind} onChange={(event) => setForm({ ...form, kind: event.target.value })}>
              {KINDS.map((kind) => <option key={kind} value={kind}>{kind}</option>)}
            </select>
          </Field>
          <Field label="Tags" hint="Comma separated.">
            <input className="input" value={form.tags} onChange={(event) => setForm({ ...form, tags: event.target.value })} placeholder="payments, django, reliability" />
          </Field>
        </div>
        <Field label="Title"><input className="input" value={form.title} onChange={(event) => setForm({ ...form, title: event.target.value })} placeholder="Idempotent callback handling" autoFocus /></Field>
        <Field label="Content" hint="The decision, rationale, constraints or lesson another agent should know.">
          <textarea className="textarea" style={{ minHeight: 130 }} value={form.content} onChange={(event) => setForm({ ...form, content: event.target.value })} placeholder="Record the decision, the alternatives considered, and what future engineers should know." />
        </Field>
        <label className="checkbox-row" style={{ marginTop: 8 }}>
          <input type="checkbox" checked={form.shared} onChange={(event) => setForm({ ...form, shared: event.target.checked })} />
          <span>حافظهٔ مشترک بین همهٔ پروژه‌ها (Shared) — همهٔ ایجنت‌ها در پروژه‌های دیگر هم می‌توانند از این مورد استفاده کنند.</span>
        </label>
      </Modal>
    </div>
  );
}
