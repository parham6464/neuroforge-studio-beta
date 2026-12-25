import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle, ArrowDownToLine, ArrowUpFromLine, Bot, CheckCircle2, Github, GitBranch, GitCommitHorizontal, GitFork, GitMerge, History, Loader2, RefreshCw, RotateCcw, Save, Search, Send, ShieldCheck, Sparkles, Star, Trash2, Undo2, Users, XCircle,
} from 'lucide-react';
import { formatError, get, post } from '../lib/api';
import { useStudio } from '../state/StudioContext';
import { Badge, Button, EmptyState, ErrorNotice, PageHeader } from '../components/ui';

type Pending = { title: string; simple: string; technical?: string; confirm: () => Promise<any> };
type Tab = 'overview' | 'branches' | 'history' | 'sync' | 'stash' | 'people' | 'assistant';

export function GitFlowPage() {
  const { selectedProject, selectedProjectId, notify } = useStudio();
  const [mode, setMode] = useState<'simple' | 'pro'>(() => (window.localStorage.getItem('nf.gitflow.mode') === 'pro' ? 'pro' : 'simple'));
  const [tab, setTab] = useState<Tab>('overview');
  const [overview, setOverview] = useState<any>(null);
  const [branches, setBranches] = useState<any[]>([]);
  const [compare, setCompare] = useState<any>(null);
  const [history, setHistory] = useState<any[]>([]);
  const [sync, setSync] = useState<any>(null);
  const [stash, setStash] = useState<any[]>([]);
  const [contributors, setContributors] = useState<any[]>([]);
  const [pulls, setPulls] = useState<any>(null);
  const [prDetail, setPrDetail] = useState<any>(null);
  const [terms, setTerms] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState<{ ok: boolean; text: string; technical?: string } | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState('');
  const [commitMessage, setCommitMessage] = useState('');
  const [stashMessage, setStashMessage] = useState('');
  const [newBranch, setNewBranch] = useState('');
  const [compareBase, setCompareBase] = useState('main');
  const [compareHead, setCompareHead] = useState('');
  const [selectedCommit, setSelectedCommit] = useState<any>(null);
  const [filePath, setFilePath] = useState('');
  const [fileDiff, setFileDiff] = useState<any>(null);
  const [blame, setBlame] = useState<any>(null);
  const [assistantText, setAssistantText] = useState('');
  const [assistantResult, setAssistantResult] = useState<any>(null);
  const [termQuery, setTermQuery] = useState('');
  const [repoUrl, setRepoUrl] = useState('');
  const [newRepoName, setNewRepoName] = useState('');
  const [newRepoPrivate, setNewRepoPrivate] = useState(false);

  const base = selectedProjectId ? `/api/projects/${selectedProjectId}/gitflow` : '';

  const loadOverview = useCallback(async () => {
    if (!base) return;
    setLoading(true);
    try {
      const data = await get<any>(base);
      setOverview(data);
      if (Array.isArray(data.terms)) setTerms(data.terms);
      if (data.is_repo) {
        setSync(await get<any>(`${base}/sync`));
      }
      setError('');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setLoading(false);
    }
  }, [base]);

  useEffect(() => {
    setOverview(null);
    setBranches([]);
    setCompare(null);
    setHistory([]);
    setSync(null);
    setStash([]);
    setContributors([]);
    setPulls(null);
    setPrDetail(null);
    setPending(null);
    setNotice(null);
    setSelectedCommit(null);
    setFileDiff(null);
    setBlame(null);
    setAssistantResult(null);
    setRepoUrl('');
    setNewRepoName('');
    if (selectedProjectId) void loadOverview();
  }, [selectedProjectId, loadOverview]);

  const loadTab = useCallback(async (nextTab: Tab) => {
    if (!base || !overview?.is_repo) return;
    try {
      if (nextTab === 'branches') {
        const data = await get<any>(`${base}/branches`);
        setBranches(data.branches || []);
        setCompareBase((current) => current || data.base || 'main');
      } else if (nextTab === 'history') {
        const data = await get<any>(`${base}/history?limit=40`);
        setHistory(data.commits || []);
      } else if (nextTab === 'sync') {
        setSync(await get<any>(`${base}/sync`));
      } else if (nextTab === 'stash') {
        const data = await get<any>(`${base}/stash`);
        setStash(data.stashes || []);
      } else if (nextTab === 'people') {
        const data = await get<any>(`${base}/contributors`);
        setContributors(data.contributors || []);
        setPulls(await get<any>(`${base}/github/pulls`));
      }
    } catch (err) {
      setError(formatError(err));
    }
  }, [base, overview?.is_repo]);

  useEffect(() => {
    if (overview?.is_repo) void loadTab(tab);
  }, [tab, overview?.is_repo, loadTab]);

  const changeMode = (next: 'simple' | 'pro') => {
    setMode(next);
    try {
      window.localStorage.setItem('nf.gitflow.mode', next);
    } catch {
      /* ignore */
    }
  };

  // Generic action runner: handles requires_confirmation by showing an inline confirm bar.
  const runAction = async (label: string, fn: () => Promise<any>, confirmFn?: () => Promise<any>, quiet = false) => {
    setBusy(label);
    setNotice(null);
    setError('');
    try {
      const res = await fn();
      if (res && res.ok === false && res.requires_confirmation && confirmFn) {
        setPending({ title: label, simple: res.simple || res.error || 'This operation needs your confirmation.', technical: res.technical || res.command, confirm: confirmFn });
        return null;
      }
      if (res && res.ok === false) {
        setNotice({ ok: false, text: res.error || res.simple || 'Operation failed.', technical: res.technical });
        return res;
      }
      if (!quiet) {
        const text = res?.simple || res?.message || `${label}: done.`;
        setNotice({ ok: true, text: typeof text === 'string' ? text : `${label}: done.`, technical: res?.technical || res?.command });
      }
      setPending(null);
      await loadOverview();
      await loadTab(tab);
      return res;
    } catch (err) {
      const message = formatError(err);
      setNotice({ ok: false, text: message });
      return null;
    } finally {
      setBusy('');
    }
  };

  const confirmPending = async () => {
    if (!pending) return;
    const current = pending;
    setPending(null);
    await runAction(current.title, current.confirm);
  };

  const initRepo = () => {
    void runAction('ساخت مخزن Git', () => post(`${base}/init`, { confirm: true }));
  };

  const connectRemote = () => {
    const url = repoUrl.trim();
    if (!url) {
      notify('لینک مخزن گیت‌هاب را وارد کن؛ مثلاً https://github.com/username/repo', 'error');
      return;
    }
    void runAction('تنظیم Remote گیت‌هاب', () => post(`${base}/remote`, { url, confirm: true })).then((res) => {
      if (res?.ok) setRepoUrl('');
    });
  };

  const createGithubRepo = () => {
    const fallbackName = (selectedProject?.name || 'my-project').toLowerCase().replace(/[^a-z0-9._-]+/g, '-').replace(/^-+|-+$/g, '') || 'my-project';
    const name = newRepoName.trim() || fallbackName;
    void runAction('ساخت مخزن در GitHub', () => post(`${base}/github/create`, { name, private: newRepoPrivate, confirm: true })).then((res) => {
      if (res?.ok) setNewRepoName('');
    });
  };

  const executePlanStep = (step: any, index: number) => {
    const rawEndpoint = String(step?.endpoint || '');
    const endpoint = rawEndpoint
      .replace('/api/projects/{id}/gitflow', base)
      .replace('/api/projects/{id}', selectedProjectId ? `/api/projects/${selectedProjectId}` : '');
    if (!endpoint || !endpoint.startsWith('/api/')) {
      notify('این مرحله قابل اجرای مستقیم نیست؛ دستی انجامش بده.', 'error');
      return;
    }
    const payload = step?.payload && typeof step.payload === 'object' ? { ...step.payload } : {};
    const run = (confirm: boolean) => post(endpoint, { ...payload, confirm });
    const label = step?.kind ? String(step.kind) : `مرحله ${index + 1}`;
    if (step?.requires_confirm) {
      setPending({
        title: `تأیید مرحلهٔ ${label}`,
        simple: String(step?.note || step?.simple || 'این عملیات نیاز به تأیید تو دارد.'),
        technical: typeof step?.payload === 'object' ? JSON.stringify(step.payload) : undefined,
        confirm: () => run(true),
      });
      return;
    }
    void runAction(`اجرای ${label}`, () => run(false));
  };

  const commit = () => {
    if (!commitMessage.trim()) return;
    void runAction('Commit', () => post(`${base}/commit`, { message: commitMessage.trim(), confirm: false }), () => post(`${base}/commit`, { message: commitMessage.trim(), confirm: true }));
  };

  const syncAction = (action: 'pull' | 'push' | 'fetch') => {
    const labels: Record<string, string> = { pull: 'Pull (دریافت تغییرات)', push: 'Push (ارسال کامیت‌ها)', fetch: 'Fetch (بررسی تغییرات آنلاین)' };
    void runAction(labels[action], () => post(`${base}/sync`, { action, confirm: false }), () => post(`${base}/sync`, { action, confirm: true }));
  };

  const stashAction = (action: 'push' | 'pop' | 'apply' | 'drop', index = 0) => {
    const labels: Record<string, string> = { push: 'Stash (ذخیرهٔ موقت)', pop: 'Stash pop', apply: 'Stash apply', drop: 'Stash drop' };
    void runAction(labels[action], () => post(`${base}/stash`, { action, message: action === 'push' ? stashMessage.trim() : '', index, confirm: false }), () => post(`${base}/stash`, { action, message: stashMessage.trim(), index, confirm: true }));
  };

  const branchAction = (action: 'create' | 'switch' | 'delete', name: string) => {
    const labels: Record<string, string> = { create: `ساخت شاخهٔ ${name}`, switch: `رفتن به شاخهٔ ${name}`, delete: `حذف شاخهٔ ${name}` };
    void runAction(labels[action], () => post(`${base}/branches`, { action, name, confirm: false }), () => post(`${base}/branches`, { action, name, confirm: true }));
  };

  const runCompare = async () => {
    if (!base) return;
    setBusy('compare');
    try {
      const data = await get<any>(`${base}/compare?base=${encodeURIComponent(compareBase)}&head=${encodeURIComponent(compareHead || overview?.branch || '')}`);
      setCompare(data);
      setError('');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setBusy('');
    }
  };

  const mergeSource = (source: string, target: string) => {
    const label = `ادغام ${source} داخل ${target}`;
    void runAction(label, () => post(`${base}/merge`, { source, target, confirm: false }), () => post(`${base}/merge`, { source, target, confirm: true }));
  };

  const recovery = (action: string, ref = '', path = '') => {
    const labels: Record<string, string> = { revert: 'Revert (برگرداندن امن)', reset: 'Reset (با پشتیبان)', restore_file: 'Restore file (بازگردانی فایل)' };
    void runAction(labels[action] || action, () => post(`${base}/recovery`, { action, ref, path, confirm: false, keep_backup: true }), () => post(`${base}/recovery`, { action, ref, path, confirm: true, keep_backup: true }));
  };

  const loadFileDiff = async () => {
    if (!base || !filePath.trim()) return;
    try {
      setFileDiff(await get<any>(`${base}/file-diff?path=${encodeURIComponent(filePath.trim())}`));
    } catch (err) {
      setError(formatError(err));
    }
  };

  const loadBlame = async () => {
    if (!base || !filePath.trim()) return;
    try {
      setBlame(await get<any>(`${base}/blame?file=${encodeURIComponent(filePath.trim())}`));
    } catch (err) {
      setError(formatError(err));
    }
  };

  const askAssistant = async () => {
    if (!base || !assistantText.trim()) return;
    setBusy('assistant');
    setAssistantResult(null);
    try {
      setAssistantResult(await post<any>(`${base}/assistant`, { text: assistantText.trim() }));
    } catch (err) {
      setError(formatError(err));
    } finally {
      setBusy('');
    }
  };

  const loadPull = async (number: number) => {
    try {
      setPrDetail(await get<any>(`${base}/github/pulls/${number}`));
    } catch (err) {
      setError(formatError(err));
    }
  };

  const filteredTerms = useMemo(() => {
    const query = termQuery.trim().toLowerCase();
    if (!query) return terms;
    return terms.filter((term: any) => JSON.stringify(term).toLowerCase().includes(query));
  }, [terms, termQuery]);

  if (!selectedProject) {
    return (
      <div className="page">
        <PageHeader title="GitFlow Intelligence" description="A beginner-friendly Git and GitHub workspace with real git, safe previews and confirmations." />
        <EmptyState icon={<GitBranch size={22} />} title="Open a project to use GitFlow" description="Branches, compare/merge with conflict preview, history, safe sync, stash, recovery with backup and a plain-language assistant." />
      </div>
    );
  }

  const branchName = overview?.branch || '';
  const changes = overview?.changes || [];

  return (
    <div className="page gfi-page" data-testid="gitflow-page">
      <PageHeader
        title="GitFlow Intelligence"
        description={`Git و GitHub به زبان ساده برای ${selectedProject.name} — ادغام، همگام‌سازی و بازیابی همیشه اول پیش‌نمایش و تأیید دارند؛ هیچ Push اجباری یا بازنویسی تاریخچه‌ای انجام نمی‌شود.`}
        actions={
          <>
            <div className="gfi-mode" role="group" aria-label="GitFlow mode">
              <button type="button" className={mode === 'simple' ? 'active' : ''} onClick={() => changeMode('simple')} data-testid="gfi-mode-simple">Simple · ساده</button>
              <button type="button" className={mode === 'pro' ? 'active' : ''} onClick={() => changeMode('pro')} data-testid="gfi-mode-pro">Pro · حرفه‌ای</button>
            </div>
            <Button onClick={() => void loadOverview()} disabled={loading}>{loading ? <Loader2 size={14} className="spin" /> : <RefreshCw size={14} />} Refresh</Button>
          </>
        }
      />
      {error && <ErrorNotice message={error} onDismiss={() => setError('')} />}

      {notice && (
        <div className={`gfi-notice ${notice.ok ? 'ok' : 'failed'}`} role="status" data-testid="gfi-notice">
          {notice.ok ? <CheckCircle2 size={15} /> : <XCircle size={15} />}
          <div className="grow">
            <div style={{ whiteSpace: 'pre-wrap' }}>{notice.text}</div>
            {mode === 'pro' && notice.technical && <pre className="gfi-technical mono">{notice.technical}</pre>}
          </div>
          <button type="button" className="nce-mini" onClick={() => setNotice(null)} aria-label="Dismiss notice">×</button>
        </div>
      )}
      {pending && (
        <div className="gfi-confirm" role="alertdialog" aria-label="Confirmation required" data-testid="gfi-confirm">
          <div className="grow">
            <strong><ShieldCheck size={14} /> تأیید لازم است — {pending.title}</strong>
            <p style={{ margin: '4px 0', whiteSpace: 'pre-wrap' }}>{pending.simple}</p>
            {mode === 'pro' && pending.technical && <pre className="gfi-technical mono">{pending.technical}</pre>}
          </div>
          <Button variant="accent" onClick={() => void confirmPending()} disabled={Boolean(busy)} data-testid="gfi-confirm-yes">تأیید و ادامه</Button>
          <Button onClick={() => setPending(null)} data-testid="gfi-confirm-no">لغو</Button>
        </div>
      )}

      {overview && overview.is_repo === false && (
        <div className="card gfi-onboard" data-testid="gfi-onboard">
          <GitFork size={26} />
          <h2 className="card-title">این پوشه هنوز مخزن Git نیست</h2>
          <p className="text-sm">{overview.message || 'با ساخت مخزن می‌توانی نسخه‌بندی را شروع کنی؛ فایل‌هایت دست‌نخورده می‌مانند.'}</p>
          <Button variant="accent" onClick={initRepo} disabled={Boolean(busy)} data-testid="gfi-init"><GitBranch size={14} /> ساخت مخزن Git</Button>
        </div>
      )}

      {overview?.is_repo && (
        <>
          <div className="gfi-summary card" data-testid="gfi-summary">
            <div className="gfi-summary-item"><small>شاخهٔ فعلی (Branch)</small><strong><GitBranch size={14} /> {branchName || '—'}</strong></div>
            <div className="gfi-summary-item"><small>شاخهٔ اصلی</small><strong>{overview.base_branch || 'main'}</strong></div>
            <div className="gfi-summary-item"><small>جلوتر از upstream (Push نشده)</small><strong>{overview.ahead_upstream ?? 0}</strong></div>
            <div className="gfi-summary-item"><small>عقب‌تر از upstream (دریافت‌نشده)</small><strong>{overview.behind_upstream ?? 0}</strong></div>
            <div className="gfi-summary-item"><small>تغییرات ذخیره‌نشده</small><strong>{overview.changes_count ?? changes.length}</strong></div>
            <div className="gfi-summary-item"><small>Stash</small><strong>{overview.stash_count ?? 0}</strong></div>
            <div className="gfi-summary-item"><small>وضعیت</small><strong>{overview.clean ? 'پاک و همگام' : 'نیاز به Commit یا Stash'}</strong></div>
          </div>

          <div className="gfi-tabs" role="tablist">
            {([
              ['overview', 'نمای کلی', GitFork], ['branches', 'شاخه‌ها و ادغام', GitMerge], ['history', 'تاریخچه و بازیابی', History],
              ['sync', 'همگام‌سازی امن', ArrowDownToLine], ['stash', 'Stash', Save], ['people', 'مشارکت‌کنندگان و PR', Users], ['assistant', 'دستیار Git', Bot],
            ] as [Tab, string, any][]).map(([id, label, Icon]) => (
              <button type="button" key={id} role="tab" aria-selected={tab === id} className={tab === id ? 'active' : ''} onClick={() => setTab(id)} data-testid={`gfi-tab-${id}`}><Icon size={13} /> {label}</button>
            ))}
          </div>

          {tab === 'overview' && (
            <div className="gfi-panel" data-testid="gfi-panel-overview">
              <div className="gfi-grid">
                <div className="card">
                  <h3 className="card-title"><Save size={15} /> ثبت تغییرات (Commit)</h3>
                  <p className="text-sm text-muted">تغییرات فعلی را با یک پیام روشن ثبت کن. اگر تاریخچه‌ای لازم باشد، GitFlow قبل از هر عملیات حساس توضیح می‌دهد و تأیید می‌گیرد.</p>
                  <div className="gfi-inline">
                    <input className="input grow" value={commitMessage} onChange={(event) => setCommitMessage(event.target.value)} placeholder="پیام Commit — مثلاً: رفع خطای ورود کاربر" aria-label="Commit message" data-testid="gfi-commit-message" />
                    <Button variant="accent" onClick={commit} disabled={Boolean(busy)} title="همهٔ فایل‌های تغییرکرده (git add -A) در یک Commit ثبت می‌شوند" data-testid="gfi-commit">{busy === 'Commit' ? <Loader2 size={13} className="spin" /> : <GitCommitHorizontal size={14} />} Commit همه ({overview.changes_count ?? changes.length} فایل)</Button>
                  </div>
                  <div className="gfi-inline" style={{ marginTop: 8 }}>
                    <input className="input grow" value={stashMessage} onChange={(event) => setStashMessage(event.target.value)} placeholder="پیام Stash (اختیاری) — تغییرات موقت را کنار بگذار" aria-label="Stash message" data-testid="gfi-stash-message" />
                    <Button onClick={() => stashAction('push')} disabled={Boolean(busy)} data-testid="gfi-stash-push"><Save size={13} /> Stash</Button>
                  </div>
                </div>
                <div className="card">
                  <h3 className="card-title"><ArrowDownToLine size={15} /> همگام‌سازی سریع</h3>
                  <p className="text-sm text-muted">{sync?.simple || 'برای دیدن وضعیت آنلاین، همگام‌سازی را بررسی کن.'}</p>
                  <div className="row-wrap">
                    <Button onClick={() => syncAction('fetch')} disabled={Boolean(busy)} data-testid="gfi-fetch"><Search size={13} /> Fetch</Button>
                    <Button onClick={() => syncAction('pull')} disabled={Boolean(busy)} data-testid="gfi-pull"><ArrowDownToLine size={13} /> Pull</Button>
                    <Button variant="accent" onClick={() => syncAction('push')} disabled={Boolean(busy)} data-testid="gfi-push"><ArrowUpFromLine size={13} /> Push</Button>
                  </div>
                  {mode === 'pro' && sync && (
                    <details className="gfi-details"><summary>جزئیات فنی (Technical details on demand)</summary><pre className="gfi-technical mono">{JSON.stringify({ branch: sync.branch, upstream: sync.upstream, ahead: sync.ahead_upstream, behind: sync.behind_upstream, unpushed: sync.unpushed_count, dirty: sync.dirty }, null, 2)}</pre></details>
                  )}
                </div>
              </div>
              <div className="card gfi-github-card" style={{ marginTop: 12 }} data-testid="gfi-github-panel">
                <h3 className="card-title"><Github size={15} /> اتصال به GitHub</h3>
                <p className="text-sm" style={{ margin: '4px 0 8px' }}>
                  ریموت فعلی: {overview.remote_url ? <a href={String(overview.remote_url).replace(/\.git$/, '')} target="_blank" rel="noreferrer" className="mono">{overview.remote_url}</a> : <span className="text-muted">هنوز به مخزنی در گیت‌هاب وصل نیست.</span>}
                  {overview.github?.repo && <span className="text-muted"> · شناسایی GitHub: <span className="mono">{overview.github.repo.owner}/{overview.github.repo.name}</span></span>}
                </p>
                <div className="gfi-inline">
                  <input className="input grow" value={repoUrl} onChange={(event) => setRepoUrl(event.target.value)} placeholder="لینک مخزن — https://github.com/username/repo یا username/repo" aria-label="GitHub repo URL" data-testid="gfi-remote-url" onKeyDown={(event) => { if (event.key === 'Enter') connectRemote(); }} />
                  <Button variant="accent" onClick={connectRemote} disabled={Boolean(busy) || !repoUrl.trim()} data-testid="gfi-remote-save">وصل کردن / تغییر Remote</Button>
                </div>
                <div className="gfi-inline" style={{ marginTop: 8 }}>
                  <input className="input grow" value={newRepoName} onChange={(event) => setNewRepoName(event.target.value)} placeholder="نام مخزن جدید در GitHub (مثلاً trading-bot)" aria-label="New GitHub repo name" data-testid="gfi-new-repo-name" />
                  <label className="gfi-label" style={{ flex: '0 0 auto', flexDirection: 'row', alignItems: 'center', gap: 5 }}>
                    <input type="checkbox" checked={newRepoPrivate} onChange={(event) => setNewRepoPrivate(event.target.checked)} data-testid="gfi-new-repo-private" /> خصوصی
                  </label>
                  <Button onClick={createGithubRepo} disabled={Boolean(busy)} data-testid="gfi-create-repo">ساخت مخزن جدید در GitHub</Button>
                </div>
                <p className="text-xs text-muted" style={{ margin: '6px 0 0' }}>ساخت مخزن جدید با API رسمی GitHub انجام می‌شود و به توکن <span className="mono">GITHUB_TOKEN</span> در Env Vault نیاز دارد؛ بعد از ساخت، Remote تنظیم می‌شود و Push اختیاری و با تأیید است. اگر مخزن را از قبل ساخته‌ای فقط لینکش را در کادر بالا بگذار.</p>
              </div>

              <div className="card" style={{ marginTop: 12 }}>
                <h3 className="card-title"><GitCommitHorizontal size={15} /> تغییرات فعلی ({overview.changes_count ?? changes.length})</h3>
                {changes.length === 0 && <p className="text-sm text-muted">فایل تغییرکرده‌ای نیست. کارت پاک است ✓</p>}
                <div className="gfi-change-list">
                  {changes.slice(0, 60).map((change: any, index: number) => (
                    <button type="button" key={`${change.path}:${index}`} className="gfi-change" onClick={() => { setFilePath(change.path); setTab('history'); window.setTimeout(() => void loadFileDiff(), 250); }} title="نمایش تفاوت این فایل">
                      <Badge tone={change.code?.includes('D') ? 'danger' : change.code?.includes('A') || change.code?.includes('?') ? 'ok' : 'accent'}>{change.code || change.status || 'M'}</Badge>
                      <span className="mono truncate">{change.path}</span>
                    </button>
                  ))}
                </div>
              </div>
            </div>
          )}

          {tab === 'branches' && (
            <div className="gfi-panel" data-testid="gfi-panel-branches">
              <div className="card">
                <h3 className="card-title"><GitBranch size={15} /> شاخه‌ها (Branches)</h3>
                <div className="gfi-inline" style={{ marginBottom: 8 }}>
                  <input className="input grow" value={newBranch} onChange={(event) => setNewBranch(event.target.value)} placeholder="نام شاخهٔ جدید — مثلاً feature/login-fix" aria-label="New branch name" data-testid="gfi-new-branch" />
                  <Button variant="accent" onClick={() => { if (newBranch.trim()) { branchAction('create', newBranch.trim()); setNewBranch(''); } }} disabled={!newBranch.trim() || Boolean(busy)} data-testid="gfi-create-branch">ساخت شاخه</Button>
                </div>
                <div className="gfi-branch-list">
                  {branches.map((branch: any) => (
                    <div key={branch.name} className={`gfi-branch ${branch.current ? 'current' : ''}`} data-testid="gfi-branch-row">
                      <div className="grow">
                        <strong>{branch.name}</strong> {branch.current && <Badge tone="accent">فعلی</Badge>} {branch.name === (overview.base_branch || 'main') && <Badge tone="ok">اصلی</Badge>}
                        <div className="text-xs text-muted">{branch.subject || branch.tip_subject || ''} · جلوتر: {branch.ahead ?? branch.ahead_of_base ?? 0} · عقب‌تر: {branch.behind ?? branch.behind_base ?? 0}</div>
                      </div>
                      {!branch.current && <Button size="sm" onClick={() => branchAction('switch', branch.name)} disabled={Boolean(busy)}>رفتن به این شاخه</Button>}
                      {!branch.current && branch.name !== (overview.base_branch || 'main') && <Button size="sm" onClick={() => branchAction('delete', branch.name)} disabled={Boolean(busy)}><Trash2 size={12} /></Button>}
                    </div>
                  ))}
                </div>
              </div>
              <div className="card" style={{ marginTop: 12 }}>
                <h3 className="card-title"><GitMerge size={15} /> مقایسه و ادغام (Compare & Merge)</h3>
                <div className="gfi-inline">
                  <label className="gfi-label">مبنا (Base)<input className="input" value={compareBase} onChange={(event) => setCompareBase(event.target.value)} list="gfi-branch-names" aria-label="Compare base" /></label>
                  <label className="gfi-label">شاخهٔ من (Head)<input className="input" value={compareHead} onChange={(event) => setCompareHead(event.target.value)} list="gfi-branch-names" placeholder={branchName} aria-label="Compare head" /></label>
                  <datalist id="gfi-branch-names">{branches.map((branch: any) => <option key={branch.name} value={branch.name} />)}</datalist>
                  <Button variant="accent" onClick={() => void runCompare()} disabled={busy === 'compare'} data-testid="gfi-compare">{busy === 'compare' ? <Loader2 size={13} className="spin" /> : <GitMerge size={13} />} مقایسه</Button>
                </div>
                {compare && (
                  <div className="gfi-compare" data-testid="gfi-compare-result">
                    <p className="text-sm">{compare.plain_summary}</p>
                    <div className="row-wrap">
                      <Badge tone="accent">{compare.stats?.files_changed ?? 0} فایل</Badge>
                      <Badge tone="ok">+{compare.stats?.additions ?? 0}</Badge>
                      <Badge tone="danger">-{compare.stats?.deletions ?? 0}</Badge>
                      <Badge tone={compare.merge_preview?.clean ? 'ok' : 'danger'}>{compare.merge_preview?.clean ? 'بدون تداخل پیش‌بینی‌شده' : `تداخل احتمالی در ${compare.merge_preview?.conflicts?.length ?? 0} فایل`}</Badge>
                    </div>
                    {compare.merge_preview && !compare.merge_preview.clean && (
                      <div className="nf-reply-alert" style={{ marginTop: 8 }}><AlertTriangle size={14} /><div><strong>فایل‌های دارای تداخل احتمالی:</strong><ul style={{ margin: '4px 0 0 18px' }}>{(compare.merge_preview.conflicts || []).map((item: any) => <li key={item.path || item}>{item.path || item}</li>)}</ul><small>ادغام فقط بعد از تأیید شما و با توقف امن در صورت تداخل واقعی انجام می‌شود.</small></div></div>
                    )}
                    {compare.commits?.length > 0 && <ul className="gfi-commit-mini">{compare.commits.slice(0, 10).map((item: any) => <li key={item.sha}><code>{String(item.sha || '').slice(0, 7)}</code> {item.subject}</li>)}</ul>}
                    {compare.files?.length > 0 && <div className="gfi-change-list">{(compare.files || []).slice(0, 40).map((file: any) => <div className="gfi-change" key={file.path}><Badge tone={file.status === 'A' ? 'ok' : file.status === 'D' ? 'danger' : 'accent'}>{file.status || 'M'}</Badge><span className="mono truncate">{file.path}</span><small className="text-muted">+{file.additions ?? 0} -{file.deletions ?? 0}</small></div>)}</div>}
                    <div className="row-wrap" style={{ marginTop: 8 }}>
                      <Button variant="accent" onClick={() => mergeSource(compareHead || branchName, compareBase)} disabled={Boolean(busy)} data-testid="gfi-merge"><GitMerge size={13} /> ادغام «{compareHead || branchName}» داخل «{compareBase}»</Button>
                    </div>
                    <details className="gfi-details"><summary>نمایش Patch (Pro)</summary><pre className="gfi-technical mono" dir="ltr">{compare.patch || '(empty)'}</pre></details>
                  </div>
                )}
              </div>
            </div>
          )}

          {tab === 'history' && (
            <div className="gfi-panel" data-testid="gfi-panel-history">
              <div className="gfi-grid">
                <div className="card">
                  <h3 className="card-title"><History size={15} /> تاریخچه (آخرین ۴۰ کامیت)</h3>
                  {history.length === 0 && <p className="text-sm text-muted">هنوز کامیتی ثبت نشده است.</p>}
                  <div className="gfi-history-list">
                    {history.map((item: any) => (
                      <div key={item.sha} className={`gfi-history-row ${selectedCommit?.sha === item.sha ? 'active' : ''}`}>
                        <button type="button" className="gfi-history-main" onClick={() => setSelectedCommit(item)}>
                          <code>{String(item.sha || '').slice(0, 7)}</code>
                          <span className="truncate">{item.subject}</span>
                          <small className="text-muted">{item.author || item.author_name || ''} · {String(item.date || item.committed_at || '').slice(0, 16).replace('T', ' ')}</small>
                        </button>
                        {selectedCommit?.sha === item.sha && (
                          <div className="gfi-history-actions">
                            <Button size="sm" onClick={() => recovery('revert', item.sha)} disabled={Boolean(busy)} data-testid="gfi-revert"><Undo2 size={12} /> Revert (امن)</Button>
                            <Button size="sm" onClick={() => { if (window.confirm(`Reset mixed به ${String(item.sha).slice(0, 7)}؟ قبل از آن یک شاخهٔ پشتیبان ساخته می‌شود و تغییرات فایل‌ها حفظ می‌شود.`)) recovery('reset', item.sha); }} disabled={Boolean(busy)} data-testid="gfi-reset"><RotateCcw size={12} /> Reset با پشتیبان</Button>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
                <div className="card">
                  <h3 className="card-title"><FileTextIcon /> فایل: تفاوت، بازگردانی و Blame</h3>
                  <div className="gfi-inline">
                    <input className="input grow" value={filePath} onChange={(event) => setFilePath(event.target.value)} placeholder="مسیر فایل — مثلاً src/app.py" aria-label="File path" data-testid="gfi-file-path" />
                    <Button size="sm" onClick={() => void loadFileDiff()} disabled={!filePath.trim()}>Diff</Button>
                    <Button size="sm" onClick={() => void loadBlame()} disabled={!filePath.trim()}>Blame</Button>
                  </div>
                  {filePath.trim() && <Button size="sm" style={{ marginTop: 6 }} onClick={() => recovery('restore_file', '', filePath.trim())} disabled={Boolean(busy)} data-testid="gfi-restore-file">بازگردانی فایل به آخرین Commit (تغییرات ذخیره‌نشدهٔ این فایل کنار گذاشته می‌شود)</Button>}
                  {fileDiff && (
                    <div style={{ marginTop: 8 }}>
                      <strong className="text-sm">تفاوت (Diff) · {fileDiff.path || filePath}</strong>
                      <pre className="gfi-technical mono" dir="ltr">{fileDiff.diff || fileDiff.patch || fileDiff.content || JSON.stringify(fileDiff).slice(0, 2000)}</pre>
                    </div>
                  )}
                  {blame && (
                    <div style={{ marginTop: 8 }}>
                      <strong className="text-sm">Blame — مسئول هر خط</strong>
                      <div className="gfi-blame">{Array.isArray(blame.lines) ? blame.lines.slice(0, 300).map((line: any, index: number) => <div key={index} className="gfi-blame-row"><span className="mono">{String(line.sha || line.commit || '').slice(0, 7)}</span> <span className="text-muted">{line.author || line.author_name || ''}</span> <span className="mono truncate">{line.text || line.content || ''}</span></div>) : <pre className="gfi-technical mono" dir="ltr">{JSON.stringify(blame).slice(0, 1500)}</pre>}</div>
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}

          {tab === 'sync' && (
            <div className="gfi-panel card" data-testid="gfi-panel-sync">
              <h3 className="card-title"><ArrowDownToLine size={15} /> همگام‌سازی امن (Safe Sync)</h3>
              {sync && (
                <>
                  <p className="text-sm">{sync.simple}</p>
                  <div className="row-wrap">
                    <Badge tone="neutral">Branch: {sync.branch || '—'}</Badge>
                    <Badge tone="neutral">Upstream: {sync.upstream || 'ثبت نشده'}</Badge>
                    {(sync.ahead_upstream ?? 0) > 0 && <Badge tone="accent">{sync.ahead_upstream} کامیت برای Push</Badge>}
                    {(sync.behind_upstream ?? 0) > 0 && <Badge tone="info">{sync.behind_upstream} کامیت جدید آنلاین</Badge>}
                    {sync.dirty && <Badge tone="danger">{sync.changes_count} تغییر ذخیره‌نشده</Badge>}
                  </div>
                  {sync.unpushed_commits?.length > 0 && (
                    <div style={{ marginTop: 8 }}><strong className="text-sm">کامیت‌هایی که با Push ارسال می‌شوند:</strong><ul className="gfi-commit-mini">{sync.unpushed_commits.slice(0, 15).map((item: any) => <li key={item.sha}><code>{String(item.sha || '').slice(0, 7)}</code> {item.subject}</li>)}</ul></div>
                  )}
                  <div className="row-wrap" style={{ marginTop: 10 }}>
                    <Button onClick={() => syncAction('fetch')} disabled={Boolean(busy)}><Search size={13} /> Fetch</Button>
                    <Button onClick={() => syncAction('pull')} disabled={Boolean(busy)}><ArrowDownToLine size={13} /> Pull</Button>
                    <Button variant="accent" onClick={() => syncAction('push')} disabled={Boolean(busy)}><ArrowUpFromLine size={13} /> Push</Button>
                  </div>
                  <p className="text-xs text-muted" style={{ marginTop: 8 }}>هیچ‌گاه Force Push انجام نمی‌شود؛ اگر شاخهٔ آنلاین جلوتر باشد یا تغییر ذخیره‌نشده وجود داشته باشد، Push/Pull با توضیح متوقف می‌شود و راه امن پیشنهاد می‌دهد.</p>
                </>
              )}
            </div>
          )}

          {tab === 'stash' && (
            <div className="gfi-panel card" data-testid="gfi-panel-stash">
              <h3 className="card-title"><Save size={15} /> Stash — ذخیرهٔ موقت تغییرات</h3>
              <div className="gfi-inline" style={{ marginBottom: 8 }}>
                <input className="input grow" value={stashMessage} onChange={(event) => setStashMessage(event.target.value)} placeholder="پیام Stash (اختیاری)" aria-label="Stash message tab" data-testid="gfi-stash-message-2" />
                <Button variant="accent" onClick={() => stashAction('push')} disabled={Boolean(busy)} data-testid="gfi-stash-push-2">Stash کردن تغییرات فعلی</Button>
              </div>
              {stash.length === 0 && <p className="text-sm text-muted">Stash خالی است.</p>}
              <div className="gfi-branch-list">
                {stash.map((item: any, index: number) => (
                  <div key={item.sha || index} className="gfi-branch">
                    <div className="grow"><strong>stash@{'{'}{item.index ?? index}{'}'}</strong> <span className="text-sm">{item.message || item.subject || ''}</span><div className="text-xs text-muted">{String(item.sha || '').slice(0, 7)}</div></div>
                    <Button size="sm" onClick={() => stashAction('pop', item.index ?? index)} disabled={Boolean(busy)}>Pop</Button>
                    <Button size="sm" onClick={() => stashAction('apply', item.index ?? index)} disabled={Boolean(busy)}>Apply</Button>
                    <Button size="sm" onClick={() => stashAction('drop', item.index ?? index)} disabled={Boolean(busy)}><Trash2 size={12} /></Button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {tab === 'people' && (
            <div className="gfi-panel" data-testid="gfi-panel-people">
              <div className="gfi-grid">
                <div className="card">
                  <h3 className="card-title"><Users size={15} /> مشارکت‌کنندگان (Contributors)</h3>
                  {contributors.length === 0 && <p className="text-sm text-muted">اطلاعات مشارکت‌کننده‌ای پیدا نشد.</p>}
                  <div className="gfi-branch-list">
                    {contributors.map((person: any, index: number) => (
                      <div key={person.email || person.name || index} className="gfi-branch">
                        <div className="gfi-person-avatar">{(person.name || person.author || '?').slice(0, 1).toUpperCase()}</div>
                        <div className="grow"><strong>{person.name || person.author || 'Unknown'}</strong><div className="text-xs text-muted">{person.email || ''}</div></div>
                        <Badge tone="accent">{person.commits ?? person.count ?? 0} کامیت</Badge>
                      </div>
                    ))}
                  </div>
                </div>
                <div className="card">
                  <h3 className="card-title"><GitFork size={15} /> Pull Requests گیت‌هاب</h3>
                  {pulls && pulls.ok === false && (
                    <div className="gfi-onboard-mini">
                      <AlertTriangle size={16} />
                      <p className="text-sm">{pulls.error || 'برای دیدن Pull Requestها به اتصال GitHub نیاز است. توکن GitHub را در Env Vault وارد کن (اختیاری).'}</p>
                    </div>
                  )}
                  {pulls && pulls.ok && (
                    <>
                      <p className="text-xs text-muted">{pulls.repo ? `${pulls.repo.owner}/${pulls.repo.name}` : ''} · {pulls.count ?? 0} مورد</p>
                      {(pulls.pulls || []).length === 0 && <p className="text-sm text-muted">Pull Request بازی وجود ندارد.</p>}
                      <div className="gfi-branch-list">
                        {(pulls.pulls || []).map((pr: any) => (
                          <button type="button" key={pr.number} className="gfi-pr" onClick={() => void loadPull(pr.number)}>
                            <Badge tone="accent">#{pr.number}</Badge> <span className="truncate">{pr.title}</span> <small className="text-muted">{pr.user?.login || pr.author || ''}</small>
                          </button>
                        ))}
                      </div>
                      {prDetail && (
                        <div className="gfi-pr-detail">
                          <strong>#{prDetail.number || prDetail.pull?.number} {prDetail.title || prDetail.pull?.title}</strong>
                          <p className="text-sm" style={{ whiteSpace: 'pre-wrap' }}>{prDetail.body || prDetail.pull?.body || ''}</p>
                          {(prDetail.files || []).length > 0 && <div className="gfi-change-list">{(prDetail.files || []).slice(0, 30).map((file: any) => <div key={file.filename} className="gfi-change"><Badge tone="accent">{file.status || 'M'}</Badge><span className="mono truncate">{file.filename}</span></div>)}</div>}
                        </div>
                      )}
                    </>
                  )}
                </div>
              </div>
            </div>
          )}

          {tab === 'assistant' && (
            <div className="gfi-panel card" data-testid="gfi-panel-assistant">
              <h3 className="card-title"><Bot size={15} /> دستیار Git — به زبان ساده بپرس</h3>
              <p className="text-sm text-muted">مثلاً: «آخرین تغییرات بقیه رو بگیر ولی کدهای من دست‌نخورده بمونه»، «قبل از Push چی می‌ره؟»، «چرا نمی‌تونم ادغام کنم؟»، «چه کسی این فایل رو تغییر داده؟»</p>
              <div className="gfi-inline">
                <input className="input grow" value={assistantText} onChange={(event) => setAssistantText(event.target.value)} placeholder="سؤال یا درخواست Git خود را ساده بنویس…" aria-label="Git assistant question" data-testid="gfi-assistant-input" onKeyDown={(event) => { if (event.key === 'Enter') void askAssistant(); }} />
                <Button variant="accent" onClick={() => void askAssistant()} disabled={!assistantText.trim() || busy === 'assistant'} data-testid="gfi-assistant-ask">{busy === 'assistant' ? <Loader2 size={13} className="spin" /> : <Sparkles size={13} />} بپرس</Button>
              </div>
              {assistantResult && (
                <div className="gfi-assistant-result" data-testid="gfi-assistant-result">
                  <p className="text-sm" style={{ whiteSpace: 'pre-wrap' }}>{assistantResult.simple_answer || assistantResult.error || JSON.stringify(assistantResult).slice(0, 1200)}</p>
                  {Array.isArray(assistantResult.plan) && assistantResult.plan.length > 0 && (
                    <div className="gfi-plan" data-testid="gfi-plan">
                      {assistantResult.plan.map((step: any, index: number) => (
                        <div key={index} className="gfi-plan-step">
                          <div className="row-wrap" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
                            <strong>{index + 1}. {step.title || step.label || step.action || step.kind || step.description || 'مرحله'}</strong>
                            <div className="row-wrap">
                              {step.requires_confirm && <Badge tone="accent">نیاز به تأیید</Badge>}
                              {step.endpoint && <Button size="sm" variant="accent" onClick={() => executePlanStep(step, index)} disabled={Boolean(busy)} data-testid={`gfi-plan-run-${index}`}>اجرای این مرحله</Button>}
                            </div>
                          </div>
                          {step.note && <div className="text-sm">{step.note}</div>}
                          {step.simple && <div className="text-sm">{step.simple}</div>}
                          {step.command && <code className="mono text-xs">{step.command}</code>}
                        </div>
                      ))}
                    </div>
                  )}
                  {assistantResult.learning_terms?.length > 0 && <div className="row-wrap" style={{ marginTop: 6 }}>{assistantResult.learning_terms.map((term: string) => <Badge key={term} tone="outline">{term}</Badge>)}</div>}
                  {mode === 'pro' && assistantResult.technical_details && <details className="gfi-details"><summary>جزئیات فنی</summary><pre className="gfi-technical mono" dir="ltr">{JSON.stringify(assistantResult.technical_details, null, 2)}</pre></details>}
                </div>
              )}
            </div>
          )}

          <div className="card gfi-terms" data-testid="gfi-terms">
            <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
              <h3 className="card-title"><Star size={15} /> واژه‌نامهٔ سادهٔ Git (Learning mode)</h3>
              <div className="nce-side-search gfi-term-search"><Search size={12} /><input value={termQuery} onChange={(event) => setTermQuery(event.target.value)} placeholder="جستجوی واژه…" aria-label="Search git terms" /></div>
            </div>
            {terms.length === 0 && <p className="text-sm text-muted">واژه‌نامه پس از بارگذاری مخزن نمایش داده می‌شود.</p>}
            <div className="gfi-terms-grid">
              {filteredTerms.map((term: any, index: number) => (
                <div key={term.term || term.name || index} className="gfi-term">
                  <strong>{term.term || term.name || term.title}</strong>{term.fa || term.simple || term.meaning ? <span> — {term.fa || term.simple || term.meaning}</span> : null}
                  {(term.description || term.explain || term.detail) && <div className="text-sm text-muted">{term.description || term.explain || term.detail}</div>}
                  {mode === 'pro' && term.command && <code className="mono text-xs">{term.command}</code>}
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function FileTextIcon() {
  return <History size={14} />;
}
