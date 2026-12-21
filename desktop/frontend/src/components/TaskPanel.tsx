import { Ban, CheckCircle2, Circle, Loader2, RefreshCw, XCircle } from 'lucide-react';
import type { Run } from '../lib/types';

function TaskIcon({ status }: { status: string }) {
  if (status === 'done') return <CheckCircle2 size={15} className="nf-task-icon done" aria-hidden="true" />;
  if (status === 'failed') return <XCircle size={15} className="nf-task-icon failed" aria-hidden="true" />;
  if (status === 'cancelled') return <Ban size={15} className="nf-task-icon cancelled" aria-hidden="true" />;
  if (status === 'in_progress') return <Loader2 size={15} className="nf-task-icon active spin" aria-hidden="true" />;
  return <Circle size={15} className="nf-task-icon todo" aria-hidden="true" />;
}

export function TaskPanel({ run, dense = false, dark = false, title = 'Task progress' }: { run: Run | null; dense?: boolean; dark?: boolean; title?: string }) {
  if (!run) {
    return (
      <div className={`nf-tasks-empty ${dark ? 'dark' : ''}`}>
        No active run yet. Send a prompt and Studio will show its task list and progress here.
      </div>
    );
  }
  const retry = run.meta?.last_retry;
  const statusTone = run.status === 'failed' || run.status === 'cancelled' ? 'failed' : run.status === 'waiting_input' ? 'waiting' : run.status === 'completed' ? 'done' : 'active';
  return (
    <div className={`nf-taskpanel ${dense ? 'dense' : ''} ${dark ? 'dark' : ''}`} aria-label={title}>
      <div className="nf-taskpanel-head">
        <div className="grow">
          <div className="nf-taskpanel-kicker">{title}</div>
          <div className="nf-taskpanel-title">{run.title || 'Current turn'}</div>
        </div>
        <div className={`nf-progress-ring tone-${statusTone}`} style={{ ['--p' as any]: `${Math.max(0, Math.min(100, run.progress))}` }} aria-label={`Overall progress ${run.progress}%`}>
          <span>{run.progress}%</span>
        </div>
      </div>
      {run.status === 'waiting_input' && <div className="nf-run-note waiting">Waiting for your answer or permission above.</div>}
      {run.status === 'failed' && <div className="nf-run-note failed">{run.summary || 'This run stopped after an error.'}</div>}
      {run.status === 'cancelled' && <div className="nf-run-note failed">این کار به‌درخواست تو متوقف شد؛ با «ادامه بده» می‌توانی از همین مرحله ادامه بدهی.</div>}
      {retry && run.status === 'running' && (
        <div className="nf-run-note retry"><RefreshCw size={12} className="spin-slow" /> Retrying {retry.attempt}/{retry.max_retries || 30}: {String(retry.error || '').slice(0, 110)}</div>
      )}
      <div className="nf-tasklist" role="list">
        {run.tasks.map((task) => (
          <div className={`nf-task-row status-${task.status}`} key={task.id} role="listitem">
            <TaskIcon status={task.status} />
            <div className="grow nf-task-body">
              <div className="nf-task-title-row">
                <span className="nf-task-title">{task.title}</span>
                <span className="nf-task-pct">{task.progress}%</span>
              </div>
              <div className="nf-task-bar" aria-hidden="true"><span style={{ width: `${Math.max(0, Math.min(100, task.progress))}%` }} /></div>
              {!dense && task.detail && <div className="nf-task-detail">{task.detail}</div>}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
