import { useState } from 'react';
import { Ban, CheckCircle2, ChevronDown, Circle, ListChecks, Loader2, XCircle } from 'lucide-react';
import type { Run } from '../lib/types';

function PlanTaskIcon({ status }: { status: string }) {
  if (status === 'done') return <CheckCircle2 size={15} className="nf-run-plan-icon done" aria-hidden="true" />;
  if (status === 'failed') return <XCircle size={15} className="nf-run-plan-icon failed" aria-hidden="true" />;
  if (status === 'cancelled') return <Ban size={15} className="nf-run-plan-icon cancelled" aria-hidden="true" />;
  if (status === 'in_progress') return <Loader2 size={15} className="nf-run-plan-icon active spin" aria-hidden="true" />;
  return <Circle size={15} className="nf-run-plan-icon todo" aria-hidden="true" />;
}

function runStatusLabel(run: Run): string {
  if (run.status === 'completed') return 'تمام شد';
  if (run.status === 'failed') return 'ناتمام ماند';
  if (run.status === 'cancelled' || run.status === 'stopped') return 'متوقف شد';
  if (run.status === 'waiting_input') return 'منتظر جواب تو';
  if (run.status === 'queued') return 'در صف اجرا';
  if (run.status === 'running') return 'در حال انجام';
  return run.status.replace('_', ' ');
}

export function RunPlanCard({ run, dark = false }: { run: Run; dark?: boolean }) {
  const [open, setOpen] = useState(true);
  const todos = run.todos || [];
  const steps = run.tasks || [];
  if (todos.length === 0 && steps.length === 0) return null;
  const doneTodos = todos.filter((todo) => todo.status === 'done').length;
  return (
    <div className={`nf-run-plan ${dark ? 'dark' : ''} status-${run.status}`} data-run-id={run.id}>
      <button
        type="button"
        className="nf-run-plan-head"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        aria-label="نمایش todo و مراحل این کار"
      >
        <span className="nf-run-plan-badge"><ListChecks size={14} /></span>
        <span className="grow nf-run-plan-heading">
          <strong>todo و مراحل این کار</strong>
          <small>{runStatusLabel(run)}{todos.length ? ` · todo ${doneTodos}/${todos.length}` : ''}{steps.length ? ` · ${steps.length} مرحله` : ''}</small>
        </span>
        <span className="nf-run-plan-progress">{run.progress}%</span>
        <ChevronDown size={14} className={`nf-run-plan-chevron ${open ? 'open' : ''}`} aria-hidden="true" />
      </button>
      {open && (
        <div className="nf-run-plan-body">
          <div className="nf-run-plan-section-label">Todo کلی این پرامپت</div>
          <div className="nf-run-plan-list" role="list" aria-label="Prompt todo list">
            {todos.length === 0 && <div className="nf-run-plan-empty">todo ثبت نشده است.</div>}
            {todos.map((todo) => {
              const detailText = todo.detail || todo.result;
              return (
                <div className={`nf-run-plan-row nf-run-plan-todo status-${todo.status}`} key={todo.id} role="listitem">
                  <PlanTaskIcon status={todo.status} />
                  <div className="grow nf-run-plan-body">
                    <span className="nf-run-plan-title">{todo.title}</span>
                    {detailText && <small className="nf-run-plan-detail">{detailText}</small>}
                  </div>
                  <small className="nf-run-plan-pct">{todo.progress}%</small>
                </div>
              );
            })}
          </div>
          <div className="nf-run-plan-section-label">مراحل انجام کار</div>
          <div className="nf-run-plan-list nf-run-plan-steps" role="list" aria-label="Activity steps">
            {steps.length === 0 && <div className="nf-run-plan-empty">هنوز مرحله‌ای ثبت نشده است.</div>}
            {steps.map((task) => {
              const detailText = task.detail || task.result;
              return (
                <div className={`nf-run-plan-row nf-run-plan-step status-${task.status}`} key={task.id} role="listitem">
                  <PlanTaskIcon status={task.status} />
                  <div className="grow nf-run-plan-body">
                    <span className="nf-run-plan-title">{task.title}</span>
                    {(task.status === 'in_progress' || task.status === 'failed') && detailText && <small className="nf-run-plan-detail">{detailText}</small>}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
