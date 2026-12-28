import { useCallback, useEffect, useMemo, useState } from 'react';
import { BookOpen, Download, FileText, FolderOpen, RefreshCw, Search, Sparkles, Trash2, Upload } from 'lucide-react';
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
  path?: string;
  mime: string;
  size: number;
  status: string;
  chunks_count: number;
  summary: string;
  keywords: string[];
  error?: string;
  kind?: 'file' | 'folder' | string;
  root_path?: string;
  meta?: Record<string, any>;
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
  const [folderOpen, setFolderOpen] = useState(false);
  const [folderForm, setFolderForm] = useState({ path: '', title: '', agentId: '', projectId: selectedProjectId || '' });
  const [folderBusy, setFolderBusy] = useState(false);
  const [folderError, setFolderError] = useState('');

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

  const openFolder = () => {
    setFolderForm({ path: '', title: '', agentId: '', projectId: selectedProjectId || '' });
    setFolderError('');
    setFolderOpen(true);
  };

  const addFolder = async () => {
    if (!folderForm.path.trim()) {
      setFolderError('مسیر کامل پوشه یا ریپو را بنویس؛ مثلاً C:\\Projects\\my-repo یا D:\\Docs\\handbook');
      return;
    }
    setFolderBusy(true);
    setFolderError('');
    try {
      const created = await post<ReferenceSource>('/api/references/folder', {
        path: folderForm.path.trim(),
        title: folderForm.title.trim(),
        agent_id: folderForm.agentId,
        project_id: folderForm.projectId,
      });
      setFolderOpen(false);
      notify(`پوشهٔ مرجع «${created.title}» ثبت شد؛ فایل‌های قابل‌خواندنش در پس‌زمینه index می‌شوند و خودکار در یادگیری استفاده می‌شوند.`, 'ok');
      await load();
    } catch (err) {
      setFolderError(formatError(err));
    } finally {
      setFolderBusy(false);
    }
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
        description="کتاب‌ها، مستندات یا پوشه‌های ابزار/ریپو را به هر ایجنت بده تا Studio آن‌ها را محلی بخواند و به‌عنوان دانش قابل‌جست‌وجو ذخیره کند. پس از آماده‌شدن، بخش‌های مرتبط (و خلاصهٔ کتابخانهٔ مرجع) خودکار در پرامپت‌های بعدی همان ایجنت قرار می‌گیرد؛ لازم نیست کاربر بگوید «از رفرنس استفاده کن». می‌توانی PDF یا سند را آپلود کنی یا یک پوشه/ریپوی کامل مثل پوشهٔ SEO یا ابزارهای ویدیو را با مسیرش اضافه کنی."
        actions={
          <>
            <Badge tone={ready ? 'ok' : 'neutral'}>{ready} ready · {items.length} total</Badge>
            <Button onClick={() => void load()}><RefreshCw size={14} /> Refresh</Button>
            <Button id="add-folder-btn" onClick={openFolder}><FolderOpen size={14} /> افزودن پوشه / ریپو</Button>
            <Button variant="primary" id="upload-reference-btn" onClick={openUpload}><Upload size={14} /> Add book / document</Button>
          </>
        }
      />
      <ErrorNotice message={error} onDismiss={() => setError('')} />
      <div className="nf-mandatory-banner compact">
        <div className="nf-mandatory-icon"><BookOpen size={19} /></div>
        <div className="grow">
          <strong>How Reference Learning works</strong>
          <p>کتاب‌ها و پوشه‌ها محلی و بدون مصرف توکن مدل پردازش و تکه‌تکه می‌شوند. هنگام پاسخ هر ایجنت، «کتابخانهٔ مرجع» (عنوان‌ها، خلاصه‌ها و مسیر پوشه‌ها) همیشه خودکار در زمینه می‌آید و بخش‌های مرتبط با درخواست روی آن اضافه می‌شود؛ در حالت حالت هدف/Infinity هم مرجع‌ها در هر تلاش استفاده می‌شوند. برای پوشه‌ها، ایجنت ابزاردار می‌تواند فایل‌ها را از همان مسیر هم بخواند. رفرنس‌های اختصاصی هر ایجنت خصوصی می‌مانند و رفرنس‌های مشترک برای همه از جمله کارن استفاده می‌شوند. افزودن پوشه از چت هم ممکن است: «پوشه C:\\Projects\\my-repo را به عنوان مرجع اضافه کن».</p>
        </div>
      </div>

      {loading && items.length === 0 && <div className="ws-loading"><Spinner label="Loading references…" /></div>}
      {!loading && items.length === 0 && (
        <div className="nf-reference-empty">
          <div className="nf-reference-empty-icon"><BookOpen size={26} /></div>
          <h2>No reference books or folders yet</h2>
          <p>یک کتاب/سند آپلود کن یا مسیر یک پوشهٔ ابزار/ریپو (مثل C:\\Projects\\my-repo یا D:\\Docs\\handbook) را اضافه کن تا کل محتوای قابل‌خواندنش یاد گرفته شود و خودکار در پاسخ‌ها استفاده شود.</p>
          <div className="row-wrap" style={{ justifyContent: 'center' }}>
            <Button variant="accent" onClick={openUpload}><Upload size={14} /> Add the first reference</Button>
            <Button onClick={openFolder}><FolderOpen size={14} /> افزودن پوشه / ریپو</Button>
          </div>
        </div>
      )}

      <div className="nf-reference-grid">
        {items.map((item) => (
          <article className={`nf-reference-card status-${item.status} ${item.kind === 'folder' ? 'is-folder' : ''}`} key={item.id} data-reference-id={item.id}>
            <div className="nf-reference-head">
              <span className={`nf-reference-file kind-${item.kind === 'folder' ? 'folder' : (item.filename.split('.').pop()?.toLowerCase() || 'txt')}`}>{item.kind === 'folder' ? <FolderOpen size={17} aria-hidden="true" /> : (item.filename.split('.').pop()?.toUpperCase().slice(0, 4) || 'DOC')}</span>
              <div className="grow">
                <h3>{item.title}</h3>
                <small>{item.kind === 'folder' ? 'Folder / Repo reference' : item.filename} · {formatBytes(item.size)} · added {formatWhen(item.created_at)}</small>
              </div>
              <Badge tone={item.status === 'ready' ? 'ok' : item.status === 'failed' ? 'danger' : 'warn'}>{item.status === 'ready' ? `${item.chunks_count} chunks` : item.status}</Badge>
            </div>
            <div className="row-wrap">
              <Badge tone={item.kind === 'folder' ? 'info' : 'neutral'}>{item.kind === 'folder' ? 'پوشه / ریپو' : 'فایل / کتاب'}</Badge>
              <Badge tone={item.agent_id ? 'accent' : 'info'}>{item.agent_id ? `Learned by ${item.agent_name}` : 'Shared with all agents (automatic)'}</Badge>
              <Badge tone="outline">{item.project_id ? item.project_name : 'All projects'}</Badge>
            </div>
            {item.kind === 'folder' && item.root_path && <div className="nf-reference-root"><code className="mono" dir="ltr">{item.root_path}</code>{item.meta?.files_indexed ? <small>{item.meta.files_indexed} فایل index شد{item.meta.truncated ? ' (محدود به سقف امن)' : ''}</small> : null}</div>}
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
        open={folderOpen}
        onClose={() => { if (!folderBusy) setFolderOpen(false); }}
        title="افزودن پوشه / ریپو به‌عنوان مرجع (Reference Sources)"
        footer={
          <>
            <Button onClick={() => setFolderOpen(false)} disabled={folderBusy}>انصراف</Button>
            <Button variant="accent" loading={folderBusy} disabled={!folderForm.path.trim()} onClick={() => void addFolder()}><FolderOpen size={14} /> ثبت و یادگیری پوشه</Button>
          </>
        }
      >
        <ErrorNotice message={folderError} onDismiss={() => setFolderError('')} />
        <Field label="مسیر کامل پوشه یا ریپو" hint="مثلاً C:\\Projects\\my-repo یا D:\\Docs\\handbook. فایل‌های متنی/کد/مستند (README، md، py، js، ts، json و ...) به‌صورت خودکار خوانده و index می‌شوند؛ پوشه‌های سیستمی، .git، node_modules و خروجی‌های حجیم نادیده گرفته می‌شوند.">
          <input className="input" dir="ltr" aria-label="مسیر پوشهٔ مرجع" value={folderForm.path} onChange={(event) => setFolderForm({ ...folderForm, path: event.target.value })} placeholder="C:\\Projects\\my-repo" />
        </Field>
        <Field label="عنوان نمایشی (اختیاری)">
          <input className="input" value={folderForm.title} onChange={(event) => setFolderForm({ ...folderForm, title: event.target.value })} placeholder="مثلاً ابزارهای سئو یا ابزارهای ساخت ویدیو" />
        </Field>
        <div className="form-row">
          <Field label="چه کسی یاد بگیرد؟" hint="پیش‌فرض «همهٔ ایجنت‌ها (مشترک)» است تا کارن و همهٔ ایجنت‌ها خودکار استفاده کنند.">
            <select className="select" value={folderForm.agentId} onChange={(event) => setFolderForm({ ...folderForm, agentId: event.target.value })}>
              <option value="">All agents (shared, including Karen)</option>
              {rootAgents.map((agent) => <option key={agent.id} value={agent.id}>{agent.name}{agent.super_agent ? ' (Super Agent)' : ''}</option>)}
            </select>
          </Field>
          <Field label="محدودهٔ پروژه" hint="خالی یعنی در همهٔ پروژه‌ها قابل استفاده باشد؛ یا این دانش را فقط داخل یک پروژه نگه دار.">
            <select className="select" value={folderForm.projectId} onChange={(event) => setFolderForm({ ...folderForm, projectId: event.target.value })}>
              <option value="">All projects</option>
              {projects.map((project: Project) => <option key={project.id} value={project.id}>{project.name}</option>)}
            </select>
          </Field>
        </div>
        <div className="banner banner-info" style={{ marginBottom: 0 }}>
          <FolderOpen size={15} />
          <span>این پوشه کپی نمی‌شود؛ محتوایش در دیتابیس محلی index می‌شود و مسیرش هم به ایجنت‌های ابزاردار داده می‌شود تا در صورت نیاز مستقیم فایل‌ها را بخوانند. استفاده از آن خودکار است و به گفتن «از رفرنس استفاده کن» نیاز ندارد.</span>
        </div>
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
