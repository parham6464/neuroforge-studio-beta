import { useCallback, useEffect, useMemo, useState } from 'react';
import { BookOpen, Download, FileText, RefreshCw, Search, Sparkles, Trash2, Upload } from 'lucide-react';
import { del, formatError, get, post } from '../lib/api';
import { formatWhen } from '../lib/format';
import type { Agent, Project } from '../lib/types';
import { useStudio, useStudioEvent } from '../state/StudioContext';
import { Badge, Button, ErrorNotice, Field, Modal, PageHeader, Spinner } from '../components/ui';
import { formatBytes } from '../components/Attachments';

type ReferenceSource = {
  id: string;
  project_id?: string | null;
  agent_id?: string | null;
  title: string;
  filename: string;
  mime: string;
  size: number;
  status: string;
  chunks_count: number;
  summary: string;
  keywords: string[];
  error?: string;
  created_at: string;
  updated_at?: string;
  agent_name?: string;
  project_name?: string;
  chunks?: Array<{ id: number; chunk_index: number; content: string; keywords: string[] }>;
};

const ACCEPT = '.pdf,.epub,.docx,.txt,.md,.markdown,.rst,.html,.htm,.rtf,.json,.csv,.xml,.yaml,.yml,.py,.js,.ts,.log';

export function ReferencesPage() {
  const { agents, projects, selectedProjectId, notify, openAgent } = useStudio();
  const [items, setItems] = useState<ReferenceSource[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [uploadOpen, setUploadOpen] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [agentId, setAgentId] = useState('');
  const [projectId, setProjectId] = useState(selectedProjectId || '');
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState('');
  const [detail, setDetail] = useState<ReferenceSource | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<Array<{ chunk_index: number; content: string; score: number; title: string }>>([]);
  const [searchBusy, setSearchBusy] = useState(false);
  const [deleting, setDeleting] = useState<ReferenceSource | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [reindexingId, setReindexingId] = useState('');

  const load = useCallback(async () => {
    try {
      setItems(await get<ReferenceSource[]>('/api/references'));
      setError('');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useStudioEvent((event) => {
    if (event.type === 'references.changed') {
      void load();
      if (detail && event.payload?.source_id === detail.id) {
        get<ReferenceSource>(`/api/references/${detail.id}`).then(setDetail).catch(() => undefined);
      }
    }
  });

  const rootAgents = useMemo(() => agents.filter((agent) => !agent.parent_agent_id), [agents]);
  const ready = items.filter((item) => item.status === 'ready').length;

  const openUpload = () => {
    setFile(null);
    setTitle('');
    setAgentId('agt_karen');
    setProjectId(selectedProjectId || '');
    setUploadError('');
    setUploadOpen(true);
  };

  const upload = async () => {
    if (!file) {
      setUploadError('Choose a book or document first (PDF, EPUB, DOCX, TXT, Markdown, HTML…).');
      return;
    }
    setUploading(true);
    setUploadError('');
    try {
      const form = new FormData();
      form.append('file', file, file.name);
      form.append('title', title.trim() || file.name.replace(/\.[^.]+$/, ''));
      form.append('agent_id', agentId);
      form.append('project_id', projectId);
      const created = await post<ReferenceSource>('/api/references', form);
      setUploadOpen(false);
      notify(`Reference «${created.title}» uploaded. Reading and indexing in the background…`, 'ok');
      await load();
      void openDetail(created);
    } catch (err) {
      setUploadError(formatError(err));
    } finally {
      setUploading(false);
    }
  };

  const openDetail = async (item: ReferenceSource) => {
    setDetail(item);
    setDetailLoading(true);
    setSearchQuery('');
    setSearchResults([]);
    try {
      setDetail(await get<ReferenceSource>(`/api/references/${item.id}?chunk_limit=60`));
    } catch {
      /* keep list version */
    } finally {
      setDetailLoading(false);
    }
  };

  const runSearch = async () => {
    if (!detail || !searchQuery.trim()) return;
    setSearchBusy(true);
    try {
      const result = await post<{ results: Array<{ chunk_index: number; content: string; score: number; title: string }> }>(`/api/references/${detail.id}/search`, { query: searchQuery.trim(), limit: 6 });
      setSearchResults(result.results || []);
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setSearchBusy(false);
    }
  };

  const reindex = async (item: ReferenceSource) => {
    setReindexingId(item.id);
    try {
      await post(`/api/references/${item.id}/reindex`, {});
      notify(`Re-indexing «${item.title}»…`, 'info');
      await load();
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setReindexingId('');
    }
  };

  const remove = async () => {
    if (!deleting) return;
    setDeleteBusy(true);
    try {
      await del(`/api/references/${deleting.id}`);
      notify(`Reference removed: ${deleting.title}`, 'ok');
      if (detail?.id === deleting.id) setDetail(null);
      setDeleting(null);
      await load();
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setDeleteBusy(false);
    }
  };

  return (
    <div className="page nf-references-page">
      <PageHeader
        title="Reference Learning"
        description="Give any agent books, manuals, docs or notes. Studio reads the full document locally, stores it as searchable knowledge scoped to that agent (or all agents), and automatically brings the relevant passages into later prompts. You can also send a file in chat and say “این را یاد بگیر”."
        actions={
          <>
            <Badge tone={ready ? 'ok' : 'neutral'}>{ready} ready · {items.length} total</Badge>
            <Button onClick={() => void load()}><RefreshCw size={14} /> Refresh</Button>
            <Button variant="primary" id="upload-reference-btn" onClick={openUpload}><Upload size={14} /> Add book / document</Button>
          </>
        }
      />
      <ErrorNotice message={error} onDismiss={() => setError('')} />
      <div className="nf-mandatory-banner compact">
        <div className="nf-mandatory-icon"><BookOpen size={19} /></div>
        <div className="grow">
          <strong>How Reference Learning works</strong>
          <p>Books are extracted and chunked offline, so indexing spends zero model tokens. When an agent replies, only relevant passages are injected in a bounded block. Scoped references stay private to their agent; shared references apply to everyone including Karen. Karen can list learned references with “مرجع‌ها را نشان بده”.</p>
        </div>
      </div>

      {loading && items.length === 0 && <div className="ws-loading"><Spinner label="Loading references…" /></div>}
      {!loading && items.length === 0 && (
        <div className="nf-reference-empty">
          <div className="nf-reference-empty-icon"><BookOpen size={26} /></div>
          <h2>No reference books yet</h2>
          <p>Upload a PDF, EPUB, DOCX, Markdown or text book and choose which agent should learn it. The whole document is read and remembered, and the agent uses it in similar future conversations.</p>
          <Button variant="accent" onClick={openUpload}><Upload size={14} /> Add the first reference</Button>
        </div>
      )}

      <div className="nf-reference-grid">
        {items.map((item) => (
          <article className={`nf-reference-card status-${item.status}`} key={item.id} data-reference-id={item.id}>
            <div className="nf-reference-head">
              <span className={`nf-reference-file kind-${item.filename.split('.').pop()?.toLowerCase() || 'txt'}`}>{item.filename.split('.').pop()?.toUpperCase().slice(0, 4) || 'DOC'}</span>
              <div className="grow">
                <h3>{item.title}</h3>
                <small>{item.filename} · {formatBytes(item.size)} · added {formatWhen(item.created_at)}</small>
              </div>
              <Badge tone={item.status === 'ready' ? 'ok' : item.status === 'failed' ? 'danger' : 'warn'}>{item.status === 'ready' ? `${item.chunks_count} chunks` : item.status}</Badge>
            </div>
            <div className="row-wrap">
              <Badge tone={item.agent_id ? 'accent' : 'info'}>{item.agent_id ? `Learned by ${item.agent_name}` : 'Shared with all agents'}</Badge>
              <Badge tone="outline">{item.project_id ? item.project_name : 'All projects'}</Badge>
            </div>
            {item.summary && <p className="nf-reference-summary">{item.summary}</p>}
            {item.error && <div className="nf-infinity-warning">Indexing error: {item.error}</div>}
            {item.keywords?.length > 0 && <div className="row-wrap">{item.keywords.slice(0, 8).map((keyword) => <span className="nf-keyword-chip" key={keyword}>{keyword}</span>)}</div>}
            <div className="row-wrap nf-reference-actions">
              <Button size="sm" variant="primary" onClick={() => void openDetail(item)}><Search size={13} /> Open &amp; preview</Button>
              {item.agent_id && <Button size="sm" onClick={() => openAgent(item.agent_id!)}><Sparkles size={13} /> Chat with {item.agent_name?.split(' ')[0] || 'agent'}</Button>}
              <Button size="sm" loading={reindexingId === item.id} onClick={() => void reindex(item)}><RefreshCw size={13} /> Re-index</Button>
              <Button size="sm" variant="danger" onClick={() => setDeleting(item)} aria-label={`Delete ${item.title}`}><Trash2 size={13} /></Button>
            </div>
          </article>
        ))}
      </div>

      <Modal
        open={uploadOpen}
        onClose={() => !uploading && setUploadOpen(false)}
        title="Add a reference book or document"
        footer={
          <>
            <Button onClick={() => setUploadOpen(false)} disabled={uploading}>Cancel</Button>
            <Button variant="accent" loading={uploading} disabled={!file} onClick={() => void upload()}><Upload size={14} /> Upload &amp; learn</Button>
          </>
        }
      >
        <ErrorNotice message={uploadError} onDismiss={() => setUploadError('')} />
        <Field label="Book / document file" hint="PDF, EPUB, DOCX, TXT, Markdown, HTML, RTF, JSON, CSV and source files are supported. Text is read locally; large books are chunked automatically.">
          <input
            className="input"
            type="file"
            accept={ACCEPT}
            onChange={(event) => {
              const selected = event.target.files?.[0] || null;
              setFile(selected);
              if (selected && !title.trim()) setTitle(selected.name.replace(/\.[^.]+$/, ''));
            }}
          />
        </Field>
        <Field label="Title"><input className="input" value={title} onChange={(event) => setTitle(event.target.value)} placeholder="e.g. Clean Architecture — Persian notes" /></Field>
        <div className="form-row">
          <Field label="Who learns it?" hint="Scoped references are only used when that agent replies. “All agents” makes it shared knowledge.">
            <select className="select" value={agentId} onChange={(event) => setAgentId(event.target.value)}>
              <option value="">All agents (shared, including Karen)</option>
              {rootAgents.map((agent) => <option key={agent.id} value={agent.id}>{agent.name}{agent.super_agent ? ' (Super Agent)' : ''}</option>)}
            </select>
          </Field>
          <Field label="Project scope" hint="Choose a project to keep this knowledge in that workspace, or leave empty for every project.">
            <select className="select" value={projectId} onChange={(event) => setProjectId(event.target.value)}>
              <option value="">All projects</option>
              {projects.map((project: Project) => <option key={project.id} value={project.id}>{project.name}</option>)}
            </select>
          </Field>
        </div>
        <div className="banner banner-info" style={{ marginBottom: 0 }}><FileText size={15} /><span>Tip: you can also attach a document inside any chat and say “این را یاد بگیر” or “learn this reference”; Studio indexes it for that room's agent automatically.</span></div>
      </Modal>

      <Modal
        open={Boolean(detail)}
        onClose={() => { setDetail(null); setSearchResults([]); }}
        title={`Reference · ${detail?.title || ''}`}
        wide
        footer={<Button onClick={() => { setDetail(null); setSearchResults([]); }}>Close</Button>}
      >
        {detail && (
          <>
            <div className="row-wrap" style={{ marginBottom: 8 }}>
              <Badge tone={detail.status === 'ready' ? 'ok' : detail.status === 'failed' ? 'danger' : 'warn'}>{detail.status}</Badge>
              <Badge tone="neutral">{detail.chunks_count} chunks</Badge>
              <Badge tone={detail.agent_id ? 'accent' : 'info'}>{detail.agent_id ? detail.agent_name : 'Shared with all agents'}</Badge>
              <Badge tone="outline">{detail.project_id ? detail.project_name : 'All projects'}</Badge>
              <span className="text-xs text-muted">{formatBytes(detail.size)}</span>
            </div>
            {detail.summary && <p className="text-sm" style={{ margin: '0 0 10px', lineHeight: 1.65 }}><strong>Summary:</strong> {detail.summary}</p>}
            <div className="nf-reference-search">
              <input className="input grow" value={searchQuery} onChange={(event) => setSearchQuery(event.target.value)} placeholder="Search inside this reference (e.g. a concept, chapter or phrase)…" onKeyDown={(event) => event.key === 'Enter' && void runSearch()} aria-label="Search inside reference" />
              <Button variant="accent" loading={searchBusy} disabled={!searchQuery.trim()} onClick={() => void runSearch()}><Search size={14} /> Search</Button>
            </div>
            {searchResults.length > 0 && (
              <div className="nf-reference-search-results">
                <strong>Top passages for “{searchQuery}”</strong>
                {searchResults.map((result) => (
                  <div className="nf-reference-chunk" key={`${result.chunk_index}-${result.score}`}>
                    <div className="row-between"><span className="nf-keyword-chip">chunk {result.chunk_index + 1}</span><span className="text-xs text-muted">score {result.score}</span></div>
                    <p>{result.content}</p>
                  </div>
                ))}
              </div>
            )}
            <h3 className="nf-mobile-subtitle" style={{ marginTop: 12 }}>Stored knowledge chunks</h3>
            {detailLoading && <Spinner label="Loading chunks…" />}
            <div className="nf-reference-chunks">
              {(detail.chunks || []).map((chunk) => (
                <div className="nf-reference-chunk" key={chunk.id}>
                  <div className="row-between"><span className="nf-keyword-chip">chunk {chunk.chunk_index + 1}</span><span className="text-xs text-muted">~{Math.round(chunk.content.length / 4)} tokens</span></div>
                  <p>{chunk.content}</p>
                </div>
              ))}
            </div>
          </>
        )}
      </Modal>

      <Modal
        open={Boolean(deleting)}
        onClose={() => !deleteBusy && setDeleting(null)}
        title={`Remove ${deleting?.title || 'reference'}?`}
        footer={
          <>
            <Button onClick={() => setDeleting(null)} disabled={deleteBusy}>Cancel</Button>
            <Button variant="danger" loading={deleteBusy} onClick={() => void remove()}><Trash2 size={14} /> Remove reference</Button>
          </>
        }
      >
        <p>This deletes the stored file and every indexed chunk. Agents will no longer use this reference in future replies. Existing chat history is kept.</p>
      </Modal>
    </div>
  );
}

export default ReferencesPage;
