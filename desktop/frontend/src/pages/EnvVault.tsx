import { useCallback, useEffect, useMemo, useState } from 'react';
import { CheckCircle2, KeyRound, Lock, RefreshCw, ShieldCheck, Trash2, Upload } from 'lucide-react';
import { del, formatError, get, post } from '../lib/api';
import type { EnvVarEntry } from '../lib/types';
import { useStudio } from '../state/StudioContext';
import { Badge, Button, ErrorNotice, Field, PageHeader } from '../components/ui';

type VaultStatus = { backend?: string; available?: boolean; label?: string } | null;

export function EnvVaultPage() {
  const { projects, selectedProjectId, notify, connected } = useStudio();
  const [vars, setVars] = useState<EnvVarEntry[]>([]);
  const [vault, setVault] = useState<VaultStatus>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [key, setKey] = useState('');
  const [value, setValue] = useState('');
  const [description, setDescription] = useState('');
  const [scope, setScope] = useState<'global' | 'project'>('global');
  const [projectId, setProjectId] = useState(selectedProjectId || '');
  const [importText, setImportText] = useState('');

  useEffect(() => {
    if (selectedProjectId) setProjectId((current) => current || selectedProjectId);
  }, [selectedProjectId]);

  const load = useCallback(async () => {
    try {
      const data = await get<{ vars: EnvVarEntry[]; vault: VaultStatus }>('/api/env');
      setVars(data.vars || []);
      setVault(data.vault || null);
      setError('');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load, connected]);

  const save = async () => {
    if (!key.trim() || !value.trim()) {
      setError('نام و مقدار متغیر را وارد کن.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const targetProject = scope === 'project' ? (projectId || selectedProjectId || '') : '';
      if (scope === 'project' && !targetProject) {
        setError('برای متغیر پروژه‌ای، اول یک پروژه را انتخاب کن.');
        return;
      }
      await post<EnvVarEntry>('/api/env', {
        key: key.trim().toUpperCase(),
        value,
        description: description.trim(),
        project_id: targetProject,
        shared: true,
      });
      notify(`${key.trim().toUpperCase()} در Env Vault ذخیره شد و بلافاصله در اختیار ایجنت‌هاست.`, 'ok');
      setKey('');
      setValue('');
      setDescription('');
      await load();
    } catch (err) {
      setError(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const runImport = async () => {
    if (!importText.trim()) return;
    setBusy(true);
    setError('');
    try {
      const targetProject = scope === 'project' ? (projectId || selectedProjectId || '') : '';
      const result = await post<{ imported: string[]; errors: string[] }>('/api/env/import', {
        text: importText,
        project_id: targetProject,
        shared: true,
      });
      const im = result.imported || [];
      notify(im.length ? `${im.length} متغیر ذخیره شد: ${im.join('، ')}` : 'هیچ متغیری ذخیره نشد.', im.length ? 'ok' : 'error');
      if (result.errors?.length) setError(result.errors.join(' | '));
      setImportText('');
      await load();
    } catch (err) {
      setError(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const remove = async (entry: EnvVarEntry) => {
    setBusy(true);
    try {
      await del(`/api/env/${entry.id}`);
      notify(`${entry.key} حذف شد.`, 'ok');
      await load();
    } catch (err) {
      setError(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const projectName = (id: string) => projects.find((item) => item.id === id)?.name || id;
  const grouped = useMemo(() => ({
    global: vars.filter((item) => !item.project_id),
    project: vars.filter((item) => Boolean(item.project_id)),
  }), [vars]);

  const row = (entry: EnvVarEntry) => (
    <div className="env-item" key={entry.id} data-env-key={entry.key}>
      <KeyRound size={16} aria-hidden="true" />
      <div className="grow" style={{ minWidth: 0 }}>
        <div className="env-item-key">{entry.key}</div>
        <div className="env-item-sub">
          <span className={`env-pill ${entry.project_id ? 'project' : ''}`}>{entry.project_id ? `پروژهٔ ${projectName(entry.project_id)}` : 'مشترک بین همهٔ ایجنت‌ها'}</span>
          {entry.description && <span>{entry.description}</span>}
          <span className="env-item-value">{entry.preview || '••••••'}</span>
          {entry.has_value && <CheckCircle2 size={12} aria-label="ذخیره‌شده در Vault" />}
        </div>
      </div>
      <Button size="sm" variant="ghost" onClick={() => void remove(entry)} disabled={busy} aria-label={`حذف ${entry.key}`}>
        <Trash2 size={13} />
      </Button>
    </div>
  );

  return (
    <div className="page env-page" data-page="env-vault">
      <PageHeader
        title="Env Vault · گاوصندوق متغیرهای محیطی"
        description="کلیدهای API و متغیرهای محیطی را یک‌بار اینجا ذخیره کن؛ مقدارها رمزنگاری‌شده در Windows Credential Manager می‌مانند و همهٔ ایجنت‌ها، Karen، مدل‌ها و ابزارها بلافاصله از آن‌ها استفاده می‌کنند. خود ایجنت‌ها هم می‌توانند کلید جدید را در Vault اضافه کنند."
        actions={<Button onClick={() => void load()}><RefreshCw size={14} /> به‌روزرسانی</Button>}
      />
      <ErrorNotice message={error} onDismiss={() => setError('')} />
      <div className="nf-consultant-note" style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
        <Badge tone={vault?.available === false ? 'warn' : 'ok'}><Lock size={12} /> Vault: {vault?.label || vault?.backend || 'OS vault'}</Badge>
        <span>ذخیرهٔ <b>GITHUB_TOKEN</b> یا <b>GH_TOKEN</b> اتصال GitHub را خودکار فعال می‌کند؛ ذخیرهٔ <b>ZAI_API_KEY</b> پرووایدر Z.AI را می‌سازد.</span>
      </div>

      <div className="env-grid">
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <section className="env-card">
            <h2><ShieldCheck size={16} /> افزودن متغیر جدید</h2>
            <p className="env-hint">نام باید مثل <code>OPENAI_API_KEY</code> یا <code>GITHUB_TOKEN</code> باشد (فقط حروف بزرگ، عدد و _). مقدار هرگز در API یا لاگ برنمی‌گردد.</p>
            <div className="env-form">
              <div className="env-form-row">
                <Field label="نام متغیر">
                  <input className="input" dir="ltr" value={key} onChange={(event) => setKey(event.target.value.toUpperCase())} placeholder="GITHUB_TOKEN" data-env-key-input />
                </Field>
                <Field label="مقدار">
                  <input className="input" dir="ltr" type="password" autoComplete="off" value={value} onChange={(event) => setValue(event.target.value)} placeholder="ghp_…" data-env-value-input />
                </Field>
              </div>
              <Field label="توضیح (اختیاری)">
                  <input className="input" value={description} onChange={(event) => setDescription(event.target.value)} placeholder="مثلاً توکن دسترسی GitHub برای ایجنت‌ها" />
                </Field>
              <div className="env-form-row" style={{ alignItems: 'center' }}>
                <label className="env-check"><input type="radio" name="env-scope" checked={scope === 'global'} onChange={() => setScope('global')} /> مشترک بین همهٔ ایجنت‌ها</label>
                <label className="env-check"><input type="radio" name="env-scope" checked={scope === 'project'} onChange={() => setScope('project')} /> مخصوص یک پروژه</label>
                {scope === 'project' && (
                  <select className="select" value={projectId} onChange={(event) => setProjectId(event.target.value)} aria-label="پروژه">
                    <option value="">انتخاب پروژه…</option>
                    {projects.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                  </select>
                )}
              </div>
              <div>
                <Button variant="primary" onClick={() => void save()} disabled={busy} data-env-save><Lock size={13} /> ذخیره در Vault</Button>
              </div>
            </div>
          </section>

          <section className="env-card env-import">
            <h2><Upload size={16} /> افزودن گروهی (.env)</h2>
            <p className="env-hint">چند خط <code>KEY=VALUE</code> را بچسبان تا همه با هم ذخیره شوند.</p>
            <textarea className="input" dir="ltr" value={importText} onChange={(event) => setImportText(event.target.value)} placeholder={'GITHUB_TOKEN=ghp_…\nZAI_API_KEY=…'} aria-label="محتوای env" />
            <div style={{ marginTop: 8 }}>
              <Button onClick={() => void runImport()} disabled={busy || !importText.trim()} data-env-import><Upload size={13} /> افزودن همه</Button>
            </div>
          </section>
        </div>

        <section className="env-card">
          <h2>متغیرهای ذخیره‌شده</h2>
          <p className="env-hint">این کلیدها به همهٔ مدل‌ها، ابزارها، ترمینال ایجنت‌ها و GitHub/Z.AI تزریق می‌شوند. مقدار واقعی فقط در Vault سیستم‌عامل است.</p>
          {loading ? <div className="env-empty">در حال بارگذاری…</div> : vars.length === 0 ? (
            <div className="env-empty" data-env-empty>هنوز متغیری ذخیره نشده. اولین کلید را از فرم روبه‌رو اضافه کن.</div>
          ) : (
            <div className="env-list">
              {grouped.global.length > 0 && <div className="ws-agent-folder-label">مشترک بین همهٔ ایجنت‌ها</div>}
              {grouped.global.map(row)}
              {grouped.project.length > 0 && <div className="ws-agent-folder-label">متغیرهای پروژه‌ای</div>}
              {grouped.project.map(row)}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
