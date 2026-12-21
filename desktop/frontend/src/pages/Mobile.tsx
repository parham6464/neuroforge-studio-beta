import { useCallback, useEffect, useState } from 'react';
import { Copy, Link2, Lock, RefreshCw, ShieldCheck, Smartphone, Trash2, Wifi } from 'lucide-react';
import { del, formatError, get, post, put } from '../lib/api';
import { formatWhen } from '../lib/format';
import { useStudio, useStudioEvent } from '../state/StudioContext';
import { Badge, Button, CopyButton, ErrorNotice, Field, Modal, PageHeader } from '../components/ui';

type MobileInfo = {
  pairing: { id: string; broker: string; topic: string; label: string; created_at?: string };
  mobile_url: string;
  pair_url: string;
  qr_svg: string;
  setup_required: boolean;
  relay: { enabled?: boolean; connected?: boolean; broker?: string; error?: string; events_forwarded?: number; last_connected_at?: string };
  devices: Array<{ id: string; pairing_id: string; name: string; paired_at: string; last_seen_at?: string | null; revoked?: number | boolean; pairing_active?: number | boolean }>;
  note: string;
};

export function MobilePage() {
  const { notify } = useStudio();
  const [info, setInfo] = useState<MobileInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [urlInput, setUrlInput] = useState('');
  const [savingUrl, setSavingUrl] = useState(false);
  const [resetOpen, setResetOpen] = useState(false);
  const [resetBusy, setResetBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await get<MobileInfo>('/api/mobile');
      setInfo(data);
      setUrlInput(data.mobile_url || '');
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
    if (event.type === 'mobile.changed') void load();
  });

  const saveUrl = async () => {
    setSavingUrl(true);
    setError('');
    try {
      const data = await put<MobileInfo>('/api/mobile/public-url', { url: urlInput.trim() });
      setInfo(data);
      setUrlInput(data.mobile_url || '');
      notify(data.setup_required ? 'Mobile URL cleared; set the hosted PWA URL to generate the QR code.' : 'Mobile URL saved. QR code regenerated.', 'ok');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setSavingUrl(false);
    }
  };

  const revoke = async (deviceId: string) => {
    try {
      await del(`/api/mobile/devices/${deviceId}`);
      notify('Device revoked. It can no longer send commands.', 'ok');
      await load();
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  const reset = async () => {
    setResetBusy(true);
    try {
      const data = await post<MobileInfo>('/api/mobile/reset', {});
      setInfo(data);
      setUrlInput(data.mobile_url || '');
      setResetOpen(false);
      notify('Pairing rotated. Old links and devices no longer work; scan the new QR code.', 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setResetBusy(false);
    }
  };

  const relay = info?.relay || {};
  const activeDevices = (info?.devices || []).filter((device) => !device.revoked);

  return (
    <div className="page nf-mobile-page">
      <PageHeader
        title="Mobile Companion"
        description="Scan one QR code from your phone to stay signed in. While this computer is on and connected to the internet, send commands from anywhere; they execute here through Studio, Karen and NeuroForge. Traffic is end-to-end encrypted with AES-256-GCM."
        actions={<Button onClick={() => void load()}><RefreshCw size={14} /> Refresh</Button>}
      />
      <ErrorNotice message={error} onDismiss={() => setError('')} />
      {loading && !info && <div className="ws-loading">Loading pairing information…</div>}
      {info && (
        <div className="nf-mobile-grid">
          <section className="card nf-mobile-qr-card">
            <div className="nf-mobile-card-head">
              <div className="nf-mobile-icon"><Smartphone size={20} /></div>
              <div className="grow"><h2>Scan to pair your phone</h2><p>Open the phone camera, scan this QR code, and the mobile app signs in persistently. No password typing on the phone.</p></div>
            </div>
            {info.qr_svg ? (
              <div className="nf-mobile-qr" dangerouslySetInnerHTML={{ __html: info.qr_svg }} aria-label="Pairing QR code" />
            ) : (
              <div className="nf-mobile-qr-missing">
                <Link2 size={26} />
                <strong>Set the mobile app URL first</strong>
                <span>Enter the hosted mobile PWA address below and Studio will generate the QR code and encrypted pairing link.</span>
              </div>
            )}
            {info.pair_url && (
              <div className="nf-mobile-pair-url">
                <CopyButton text={info.pair_url} label="Copy pair link" />
                <span className="text-xs text-muted">Pair link contains the encryption key. Share it only with your own phone.</span>
              </div>
            )}
            <div className="nf-mobile-steps">
              <strong>How it works</strong>
              <ol>
                <li>Scan the QR code with your phone (or open the pair link on the phone).</li>
                <li>The mobile app stores the pairing key locally and connects through the encrypted relay. It stays logged in across desktop restarts.</li>
                <li>Send a message to Karen or any agent from your phone. The same chat, task list and voice replies stay in sync here.</li>
              </ol>
            </div>
          </section>

          <section className="card nf-mobile-config-card">
            <h2>Connection &amp; security</h2>
            <div className="nf-mobile-status-grid">
              <div><small>Encrypted relay</small><strong><span className={`nf-live-dot ${relay.connected ? '' : 'off'}`} /> {relay.connected ? 'Connected' : relay.enabled ? 'Connecting / relay offline' : 'Not connected'}</strong></div>
              <div><small>Paired devices</small><strong>{activeDevices.length}</strong></div>
              <div><small>Broker</small><strong className="mono text-xs break">{relay.broker || info.pairing.broker}</strong></div>
              <div><small>Events forwarded</small><strong>{relay.events_forwarded ?? 0}</strong></div>
            </div>
            {relay.error && <div className="nf-infinity-warning">{relay.error}</div>}
            <Field label="Mobile web app URL" hint="The hosted PWA address that phones open. The pairing key is carried only in the URL fragment (#pair=…), which is never sent to the web server.">
              <div className="row-wrap">
                <input id="mobile-public-url" className="input mono grow" value={urlInput} onChange={(event) => setUrlInput(event.target.value)} placeholder="https://your-mobile-app.openbot.site/" />
                <Button variant="accent" loading={savingUrl} onClick={() => void saveUrl()}>Save URL</Button>
              </div>
            </Field>
            <div className="nf-mobile-security-note"><ShieldCheck size={14} /><span>Pairing key lives in the OS vault, never in SQLite. Only ciphertext crosses the public relay; the phone stores the key in its own local storage. Revoke a lost phone below or rotate the pairing.</span></div>
            <div className="nf-mobile-actions">
              <Button variant="danger" onClick={() => setResetOpen(true)}><RefreshCw size={14} /> Rotate pairing &amp; revoke all devices</Button>
            </div>

            <h3 className="nf-mobile-subtitle">Paired devices</h3>
            {(!info.devices || info.devices.length === 0) && <div className="ws-inspector-empty">No device has scanned this QR yet.</div>}
            <div className="nf-device-list">
              {(info.devices || []).map((device) => (
                <div className={`nf-device-row ${device.revoked ? 'revoked' : ''}`} key={device.id}>
                  <div className="nf-device-avatar"><Smartphone size={16} /></div>
                  <div className="grow">
                    <strong>{device.name || 'Phone'} {device.revoked ? <Badge tone="danger">revoked</Badge> : <Badge tone="ok">active</Badge>}</strong>
                    <small>Paired {formatWhen(device.paired_at)} · last seen {formatWhen(device.last_seen_at)}</small>
                  </div>
                  {!device.revoked && <Button size="sm" variant="danger" onClick={() => void revoke(device.id)}><Trash2 size={13} /> Revoke</Button>}
                </div>
              ))}
            </div>
            <div className="nf-mobile-notify-note"><Lock size={13} /> Notifications: the mobile PWA uses the browser Notification API for new messages and failed runs. Keep the app installed on your home screen for reliable background alerts; a custom Firebase project is optional and not required.</div>
          </section>
        </div>
      )}
      <Modal
        open={resetOpen}
        onClose={() => !resetBusy && setResetOpen(false)}
        title="Rotate pairing?"
        footer={
          <>
            <Button onClick={() => setResetOpen(false)} disabled={resetBusy}>Cancel</Button>
            <Button variant="danger" loading={resetBusy} onClick={() => void reset()}>Rotate &amp; revoke all</Button>
          </>
        }
      >
        <p>This generates a new encryption key and topic, revokes every paired phone, and invalidates the old QR code. Each phone must scan the new code once. Encrypted chat history in Studio is not deleted.</p>
      </Modal>
    </div>
  );
}
