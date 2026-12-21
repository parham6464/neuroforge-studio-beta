import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  Camera,
  FileDiff,
  GitBranch,
  History,
  RotateCcw,
  SearchCheck,
  ShieldCheck,
} from 'lucide-react';
import { formatError, get, post } from '../lib/api';
import { formatWhen, humanSize, shortSha } from '../lib/format';
import type { Approval, Snapshot } from '../lib/types';
import { useStudio, useStudioEvent } from '../state/StudioContext';
import { Badge, Button, EmptyState, ErrorNotice, Field, PageHeader, Spinner, StatusBadge } from '../components/ui';

interface ChangeResponse {
  is_git: boolean;
  head?: string;
  changed_files: Array<{ path: string; status: string; diff_preview: string; truncated?: boolean }>;
  snapshots: Snapshot[];
  note?: string;
  error?: string;
}

export function ChangesPage() {
  const { selectedProject, selectedProjectId, notify } = useStudio();
  const [data, setData] = useState<ChangeResponse | null>(null);
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [snapshotPath, setSnapshotPath] = useState('');
  const [snapshotNote, setSnapshotNote] = useState('');
  const [busy, setBusy] = useState('');
  const [impactFile, setImpactFile] = useState('');
  const [impact, setImpact] = useState<any>(null);
  const [impactError, setImpactError] = useState('');
  const [impactLoading, setImpactLoading] = useState(false);

  const load = useCallback(async () => {
    if (!selectedProjectId) {
      setData(null);
      setApprovals([]);
      return;
    }
    setLoading(true);
    setError('');
    try {
      const [changes, approvalsList] = await Promise.all([
        get<ChangeResponse>(`/api/projects/${selectedProjectId}/changes`),
        get<Approval[]>(`/api/projects/${selectedProjectId}/approvals`),
      ]);
      setData(changes);
      setApprovals(approvalsList);
      setSnapshotPath((current) => current || changes.changed_files[0]?.path || '');
      setImpactFile((current) => current || changes.changed_files[0]?.path || '');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setLoading(false);
    }
  }, [selectedProjectId]);

  useEffect(() => {
    setData(null);
    setImpact(null);
    setSnapshotPath('');
    setImpactFile('');
    void load();
  }, [load]);

  useStudioEvent((event) => {
    if (event.type === 'timeline' || event.type === 'changes.changed' || event.type === 'approvals.changed') {
      const type = String(event.payload?.type || '');
      if (event.type === 'changes.changed' || event.type === 'approvals.changed' || type.startsWith('change.') || type.startsWith('approval.')) {
        if (!selectedProjectId || !event.payload?.project_id || event.payload.project_id === selectedProjectId) void load();
      }
    }
  });

  const snapshots = data?.snapshots || [];
  const approvedFor = useMemo(() => {
    const map = new Map<string, Approval>();
    for (const approval of approvals) {
      const snapId = approval.payload?.snapshot_id;
      if (approval.kind === 'restore_file' && approval.status === 'approved' && snapId) map.set(snapId, approval);
    }
    return map;
  }, [approvals]);

  const makeSnapshot = async (paths: string[], note: string) => {
    if (!selectedProjectId || !paths.length) return;
    setBusy('snapshot');
    try {
      const created = await post<Snapshot[]>(`/api/projects/${selectedProjectId}/snapshots`, { paths, note });
      await load();
      setSnapshotNote('');
      notify(`Snapshot saved for ${created.length} file(s).`, 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setBusy('');
    }
  };

  const requestRestore = async (snapshot: Snapshot) => {
    setBusy(`request:${snapshot.id}`);
    try {
      const approval = await post<Approval>(`/api/snapshots/${snapshot.id}/restore-request`, {});
      await load();
      notify(`Approval requested: ${approval.title}. Approve it in Privacy & Control Center, then return here to apply.`, 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setBusy('');
    }
  };

  const applyRestore = async (snapshot: Snapshot, approval: Approval) => {
    setBusy(`restore:${snapshot.id}`);
    try {
      const result = await post(`/api/snapshots/${snapshot.id}/restore`, { approval_id: approval.id });
      await load();
      notify(`Restored ${result.restored}. A safety snapshot of the previous content was kept.`, 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setBusy('');
    }
  };

  const runImpact = async () => {
    if (!selectedProjectId || !impactFile.trim()) return;
    setImpactLoading(true);
    setImpactError('');
    setImpact(null);
    try {
      const files = impactFile.split(/[,\n]/).map((item) => item.trim()).filter(Boolean);
      setImpact(await post(`/api/projects/${selectedProjectId}/impact`, { files, depth: 3 }));
    } catch (err) {
      setImpactError(formatError(err));
    } finally {
      setImpactLoading(false);
    }
  };

  if (!selectedProject) {
    return (
      <div className="page">
        <PageHeader title="Change Intelligence" description="See file changes, NeuroForge blast-radius analysis, snapshots and approval-gated restore." />
        <EmptyState icon={<GitBranch size={22} />} title="Open a project to inspect changes" description="Change Intelligence works on the selected local project folder." />
      </div>
    );
  }

  const changedPaths = data?.changed_files.map((file) => file.path) || [];

  return (
    <div className="page">
      <PageHeader
        title="Change Intelligence"
        description="Inspect working-tree changes, ask the real NeuroForge engine for blast-radius impact, capture before/after snapshots and restore only after an explicit human approval."
        actions={<Button onClick={() => void load()} loading={loading}><History size={14} /> Refresh changes</Button>}
      />
      {error && <ErrorNotice message={error} onDismiss={() => setError('')} />}

      <div className="grid-2">
        <div className="stack">
          <div className="card">
            <div className="section-head">
              <div>
                <h2 className="card-title"><FileDiff size={15} style={{ display: 'inline', marginRight: 5 }} /> Working tree changes</h2>
                <p className="card-sub">{data?.is_git ? `Git repository${data.head ? ` · HEAD ${shortSha(data.head)}` : ''}` : 'Not a Git repository'}</p>
              </div>
              {data?.is_git && <Badge tone="info"><GitBranch size={11} /> git</Badge>}
            </div>
            {loading && !data && <Spinner label="Reading project changes" />}
            {data && !data.is_git && (
              <div className="banner banner-warn" style={{ marginBottom: 0 }}>
                <AlertTriangle size={14} style={{ flexShrink: 0, marginTop: 1 }} />
                <span>{data.note} Snapshots still work for any folder: pick a relative file path below to capture its exact content and hash.</span>
              </div>
            )}
            {data?.is_git && (
              <>
                {data.note && <p className="card-sub" style={{ marginBottom: 8 }}>{data.note}</p>}
                {!data.changed_files.length ? (
                  <div className="banner" style={{ marginBottom: 0 }}>Working tree is clean. Modify a file and refresh, or use snapshots to compare versions manually.</div>
                ) : (
                  <div className="stack" style={{ gap: 8 }}>
                    {data.changed_files.map((file) => (
                      <details key={file.path} className="card" style={{ padding: '9px 11px', background: '#faf8f3' }}>
                        <summary style={{ cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 7, flexWrap: 'wrap' }}>
                          <Badge tone={file.status.includes('D') ? 'danger' : file.status.includes('A') || file.status.includes('?') ? 'accent' : 'warn'}>{file.status || 'M'}</Badge>
                          <span className="mono text-sm">{file.path}</span>
                          {file.truncated && <span className="text-xs text-muted">preview truncated</span>}
                        </summary>
                        <pre className="diff-preview" style={{ marginTop: 8 }}>{file.diff_preview || '(no text preview available)'}</pre>
                        <div className="row-wrap" style={{ marginTop: 7 }}>
                          <Button size="sm" onClick={() => { setSnapshotPath(file.path); setImpactFile(file.path); }}>Use this path</Button>
                          <Button size="sm" variant="ghost" onClick={() => void makeSnapshot([file.path], 'Snapshot from change inspector')} loading={busy === 'snapshot'}>
                            <Camera size={13} /> Snapshot now
                          </Button>
                        </div>
                      </details>
                    ))}
                  </div>
                )}
              </>
            )}
          </div>

          <div className="card">
            <div className="section-head">
              <div>
                <h2 className="card-title"><SearchCheck size={15} style={{ display: 'inline', marginRight: 5 }} /> Impact analysis</h2>
                <p className="card-sub">Runs the bundled NeuroForge <span className="mono">impact --json</span> on the real dependency graph. Read-only.</p>
              </div>
            </div>
            <Field label="Changed file(s)" hint="Relative to the project root. Comma or newline separated for multiple files.">
              <input className="input mono" value={impactFile} onChange={(event) => setImpactFile(event.target.value)} placeholder="src/app.py" />
            </Field>
            {changedPaths.length > 0 && (
              <div className="row-wrap" style={{ marginTop: -6, marginBottom: 10 }}>
                {changedPaths.map((path) => <button className="file-chip" key={path} onClick={() => setImpactFile(path)}>{path}</button>)}
              </div>
            )}
            <Button variant="primary" onClick={() => void runImpact()} loading={impactLoading} disabled={!impactFile.trim()}>Analyze blast radius</Button>
            {impactError && <div style={{ marginTop: 10 }}><ErrorNotice message={impactError} /></div>}
            {impact && (
              <div style={{ marginTop: 12 }}>
                <div className="row-wrap" style={{ marginBottom: 8 }}>
                  <span className="eyebrow">Risk</span>
                  <Badge tone={impact.risk === 'high' ? 'danger' : impact.risk === 'medium' ? 'warn' : 'ok'}>{impact.risk}</Badge>
                  <Badge tone="neutral">{impact.direct_dependents?.length || 0} direct dependents</Badge>
                  <Badge tone="neutral">{impact.affected_tests?.length || 0} affected tests</Badge>
                  <Badge tone="neutral">{impact.affected_routes?.length || 0} affected routes</Badge>
                  <Badge tone={impact.migration_required ? 'warn' : 'outline'}>migration: {String(Boolean(impact.migration_required))}</Badge>
                </div>
                {(impact.risk_reasons || []).length > 0 && <ul className="text-sm" style={{ margin: '4px 0 8px', paddingLeft: 19 }}>{impact.risk_reasons.map((reason: string, index: number) => <li key={index}>{reason}</li>)}</ul>}
                {(impact.affected_tests || []).length > 0 && <div className="text-xs text-muted break"><strong>Affected tests:</strong> {impact.affected_tests.join(', ')}</div>}
                {(impact.dependencies || []).length > 0 && <div className="text-xs text-muted break" style={{ marginTop: 4 }}><strong>Dependencies:</strong> {impact.dependencies.join(', ')}</div>}
              </div>
            )}
          </div>
        </div>

        <div className="stack">
          <div className="card">
            <div className="section-head">
              <div>
                <h2 className="card-title"><Camera size={15} style={{ display: 'inline', marginRight: 5 }} /> Snapshots</h2>
                <p className="card-sub">Exact file copies with SHA-256 + Git commit, stored outside the repository in Studio data.</p>
              </div>
              {changedPaths.length > 0 && (
                <Button size="sm" onClick={() => void makeSnapshot(changedPaths, 'All working tree changed files')} loading={busy === 'snapshot'}>
                  <Camera size={13} /> Snapshot all changed ({changedPaths.length})
                </Button>
              )}
            </div>
            <div className="form-row">
              <Field label="File path">
                <input className="input mono" list="snapshot-file-paths" value={snapshotPath} onChange={(event) => setSnapshotPath(event.target.value)} placeholder="src/app.py" />
                <datalist id="snapshot-file-paths">{changedPaths.map((path) => <option key={path} value={path} />)}</datalist>
              </Field>
              <Field label="Note (optional)">
                <input className="input" value={snapshotNote} onChange={(event) => setSnapshotNote(event.target.value)} placeholder="Before fixing the bug" />
              </Field>
            </div>
            <Button onClick={() => void makeSnapshot(snapshotPath.split(/[,\n]/).map((item) => item.trim()).filter(Boolean), snapshotNote)} loading={busy === 'snapshot'} disabled={!snapshotPath.trim()}>
              <Camera size={14} /> Capture snapshot
            </Button>
            <hr className="divider" />
            {!snapshots.length ? (
              <div className="card-sub">No snapshots yet. Capture a file before editing so you can compare or restore it with approval.</div>
            ) : (
              <div className="stack" style={{ gap: 9 }}>
                {snapshots.map((snapshot) => {
                  const approval = approvedFor.get(snapshot.id);
                  const applied = approvals.find((item) => item.payload?.snapshot_id === snapshot.id && item.status === 'applied');
                  const pending = approvals.find((item) => item.payload?.snapshot_id === snapshot.id && item.status === 'pending');
                  return (
                    <div key={snapshot.id} className="card" style={{ padding: '10px 11px', background: '#faf8f3' }}>
                      <div className="row-wrap">
                        <strong className="mono text-sm">{snapshot.rel_path}</strong>
                        <Badge tone="neutral">{humanSize(snapshot.size)}</Badge>
                        {snapshot.git_commit && <Badge tone="info">commit {shortSha(snapshot.git_commit)}</Badge>}
                        {applied && <Badge tone="ok">restored</Badge>}
                        {pending && <Badge tone="warn">approval pending</Badge>}
                      </div>
                      <div className="card-sub" style={{ marginTop: 3 }}>
                        {formatWhen(snapshot.created_at)} · sha256 <span className="mono">{shortSha(snapshot.sha256, 12)}</span>
                        {snapshot.note ? ` · ${snapshot.note}` : ''}
                      </div>
                      <div className="row-wrap" style={{ marginTop: 7 }}>
                        {approval ? (
                          <Button size="sm" variant="accent" onClick={() => void applyRestore(snapshot, approval)} loading={busy === `restore:${snapshot.id}`}>
                            <RotateCcw size={13} /> Apply approved restore
                          </Button>
                        ) : (
                          <Button size="sm" onClick={() => void requestRestore(snapshot)} loading={busy === `request:${snapshot.id}`} disabled={Boolean(pending)}>
                            <ShieldCheck size={13} /> {pending ? 'Awaiting approval' : 'Request restore (needs approval)'}
                          </Button>
                        )}
                        {pending && <span className="text-xs text-muted">Approve in Privacy & Control Center.</span>}
                        {applied && <span className="text-xs text-muted">Applied {formatWhen(applied.decided_at)}</span>}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          <div className="card">
            <div className="section-head">
              <h2 className="card-title">Approval-gated safety</h2>
              <StatusBadge status="protected" />
            </div>
            <p className="card-sub">
              Restoring a snapshot never runs automatically. Studio creates a pending approval; a human must approve it in Privacy & Control Center. Applying the restore first saves a safety snapshot of the current file, validates that the target stays inside the project root, and records both events on the timeline.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
