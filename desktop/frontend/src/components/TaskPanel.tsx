import { useState } from 'react';
import { Activity, Ban, CheckCircle2, ChevronDown, Circle, ListChecks, Loader2, XCircle } from 'lucide-react';
import type { Run, RunTask, RunTodo } from '../lib/types';

function TaskIcon({ status }: { status: string }) {
  if (status === 'done') return <CheckCircle2 size={15} className="nf-task-icon done" aria-hidden="true" />;
  if (status === 'failed') return <XCircle size={15} className="nf-task-icon failed" aria-hidden="true" />;
  if (status === 'cancelled') return <Ban size={15} className="nf-task-icon cancelled" aria-hidden="true" />;
  if (status === 'in_progress') return <Loader2 size={15} className="nf-task-icon active spin" aria-hidden="true" />;
  return <Circle size={15} className="nf-task-icon todo" aria-hidden="true" />;
}

type TodoRow = Pick<RunTodo, 'id' | 'title' | 'detail' | 'status' | 'progress'>;
type StepRow = Pick<RunTask, 'id' | 'title' | 'detail' | 'status' | 'progress'>;

function statusLabel(status: string): string {
  if (status === 'completed' || status === 'achieved') return 'انجام شد';
  if (status === 'failed') return 'ناموفق';
  if (status === 'cancelled' || status === 'stopped') return 'متوقف شد';
  if (status === 'queued') return 'در صف اجرا';
  if (status === 'running') return 'در حال انجام';
  if (status === 'waiting_input') return 'منتظر جواب تو';
  if (status === 'paused') return 'موقتاً متوقف';
  if (status === 'blocked') return 'نیازمند رفع مانع';
  return status || '—';
}

export function TaskPanel({ run, dense = false, dark = false, title = 'todo و مراحل کار' }: { run: Run | null; dense?: boolean; dark?: boolean; title?: string }) {
  const [stepsOpen, setStepsOpen] = useState(true);
  if (!run) {
    return (
      <div className={`nf-tasks-empty ${dark ? 'dark' : ''}`}>
        هنوز کاری اجرا نشده است. یک پیام بفرست تا todo هر پرامپت و مراحل انجام کار همین‌جا نمایش داده شود.
      </div>
    );
  }
  const todos: TodoRow[] = (run.todos || []) as TodoRow[];
  const steps: StepRow[] = (run.tasks || []) as StepRow[];
  const retry = run.meta?.last_retry;
  const statusTone = run.status === 'failed' || run.status === 'cancelled' || run.status === 'stopped' ? 'failed' : run.status === 'waiting_input' || run.status === 'blocked' || run.status === 'paused' ? 'waiting' : run.status === 'completed' || run.status === 'achieved' ? 'done' : run.status === 'queued' ? 'waiting' : 'active';
  const doneTodos = todos.filter((todo) => todo.status === 'done').length;
  return (
    <div className={`nf-taskpanel ${dense ? 'dense' : ''} ${dark ? 'dark' : ''}`} aria-label={title} data-run-id={run.id} data-run-status={run.status}>
      <div className="nf-taskpanel-head">
        <div className="grow">
          <div className="nf-taskpanel-kicker">{title}</div>
          <div className="nf-taskpanel-title">{run.title || 'این نوبت'}</div>
          <div className="nf-taskpanel-meta">
            <span className={`nf-run-state-pill status-${run.status}`}>{statusLabel(run.status)}</span>
            {todos.length > 0 && <span className="nf-todo-count">todo: {doneTodos}/{todos.length}</span>}
            {steps.length > 0 && <span className="nf-step-count">مراحل: {steps.length}</span>}
          </div>
        </div>
        <div className={`nf-progress-ring tone-${statusTone}`} style={{ ['--p' as any]: `${Math.max(0, Math.min(100, run.progress))}` }} aria-label={`Overall progress ${run.progress}%`}>
          <span>{run.progress}%</span>
        </div>
      </div>
      {run.status === 'queued' && <div className="nf-run-note waiting">این پیام در صف است؛ todo‌هایش ثبت شده و بعد از کار در حال اجرا خودکار شروع می‌شود.</div>}
      {run.status === 'waiting_input' && <div className="nf-run-note waiting">منتظر جواب یا اجازهٔ توست.</div>}
      {run.status === 'failed' && <div className="nf-run-note failed">{run.summary || 'این کار با خطا متوقف شد.'}</div>}
      {run.status === 'cancelled' && <div className="nf-run-note failed">این کار به‌درخواست تو متوقف شد؛ با «ادامه بده» می‌توانی از همین مرحله ادامه بدهی.</div>}
      {retry && run.status === 'running' && (
        <div className="nf-run-note retry"><RefreshSpin /> تلاش مجدد {retry.attempt}/{retry.max_retries || 30}: {String(retry.error || '').slice(0, 110)}</div>
      )}

      <div className="nf-todo-section">
        <div className="nf-task-section-head">
          <span><ListChecks size={13} aria-hidden="true" /> <strong>Todo کلی این پرامپت</strong></span>
          <small>{todos.length ? `${doneTodos}/${todos.length} انجام‌شده` : 'خالی'}</small>
        </div>
        {todos.length === 0 ? (
          <div className="nf-todo-empty">برای این کار هنوز todo ثبت نشده است.</div>
        ) : (
          <div className="nf-tasklist nf-todolist" role="list" aria-label="Todo list for this prompt">
            {todos.map((todo) => (
              <div className={`nf-task-row nf-todo-row status-${todo.status}`} key={todo.id} role="listitem">
                <TaskIcon status={todo.status} />
                <div className="grow nf-task-body">
                  <div className="nf-task-title-row">
                    <span className="nf-task-title">{todo.title}</span>
                    <span className="nf-task-pct">{todo.progress}%</span>
                  </div>
                  {!dense && todo.detail && <div className="nf-task-detail">{todo.detail}</div>}
                  <div className="nf-task-bar" aria-hidden="true"><span style={{ width: `${Math.max(0, Math.min(100, todo.progress))}%` }} /></div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="nf-step-section">
        <button type="button" className="nf-task-section-head nf-step-toggle" onClick={() => setStepsOpen((value) => !value)} aria-expanded={stepsOpen}>
          <span><Activity size={13} aria-hidden="true" /> <strong>مراحل انجام کار</strong></span>
          <small>{steps.length} مرحله <ChevronDown size={12} className={`nf-run-plan-chevron ${stepsOpen ? 'open' : ''}`} aria-hidden="true" /></small>
        </button>
        {stepsOpen && (
          <div className="nf-tasklist nf-steplist" role="list" aria-label="Activity steps">
            {steps.length === 0 && <div className="nf-todo-empty">هنوز مرحله‌ای ثبت نشده است.</div>}
            {steps.map((task) => (
              <div className={`nf-task-row nf-step-row status-${task.status}`} key={task.id} role="listitem">
                <TaskIcon status={task.status} />
                <div className="grow nf-task-body">
                  <div className="nf-task-title-row">
                    <span className="nf-task-title">{task.title}</span>
                    <span className="nf-task-pct">{task.progress}%</span>
                  </div>
                  {task.detail && (dense || task.status === 'in_progress' || task.status === 'failed') && <div className="nf-task-detail">{task.detail}</div>}
                  <div className="nf-task-bar" aria-hidden="true"><span style={{ width: `${Math.max(0, Math.min(100, task.progress))}%` }} /></div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function RefreshSpin() {
  return <Loader2 size={12} className="spin-slow" aria-hidden="true" />;
}
