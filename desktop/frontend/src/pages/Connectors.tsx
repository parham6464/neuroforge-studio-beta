import { useCallback, useEffect, useMemo, useState } from 'react';
import { CheckCircle2, ChevronDown, ChevronUp, PlugZap, Plus, RefreshCw, Send, Trash2 } from 'lucide-react';
import { del, formatError, get, patch, post } from '../lib/api';
import type { Connector, ConnectorKind } from '../lib/types';
import { useStudio } from '../state/StudioContext';
import { Badge, Button, EmptyState, ErrorNotice, Field, Modal, PageHeader, StatusBadge } from '../components/ui';

const KIND_ICONS: Record<string, string> = { telegram: 'TG', discord: 'DC', linkedin: 'IN', instagram: 'IG', cpanel: 'cP', ssh: 'SSH', game_engine: 'UE' };

function sampleParams(kind: string, action: string): string {
  const samples: Record<string, Record<string, any>> = {
    telegram: { send_message: { chat_id: '123456789', text: 'سلام از NeuroForge Studio Beta' }, get_updates: { limit: 10 }, get_chat: { chat_id: '123456789' }, send_photo: { chat_id: '123456789', photo: 'https://example.com/image.jpg', caption: '' }, get_me: {} },
    discord: { send_message: { channel_id: '1234567890', content: 'Hello from NeuroForge Studio Beta' }, list_channels: { guild_id: '1234567890' }, get_messages: { channel_id: '1234567890', limit: 10 }, list_guilds: {}, get_me: {} },
    linkedin: { create_post: { author_urn: 'urn:li:person:YOUR_ID', text: 'Hello from NeuroForge Studio Beta' }, get_profile: {} },
    instagram: { publish_image: { image_url: 'https://example.com/photo.jpg', caption: 'Hello from Studio' }, list_media: { limit: 6 }, get_profile: {} },
    cpanel: { list_domains: {}, list_databases: {}, list_files: { path: '/' }, read_file: { path: '/public_html/index.html' }, write_file: { path: '/public_html/test.txt', content: 'hello' }, create_folder: { path: '/public_html/new-folder' }, test: {} },
    ssh: { run_command: { command: 'uname -a' }, list_files: { path: '.' }, read_file: { path: 'public_html/index.html' }, write_file: { path: 'public_html/test.txt', content: 'hello' }, test: {} },
    game_engine: { detect: {}, inspect: {}, list_files: { category: 'scripts', subdir: '' }, read_file: { path: 'Assets/Scripts/Player.cs' }, write_file: { path: 'Assets/Scripts/Example.cs', content: '// written by NeuroForge Studio Beta' } },
  };
  return JSON.stringify(samples[kind]?.[action] ?? {}, null, 2);
}

function defaultAction(kind: ConnectorKind): string {
  if (kind.actions.includes('send_message')) return 'send_message';
  if (kind.actions.includes('get_profile')) return 'get_profile';
  if (kind.actions.includes('detect')) return 'detect';
  if (kind.actions.includes('test')) return 'test';
  return kind.actions[0] || '';
}

export function ConnectorsPage() {
  const { notify, openBrowser } = useStudio();
  const [catalog, setCatalog] = useState<Record<string, ConnectorKind>>({});
  const [integrations, setIntegrations] = useState<Connector[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [modal, setModal] = useState<{ mode: 'add' | 'edit'; kind: string; connector?: Connector } | null>(null);
  const [formName, setFormName] = useState('');
  const [formValues, setFormValues] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState('');
  const [formBusy, setFormBusy] = useState(false);
  const [testingId, setTestingId] = useState('');
  const [expandedId, setExpandedId] = useState('');
  const [actionDrafts, setActionDrafts] = useState<Record<string, { action: string; params: string; busy: boolean; result: any }>>({});
  const [deleting, setDeleting] = useState<Connector | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await get<{ kinds: Record<string, ConnectorKind>; integrations: Connector[] }>('/api/connectors');
      setCatalog(data.kinds || {});
      setIntegrations(data.integrations || []);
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

  const connectedKinds = useMemo(() => new Set(integrations.map((item) => item.kind)), [integrations]);

  const openAdd = (kind: string) => {
    const meta = catalog[kind];
    setModal({ mode: 'add', kind });
    setFormName(meta?.label || kind);
    setFormValues(Object.fromEntries((meta?.fields || []).map((field) => [field.key, field.placeholder && field.key === 'engine' ? 'auto' : field.placeholder?.startsWith('http') ? '' : field.key === 'port' && kind === 'cpanel' ? '2083' : field.key === 'port' && kind === 'ssh' ? '22' : field.key === 'verify_ssl' ? 'true' : ''])));
    setFormError('');
  };

  const openEdit = (connector: Connector) => {
    setModal({ mode: 'edit', kind: connector.kind, connector });
    setFormName(connector.name);
    const values: Record<string, string> = {};
    for (const field of connector.fields) {
      if (!field.secret) values[field.key] = String(connector.config?.[field.key] ?? '');
    }
    setFormValues(values);
    setFormError('');
  };

  const save = async () => {
    if (!modal) return;
    setFormBusy(true);
    setFormError('');
    try {
      if (!formName.trim()) throw new Error('Connection name is required.');
      const meta = catalog[modal.kind];
      if (modal.mode === 'add') {
        const payload: Record<string, any> = { name: formName.trim(), kind: modal.kind, config: {} };
        for (const field of meta.fields) {
          const value = (formValues[field.key] || '').trim();
          const defaultVal = field.key === 'engine' && modal.kind === 'game_engine' ? 'auto' : field.key === 'verify_ssl' ? 'true' : field.key === 'port' && modal.kind === 'cpanel' ? '2083' : field.key === 'port' && modal.kind === 'ssh' ? '22' : '';
          const finalValue = value || defaultVal;
          if (!finalValue) {
            if (field.required) throw new Error(`${field.label} is required.`);
            continue;
          }
          payload.config[field.key] = finalValue;
        }
        const created = await post<Connector>('/api/connectors', payload);
        setModal(null);
        notify(`${created.name} saved. Credentials stay in Windows Credential Manager.`, 'ok');
        await load();
        setExpandedId(created.id);
      } else if (modal.connector) {
        const payload: Record<string, any> = { name: formName.trim(), config: {} };
        for (const field of meta.fields) {
          const value = (formValues[field.key] || '').trim();
          if (value || !field.secret) payload.config[field.key] = value;
        }
        await patch<Connector>(`/api/connectors/${modal.connector.id}`, payload);
        setModal(null);
        notify(`Connection updated: ${formName.trim()}`, 'ok');
        await load();
      }
    } catch (err) {
      setFormError(formatError(err));
    } finally {
      setFormBusy(false);
    }
  };

  const test = async (connector: Connector) => {
    setTestingId(connector.id);
    try {
      const result = await post<{ integration: Connector; result: any }>(`/api/connectors/${connector.id}/test`, {});
      if (result.result?.ok) notify(`${connector.name}: connection OK`, 'ok');
      else notify(`${connector.name}: ${result.result?.error || result.result?.detail || 'connection failed'}`, 'error');
      await load();
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setTestingId('');
    }
  };

  const remove = async () => {
    if (!deleting) return;
    setDeleteBusy(true);
    try {
      await del(`/api/connectors/${deleting.id}`);
      notify(`Connection removed: ${deleting.name}`, 'ok');
      setDeleting(null);
      await load();
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setDeleteBusy(false);
    }
  };

  const draftFor = (connector: Connector) => actionDrafts[connector.id] || { action: defaultAction(catalog[connector.kind] || { actions: connector.actions } as any), params: sampleParams(connector.kind, defaultAction(catalog[connector.kind] || { actions: connector.actions } as any)), busy: false, result: null };

  const setDraft = (connector: Connector, patchValue: Partial<{ action: string; params: string; busy: boolean; result: any }>) => {
    setActionDrafts((current) => ({ ...current, [connector.id]: { ...draftFor(connector), ...(current[connector.id] || {}), ...patchValue } }));
  };

  const runAction = async (connector: Connector) => {
    const draft = draftFor(connector);
    let params: any = {};
    try {
      params = draft.params.trim() ? JSON.parse(draft.params) : {};
    } catch {
      notify('Params must be valid JSON.', 'error');
      return;
    }
    setDraft(connector, { busy: true, result: null });
    try {
      const result = await post<any>(`/api/connectors/${connector.id}/action`, { action: draft.action, params });
      setDraft(connector, { busy: false, result });
      notify(`${connector.name} · ${draft.action}: ${result.ok ? 'done' : 'failed'}`, result.ok ? 'ok' : 'error');
    } catch (err) {
      setDraft(connector, { busy: false, result: { ok: false, error: formatError(err) } });
      notify(formatError(err), 'error');
    }
  };

  const activeKind = modal?.kind ? catalog[modal.kind] : null;

  return (
    <div className="page nf-connectors-page">
      <PageHeader
        title="Integrations & Coworker Tools"
        description="Connect Telegram, Discord, LinkedIn, Instagram, cPanel hosting, SSH servers and Unity / Unreal / Godot projects. Credentials are stored only in the OS vault and every action is audited. Karen can use connected tools directly from chat."
        actions={<Button onClick={() => void load()}><RefreshCw size={14} /> Refresh</Button>}
      />
      <ErrorNotice message={error} onDismiss={() => setError('')} />

      <section className="nf-connector-section">
        <div className="nf-section-head"><h2>Connected</h2><Badge tone="neutral">{integrations.length}</Badge></div>
        {loading && <div className="ws-loading">Loading connections…</div>}
        {!loading && integrations.length === 0 && (
          <EmptyState icon={<PlugZap size={22} />} title="No integrations connected yet" description="Pick a service below. You only enter credentials once; Studio keeps them in Windows Credential Manager and never returns them over its API." />
        )}
        <div className="nf-connector-list">
          {integrations.map((connector) => {
            const draft = draftFor(connector);
            const expanded = expandedId === connector.id;
            return (
              <article className={`nf-connector-card ${expanded ? 'expanded' : ''}`} key={connector.id} data-connector-kind={connector.kind}>
                <div className="nf-connector-head">
                  <span className={`nf-connector-badge kind-${connector.kind}`}>{KIND_ICONS[connector.kind] || 'API'}</span>
                  <div className="grow">
                    <div className="row-wrap"><h3>{connector.name}</h3><Badge tone="outline">{connector.label}</Badge><StatusBadge status={connector.status} />{connector.configured && <Badge tone="ok"><CheckCircle2 size={11} /> configured</Badge>}</div>
                    <p>{connector.description}</p>
                  </div>
                  <div className="nf-connector-actions">
                    <Button size="sm" variant="primary" loading={testingId === connector.id} onClick={() => void test(connector)}><PlugZap size={13} /> Test</Button>
                    <Button size="sm" onClick={() => setExpandedId(expanded ? '' : connector.id)} aria-expanded={expanded}>{expanded ? <ChevronUp size={13} /> : <ChevronDown size={13} />} Actions</Button>
                    <Button size="sm" variant="ghost" onClick={() => openEdit(connector)}>Edit</Button>
                    <Button size="sm" variant="danger" onClick={() => setDeleting(connector)} aria-label={`Delete ${connector.name}`}><Trash2 size={13} /></Button>
                  </div>
                </div>
                {expanded && (
                  <div className="nf-connector-runner">
                    <div className="form-row">
                      <Field label="Action">
                        <select className="select" value={draft.action} onChange={(event) => { const action = event.target.value; setDraft(connector, { action, params: sampleParams(connector.kind, action), result: null }); }}>
                          {connector.actions.map((action) => <option key={action} value={action}>{action}</option>)}
                        </select>
                      </Field>
                      <Field label="Parameters (JSON)" hint="Only non-secret parameters are entered here. Tokens and passwords stay in the OS vault.">
                        <textarea className="input mono" rows={4} value={draft.params} onChange={(event) => setDraft(connector, { params: event.target.value })} aria-label="Action parameters JSON" />
                      </Field>
                    </div>
                    <div className="row-wrap">
                      <Button size="sm" variant="accent" loading={draft.busy} onClick={() => void runAction(connector)}><Send size={13} /> Run {draft.action}</Button>
                      {connector.kind === 'game_engine' && <span className="text-xs text-muted">Unity / Unreal / Godot projects are edited in place; CLI agents can also work in the same project folder.</span>}
                    </div>
                    {draft.result && <pre className="code-block nf-connector-result">{JSON.stringify(draft.result, null, 2).slice(0, 8000)}</pre>}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      </section>

      <section className="nf-connector-section">
        <div className="nf-section-head"><h2>Add a connection</h2><span className="text-xs text-muted">Secrets go directly to Windows Credential Manager</span></div>
        <div className="nf-connector-kinds">
          {Object.entries(catalog).map(([kind, meta]) => (
            <div className="nf-connector-kind" key={kind}>
              <span className={`nf-connector-badge kind-${kind}`}>{KIND_ICONS[kind] || 'API'}</span>
              <div className="grow">
                <strong>{meta.label}</strong>
                <p>{meta.description}</p>
                <div className="row-wrap">{meta.actions.map((action) => <Badge key={action} tone="neutral">{action}</Badge>)}</div>
              </div>
              <Button size="sm" variant={connectedKinds.has(kind) ? 'default' : 'accent'} onClick={() => openAdd(kind)}><Plus size={13} /> {connectedKinds.has(kind) ? 'Add another' : 'Connect'}</Button>
            </div>
          ))}
        </div>
      </section>

      <Modal
        open={Boolean(modal)}
        onClose={() => !formBusy && setModal(null)}
        title={modal?.mode === 'edit' ? `Edit ${modal.connector?.name || ''}` : `Connect ${activeKind?.label || modal?.kind || ''}`}
        footer={
          <>
            <Button onClick={() => setModal(null)} disabled={formBusy}>Cancel</Button>
            <Button variant="accent" onClick={() => void save()} loading={formBusy}>{modal?.mode === 'edit' ? 'Save changes' : 'Save connection'}</Button>
          </>
        }
      >
        <ErrorNotice message={formError} onDismiss={() => setFormError('')} />
        <Field label="Connection name"><input className="input" value={formName} onChange={(event) => setFormName(event.target.value)} autoFocus /></Field>
        {(activeKind?.fields || []).map((field) => (
          <Field key={field.key} label={`${field.label}${field.required ? ' *' : ''}`} hint={field.secret ? (modal?.mode === 'edit' ? 'Stored in the OS vault. Leave blank to keep the existing value.' : 'Stored in Windows Credential Manager; never written to SQLite or logs.') : undefined}>
            <input
              className="input"
              type={field.secret ? 'password' : 'text'}
              autoComplete="off"
              value={formValues[field.key] || ''}
              placeholder={field.placeholder || ''}
              onChange={(event) => setFormValues((current) => ({ ...current, [field.key]: event.target.value }))}
            />
          </Field>
        ))}
        {modal?.kind === 'ssh' && <p className="card-sub">Use a password stored in the vault or a local private key path. Passwords are never persisted in Studio's SQLite database.</p>}
        {modal?.kind === 'game_engine' && <p className="card-sub">Point Studio at a Unity, Unreal or Godot project folder. Studio detects the engine, reads project metadata, and lets agents inspect or edit scripts and assets.</p>}
      </Modal>

      <Modal
        open={Boolean(deleting)}
        onClose={() => !deleteBusy && setDeleting(null)}
        title={`Remove ${deleting?.name || ''}?`}
        footer={
          <>
            <Button onClick={() => setDeleting(null)} disabled={deleteBusy}>Cancel</Button>
            <Button variant="danger" loading={deleteBusy} onClick={() => void remove()}>Remove connection</Button>
          </>
        }
      >
        <p>This removes the saved connection and deletes its secrets from Windows Credential Manager. Existing chat history and audit records are kept.</p>
      </Modal>
    </div>
  );
}

export default ConnectorsPage;
