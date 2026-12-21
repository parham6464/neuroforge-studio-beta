import { useCallback, useEffect, useState } from 'react';
import {
  Check,
  Eye,
  KeyRound,
  LockKeyhole,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  X,
} from 'lucide-react';
import { formatError, get, post } from '../lib/api';
import { formatDateTime } from '../lib/format';
import type { Approval, PrivacyOverview, Room } from '../lib/types';
import { useStudio } from '../state/StudioContext';
import { Badge, Button, EmptyState, ErrorNotice, PageHeader, Spinner, StatusBadge } from '../components/ui';

type DoctorCheck = { ok: boolean; required?: boolean; detail: string };
type DoctorReport = { ok: boolean; checks: Record<string, DoctorCheck>; checked_at: string };

const DOCTOR_LABELS: Record<string, string> = {
  neuroforge_engine: 'موتور NeuroForge',
  data_dir: 'پوشهٔ داده‌های Studio',
  runtime_temp: 'فضای موقت رانتایم',
  opencode_cli: 'OpenCode CLI',
  voice: 'موتور صدا (VST/TTS)',
  providers: 'پرووایدرهای آماده',
  active_runs: 'کارهای در حال اجرا',
};

export function PrivacyPage() {
  const { selectedProjectId, selectedProject, notify, refreshDashboard } = useStudio();
  const [privacy, setPrivacy] = useState<PrivacyOverview | null>(null);
  const [rooms, setRooms] = useState<Room[]>([]);
  const [roomId, setRoomId] = useState('');
  const [preview, setPreview] = useState<any>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [deciding, setDeciding] = useState('');
  const [doctor, setDoctor] = useState<DoctorReport | null>(null);
  const [doctorLoading, setDoctorLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setPrivacy(await get<PrivacyOverview>('/api/privacy'));
      setError('');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  const loadDoctor = useCallback(async () => {
    setDoctorLoading(true);
    try {
      setDoctor(await get<DoctorReport>('/api/doctor'));
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setDoctorLoading(false);
    }
  }, [notify]);

  useEffect(() => {
    void load();
    void loadDoctor();
  }, [load, loadDoctor]);

  useEffect(() => {
    let cancelled = false;
    setRooms([]);
    setRoomId('');
    setPreview(null);
    if (!selectedProjectId) return;
    get<Room[]>(`/api/projects/${selectedProjectId}/rooms`)
      .then((list) => {
        if (cancelled) return;
        setRooms(list);
        setRoomId(list[0]?.id || '');
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [selectedProjectId]);

  const loadPreview = useCallback(async (targetRoomId: string) => {
    if (!targetRoomId) {
      setPreview(null);
      return;
    }
    setPreviewLoading(true);
    try {
      setPreview(await get(`/api/rooms/${targetRoomId}/outbound-preview?limit=10`));
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setPreviewLoading(false);
    }
  }, [notify]);

  useEffect(() => {
    if (roomId) void loadPreview(roomId);
  }, [roomId, loadPreview]);

  const decide = async (approval: Approval, decision: 'approved' | 'denied') => {
    setDeciding(`${approval.id}:${decision}`);
    try {
      await post(`/api/approvals/${approval.id}/decide`, { decision, note: decision === 'approved' ? 'Approved in Privacy & Control Center' : 'Denied in Privacy & Control Center' });
      await Promise.all([load(), refreshDashboard()]);
      notify(
        decision === 'approved'
          ? approval.kind === 'restore_file'
            ? 'Restore approved. Go to Change Intelligence to apply it; nothing was written yet.'
            : 'Operation approved.'
          : 'Operation denied.',
        'ok',
      );
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setDeciding('');
    }
  };

  if (loading && !privacy) {
    return (
      <div className="page">
        <PageHeader title="Privacy & Control Center" />
        <Spinner label="Loading privacy controls" />
      </div>
    );
  }

  const vault = privacy?.vault;
  const pending = privacy?.pending_approvals || [];

  return (
    <div className="page">
      <PageHeader
        title="Privacy & Control Center"
        description="Know where credentials live, approve sensitive operations, and preview what context can leave your machine for an external model provider. Local chats and memory stay on this computer."
        actions={<Button onClick={() => void load()} loading={loading}><RefreshCw size={14} /> Refresh</Button>}
      />
      {error && <ErrorNotice message={error} onDismiss={() => setError('')} />}

      <div className="stat-grid" style={{ gridTemplateColumns: 'repeat(4, minmax(0, 1fr))' }}>
        <div className="stat-card">
          <div className="stat-label"><LockKeyhole size={13} /> OS credential vault</div>
          <div className="row-wrap" style={{ marginTop: 6 }}><Badge tone={vault?.available ? 'ok' : 'danger'}>{vault?.available ? 'available' : 'unavailable'}</Badge></div>
          <div className="stat-note" style={{ marginTop: 5 }}>{vault?.backend || 'unknown backend'}</div>
        </div>
        <div className="stat-card">
          <div className="stat-label"><KeyRound size={13} /> Keys in SQLite</div>
          <div className="stat-value">{privacy?.keys_in_sqlite ? 'YES' : '0'}</div>
          <div className="stat-note">Keys never stored in the local DB</div>
        </div>
        <div className="stat-card">
          <div className="stat-label"><ShieldAlert size={13} /> Pending approvals</div>
          <div className="stat-value">{pending.length}</div>
          <div className="stat-note">Human decisions required</div>
        </div>
        <div className="stat-card">
          <div className="stat-label"><Eye size={13} /> Outbound events logged</div>
          <div className="stat-value">{privacy?.audit.length ?? 0}</div>
          <div className="stat-note">Metadata only, never payloads or keys</div>
        </div>
      </div>

      <div className="two-col">
        <div className="stack">
          <div className="card">
            <div className="section-head">
              <div>
                <h2 className="card-title"><ShieldAlert size={15} style={{ display: 'inline', marginRight: 5 }} /> Approval queue</h2>
                <p className="card-sub">Sensitive operations wait for an explicit human decision. Approving a restore does not write anything yet; apply it from Change Intelligence.</p>
              </div>
              <Badge tone={pending.length ? 'warn' : 'neutral'}>{pending.length} pending</Badge>
            </div>
            {!pending.length ? (
              <div className="banner" style={{ marginBottom: 0 }}>No pending approvals. Request a file restore from Change Intelligence to see the approval flow.</div>
            ) : (
              <div className="stack" style={{ gap: 10 }}>
                {pending.map((approval) => (
                  <div className="card" key={approval.id} style={{ background: '#fffaf1', borderColor: '#ecd1a5' }}>
                    <div className="row-between" style={{ alignItems: 'flex-start' }}>
                      <div>
                        <div className="row-wrap" style={{ marginBottom: 3 }}>
                          <Badge tone="warn">{approval.kind}</Badge>
                          <strong>{approval.title}</strong>
                        </div>
                        <div className="text-sm break" style={{ whiteSpace: 'pre-wrap' }}>{approval.detail}</div>
                        <div className="text-xs text-muted" style={{ marginTop: 4 }}>Requested {formatDateTime(approval.created_at)}</div>
                      </div>
                    </div>
                    <div className="row-wrap" style={{ marginTop: 9 }}>
                      <Button size="sm" variant="accent" onClick={() => void decide(approval, 'approved')} loading={deciding === `${approval.id}:approved`}><Check size={13} /> Approve</Button>
                      <Button size="sm" variant="danger" onClick={() => void decide(approval, 'denied')} loading={deciding === `${approval.id}:denied`}><X size={13} /> Deny</Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="card">
            <div className="section-head">
              <h2 className="card-title">Approval history</h2>
              <Badge tone="neutral">{privacy?.approvals.length ?? 0} recorded</Badge>
            </div>
            {(privacy?.approvals.length || 0) === 0 ? (
              <div className="card-sub">No approval history yet.</div>
            ) : (
              <div className="table-wrap">
                <table className="data">
                  <thead><tr><th>Operation</th><th>Status</th><th>Requested</th><th>Decided</th></tr></thead>
                  <tbody>
                    {(privacy?.approvals || []).map((approval) => (
                      <tr key={approval.id}>
                        <td><strong>{approval.title}</strong><div className="text-xs text-muted">{approval.kind}</div></td>
                        <td><StatusBadge status={approval.status} /></td>
                        <td className="text-xs text-muted">{formatDateTime(approval.created_at)}</td>
                        <td className="text-xs text-muted">{formatDateTime(approval.decided_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="card">
            <div className="section-head">
              <h2 className="card-title">Outbound audit log</h2>
              <Badge tone="outline">metadata only</Badge>
            </div>
            {(privacy?.audit.length || 0) === 0 ? (
              <div className="card-sub">No external provider calls or provider tests recorded yet.</div>
            ) : (
              <div className="table-wrap">
                <table className="data">
                  <thead><tr><th>When</th><th>Provider</th><th>Kind</th><th>Host / model</th><th>Result</th></tr></thead>
                  <tbody>
                    {(privacy?.audit || []).map((entry) => (
                      <tr key={entry.id}>
                        <td className="text-xs text-muted">{formatDateTime(entry.created_at)}</td>
                        <td>{entry.provider_name}</td>
                        <td><Badge tone="neutral">{entry.metadata?.kind || entry.direction}</Badge></td>
                        <td className="text-xs"><span className="mono">{entry.host || 'local'}</span>{entry.model ? ` · ${entry.model}` : ''}</td>
                        <td>
                          <Badge tone={entry.metadata?.ok ? 'ok' : entry.metadata?.ok === false ? 'danger' : 'neutral'}>
                            {entry.metadata?.ok === true ? 'ok' : entry.metadata?.ok === false ? 'failed' : 'n/a'}
                          </Badge>
                          {entry.metadata?.latency_ms !== undefined && <span className="text-xs text-muted"> {entry.metadata.latency_ms}ms</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>

        <div className="stack">
          <div className="card">
            <div className="section-head">
              <div>
                <h2 className="card-title"><ShieldCheck size={15} style={{ display: 'inline', marginRight: 5 }} /> What would be sent?</h2>
                <p className="card-sub">Preview of the conversation context an HTTP model provider would receive for a room. API keys are never included in prompts; secret-looking strings are redacted here.</p>
              </div>
            </div>
            <div className="row-wrap" style={{ marginBottom: 9 }}>
              <label className="text-xs text-muted" htmlFor="privacy-room">Project room</label>
              <select id="privacy-room" className="select" style={{ width: 'auto', maxWidth: 280 }} value={roomId} onChange={(event) => setRoomId(event.target.value)} disabled={!rooms.length}>
                {!rooms.length && <option value="">{selectedProject ? 'No rooms in selected project' : 'Open a project first'}</option>}
                {rooms.map((room) => <option key={room.id} value={room.id}>{room.name} ({room.category})</option>)}
              </select>
              <Button size="sm" variant="ghost" onClick={() => void loadPreview(roomId)} disabled={!roomId} loading={previewLoading}>Refresh preview</Button>
            </div>
            {!rooms.length && <div className="card-sub">{selectedProject ? 'Create a shared room first.' : 'Select a project to preview its room context.'}</div>}
            {preview && (
              <>
                <div className="row-wrap" style={{ marginBottom: 8 }}>
                  <Badge tone="neutral">{preview.messages.length} message(s)</Badge>
                  <Badge tone="neutral">{preview.total_chars} chars</Badge>
                  <Badge tone={preview.redactions ? 'warn' : 'ok'}>{preview.redactions} redaction(s)</Badge>
                </div>
                <div className="stack" style={{ gap: 7, maxHeight: 360, overflowY: 'auto' }}>
                  {preview.messages.map((message: any, index: number) => (
                    <div className="card" key={index} style={{ padding: '8px 10px', background: '#faf8f3' }}>
                      <div className="text-xs text-muted" style={{ marginBottom: 3 }}>{message.sender_name} · {message.kind}{message.redactions ? ` · ${message.redactions} redacted` : ''}</div>
                      <div className="text-sm break" style={{ whiteSpace: 'pre-wrap' }}>{message.content}</div>
                    </div>
                  ))}
                  {!preview.messages.length && <div className="card-sub">This room has no messages yet.</div>}
                </div>
                <p className="card-sub" style={{ marginTop: 8 }}>{preview.note}</p>
              </>
            )}
          </div>

          <div className="card nf-doctor-card">
            <div className="section-head">
              <h2 className="card-title"><ShieldCheck size={15} style={{ display: 'inline', marginRight: 5 }} /> بررسی سلامت سیستم</h2>
              <div className="row-wrap">
                <Badge tone={doctor ? (doctor.ok ? 'ok' : 'warn') : 'neutral'}>{doctor ? (doctor.ok ? 'آماده' : 'نیاز به بررسی') : 'در حال بررسی'}</Badge>
                <Button size="sm" onClick={() => void loadDoctor()} loading={doctorLoading}><RefreshCw size={12} /> بررسی دوباره</Button>
              </div>
            </div>
            <p className="card-sub" style={{ marginBottom: 8 }}>بررسی سریع موتور NeuroForge، پوشهٔ داده، فضای موقت، OpenCode، صدا و پرووایدرها.</p>
            <div className="nf-doctor-grid">
              {doctor && Object.entries(doctor.checks).map(([key, item]) => (
                <div className={`nf-doctor-item ${item.ok ? 'ok' : 'warn'}`} key={key}>
                  <span className="nf-doctor-dot" aria-hidden="true" />
                  <div className="grow">
                    <strong>{DOCTOR_LABELS[key] || key}</strong>
                    <small dir="auto">{item.detail}</small>
                  </div>
                  <Badge tone={item.ok ? 'ok' : (item.required === false ? 'neutral' : 'warn')}>{item.ok ? 'سالم' : (item.required === false ? 'اختیاری' : 'نیاز به بررسی')}</Badge>
                </div>
              ))}
            </div>
          </div>

          <div className="card">
            <div className="section-head">
              <h2 className="card-title"><KeyRound size={15} style={{ display: 'inline', marginRight: 5 }} /> Provider credential status</h2>
              <Badge tone={vault?.encrypted_at_rest ? 'ok' : 'warn'}>{vault?.encrypted_at_rest ? 'encrypted at rest' : 'not encrypted'}</Badge>
            </div>
            <p className="card-sub" style={{ marginBottom: 8 }}>{vault?.detail}</p>
            <div className="table-wrap">
              <table className="data">
                <thead><tr><th>Provider</th><th>Kind</th><th>Key</th></tr></thead>
                <tbody>
                  {(privacy?.providers || []).map((provider) => (
                    <tr key={provider.id}>
                      <td><strong>{provider.name}</strong><div className="text-xs text-muted mono">{provider.base_url || provider.kind}</div></td>
                      <td><Badge tone="neutral">{provider.kind}</Badge></td>
                      <td>{provider.has_key ? <Badge tone="ok"><KeyRound size={11} /> in OS vault</Badge> : <Badge tone="outline">none</Badge>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="card">
            <div className="section-head">
              <h2 className="card-title">Protected operations</h2>
              <Badge tone="accent">policy</Badge>
            </div>
            <div className="row-wrap">
              {(privacy?.protected_operations || []).map((operation) => <Badge key={operation} tone="outline">{operation}</Badge>)}
            </div>
            <p className="card-sub" style={{ marginTop: 8 }}>{privacy?.note}</p>
          </div>
        </div>
      </div>
    </div>
  );
}
