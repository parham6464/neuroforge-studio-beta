import { useCallback, useEffect, useMemo, useState } from 'react';
import { AlertTriangle, CheckCircle2, Clock, Pause, Play, RotateCcw, Square, Target, XCircle } from 'lucide-react';
import { formatError, get, post } from '../lib/api';
import type { GoalRun } from '../lib/types';
import { useStudio, useStudioEvent } from '../state/StudioContext';
import { Badge, Button, Modal, Spinner } from './ui';

function formatElapsed(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return '0s';
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const secs = Math.floor(seconds % 60);
  return hours > 0 ? `${hours}h ${minutes}m` : minutes > 0 ? `${minutes}m ${secs}s` : `${secs}s`;
}

const STATUS_LABEL: Record<string, string> = {
  running: 'در حال تلاش تا رسیدن به هدف',
  pausing: 'در حال توقف موقت…',
  stopping: 'در حال توقف…',
  paused: 'موقتاً متوقف (تلاش‌ها ذخیره شده)',
  achieved: 'هدف محقق شد ✅',
  blocked: 'متوقف با مانع بیرونی',
  stopped: 'متوقف‌شده؛ هدف هنوز محقق نشده',
  failed: 'متوقف با خطای غیرمنتظره',
};

const ATTEMPT_LABEL: Record<string, string> = {
  reached: 'محقق شد',
  not_reached: 'هنوز نه',
  verification_failed: 'تأیید مستقل رد شد',
  blocked: 'مانع بیرونی',
  error: 'خطا',
};

function attemptTone(status: string): 'ok' | 'danger' | 'warn' | 'neutral' {
  if (status === 'reached') return 'ok';
  if (status === 'verification_failed' || status === 'error' || status === 'blocked') return 'danger';
  if (status === 'not_reached') return 'warn';
  return 'neutral';
}

export function GoalModal({ projectId, projectName, onClose }: { projectId: string | null; projectName?: string; onClose: () => void }) {
  const { notify } = useStudio();
  const [goal, setGoal] = useState<GoalRun | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [showForm, setShowForm] = useState(true);
  const [form, setForm] = useState({ goal: '', criteria: '', verify: '', hours: 6 });

  const load = useCallback(async () => {
    if (!projectId) return;
    try {
      const result = await get<{ goal: GoalRun | null }>(`/api/projects/${projectId}/goal`);
      setGoal(result.goal);
      setShowForm(!result.goal || result.goal.status === 'achieved');
    } catch (err) {
      setError(formatError(err));
    }
  }, [projectId]);

  useEffect(() => {
    if (!projectId) return;
    setLoading(true);
    setError('');
    setGoal(null);
    setForm({ goal: '', criteria: '', verify: '', hours: 6 });
    void load().finally(() => setLoading(false));
  }, [projectId, load]);

  const active = Boolean(goal && ['running', 'pausing', 'stopping'].includes(goal.status));

  useEffect(() => {
    if (!projectId) return;
    if (!active) return;
    const timer = window.setInterval(() => { void load(); }, 4000);
    return () => window.clearInterval(timer);
  }, [active, projectId, load]);

  useStudioEvent((event) => {
    if (event.type !== 'goal.updated') return;
    const updated = event.payload?.goal as GoalRun | undefined;
    if (updated && updated.project_id === projectId) setGoal(updated);
  });

  const start = async () => {
    if (!projectId) return;
    if (!form.goal.trim()) {
      setError('هدف را واضح بنویس؛ چه نتیجه‌ای باید محقق شود؟');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const hours = Math.max(0.1, Math.min(168, Number(form.hours) || 6));
      const created = await post<GoalRun>(`/api/projects/${projectId}/goal/start`, {
        goal: form.goal.trim(),
        acceptance_criteria: form.criteria.trim(),
        verify_command: form.verify.trim(),
        max_runtime_seconds: Math.round(hours * 3600),
        cooldown_seconds: 2,
      });
      setGoal(created);
      setShowForm(false);
      notify('حالت هدف شروع شد؛ تا رسیدن واقعی به هدف (یا مانع بیرونی/توقف تو) ادامه می‌دهد.', 'ok');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const action = async (kind: 'pause' | 'resume' | 'stop') => {
    if (!projectId) return;
    setBusy(true);
    setError('');
    try {
      const payload = kind === 'resume' ? { max_runtime_seconds: Math.round(Math.max(0.1, Math.min(168, Number(form.hours) || 6)) * 3600), cooldown_seconds: 2 } : {};
      const result = await post<GoalRun | { goal: GoalRun | null }>(`/api/projects/${projectId}/goal/${kind}`, payload);
      const next = (result as { goal?: GoalRun }).goal ?? (result as GoalRun);
      if (next) setGoal(next);
      notify(kind === 'pause' ? 'حالت هدف موقتاً متوقف شد؛ تلاش‌ها ذخیره شدند.' : kind === 'resume' ? 'حالت هدف از همان تلاش‌ها ادامه می‌دهد.' : 'حالت هدف متوقف شد و گزارش صادقانه نوشته شد.', 'ok');
      if (kind === 'resume') setShowForm(false);
      await load();
    } catch (err) {
      setError(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const attempts = useMemo(() => [...(goal?.attempts || [])].reverse(), [goal?.attempts]);
  const canStartNew = !goal || goal.status === 'achieved';
  const canResume = Boolean(goal && ['paused', 'blocked', 'stopped', 'failed'].includes(goal.status));

  return (
    <Modal
      open={Boolean(projectId)}
      onClose={() => { if (!busy) onClose(); }}
      title={`حالت هدف · ${projectName || 'پروژه'}`}
      wide
      footer={
        <>
          <Button onClick={onClose} disabled={busy}>بستن</Button>
          {goal && active && goal.status === 'running' && (
            <Button loading={busy} onClick={() => void action('pause')}><Pause size={14} /> توقف موقت</Button>
          )}
          {canResume && (
            <Button variant="accent" loading={busy} onClick={() => void action('resume')}><Play size={14} /> ادامه از تلاش {goal?.iteration || 0}</Button>
          )}
          {goal && ['running', 'pausing', 'paused'].includes(goal.status) && (
            <Button variant="danger" loading={busy} onClick={() => void action('stop')}><Square size={14} /> توقف و نوشتن گزارش</Button>
          )}
          {goal && goal.status === 'blocked' && (
            <Button variant="danger" loading={busy} onClick={() => void action('stop')}><Square size={14} /> توقف و ثبت گزارش</Button>
          )}
          {canStartNew && !showForm && (
            <Button variant="accent" onClick={() => setShowForm(true)}><RotateCcw size={14} /> هدف جدید</Button>
          )}
          {showForm && (
            <Button variant="accent" loading={busy} onClick={() => void start()} disabled={!form.goal.trim()}><Target size={14} /> شروع حالت هدف</Button>
          )}
        </>
      }
    >
      <div className={`nf-goal-hero ${active ? 'active' : ''}`}>
        <div className="nf-goal-icon"><Target size={24} /></div>
        <div className="grow">
          <strong>حالت هدف: تا رسیدن به نتیجه کار را رها نکن</strong>
          <p>
            کارن/ایجنت انتخاب‌شده مثل یک AI عادی بعد از چند دقیقه تسلیم نمی‌شود: هر تلاش را واقعاً اجرا و تست می‌کند، نتیجه و شاهد را ثبت می‌کند و اگر هدف محقق نشده باشد با قدم بعدی ادامه می‌دهد. پاسخ نهایی فقط وقتی فرستاده می‌شود که هدف با شاهد محقق شود (و اگر دستور تست مستقل بدهی، آن تست هم باید موفق شود)، یا مانع بیرونی واقعی گزارش شود، یا خودت متوقفش کنی. مرجع‌ها را هم خودکار در هر تلاش استفاده می‌کند.
          </p>
        </div>
      </div>
      {error && <div className="banner banner-danger" role="alert"><span>{error}</span></div>}
      {loading && !goal && <Spinner label="در حال خواندن وضعیت حالت هدف…" />}

      {showForm && (
        <div className="nf-goal-form">
          <label className="nf-field-block">
            <strong>هدف (چه نتیجه‌ای باید محقق شود؟)</strong>
            <textarea className="textarea" rows={3} value={form.goal} onChange={(event) => setForm({ ...form, goal: event.target.value })} placeholder="مثلاً: تست‌ها را سبز کن و خطای پرداخت را طوری رفع کن که همهٔ تست‌های پروژه پاس شوند" aria-label="هدف حالت هدف" />
          </label>
          <div className="form-row">
            <label className="nf-field-block">
              <strong>معیار پذیرش (اختیاری)</strong>
              <textarea className="textarea" rows={2} value={form.criteria} onChange={(event) => setForm({ ...form, criteria: event.target.value })} placeholder="مثلاً: pytest exit 0 و هیچ خطای regression نباشد" aria-label="معیار پذیرش هدف" />
            </label>
            <label className="nf-field-block">
              <strong>دستور تأیید مستقل (اختیاری ولی توصیه‌شده)</strong>
              <input className="input" dir="ltr" value={form.verify} onChange={(event) => setForm({ ...form, verify: event.target.value })} placeholder="مثلاً: .venv\Scripts\python.exe -m pytest -q" aria-label="دستور تأیید هدف" />
            </label>
          </div>
          <div className="nf-goal-form-foot">
            <label className="nf-goal-hours">
              سقف زمان هر دوره (ساعت)
              <input className="input" type="number" min={0.1} max={168} step={0.5} value={form.hours} onChange={(event) => setForm({ ...form, hours: Number(event.target.value) || 6 })} aria-label="سقف ساعت حالت هدف" />
            </label>
            <small>پیش‌فرض ۶ ساعت کار فعال؛ اگر به سقف برسد صادقانه «هنوز محقق نشده» می‌گوید و می‌توانی ادامه بدهی.</small>
          </div>
        </div>
      )}

      {goal && (
        <>
          <div className="nf-infinity-stats nf-goal-stats">
            <div><small>وضعیت</small><strong><span className={`nf-live-dot ${active ? '' : 'off'}`} /> {STATUS_LABEL[goal.status] || goal.status}</strong></div>
            <div><small>تلاش‌ها</small><strong>{goal.iteration}</strong></div>
            <div><small>زمان فعال</small><strong><Clock size={12} /> {formatElapsed(goal.elapsed_seconds)}</strong></div>
            <div><small>سقف دوره</small><strong>{Math.round(goal.max_runtime_seconds / 3600 * 10) / 10} ساعت</strong></div>
            <div><small>مدل</small><strong dir="ltr">{goal.model || '—'}</strong></div>
            <div><small>تأیید مستقل</small><strong>{goal.verify_command ? 'دارد' : 'ندارد'}</strong></div>
          </div>
          <div className="nf-goal-objective">
            <strong>هدف:</strong> <span>{goal.goal}</span>
            {goal.acceptance_criteria && <div><strong>معیار پذیرش:</strong> <span>{goal.acceptance_criteria}</span></div>}
            {goal.verify_command && <div><strong>دستور تأیید:</strong> <code className="mono" dir="ltr">{goal.verify_command}</code></div>}
          </div>
          {goal.last_error && goal.status !== 'achieved' && (
            <div className="nf-infinity-warning"><AlertTriangle size={13} /> {goal.last_error}</div>
          )}
          {goal.output_path && (
            <div className="nf-goal-report"><strong>گزارش کامل:</strong> <code className="mono" dir="ltr">{goal.output_path}</code></div>
          )}
          <div className="nf-infinity-ideas-head">
            <strong><Target size={15} /> تلاش‌ها ({goal.attempts.length})</strong>
            <span>{goal.status === 'achieved' ? 'جدیدترین اول' : active ? 'در حال به‌روزرسانی زنده' : 'جدیدترین اول'}</span>
          </div>
          <div className="nf-goal-attempts">
            {attempts.length === 0 && <div className="nf-tasks-empty">{active ? 'اولین تلاش در حال اجراست…' : 'هنوز تلاشی ثبت نشده است.'}</div>}
            {attempts.map((attempt) => (
              <article className={`nf-goal-attempt tone-${attemptTone(attempt.status)}`} key={`${attempt.iteration}-${attempt.at || ''}`}>
                <div className="nf-goal-attempt-head">
                  <span className="nf-idea-index">{attempt.iteration}</span>
                  {attempt.status === 'reached' ? <CheckCircle2 size={15} /> : attempt.status === 'not_reached' ? <Clock size={15} /> : <XCircle size={15} />}
                  <strong>تلاش {attempt.iteration}</strong>
                  <Badge tone={attemptTone(attempt.status)}>{ATTEMPT_LABEL[attempt.status] || attempt.status}</Badge>
                  {typeof attempt.duration_ms === 'number' && <small className="nf-goal-attempt-ms">{Math.round(attempt.duration_ms / 100) / 10}s</small>}
                </div>
                {attempt.summary && <p><strong>خلاصه:</strong> {attempt.summary}</p>}
                {attempt.evidence && <p><strong>شاهد:</strong> {attempt.evidence}</p>}
                {attempt.next_step && <p><strong>قدم بعدی:</strong> {attempt.next_step}</p>}
                {attempt.verify && Object.keys(attempt.verify).length > 0 && (
                  <div className={`nf-goal-verify ${attempt.verify.ok ? 'ok' : 'failed'}`}>
                    تأیید مستقل: {attempt.verify.ok ? 'موفق' : 'ناموفق'} (exit {attempt.verify.exit_code ?? '?'})
                    {attempt.verify.output_preview && <pre className="mono" dir="ltr">{attempt.verify.output_preview.slice(0, 500)}</pre>}
                  </div>
                )}
              </article>
            ))}
          </div>
        </>
      )}
    </Modal>
  );
}
