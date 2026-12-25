import { useCallback, useEffect, useMemo, useState } from 'react';
import { CalendarClock, Clock, Pause, Play, Plus, RefreshCw, Trash2, Zap } from 'lucide-react';
import { del, formatError, get, patch, post } from '../lib/api';
import type { ScheduledJob } from '../lib/types';
import { useStudio, useStudioEvent } from '../state/StudioContext';
import { Badge, Button, ErrorNotice, Field, Modal, PageHeader, Spinner } from '../components/ui';
import { NumberInput } from '../components/NumberInput';

const WEEKDAY_OPTIONS = [
  { value: 5, label: 'شنبه' },
  { value: 6, label: 'یکشنبه' },
  { value: 0, label: 'دوشنبه' },
  { value: 1, label: 'سه‌شنبه' },
  { value: 2, label: 'چهارشنبه' },
  { value: 3, label: 'پنجشنبه' },
  { value: 4, label: 'جمعه' },
];

type FormState = {
  name: string;
  projectId: string;
  agentId: string;
  prompt: string;
  kind: 'interval' | 'daily' | 'weekly' | 'cron';
  intervalValue: number;
  intervalUnit: 'minutes' | 'hours';
  timeOfDay: string;
  weekdays: number[];
  cronExpr: string;
  enabled: boolean;
};

const EMPTY_FORM: FormState = {
  name: '',
  projectId: '',
  agentId: 'agt_karen',
  prompt: '',
  kind: 'daily',
  intervalValue: 3,
  intervalUnit: 'hours',
  timeOfDay: '09:00',
  weekdays: [5],
  cronExpr: '0 9 * * *',
  enabled: true,
};

function formatDate(iso?: string | null): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  try {
    return date.toLocaleString('fa-IR', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  } catch {
    return date.toLocaleString();
  }
}

export function SchedulesPage() {
  const { projects, agents, selectedProjectId, notify } = useStudio();
  const [items, setItems] = useState<ScheduledJob[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ScheduledJob | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [formError, setFormError] = useState('');
  const [busy, setBusy] = useState(false);
  const [busyId, setBusyId] = useState('');
  const [deleting, setDeleting] = useState<ScheduledJob | null>(null);

  const load = useCallback(async () => {
    try {
      setItems(await get<ScheduledJob[]>('/api/schedules'));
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
    if (event.type === 'schedules.changed') void load();
  });

  const visibleAgents = useMemo(() => agents.filter((agent) => !agent.internal && !agent.parent_agent_id), [agents]);

  const openCreate = () => {
    setEditing(null);
    setFormError('');
    setForm({ ...EMPTY_FORM, projectId: selectedProjectId || projects[0]?.id || '', enabled: true });
    setModalOpen(true);
  };

  const openEdit = (job: ScheduledJob) => {
    setEditing(job);
    setFormError('');
    const minutes = job.schedule_kind === 'interval' && job.interval_seconds % 3600 !== 0;
    setForm({
      name: job.name,
      projectId: job.project_id,
      agentId: job.agent_id || 'agt_karen',
      prompt: job.prompt,
      kind: (job.schedule_kind as FormState['kind']) || 'daily',
      intervalValue: minutes ? Math.max(1, Math.round(job.interval_seconds / 60)) : Math.max(1, Math.round((job.interval_seconds || 3600) / 3600)),
      intervalUnit: minutes ? 'minutes' : 'hours',
      timeOfDay: job.time_of_day || '09:00',
      weekdays: job.weekdays?.length ? job.weekdays : [5],
      cronExpr: job.cron_expr || '0 9 * * *',
      enabled: Boolean(job.enabled),
    });
    setModalOpen(true);
  };

  const save = async () => {
    if (!form.prompt.trim()) {
      setFormError('متن کاری که باید زمان‌بندی شود را بنویس.');
      return;
    }
    if (!form.projectId) {
      setFormError('اول یک پروژه باز کن تا کار زمان‌بندی‌شده داخلش اجرا شود.');
      return;
    }
    setBusy(true);
    setFormError('');
    try {
      const payload: Record<string, any> = {
        name: form.name.trim() || form.prompt.trim().slice(0, 60),
        project_id: form.projectId,
        agent_id: form.agentId || 'agt_karen',
        prompt: form.prompt.trim(),
        schedule_kind: form.kind,
        enabled: form.enabled,
      };
      if (form.kind === 'interval') {
        payload.interval_seconds = Math.max(1, Math.round(Number(form.intervalValue) || 1)) * (form.intervalUnit === 'hours' ? 3600 : 60);
      } else if (form.kind === 'daily') {
        payload.time_of_day = form.timeOfDay || '09:00';
      } else if (form.kind === 'weekly') {
        payload.time_of_day = form.timeOfDay || '09:00';
        payload.weekdays = form.weekdays.length ? form.weekdays : [5];
      } else {
        payload.cron_expr = form.cronExpr.trim();
      }
      if (editing) {
        await patch(`/api/schedules/${editing.id}`, payload);
        notify(`زمان‌بندی «${payload.name}» به‌روزرسانی شد.`, 'ok');
      } else {
        await post('/api/schedules', payload);
        notify(`زمان‌بندی «${payload.name}» ساخته شد.`, 'ok');
      }
      setModalOpen(false);
      setEditing(null);
      await load();
    } catch (err) {
      setFormError(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const toggle = async (job: ScheduledJob) => {
    setBusyId(job.id);
    try {
      await patch(`/api/schedules/${job.id}`, { enabled: !job.enabled });
      notify(job.enabled ? `زمان‌بندی «${job.name}» موقتاً متوقف شد.` : `زمان‌بندی «${job.name}» فعال شد.`, 'ok');
      await load();
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setBusyId('');
    }
  };

  const runNow = async (job: ScheduledJob) => {
    setBusyId(job.id);
    try {
      const result = await post<{ status?: string; error?: string }>(`/api/schedules/${job.id}/run`, {});
      if (result.status === 'skipped_busy') notify('اجرای قبلی این زمان‌بندی هنوز تمام نشده؛ این نوبت رد شد.', 'info');
      else if (result.status === 'error') notify(`اجرا ناموفق بود: ${result.error || 'خطای نامشخص'}`, 'error');
      else notify(`زمان‌بندی «${job.name}» همین حالا اجرا شد و در اتاق Scheduled Jobs ثبت شد.`, 'ok');
      await load();
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setBusyId('');
    }
  };

  const remove = async () => {
    if (!deleting) return;
    setBusyId(deleting.id);
    try {
      await del(`/api/schedules/${deleting.id}`);
      notify(`زمان‌بندی «${deleting.name}» حذف شد.`, 'ok');
      setDeleting(null);
      await load();
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setBusyId('');
    }
  };

  const projectName = (id: string) => projects.find((project) => project.id === id)?.name || '—';
  const agentName = (id: string) => agents.find((agent) => agent.id === id)?.name || id || 'Karen';
  const activeCount = items.filter((job) => job.enabled).length;

  return (
    <div className="page nf-schedules-page">
      <PageHeader
        title="زمان‌بندی کارها (Cron Jobs)"
        description="کارهای تکرارشونده را یک‌بار تعریف کن: هر چند دقیقه/ساعت، هر روز در ساعت مشخص، هر هفته در روزهای انتخابی یا با عبارت Cron. کارن هم می‌تواند با جملهٔ ساده همین‌ها را بسازد و مدیریت کند؛ مثلاً «هر روز ساعت ۹ صبح گزارش وضعیت پروژه را بفرست». اجراها در اتاق Scheduled Jobs ثبت می‌شوند و داده‌ها در SQLite محلی می‌مانند."
        actions={
          <>
            <Badge tone={activeCount ? 'ok' : 'neutral'}>{activeCount} فعال · {items.length} کل</Badge>
            <Button onClick={() => void load()}><RefreshCw size={14} /> به‌روزرسانی</Button>
            <Button variant="primary" id="new-schedule-btn" onClick={openCreate} disabled={!projects.length}><Plus size={14} /> زمان‌بندی جدید</Button>
          </>
        }
      />
      <ErrorNotice message={error} onDismiss={() => setError('')} />
      {!projects.length && <div className="banner banner-warn"><CalendarClock size={15} /><span>برای ساخت زمان‌بندی اول یک پروژه باز کن.</span></div>}
      <div className="nf-schedules-hero">
        <span className="nf-schedules-hero-icon"><CalendarClock size={20} /></span>
        <div className="grow">
          <strong>برنامه‌ریز محلی داخل خود Studio</strong>
          <p>هر زمان‌بندی در زمان مقرر یک پیام واقعی به ایجنت انتخابی می‌فرستد؛ اگر کار قبلی همان زمان‌بندی هنوز در حال اجرا باشد نوبت جدید رد می‌شود تا صف بی‌نهایت تشکیل نشود. ساعت‌های روزانه/هفتگی به وقت محلی همین کامپیوتر (تهران) محاسبه می‌شوند.</p>
        </div>
      </div>
      {loading && items.length === 0 && <div className="ws-loading"><Spinner label="در حال خواندن زمان‌بندی‌ها…" /></div>}
      {!loading && items.length === 0 && (
        <div className="nf-reference-empty">
          <div className="nf-reference-empty-icon"><CalendarClock size={26} /></div>
          <h2>هنوز زمان‌بندی‌ای نساخته‌ای</h2>
          <p>مثلاً بگو «هر روز ساعت ۹ صبح وضعیت پروژه را گزارش بده» یا از دکمهٔ زمان‌بندی جدید یک Cron Job بساز.</p>
          <Button variant="accent" onClick={openCreate} disabled={!projects.length}><Plus size={14} /> اولین زمان‌بندی</Button>
        </div>
      )}
      <div className="nf-schedule-grid">
        {items.map((job) => (
          <article className={`nf-schedule-card ${job.enabled ? 'enabled' : 'paused'}`} key={job.id} data-schedule-id={job.id}>
            <div className="nf-schedule-head">
              <span className="nf-schedule-icon"><CalendarClock size={17} /></span>
              <div className="grow">
                <h3>{job.name}</h3>
                <small>{projectName(job.project_id)} · ایجنت {agentName(job.agent_id)}</small>
              </div>
              <Badge tone={job.enabled ? 'ok' : 'neutral'}>{job.enabled ? 'فعال' : 'موقتاً متوقف'}</Badge>
            </div>
            <div className="nf-schedule-rule"><Clock size={13} /> <strong>{job.schedule_label}</strong></div>
            <p className="nf-schedule-prompt">{job.prompt}</p>
            <div className="nf-schedule-meta">
              <span><strong>اجرای بعدی:</strong> {job.enabled ? formatDate(job.next_run_at) : '—'}</span>
              <span><strong>آخرین اجرا:</strong> {formatDate(job.last_run_at)}</span>
              <span><strong>آخرین وضعیت:</strong> {job.last_status || '—'}</span>
            </div>
            {job.last_error && <div className="nf-infinity-warning">خطای آخرین اجرا: {job.last_error}</div>}
            <div className="row-wrap nf-schedule-actions">
              <Button size="sm" variant="primary" loading={busyId === job.id} onClick={() => void runNow(job)}><Zap size={13} /> اجرای فوری</Button>
              <Button size="sm" onClick={() => void toggle(job)} disabled={busyId === job.id}>
                {job.enabled ? <><Pause size={13} /> توقف موقت</> : <><Play size={13} /> فعال‌سازی</>}
              </Button>
              <Button size="sm" onClick={() => openEdit(job)}>ویرایش</Button>
              <Button size="sm" variant="danger" onClick={() => setDeleting(job)} aria-label={`حذف ${job.name}`}><Trash2 size={13} /></Button>
            </div>
          </article>
        ))}
      </div>

      <Modal
        open={modalOpen}
        onClose={() => { if (!busy) setModalOpen(false); }}
        title={editing ? `ویرایش زمان‌بندی · ${editing.name}` : 'ساخت زمان‌بندی جدید (Cron Job)'}
        footer={
          <>
            <Button onClick={() => setModalOpen(false)} disabled={busy}>انصراف</Button>
            <Button variant="accent" loading={busy} onClick={() => void save()} disabled={!form.prompt.trim() || !form.projectId}>{editing ? 'ذخیره تغییرات' : 'ساخت زمان‌بندی'}</Button>
          </>
        }
      >
        {formError && <div className="banner banner-danger" role="alert"><span>{formError}</span></div>}
        <div className="form-row">
          <Field label="پروژه">
            <select className="select" aria-label="پروژه زمان‌بندی" value={form.projectId} onChange={(event) => setForm({ ...form, projectId: event.target.value })}>
              {!projects.length && <option value="">پروژه‌ای باز نیست</option>}
              {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
            </select>
          </Field>
          <Field label="ایجنت اجراکننده">
            <select className="select" aria-label="ایجنت زمان‌بندی" value={form.agentId} onChange={(event) => setForm({ ...form, agentId: event.target.value })}>
              {visibleAgents.map((agent) => <option key={agent.id} value={agent.id}>{agent.name}{agent.super_agent ? ' (مدیر)' : ''}</option>)}
            </select>
          </Field>
        </div>
        <Field label="نام زمان‌بندی" hint="اگر خالی بگذاری از ابتدای متن کار ساخته می‌شود.">
          <input className="input" aria-label="نام زمان‌بندی" value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} placeholder="مثلاً گزارش صبحگاهی پروژه" />
        </Field>
        <Field label="چه کاری انجام شود؟" hint="همین متن به‌عنوان پیام واقعی به ایجنت انتخابی فرستاده می‌شود.">
          <textarea className="textarea" rows={3} aria-label="متن کار زمان‌بندی" value={form.prompt} onChange={(event) => setForm({ ...form, prompt: event.target.value })} placeholder="مثلاً: وضعیت تست‌ها و کارهای در جریان پروژه را خلاصه کن" />
        </Field>
        <div className="form-row">
          <Field label="نوع زمان‌بندی">
            <select className="select" aria-label="نوع زمان‌بندی" value={form.kind} onChange={(event) => setForm({ ...form, kind: event.target.value as FormState['kind'] })}>
              <option value="interval">هر چند ساعت / دقیقه</option>
              <option value="daily">هر روز در یک ساعت</option>
              <option value="weekly">هر هفته در روزهای انتخابی</option>
              <option value="cron">عبارت Cron پنج‌بخشی</option>
            </select>
          </Field>
          {form.kind === 'interval' && (
            <Field label="فاصله تکرار">
              <div className="nf-inline-fields">
<NumberInput min={1} max={9999} fallback={1} value={form.intervalValue} onChange={(next) => setForm({ ...form, intervalValue: next })} aria-label="فاصله زمانی" />
                <select className="select" aria-label="واحد فاصله" value={form.intervalUnit} onChange={(event) => setForm({ ...form, intervalUnit: event.target.value as FormState['intervalUnit'] })}>
                  <option value="minutes">دقیقه</option>
                  <option value="hours">ساعت</option>
                </select>
              </div>
            </Field>
          )}
          {(form.kind === 'daily' || form.kind === 'weekly') && (
            <Field label="ساعت اجرا (وقت محلی)">
              <input className="input" type="time" aria-label="ساعت اجرا" value={form.timeOfDay} onChange={(event) => setForm({ ...form, timeOfDay: event.target.value })} />
            </Field>
          )}
          {form.kind === 'cron' && (
            <Field label="عبارت Cron" hint="پنج بخش: دقیقه ساعت روز ماه روزهفته — مثال: 0 9 * * * برای هر روز ۹:۰۰">
              <input className="input" dir="ltr" aria-label="عبارت Cron" value={form.cronExpr} onChange={(event) => setForm({ ...form, cronExpr: event.target.value })} placeholder="*/30 * * * *" />
            </Field>
          )}
        </div>
        {form.kind === 'weekly' && (
          <Field label="روزهای هفته">
            <div className="nf-weekday-picker">
              {WEEKDAY_OPTIONS.map((day) => {
                const checked = form.weekdays.includes(day.value);
                return (
                  <label key={day.value} className={`nf-weekday-choice ${checked ? 'checked' : ''}`}>
                    <input type="checkbox" checked={checked} onChange={(event) => setForm((current) => ({ ...current, weekdays: event.target.checked ? [...new Set([...current.weekdays, day.value])] : current.weekdays.filter((value) => value !== day.value) }))} />
                    <span>{day.label}</span>
                  </label>
                );
              })}
            </div>
          </Field>
        )}
        <label className="checkbox-row">
          <input type="checkbox" checked={form.enabled} onChange={(event) => setForm({ ...form, enabled: event.target.checked })} />
          <span>زمان‌بندی همین الان فعال باشد</span>
        </label>
      </Modal>

      <Modal
        open={Boolean(deleting)}
        onClose={() => { if (!busyId) setDeleting(null); }}
        title={`حذف زمان‌بندی «${deleting?.name || ''}»؟`}
        footer={
          <>
            <Button onClick={() => setDeleting(null)} disabled={Boolean(busyId)}>انصراف</Button>
            <Button variant="danger" loading={Boolean(busyId)} onClick={() => void remove()}><Trash2 size={14} /> حذف زمان‌بندی</Button>
          </>
        }
      >
        <p>این زمان‌بندی حذف می‌شود و دیگر اجرا نخواهد شد. گفتگوها و اجراهای قبلی در اتاق Scheduled Jobs باقی می‌مانند.</p>
      </Modal>
    </div>
  );
}
