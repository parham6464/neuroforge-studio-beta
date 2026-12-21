import { useCallback, useEffect, useMemo, useState } from 'react';
import { Infinity as InfinityIcon, Lightbulb, Pause, Play, Square, Sparkles } from 'lucide-react';
import { formatError, get, post } from '../lib/api';
import type { Run } from '../lib/types';
import { useStudio, useStudioEvent } from '../state/StudioContext';
import { Badge, Button, Modal, Spinner } from './ui';

type InfinityRun = Run & {
  ideas: Array<{ id: string; iteration: number; focus?: string; focus_label?: string; title: string; detail: string; kind: string; evidence?: string; created_at: string }>;
  log: Array<{ iteration: number; at: string; focus: string; duration_ms: number; new_ideas: number; model_used: boolean; error?: string }>;
  output_path: string;
  last_error: string;
  iteration: number;
  interval_seconds: number;
  use_model: boolean;
  elapsed_seconds: number;
  started_at: string;
  stopped_at?: string | null;
  report_message_id?: string;
};

function formatElapsed(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return '0s';
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const secs = Math.floor(seconds % 60);
  return hours > 0 ? `${hours}h ${minutes}m` : minutes > 0 ? `${minutes}m ${secs}s` : `${secs}s`;
}

export function InfinityModal({ projectId, projectName, onClose }: { projectId: string | null; projectName?: string; onClose: () => void }) {
  const { notify, openRoom } = useStudio();
  const [run, setRun] = useState<InfinityRun | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [useModel, setUseModel] = useState(true);
  const [intervalSeconds, setIntervalSeconds] = useState(45);
  const [showLog, setShowLog] = useState(false);

  const load = useCallback(async () => {
    if (!projectId) return;
    try {
      const result = await get<{ run: InfinityRun | null }>(`/api/projects/${projectId}/infinity`);
      setRun(result.run);
      if (result.run) {
        setUseModel(result.run.use_model);
        setIntervalSeconds(result.run.interval_seconds);
      }
    } catch (err) {
      setError(formatError(err));
    }
  }, [projectId]);

  useEffect(() => {
    if (!projectId) return;
    setLoading(true);
    setError('');
    void load().finally(() => setLoading(false));
  }, [projectId, load]);

  const active = run && ['running', 'stopping', 'pausing'].includes(run.status);

  useEffect(() => {
    if (!active || !projectId) return;
    const timer = window.setInterval(() => { void load(); }, 4500);
    return () => window.clearInterval(timer);
  }, [active, projectId, load]);

  useStudioEvent((event) => {
    if (event.type !== 'infinity.updated') return;
    const updated = event.payload?.run as InfinityRun | undefined;
    if (updated && updated.project_id === projectId) setRun(updated);
  });

  const start = async () => {
    if (!projectId) return;
    setBusy(true);
    setError('');
    try {
      const created = await post<InfinityRun>(`/api/projects/${projectId}/infinity/start`, { interval_seconds: intervalSeconds, use_model: useModel });
      setRun(created);
      notify(`Infinity Learning started for ${projectName || 'the project'}. It keeps learning until you stop it.`, 'ok');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const stop = async () => {
    if (!projectId) return;
    setBusy(true);
    setError('');
    try {
      const result = await post<{ run: InfinityRun | null }>(`/api/projects/${projectId}/infinity/stop`, {});
      if (result.run) setRun(result.run);
      notify(result.run?.status === 'stopped' ? 'Infinity Learning stopped. Ideas were written to the project and saved to memory.' : 'Stopping after the current cycle…', 'ok');
      void load();
    } catch (err) {
      setError(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const pause = async () => {
    if (!projectId) return;
    setBusy(true);
    setError('');
    try {
      const result = await post<{ run: InfinityRun | null }>(`/api/projects/${projectId}/infinity/pause`, {});
      if (result.run) setRun(result.run);
      notify('Infinity Learning paused. Every idea and cycle is kept; say or click Resume to continue from here.', 'ok');
      void load();
    } catch (err) {
      setError(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const resume = async () => {
    if (!projectId) return;
    setBusy(true);
    setError('');
    try {
      const resumed = await post<InfinityRun>(`/api/projects/${projectId}/infinity/resume`, {});
      setRun(resumed);
      notify(`Infinity Learning resumed from cycle ${resumed.iteration} with ${(resumed.ideas || []).length} idea(s).`, 'ok');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const ideas = run?.ideas || [];
  const latestFirst = useMemo(() => [...ideas].reverse(), [ideas]);
  const statusLabel: Record<string, string> = { running: 'Learning continuously', pausing: 'Pausing…', stopping: 'Stopping after this cycle…', paused: 'Paused · everything kept, resume anytime', stopped: 'Stopped · ideas saved', failed: 'Stopped with an error · can resume' };

  return (
    <Modal
      open={Boolean(projectId)}
      onClose={() => !busy && onClose()}
      title={`Infinity Learning · ${projectName || 'Project'}`}
      wide
      footer={
        <>
          <Button onClick={onClose} disabled={busy}>Close</Button>
          {run && ['running', 'pausing'].includes(run.status) && (
            <Button loading={busy} onClick={() => void pause()}><Pause size={14} /> Pause (keep ideas)</Button>
          )}
          {run && (run.status === 'paused' || run.status === 'failed') ? (
            <Button variant="accent" loading={busy} onClick={() => void resume()}><Play size={14} /> Resume from cycle {run.iteration}</Button>
          ) : !active ? (
            <Button variant="accent" loading={busy} onClick={() => void start()}><Play size={14} /> {run ? 'Start again' : 'Start Infinity Learning'}</Button>
          ) : null}
          {active || run?.status === 'paused' ? (
            <Button variant="danger" loading={busy} onClick={() => void stop()}><Square size={14} /> Stop &amp; write ideas</Button>
          ) : null}
        </>
      }
    >
      <div className={`nf-infinity-head ${active ? 'active' : ''}`}>
        <div className="nf-infinity-icon"><InfinityIcon size={24} /></div>
        <div className="grow">
          <strong>{run ? statusLabel[run.status] || run.status : 'Endless project improvement loop'}</strong>
          <p>Karen repeatedly inspects this project with real NeuroForge plan / analyze / security runs, finds missing pieces and writes new ideas. It never stops on its own; when you stop it, every idea is written to <code className="mono">INFINITY_LEARNING_IDEAS.md</code>, saved to project memory, and posted to the Infinity Learning room.</p>
        </div>
      </div>
      {error && <div className="banner banner-danger" role="alert"><span>{error}</span></div>}
      {loading && !run && <Spinner label="Loading Infinity Learning state…" />}
      {!active && (
        <div className="nf-infinity-options">
          <label className="checkbox-row">
            <input type="checkbox" checked={useModel} onChange={(event) => setUseModel(event.target.checked)} />
            Also ask Karen's model for 2 creative ideas each cycle (token-optimized, small retry budget)
          </label>
          <label className="nf-infinity-interval">
            Cycle interval
            <select className="select" value={intervalSeconds} onChange={(event) => setIntervalSeconds(Number(event.target.value))}>
              <option value={15}>Every 15 seconds (intense)</option>
              <option value={45}>Every 45 seconds (recommended)</option>
              <option value={120}>Every 2 minutes (low CPU / low tokens)</option>
              <option value={300}>Every 5 minutes (background)</option>
            </select>
          </label>
        </div>
      )}
      {run && (
        <>
          <div className="nf-infinity-stats">
            <div><small>Status</small><strong><span className={`nf-live-dot ${active ? '' : 'off'}`} /> {run.status}</strong></div>
            <div><small>Cycles</small><strong>{run.iteration}</strong></div>
            <div><small>Ideas</small><strong>{ideas.length}</strong></div>
            <div><small>Elapsed</small><strong>{formatElapsed(run.elapsed_seconds)}</strong></div>
            <div><small>Interval</small><strong>{run.interval_seconds >= 60 ? `${Math.round(run.interval_seconds / 60)}m` : `${run.interval_seconds}s`}</strong></div>
            <div><small>Model ideas</small><strong>{run.use_model ? 'on' : 'off'}</strong></div>
          </div>
          {active && (
            <div className="nf-infinity-progress" role="status">
              <div className="nf-infinity-flow"><span /><span /><span /><span /><span /></div>
              <span>{run.status === 'stopping' ? 'Finishing the current cycle and writing your ideas…' : `Cycle ${run.iteration || 1} in progress · ${ideas.length} idea${ideas.length === 1 ? '' : 's'} so far · runs until you press Stop`}</span>
            </div>
          )}
          {run.last_error && active && <div className="nf-infinity-warning">Last cycle warning (loop keeps going): {run.last_error}</div>}
          {!active && run.output_path && (
            <div className="nf-infinity-output">
              <div><strong>Ideas written to:</strong> <code className="mono">{run.output_path}</code></div>
              {run.report_message_id && run.room_id && <Button size="sm" onClick={() => { onClose(); openRoom(run.room_id!); }}><Sparkles size={13} /> Open Infinity Learning report</Button>}
            </div>
          )}
          <div className="nf-infinity-ideas-head">
            <strong><Lightbulb size={15} /> Ideas ({ideas.length})</strong>
            {ideas.length > 0 && <span>Newest first · {run.log?.length || 0} cycle log entries</span>}
          </div>
          <div className="nf-infinity-ideas">
            {ideas.length === 0 && <div className="nf-tasks-empty">{active ? 'First cycle is running — ideas will appear here in a few seconds.' : 'No ideas collected yet. Start the loop and Karen will begin exploring.'}</div>}
            {latestFirst.slice(0, 80).map((idea, index) => (
              <article className="nf-idea-card" key={idea.id || index}>
                <div className="nf-idea-card-head">
                  <span className="nf-idea-index">{ideas.length - index}</span>
                  <strong>{idea.title}</strong>
                  <Badge tone={idea.kind === 'model' ? 'accent' : idea.kind === 'security' ? 'danger' : idea.kind === 'gap' ? 'warn' : 'neutral'}>{idea.kind}</Badge>
                </div>
                <p>{idea.detail}</p>
                <div className="nf-idea-meta">
                  <span>Cycle {idea.iteration}</span>
                  <span>{idea.focus_label || idea.focus || 'general'}</span>
                  {idea.evidence && <span className="mono">{idea.evidence}</span>}
                </div>
              </article>
            ))}
            {ideas.length > 80 && <div className="nf-infinity-more">Showing the newest 80 of {ideas.length} ideas. The full list is in INFINITY_LEARNING_IDEAS.md when stopped.</div>}
          </div>
          {run.log && run.log.length > 0 && (
            <div className="nf-infinity-log">
              <button type="button" className="nf-mini-link" onClick={() => setShowLog((value) => !value)}>{showLog ? 'Hide' : 'Show'} cycle log ({run.log.length})</button>
              {showLog && (
                <div className="nf-infinity-log-list mono">
                  {[...run.log].reverse().slice(0, 20).map((entry) => (
                    <div key={`${entry.iteration}-${entry.at}`}>#{entry.iteration} · {entry.focus} · +{entry.new_ideas} idea(s) · model={String(entry.model_used)} · {entry.duration_ms}ms{entry.error ? ` · ${entry.error}` : ''}</div>
                  ))}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </Modal>
  );
}
