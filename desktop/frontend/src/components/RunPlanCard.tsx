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
  if (run.status === 'cancelled') return 'متوقف شد';
  if (run.status === 'waiting_input') return 'منتظر جواب تو';
  if (run.status === 'running') return 'در حال انجام';
  return run.status.replace('_', ' ');
}

export function RunPlanCard({ run, dark = false }: { run: Run; dark?: boolean }) {
  const [open, setOpen] = useState(true);
  if (!run.tasks || run.tasks.length === 0) return null;
  return (
    <div className={`nf-run-plan ${dark ? 'dark' : ''} status-${run.status}`} data-run-id={run.id}>
      <button
        type="button"
        className="nf-run-plan-head"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        aria-label="نمایش مراحل این کار"
      >
        <span className="nf-run-plan-badge"><ListChecks size={14} /></span>
        <span className="grow nf-run-plan-heading">
          <strong>مراحل این کار</strong>
          <small>{runStatusLabel(run)}</small>
        </span>
        <span className="nf-run-plan-progress">{run.progress}%</span>
        <ChevronDown size={14} className={`nf-run-plan-chevron ${open ? 'open' : ''}`} aria-hidden="true" />
      </button>
      {open && (
        <div className="nf-run-plan-list" role="list">
          {run.tasks.map((task) => {
            const detailText = task.detail || task.result;
            return (
              <div className={`nf-run-plan-row status-${task.status}`} key={task.id} role="listitem">
                <PlanTaskIcon status={task.status} />
                <div className="grow nf-run-plan-body">
                  <span className="nf-run-plan-title">{task.title}</span>
                  {(task.status === 'in_progress' || task.status === 'failed') && detailText && <small className="nf-run-plan-detail">{detailText}</small>}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
