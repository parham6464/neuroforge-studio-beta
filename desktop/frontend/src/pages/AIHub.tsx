import { useEffect, useMemo, useState } from 'react';
import {
  Bot,
  Cable,
  CheckCircle2,
  KeyRound,
  Pencil,
  PlugZap,
  Plus,
  RefreshCw,
  Server,
  Trash2,
  Zap,
} from 'lucide-react';
import { del, formatError, get, patch, post } from '../lib/api';
import type { Provider } from '../lib/types';
import { useStudio } from '../state/StudioContext';
import { Badge, Button, CapabilityPill, CopyButton, ErrorNotice, Field, Modal, PageHeader, StatusBadge } from '../components/ui';

const KIND_LABELS: Record<string, string> = {
  neuroforge: 'NeuroForge Engine',
  'openai-compatible': 'OpenAI-compatible API',
  'ollama-local': 'Ollama / Local API',
  opencode: 'OpenCode CLI',
  'claude-code': 'Claude Code CLI',
  codex: 'Codex CLI',
};

interface ProviderFormState {
  name: string;
  kind: string;
  base_url: string;
  executable: string;
  command: string;
  subagent_visibility: string;
  audio: boolean;
  key_optional: boolean;
  transcription_model: string;
}

const EMPTY_PROVIDER_FORM: ProviderFormState = {
  name: '',
  kind: 'openai-compatible',
  base_url: 'https://api.openai.com/v1',
  executable: '',
  command: '',
  subagent_visibility: 'unavailable',
  audio: true,
  key_optional: false,
  transcription_model: 'whisper-1',
};

function providerFormFrom(provider: Provider): ProviderFormState {
  const config = provider.config || {};
  return {
    name: provider.name,
    kind: provider.kind,
    base_url: provider.base_url || '',
    executable: String(config.executable || ''),
    command: Array.isArray(config.command) ? config.command.join(' ') : String(config.command || ''),
    subagent_visibility: String(config.subagent_visibility || 'unavailable'),
    audio: Boolean(config.audio ?? config.audio_transcription ?? provider.kind === 'openai-compatible'),
    key_optional: Boolean(config.key_optional),
    transcription_model: String(config.transcription_model || 'whisper-1'),
  };
}

function buildPayload(form: ProviderFormState) {
  const config: Record<string, any> = {};
  if (form.kind === 'openai-compatible' || form.kind === 'ollama-local') {
    config.audio = form.audio;
    config.audio_transcription = form.audio;
    config.key_optional = form.key_optional || form.kind === 'ollama-local';
    config.transcription_model = form.transcription_model || 'whisper-1';
    config.subagent_visibility = form.subagent_visibility;
  } else {
    if (form.executable.trim()) config.executable = form.executable.trim();
    config.command = form.command.trim() ? form.command.trim() : [];
    config.subagent_visibility = form.subagent_visibility;
  }
  return {
    name: form.name.trim(),
    kind: form.kind,
    base_url: form.kind === 'openai-compatible' || form.kind === 'ollama-local' ? form.base_url.trim() : '',
    config,
  };
}

export function AIHubPage() {
  const { providers, refreshProviders, agents, refreshAgents, notify } = useStudio();
  const [integr, setIntegr] = useState<any>(null);
  const [integTab, setIntegTab] = useState<'opencode' | 'claude-code' | 'codex'>('opencode');
  const [testingId, setTestingId] = useState('');
  const [providerModal, setProviderModal] = useState<{ mode: 'add' | 'edit'; provider?: Provider } | null>(null);
  const [providerForm, setProviderForm] = useState<ProviderFormState>(EMPTY_PROVIDER_FORM);
  const [providerError, setProviderError] = useState('');
  const [providerBusy, setProviderBusy] = useState(false);
  const [keyModal, setKeyModal] = useState<Provider | null>(null);
  const [apiKey, setApiKey] = useState('');
  const [keyBusy, setKeyBusy] = useState(false);
  const [agentModal, setAgentModal] = useState<Provider | null>(null);
  const [agentForm, setAgentForm] = useState({ name: '', role: 'Engineer', model: '', subagent_visibility: 'unavailable', command: '' });
  const [agentBusy, setAgentBusy] = useState(false);
  const [agentError, setAgentError] = useState('');

  useEffect(() => {
    get('/api/integrations').then(setIntegr).catch(() => undefined);
  }, []);

  const agentCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const agent of agents) {
      if (agent.provider_id && !agent.parent_agent_id) counts[agent.provider_id] = (counts[agent.provider_id] || 0) + 1;
    }
    return counts;
  }, [agents]);

  const openAddProvider = () => {
    setProviderError('');
    setProviderForm(EMPTY_PROVIDER_FORM);
    setProviderModal({ mode: 'add' });
  };

  const openEditProvider = (provider: Provider) => {
    setProviderError('');
    setProviderForm(providerFormFrom(provider));
    setProviderModal({ mode: 'edit', provider });
  };

  const saveProvider = async () => {
    if (!providerModal) return;
    setProviderBusy(true);
    setProviderError('');
    try {
      const payload = buildPayload(providerForm);
      if (!payload.name) throw new Error('Provider name is required.');
      if ((payload.kind === 'openai-compatible') && !payload.base_url) throw new Error('Base URL is required for OpenAI-compatible providers.');
      if (providerModal.mode === 'add') {
        await post<Provider>('/api/providers', payload);
        notify(`Provider added: ${payload.name}`, 'ok');
      } else if (providerModal.provider) {
        await patch<Provider>(`/api/providers/${providerModal.provider.id}`, payload);
        notify(`Provider updated: ${payload.name}`, 'ok');
      }
      await refreshProviders();
      setProviderModal(null);
    } catch (err) {
      setProviderError(formatError(err));
    } finally {
      setProviderBusy(false);
    }
  };

  const testProvider = async (provider: Provider) => {
    setTestingId(provider.id);
    try {
      const response = await post(`/api/providers/${provider.id}/test`, {});
      const result = response.result || {};
      if (result.ok) {
        notify(`${provider.name}: connection OK${result.models?.length ? ` · ${result.models.length} model(s) discovered` : ''}`, 'ok');
      } else {
        notify(`${provider.name}: ${result.error || result.detail || 'connection failed'}`, 'error');
      }
      await refreshProviders();
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setTestingId('');
    }
  };

  const saveKey = async () => {
    if (!keyModal || !apiKey.trim()) return;
    setKeyBusy(true);
    try {
      await post(`/api/providers/${keyModal.id}/key`, { api_key: apiKey });
      setApiKey('');
      setKeyModal(null);
      notify(`Key stored in ${'the OS credential vault'} for ${keyModal.name}. It is never written to SQLite or returned by the API.`, 'ok');
      await refreshProviders();
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setKeyBusy(false);
    }
  };

  const removeKey = async (provider: Provider) => {
    try {
      await del(`/api/providers/${provider.id}/key`);
      await refreshProviders();
      notify(`Stored key removed for ${provider.name}.`, 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  const deleteProvider = async (provider: Provider) => {
    try {
      await del(`/api/providers/${provider.id}`);
      await refreshProviders();
      notify(`Provider removed: ${provider.name}`, 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  const openAddAgent = (provider: Provider) => {
    setAgentError('');
    const suggested =
      provider.models?.[0] ||
      (Array.isArray(provider.config?.suggested_models) ? provider.config.suggested_models[0] : '') ||
      (provider.kind === 'neuroforge' ? 'neuroforge-0.4.1' : '');
    setAgentForm({ name: '', role: 'Engineer', model: suggested || '', subagent_visibility: 'unavailable', command: '' });
    setAgentModal(provider);
  };

  const saveAgent = async () => {
    if (!agentModal) return;
    setAgentBusy(true);
    setAgentError('');
    try {
      if (!agentForm.name.trim()) throw new Error('Agent name is required.');
      if ((agentModal.kind === 'openai-compatible' || agentModal.kind === 'ollama-local') && !agentForm.model.trim()) {
        throw new Error('Model name is required for HTTP model providers.');
      }
      const config: Record<string, any> = {};
      if (agentForm.command.trim()) config.command = agentForm.command.trim();
      const created = await post('/api/agents', {
        name: agentForm.name.trim(),
        provider_id: agentModal.id,
        engine: agentModal.kind,
        model: agentForm.model.trim(),
        role: agentForm.role,
        subagent_visibility: agentForm.subagent_visibility,
        config,
      });
      await Promise.all([refreshAgents(), refreshProviders()]);
      setAgentModal(null);
      notify(`Agent added: ${created.name}. Assign it to a room from Shared chat.`, 'ok');
    } catch (err) {
      setAgentError(formatError(err));
    } finally {
      setAgentBusy(false);
    }
  };

  const integrationSnippet = integr ? JSON.stringify(integr.clients?.[integTab] || {}, null, 2) : '';

  return (
    <div className="page">
      <PageHeader
        title="Universal AI Hub"
        description="Connect local and remote models and coding-agent engines. Studio reports real availability and capabilities only: an uninstalled CLI is shown unavailable, never faked. API keys live in the OS credential vault."
        actions={
          <>
            <Button onClick={() => { void refreshProviders(); get('/api/integrations').then(setIntegr).catch(() => undefined); }}><RefreshCw size={14} /> Refresh</Button>
            <Button variant="primary" onClick={openAddProvider}><Plus size={14} /> Add provider</Button>
          </>
        }
      />

      <div className="banner banner-info">
        <PlugZap size={15} style={{ flexShrink: 0, marginTop: 1 }} />
        <span>
          Built-in <strong>NeuroForge</strong> agents run the bundled engine locally. Add an OpenAI-compatible endpoint (or local Ollama), save its key in the OS vault, test the connection, then create an agent from it. The same agents appear across rooms, tasks, workflows, benchmark and voice workflows.
        </span>
      </div>

      <div className="grid-2">
        {providers.map((provider) => {
          const caps = provider.capabilities || {};
          const isHttp = provider.kind === 'openai-compatible' || provider.kind === 'ollama-local';
          return (
            <div className="card provider-card" key={provider.id}>
              <div className="row-between" style={{ alignItems: 'flex-start' }}>
                <div className="row" style={{ alignItems: 'flex-start' }}>
                  <div className="agent-avatar">{provider.kind === 'neuroforge' ? <Zap size={16} /> : isHttp ? <Server size={16} /> : <Cable size={16} />}</div>
                  <div>
                    <h2 className="card-title">{provider.name}</h2>
                    <div className="card-sub">{KIND_LABELS[provider.kind] || provider.kind} · {agentCounts[provider.id] || 0} agent(s)</div>
                  </div>
                </div>
                <div className="row-wrap" style={{ justifyContent: 'flex-end' }}>
                  <StatusBadge status={provider.status} />
                  {provider.has_key && <Badge tone="ok"><KeyRound size={11} /> key in vault</Badge>}
                </div>
              </div>

              {provider.base_url && <div className="mono text-xs break text-muted">{provider.base_url}</div>}
              {!isHttp && provider.kind !== 'neuroforge' && (
                <div className="text-xs text-muted">
                  Executable: <span className="mono">{String(provider.config?.executable || KIND_LABELS[provider.kind] || provider.kind)}</span>
                  {' · '}
                  Command: <span className="mono">{Array.isArray(provider.config?.command) && provider.config.command.length ? provider.config.command.join(' ') : (provider.config?.command || 'not configured')}</span>
                </div>
              )}

              <div className="cap-row">
                <CapabilityPill label="chat" enabled={Boolean(caps.chat)} />
                <CapabilityPill label="tools" enabled={Boolean(caps.tools)} />
                <CapabilityPill label="audio" enabled={Boolean(caps.audio_transcription ?? caps.audio ?? (isHttp && provider.config?.audio))} />
                <CapabilityPill label="local" enabled={Boolean(caps.local)} />
                <Badge tone="outline" title="How much subagent lineage this engine reports to Studio">subagents: {String(caps.subagent_visibility || provider.config?.subagent_visibility || 'unavailable')}</Badge>
              </div>

              {provider.models.length > 0 && (
                <div className="row-wrap">
                  {provider.models.slice(0, 6).map((model) => <Badge key={model} tone="neutral">{model}</Badge>)}
                  {provider.models.length > 6 && <Badge tone="outline">+{provider.models.length - 6} more</Badge>}
                </div>
              )}

              <div className="row-wrap" style={{ marginTop: 'auto', paddingTop: 4 }}>
                <Button size="sm" variant="primary" onClick={() => void testProvider(provider)} loading={testingId === provider.id}>
                  <Zap size={13} /> Test connection
                </Button>
                {provider.kind !== 'neuroforge' && (
                  <>
                    <Button size="sm" onClick={() => { setApiKey(''); setKeyModal(provider); }}>
                      <KeyRound size={13} /> {provider.has_key ? 'Replace key' : 'Set API key'}
                    </Button>
                    {provider.has_key && <Button size="sm" variant="ghost" onClick={() => void removeKey(provider)}>Remove key</Button>}
                  </>
                )}
                <Button size="sm" onClick={() => openAddAgent(provider)}><Bot size={13} /> Add agent</Button>
                {provider.kind !== 'neuroforge' && (
                  <>
                    <Button size="sm" variant="ghost" onClick={() => openEditProvider(provider)} aria-label={`Edit ${provider.name}`}><Pencil size={13} /></Button>
                    <Button size="sm" variant="danger" onClick={() => void deleteProvider(provider)} aria-label={`Delete ${provider.name}`}><Trash2 size={13} /></Button>
                  </>
                )}
              </div>
              {provider.last_checked_at && <div className="text-xs text-muted">Last tested {new Date(provider.last_checked_at).toLocaleString()}</div>}
            </div>
          );
        })}
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <div className="section-head">
          <div>
            <h2 className="card-title">Use the same NeuroForge from OpenCode, Claude Code and Codex</h2>
            <p className="card-sub">Generate a local MCP configuration that points the client at Studio's bundled runtime. No Python install and no repository clone are needed on the target machine.</p>
          </div>
          {integr && <Badge tone="accent">{integr.tool_count} tools</Badge>}
        </div>
        <div className="tabs" role="tablist" aria-label="Client integration">
          {(['opencode', 'claude-code', 'codex'] as const).map((tab) => (
            <button key={tab} role="tab" aria-selected={integTab === tab} className={`tab ${integTab === tab ? 'active' : ''}`} onClick={() => setIntegTab(tab)}>
              {tab === 'opencode' ? 'OpenCode' : tab === 'claude-code' ? 'Claude Code' : 'Codex'}
            </button>
          ))}
        </div>
        <div className="row-between" style={{ marginBottom: 8 }}>
          <span className="text-xs text-muted">Replace <code className="mono">&lt;PROJECT_PATH&gt;</code> with the target project folder, or pass the folder on the command line.</span>
          {integr && <CopyButton text={integrationSnippet} label="Copy JSON config" />}
        </div>
        <pre className="code-block">{integrationSnippet || 'Loading integration configuration...'}</pre>
        {integr && (
          <>
            <div className="row-wrap" style={{ marginTop: 9 }}>
              <span className="text-xs text-muted">MCP tools exposed:</span>
              {integr.tools.map((tool: string) => <Badge key={tool} tone="neutral">{tool}</Badge>)}
            </div>
            <p className="card-sub" style={{ marginTop: 8 }}>{integr.note}</p>
          </>
        )}
      </div>

      <Modal
        open={Boolean(providerModal)}
        onClose={() => !providerBusy && setProviderModal(null)}
        title={providerModal?.mode === 'edit' ? `Edit provider · ${providerModal.provider?.name}` : 'Add provider'}
        footer={
          <>
            <Button onClick={() => setProviderModal(null)} disabled={providerBusy}>Cancel</Button>
            <Button variant="accent" onClick={() => void saveProvider()} loading={providerBusy}>{providerModal?.mode === 'edit' ? 'Save changes' : 'Add provider'}</Button>
          </>
        }
      >
        <ErrorNotice message={providerError} onDismiss={() => setProviderError('')} />
        <Field label="Provider name">
          <input className="input" value={providerForm.name} onChange={(event) => setProviderForm({ ...providerForm, name: event.target.value })} placeholder="My OpenAI-compatible gateway" autoFocus />
        </Field>
        <div className="form-row">
          <Field label="Provider kind" hint={providerModal?.mode === 'edit' ? 'Kind is fixed after creation.' : undefined}>
            <select className="select" value={providerForm.kind} disabled={providerModal?.mode === 'edit'} onChange={(event) => setProviderForm({ ...providerForm, kind: event.target.value })}>
              <option value="openai-compatible">OpenAI-compatible API</option>
              <option value="ollama-local">Ollama / Local API</option>
              <option value="opencode">OpenCode CLI</option>
              <option value="claude-code">Claude Code CLI</option>
              <option value="codex">Codex CLI</option>
            </select>
          </Field>
          {providerForm.kind === 'openai-compatible' || providerForm.kind === 'ollama-local' ? (
            <Field label="Base URL" hint="Must expose GET /models and POST /chat/completions.">
              <input className="input" value={providerForm.base_url} onChange={(event) => setProviderForm({ ...providerForm, base_url: event.target.value })} placeholder="https://api.example.com/v1" />
            </Field>
          ) : (
            <Field label="Executable on PATH" hint="Checked with --version; never assumed available.">
              <input className="input" value={providerForm.executable} onChange={(event) => setProviderForm({ ...providerForm, executable: event.target.value })} placeholder={providerForm.kind === 'opencode' ? 'opencode' : providerForm.kind === 'codex' ? 'codex' : 'claude'} />
            </Field>
          )}
        </div>
        {providerForm.kind === 'openai-compatible' || providerForm.kind === 'ollama-local' ? (
          <>
            <div className="form-row">
              <Field label="Transcription model (optional)" hint="Used by Voice Studio via POST /audio/transcriptions when supported.">
                <input className="input" value={providerForm.transcription_model} onChange={(event) => setProviderForm({ ...providerForm, transcription_model: event.target.value })} placeholder="whisper-1" />
              </Field>
              <Field label="Reported subagent visibility">
                <select className="select" value={providerForm.subagent_visibility} onChange={(event) => setProviderForm({ ...providerForm, subagent_visibility: event.target.value })}>
                  <option value="unavailable">unavailable (default, honest)</option>
                  <option value="partial">partial</option>
                  <option value="full">full</option>
                </select>
              </Field>
            </div>
            <label className="checkbox-row" style={{ marginBottom: 8 }}>
              <input type="checkbox" checked={providerForm.audio} onChange={(event) => setProviderForm({ ...providerForm, audio: event.target.checked })} />
              Endpoint supports audio transcription (POST /audio/transcriptions)
            </label>
            <label className="checkbox-row">
              <input type="checkbox" checked={providerForm.key_optional || providerForm.kind === 'ollama-local'} disabled={providerForm.kind === 'ollama-local'} onChange={(event) => setProviderForm({ ...providerForm, key_optional: event.target.checked })} />
              API key is optional for this endpoint (e.g. local gateway)
            </label>
          </>
        ) : (
          <>
            <Field label="Execution command (optional)" hint="Example: opencode run {prompt}. No shell is used. Leave empty to only detect the CLI; Studio will refuse to fake a session until a command is configured.">
              <input className="input mono" value={providerForm.command} onChange={(event) => setProviderForm({ ...providerForm, command: event.target.value })} placeholder="opencode run {prompt}" />
            </Field>
            <Field label="Reported subagent visibility">
              <select className="select" value={providerForm.subagent_visibility} onChange={(event) => setProviderForm({ ...providerForm, subagent_visibility: event.target.value })}>
                <option value="unavailable">unavailable (default, honest)</option>
                <option value="partial">partial</option>
                <option value="full">full</option>
              </select>
            </Field>
          </>
        )}
      </Modal>

      <Modal
        open={Boolean(keyModal)}
        onClose={() => !keyBusy && setKeyModal(null)}
        title={`Set API key · ${keyModal?.name || ''}`}
        footer={
          <>
            <Button onClick={() => setKeyModal(null)} disabled={keyBusy}>Cancel</Button>
            <Button variant="accent" onClick={() => void saveKey()} loading={keyBusy} disabled={!apiKey.trim()}><KeyRound size={14} /> Store in OS vault</Button>
          </>
        }
      >
        <p className="text-sm" style={{ marginTop: 0 }}>
          The key is sent once over the local loopback API and stored in <strong>{'Windows Credential Manager (DPAPI)'}</strong>. It is never written to SQLite, never logged, and the API only ever reports <code className="mono">has_key: true/false</code>.
        </p>
        <Field label="API key" hint="Input is masked. Leave blank to keep an existing key.">
          <input className="input" type="password" autoComplete="off" value={apiKey} onChange={(event) => setApiKey(event.target.value)} placeholder="Paste the provider key" onKeyDown={(event) => event.key === 'Enter' && void saveKey()} />
        </Field>
      </Modal>

      <Modal
        open={Boolean(agentModal)}
        onClose={() => !agentBusy && setAgentModal(null)}
        title={`Add agent · ${agentModal?.name || ''}`}
        footer={
          <>
            <Button onClick={() => setAgentModal(null)} disabled={agentBusy}>Cancel</Button>
            <Button variant="accent" onClick={() => void saveAgent()} loading={agentBusy}>Add agent</Button>
          </>
        }
      >
        <ErrorNotice message={agentError} onDismiss={() => setAgentError('')} />
        <div className="form-row">
          <Field label="Agent name">
            <input className="input" value={agentForm.name} onChange={(event) => setAgentForm({ ...agentForm, name: event.target.value })} placeholder={agentModal?.kind === 'neuroforge' ? 'NeuroForge Architect' : 'My reviewer agent'} autoFocus />
          </Field>
          <Field label="Role">
            <select className="select" value={agentForm.role} onChange={(event) => setAgentForm({ ...agentForm, role: event.target.value })}>
              {['Engineer', 'Reviewer', 'Researcher', 'Developer', 'Architect', 'Security', 'Tester'].map((role) => <option key={role}>{role}</option>)}
            </select>
          </Field>
        </div>
        <div className="form-row">
          <Field label="Model" hint={agentModal?.kind === 'neuroforge' ? 'Built-in deterministic NeuroForge engine.' : agentModal?.kind === 'opencode' || agentModal?.kind === 'claude-code' || agentModal?.kind === 'codex' ? 'Optional label for the CLI session.' : 'Required; tested provider models are suggested.'}>
            <input className="input" list="agent-models" value={agentForm.model} onChange={(event) => setAgentForm({ ...agentForm, model: event.target.value })} placeholder={agentModal?.kind === 'neuroforge' ? 'neuroforge-0.4.1' : 'model-id'} />
            <datalist id="agent-models">
              {(agentModal?.models || []).map((model) => <option key={model} value={model} />)}
              {Array.isArray(agentModal?.config?.suggested_models) && (agentModal?.config?.suggested_models as string[]).map((model) => <option key={model} value={model} />)}
            </datalist>
          </Field>
          <Field label="Subagent visibility" hint="Only set full/partial if this engine actually reports lineage. Workflows create their own visible children.">
            <select className="select" value={agentForm.subagent_visibility} onChange={(event) => setAgentForm({ ...agentForm, subagent_visibility: event.target.value })}>
              <option value="unavailable">unavailable</option>
              <option value="partial">partial</option>
              <option value="full">full</option>
            </select>
          </Field>
        </div>
        {agentModal && ['opencode', 'claude-code', 'codex'].includes(agentModal.kind) && (
          <Field label="Agent-specific command (optional)" hint="Overrides the provider command for this agent. Use {prompt} where the message should be placed.">
            <input className="input mono" value={agentForm.command} onChange={(event) => setAgentForm({ ...agentForm, command: event.target.value })} placeholder="opencode run {prompt}" />
          </Field>
        )}
        {agentModal && (
          <p className="card-sub">
            Provider status is currently <strong>{agentModal.status}</strong>. {agentModal.status !== 'available' ? 'Run “Test connection” in AI Hub before relying on this agent.' : 'Connection was verified against the real endpoint/executable.'}
          </p>
        )}
      </Modal>
    </div>
  );
}
