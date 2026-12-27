import { useEffect, useMemo, useState } from 'react';
import { Bot, Cable, CheckCircle2, Crown, KeyRound, Pencil, PlugZap, Plus, RefreshCw, Server, ShieldCheck, Trash2, Zap } from 'lucide-react';
import { del, formatError, get, patch, post } from '../lib/api';
import type { KarenInfo, Provider } from '../lib/types';
import { useStudio } from '../state/StudioContext';
import { LanguageSwitcher, useI18n } from '../lib/i18n';
import { Badge, Button, CapabilityPill, CopyButton, ErrorNotice, Field, Modal, PageHeader, StatusBadge } from '../components/ui';
import { UsageOverviewCard } from '../components/UsageWidget';

const KIND_LABELS: Record<string, string> = {
  neuroforge: 'NeuroForge Engine · always on',
  'openai-compatible': 'OpenAI-compatible API',
  'ollama-local': 'Ollama / Local API',
  opencode: 'OpenCode CLI',
  'claude-code': 'Claude Code CLI',
  codex: 'Codex CLI',
};

type Preset = { id: string; name: string; kind: string; base_url: string; hint: string; key: boolean; models?: string[] };

const ZAI_MODELS = ['glm-5.4', 'glm-5.3-flash', 'glm-5.3', 'glm-5.2', 'glm-4.7', 'glm-4.6'];

const PRESETS: Preset[] = [
  { id: 'opencode', name: 'OpenCode CLI', kind: 'opencode', base_url: '', key: false, hint: 'Auto-detects the installed CLI, discovers its models and composes the correct invocation.' },
  { id: 'deepseek', name: 'DeepSeek API', kind: 'openai-compatible', base_url: 'https://api.deepseek.com/v1', key: true, hint: 'DeepSeek models (deepseek-chat, deepseek-reasoner) with automatic /models discovery.' },
  { id: 'zai', name: 'Z.AI (GLM API)', kind: 'openai-compatible', base_url: 'https://api.z.ai/api/paas/v4', key: true, models: ZAI_MODELS, hint: 'Official Z.AI GLM models (pay-as-you-go API key from z.ai). Models are discovered automatically or kept from the preset list.' },
  { id: 'zai-coding', name: 'Z.AI GLM Coding Plan', kind: 'openai-compatible', base_url: 'https://api.z.ai/api/coding/paas/v4', key: true, models: ZAI_MODELS, hint: 'Dedicated endpoint for GLM Coding Plan subscriptions. Coding Plan keys are separate from standard API keys.' },
  { id: 'opencode-go', name: 'OpenCode Console (Go)', kind: 'openai-compatible', base_url: 'https://opencode.ai/inference/go/openai/v1', key: true, hint: 'OpenCode Go subscription through the OpenAI-compatible gateway. A stable session header is added automatically.' },
  { id: 'opencode-console', name: 'OpenCode Console (pay-as-you-go)', kind: 'openai-compatible', base_url: 'https://opencode.ai/inference/openai/v1', key: true, hint: 'OpenCode Console API key with automatic model listing.' },
  { id: 'openai', name: 'OpenAI API', kind: 'openai-compatible', base_url: 'https://api.openai.com/v1', key: true, hint: 'Any OpenAI chat model; model list is fetched automatically.' },
  { id: 'ollama', name: 'Ollama (local)', kind: 'ollama-local', base_url: 'http://127.0.0.1:11434/v1', key: false, hint: 'Discovers locally installed Ollama models; no API key needed.' },
  { id: 'claude-code', name: 'Claude Code CLI', kind: 'claude-code', base_url: '', key: false, hint: 'Detected from PATH. Model list is not exposed by this CLI; choose a model label when creating an agent.' },
  { id: 'codex', name: 'Codex CLI', kind: 'codex', base_url: '', key: false, hint: 'Detected from PATH. Model list is not exposed by this CLI; choose a model label when creating an agent.' },
  { id: 'custom', name: 'Custom provider (OpenAI-compatible)', kind: 'openai-compatible', base_url: '', key: true, models: [], hint: 'Any OpenAI-compatible endpoint: set base URL, optional API key and model IDs. If /models is missing, Studio verifies a tiny chat call instead.' },
];

function parseModelIds(value: string): string[] {
  const ids: string[] = [];
  for (const part of String(value || '').split(/[\n,;]+/)) {
    const text = part.trim().slice(0, 200);
    if (text && !ids.includes(text)) ids.push(text);
  }
  return ids.slice(0, 300);
}

function providerIcon(kind: string) {
  if (kind === 'neuroforge') return <Zap size={16} />;
  if (kind === 'openai-compatible' || kind === 'ollama-local') return <Server size={16} />;
  return <Cable size={16} />;
}

export function AIHubPage() {
  const { providers, refreshProviders, agents, refreshAgents, notify, setPage } = useStudio();
  const { t } = useI18n();
  const [integr, setIntegr] = useState<any>(null);
  const [integTab, setIntegTab] = useState<'opencode' | 'claude-code' | 'codex'>('opencode');
  const [testingId, setTestingId] = useState('');
  const [connectOpen, setConnectOpen] = useState(false);
  const [connectForm, setConnectForm] = useState({ preset: 'deepseek', name: 'DeepSeek API', base_url: 'https://api.deepseek.com/v1', api_key: '', models: '', use_for_self: false });
  const [connectBusy, setConnectBusy] = useState(false);
  const [connectError, setConnectError] = useState('');
  const [connectResult, setConnectResult] = useState<any>(null);
  const [editProvider, setEditProvider] = useState<Provider | null>(null);
  const [editForm, setEditForm] = useState({ name: '', base_url: '', model: '', modelsText: '', visibility: 'unavailable' });
  const [editBusy, setEditBusy] = useState(false);
  const [editError, setEditError] = useState('');
  const [keyModal, setKeyModal] = useState<Provider | null>(null);
  const [apiKey, setApiKey] = useState('');
  const [keyBusy, setKeyBusy] = useState(false);
  const [agentModal, setAgentModal] = useState<Provider | null>(null);
  const [agentForm, setAgentForm] = useState({ name: '', role: 'Engineer', model: '' });
  const [agentBusy, setAgentBusy] = useState(false);
  const [agentError, setAgentError] = useState('');
  const [karenModal, setKarenModal] = useState<Provider | null>(null);
  const [karenModel, setKarenModel] = useState('');
  const [karenBusy, setKarenBusy] = useState(false);
  const [karenInfo, setKarenInfo] = useState<KarenInfo | null>(null);
  const [expandedModels, setExpandedModels] = useState<Record<string, boolean>>({});

  const refreshKaren = () => get<KarenInfo>('/api/karen').then(setKarenInfo).catch(() => undefined);
  useEffect(() => {
    get('/api/integrations').then(setIntegr).catch(() => undefined);
    void refreshKaren();
  }, []);

  const activeKaren = useMemo(() => karenInfo?.agent || agents.find((agent) => agent.id === 'agt_karen') || null, [karenInfo, agents]);
  const activePreset = PRESETS.find((preset) => preset.id === connectForm.preset) || PRESETS[0];
  const integrationSnippet = integr ? JSON.stringify(integr.clients?.[integTab] || {}, null, 2) : '';

  const openConnect = () => {
    setConnectError('');
    setConnectResult(null);
    setConnectForm({ preset: 'deepseek', name: 'DeepSeek API', base_url: 'https://api.deepseek.com/v1', api_key: '', models: '', use_for_self: false });
    setConnectOpen(true);
  };

  const choosePreset = (presetId: string) => {
    const preset = PRESETS.find((item) => item.id === presetId) || PRESETS[0];
    setConnectForm((current) => ({ ...current, preset: preset.id, name: preset.name, base_url: preset.base_url, models: (preset.models || []).join(', ') }));
    setConnectError('');
    setConnectResult(null);
  };

  const connectProvider = async () => {
    setConnectBusy(true);
    setConnectError('');
    setConnectResult(null);
    try {
      if (!connectForm.name.trim()) throw new Error('Provider name is required.');
      if (activePreset.kind === 'openai-compatible' && !connectForm.base_url.trim()) throw new Error('Base URL is required for an OpenAI-compatible provider.');
      const manualModels = activePreset.kind === 'openai-compatible' || activePreset.kind === 'ollama-local' ? parseModelIds(connectForm.models) : [];
      const config: Record<string, any> = {};
      if (activePreset.id === 'custom' && !connectForm.api_key.trim()) config.key_optional = true;
      if (manualModels.length) config.default_model = manualModels[0];
      const response = await post<any>('/api/providers/connect', {
        name: connectForm.name.trim(),
        kind: activePreset.kind,
        base_url: activePreset.kind === 'openai-compatible' || activePreset.kind === 'ollama-local' ? connectForm.base_url.trim() : '',
        api_key: connectForm.api_key.trim() || undefined,
        models: manualModels,
        model: manualModels[0] || undefined,
        config,
        use_for_self: connectForm.use_for_self,
      });
      setConnectResult(response);
      await Promise.all([refreshProviders(), refreshAgents(), refreshKaren()]);
      const result = response.result || {};
      if (result.ok) {
        notify(`${response.provider.name}: connected · ${(response.models || []).length} model(s) discovered`, 'ok');
        setConnectOpen(false);
      } else {
        notify(`${response.provider.name} saved, but the connection test failed: ${result.error || result.detail || 'unknown error'}`, 'error');
      }
    } catch (err) {
      setConnectError(formatError(err));
    } finally {
      setConnectBusy(false);
    }
  };

  const testProvider = async (provider: Provider) => {
    setTestingId(provider.id);
    try {
      const response = await post<any>(`/api/providers/${provider.id}/test`, {});
      const result = response.result || {};
      if (result.ok) {
        notify(`${provider.name}: connection OK${result.models?.length ? ` · ${result.models.length} model(s) discovered` : ''}${result.version ? ` · ${result.version}` : ''}`, 'ok');
      } else {
        notify(`${provider.name}: ${result.error || result.detail || 'connection failed'}`, 'error');
      }
      await refreshProviders();
      void refreshKaren();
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
      notify(`Key stored in Windows Credential Manager for ${keyModal.name}. It is never written to SQLite or returned by the API.`, 'ok');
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
      await Promise.all([refreshProviders(), refreshKaren()]);
      notify(`Stored key removed for ${provider.name}.`, 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  const deleteProvider = async (provider: Provider) => {
    try {
      await del(`/api/providers/${provider.id}`);
      await Promise.all([refreshProviders(), refreshKaren()]);
      notify(`Provider removed: ${provider.name}`, 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  const openEdit = (provider: Provider) => {
    setEditError('');
    setEditProvider(provider);
    setEditForm({
      name: provider.name,
      base_url: provider.base_url || '',
      model: String(provider.config?.default_model || provider.models?.[0] || ''),
      modelsText: (provider.models || []).join(', '),
      visibility: String(provider.config?.subagent_visibility || 'unavailable'),
    });
  };

  const saveEdit = async () => {
    if (!editProvider) return;
    setEditBusy(true);
    setEditError('');
    try {
      const isHttp = editProvider.kind === 'openai-compatible' || editProvider.kind === 'ollama-local';
      const config: Record<string, any> = { default_model: editForm.model.trim(), subagent_visibility: editForm.visibility };
      if (!isHttp) {
        config.auto_command = true;
        config.executable = String(editProvider.config?.executable || '');
      }
      const payload: Record<string, any> = { name: editForm.name.trim(), base_url: isHttp ? editForm.base_url.trim() : '', config };
      if (isHttp) payload.models = parseModelIds(editForm.modelsText);
      await patch<Provider>(`/api/providers/${editProvider.id}`, payload);
      await Promise.all([refreshProviders(), refreshKaren()]);
      setEditProvider(null);
      notify(`Provider updated: ${editForm.name.trim()}`, 'ok');
    } catch (err) {
      setEditError(formatError(err));
    } finally {
      setEditBusy(false);
    }
  };

  const openAgentModal = (provider: Provider) => {
    setAgentError('');
    const suggested = String(provider.config?.default_model || provider.models?.[0] || (provider.kind === 'neuroforge' ? 'neuroforge-2.0.0-beta.1' : ''));
    setAgentForm({ name: '', role: 'Engineer', model: suggested });
    setAgentModal(provider);
  };

  const saveAgent = async () => {
    if (!agentModal) return;
    setAgentBusy(true);
    setAgentError('');
    try {
      if (!agentForm.name.trim()) throw new Error('Agent name is required.');
      if ((agentModal.kind === 'openai-compatible' || agentModal.kind === 'ollama-local') && !agentForm.model.trim()) {
        throw new Error('Choose a model for this agent. Test the provider first to discover its models.');
      }
      await post('/api/agents', {
        name: agentForm.name.trim(),
        provider_id: agentModal.id,
        engine: agentModal.kind,
        model: agentForm.model.trim(),
        role: agentForm.role,
        subagent_visibility: 'unavailable',
        config: {},
      });
      await Promise.all([refreshAgents(), refreshProviders()]);
      setAgentModal(null);
      notify(`Agent added: ${agentForm.name.trim()}. NeuroForge runs automatically for every task.`, 'ok');
    } catch (err) {
      setAgentError(formatError(err));
    } finally {
      setAgentBusy(false);
    }
  };

  const openKarenModal = (provider: Provider) => {
    const models = provider.models || [];
    setKarenModel(String(provider.config?.default_model || models[0] || ''));
    setKarenModal(provider);
  };

  const bindKaren = async () => {
    if (!karenModal || !karenModel.trim()) return;
    setKarenBusy(true);
    try {
      await post(`/api/providers/${karenModal.id}/set-karen`, { model: karenModel.trim() });
      await Promise.all([refreshAgents(), refreshProviders(), refreshKaren()]);
      setKarenModal(null);
      notify(`Karen's model is now ${karenModel} via ${karenModal.name}.`, 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setKarenBusy(false);
    }
  };

  return (
    <div className="page nf-hub-page">
      <PageHeader
        title="Universal AI Hub"
        description="Connect model backends and code CLIs. NeuroForge is always on for every agent, room and workflow; external providers only supply the model brain. Studio discovers models automatically and never asks you to write an execution command."
        actions={
          <>
            <Button onClick={() => { void refreshProviders(); get('/api/integrations').then(setIntegr).catch(() => undefined); void refreshKaren(); }}><RefreshCw size={14} /> Refresh</Button>
            <Button variant="primary" id="connect-provider-btn" onClick={openConnect}><Plus size={14} /> Connect provider</Button>
          </>
        }
      />

      <div className="card nf-lang-card" data-testid="settings-language">
        <div className="row-wrap" style={{ alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
          <div className="grow">
            <strong>{t('language')}</strong>
            <div className="text-xs text-muted">{t('language_hint')}</div>
          </div>
          <LanguageSwitcher />
        </div>
      </div>

      <UsageOverviewCard />

      <div className="nf-mandatory-banner">
        <div className="nf-mandatory-icon"><ShieldCheck size={20} /></div>
        <div className="grow">
          <strong>NeuroForge is built in and always on — not an optional agent</strong>
          <p>Every reply, workflow and model call is wrapped with real NeuroForge advisory analysis. Providers below are model backends, not separate agents. Karen's brain is currently <b>{karenInfo?.brain.ready ? `${karenInfo.brain.provider_name} · ${karenInfo.brain.model}` : 'not connected'}</b>.</p>
        </div>
        <Button size="sm" onClick={() => setPage('karen')}><Crown size={13} /> Open Karen</Button>
      </div>

      <div className="grid-2">
        {providers.map((provider) => {
          const caps = provider.capabilities || {};
          const isHttp = provider.kind === 'openai-compatible' || provider.kind === 'ollama-local';
          const isBase = provider.kind === 'neuroforge';
          const models = provider.models || [];
          const showAll = Boolean(expandedModels[provider.id]);
          const isKarenBrain = activeKaren?.brain_provider_id === provider.id;
          const catalogCount = Object.keys(provider.config?.model_catalog || {}).length;
          return (
            <div className={`card provider-card ${isBase ? 'nf-base-card' : ''} ${isKarenBrain ? 'nf-brain-card' : ''}`} key={provider.id} data-provider-id={provider.id} data-provider-kind={provider.kind}>
              <div className="row-between" style={{ alignItems: 'flex-start' }}>
                <div className="row" style={{ alignItems: 'flex-start' }}>
                  <div className={`agent-avatar ${isBase ? 'tone-karen' : ''}`}>{providerIcon(provider.kind)}</div>
                  <div>
                    <h2 className="card-title">{provider.name}</h2>
                    <div className="card-sub">{KIND_LABELS[provider.kind] || provider.kind} · {isBase ? 'mandatory engineering layer' : 'model backend'}</div>
                  </div>
                </div>
                <div className="row-wrap" style={{ justifyContent: 'flex-end' }}>
                  {isKarenBrain && <Badge tone="accent"><Crown size={11} /> Karen's brain</Badge>}
                  {!isBase && <StatusBadge status={provider.status} />}
                  {provider.has_key && <Badge tone="ok"><KeyRound size={11} /> key in vault</Badge>}
                </div>
              </div>

              {isBase ? (
                <p className="nf-provider-note"><ShieldCheck size={13} /> Bundled NeuroForge engine. It cannot be disabled, deleted or replaced, and every external model call receives its advisory context automatically.</p>
              ) : (
                <>
                  {provider.base_url && <div className="mono text-xs break text-muted">{provider.base_url}</div>}
                  <p className="nf-provider-note">
                    {provider.kind === 'opencode' && <><CheckCircle2 size={13} /> Auto-detected CLI: <span className="mono">{String(provider.config?.executable || 'opencode')}</span>. Invocation and session reuse are generated automatically.</>}
                    {provider.kind === 'claude-code' && <><Cable size={13} /> Auto-detected from PATH. Studio composes the non-interactive invocation for you.</>}
                    {provider.kind === 'codex' && <><Cable size={13} /> Auto-detected from PATH. Studio composes the non-interactive invocation for you.</>}
                    {(provider.kind === 'openai-compatible' || provider.kind === 'ollama-local') && <><Zap size={13} /> Models discovered from <span className="mono">/models</span>; each agent calls the right chat endpoint with the selected model id automatically.</>}
                  </p>
                  <div className="cap-row">
                    <CapabilityPill label="chat" enabled={Boolean(caps.chat)} />
                    <CapabilityPill label="tools" enabled={Boolean(caps.tools)} />
                    <CapabilityPill label="local" enabled={Boolean(caps.local)} />
                    <Badge tone="outline">auto invocation</Badge>
                    <Badge tone="neutral">{models.length} model{models.length === 1 ? '' : 's'}</Badge>
                    {catalogCount > 0 && <Badge tone="outline">{catalogCount} with metadata</Badge>}
                  </div>
                  {models.length > 0 ? (
                    <div className="row-wrap nf-model-chips">
                      {(showAll ? models : models.slice(0, 6)).map((model) => <Badge key={model} tone={model === provider.config?.default_model ? 'accent' : 'neutral'}>{model}</Badge>)}
                      {models.length > 6 && <button type="button" className="nf-mini-link" onClick={() => setExpandedModels((current) => ({ ...current, [provider.id]: !showAll }))}>{showAll ? 'Show fewer' : `+${models.length - 6} more`}</button>}
                    </div>
                  ) : (
                    <div className="nf-provider-note muted">No models discovered yet. Click “Test connection” to detect and list them.</div>
                  )}
                </>
              )}

              <div className="row-wrap" style={{ marginTop: 'auto', paddingTop: 4 }}>
                <Button size="sm" variant={isBase ? 'default' : 'primary'} onClick={() => void testProvider(provider)} loading={testingId === provider.id}>
                  <Zap size={13} /> Test connection
                </Button>
                {!isBase && (
                  <>
                    <Button size="sm" onClick={() => { setApiKey(''); setKeyModal(provider); }}>
                      <KeyRound size={13} /> {provider.has_key ? 'Replace key' : 'Set API key'}
                    </Button>
                    {provider.has_key && <Button size="sm" variant="ghost" onClick={() => void removeKey(provider)}>Remove key</Button>}
                    <Button size="sm" onClick={() => openKarenModal(provider)} title="Use a model from this provider as Karen's brain"><Crown size={13} /> Use for Karen</Button>
                    <Button size="sm" onClick={() => openAgentModal(provider)}><Bot size={13} /> Create assisted agent</Button>
                    <Button size="sm" variant="ghost" onClick={() => openEdit(provider)} aria-label={`Edit ${provider.name}`}><Pencil size={13} /></Button>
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
            <button type="button" key={tab} role="tab" aria-selected={integTab === tab} className={`tab ${integTab === tab ? 'active' : ''}`} onClick={() => setIntegTab(tab)}>
              {tab === 'opencode' ? 'OpenCode' : tab === 'claude-code' ? 'Claude Code' : 'Codex'}
            </button>
          ))}
        </div>
        <div className="row-between" style={{ marginBottom: 8 }}>
          <span className="text-xs text-muted">Replace <code className="mono">&lt;PROJECT_PATH&gt;</code> with the target project folder.</span>
          {integr && <CopyButton text={integrationSnippet} label="Copy JSON config" />}
        </div>
        <pre className="code-block">{integrationSnippet || 'Loading integration configuration...'}</pre>
        {integr && (
          <div className="row-wrap" style={{ marginTop: 9 }}>
            <span className="text-xs text-muted">MCP tools exposed:</span>
            {integr.tools.map((tool: string) => <Badge key={tool} tone="neutral">{tool}</Badge>)}
          </div>
        )}
      </div>

      {/* Connect provider */}
      <Modal
        open={connectOpen}
        onClose={() => !connectBusy && setConnectOpen(false)}
        title="Connect a model provider"
        wide
        footer={
          <>
            <Button onClick={() => setConnectOpen(false)} disabled={connectBusy}>Cancel</Button>
            <Button variant="accent" id="connect-provider-submit" onClick={() => void connectProvider()} loading={connectBusy}><PlugZap size={14} /> Connect &amp; discover models</Button>
          </>
        }
      >
        <ErrorNotice message={connectError} onDismiss={() => setConnectError('')} />
        <div className="nf-preset-grid" role="radiogroup" aria-label="Provider presets">
          {PRESETS.map((preset) => (
            <button type="button" key={preset.id} className={`nf-preset ${connectForm.preset === preset.id ? 'active' : ''}`} role="radio" aria-checked={connectForm.preset === preset.id} onClick={() => choosePreset(preset.id)}>
              <strong>{preset.name}</strong>
              <small>{preset.hint}</small>
            </button>
          ))}
        </div>
        <div className="form-row">
          <Field label="Display name"><input className="input" id="connect-provider-name" value={connectForm.name} onChange={(event) => setConnectForm({ ...connectForm, name: event.target.value })} autoFocus /></Field>
          {activePreset.kind === 'openai-compatible' || activePreset.kind === 'ollama-local' ? (
            <Field label="Base URL" hint="Studio calls GET /models, then POST /chat/completions automatically.">
              <input className="input mono" id="connect-provider-base-url" value={connectForm.base_url} onChange={(event) => setConnectForm({ ...connectForm, base_url: event.target.value })} placeholder="https://api.example.com/v1" />
            </Field>
          ) : (
            <Field label="CLI kind"><input className="input" value={activePreset.kind} readOnly aria-label="CLI kind" /></Field>
          )}
        </div>
        {activePreset.key && (
          <Field label={activePreset.id === 'custom' ? 'API key (optional for keyless endpoints; stored only in Windows Credential Manager)' : 'API key (stored only in Windows Credential Manager)'} hint="Paste the key once. It is never written to SQLite or logs and never returned by the API.">
            <input className="input" id="connect-provider-key" type="password" autoComplete="off" value={connectForm.api_key} onChange={(event) => setConnectForm({ ...connectForm, api_key: event.target.value })} placeholder="Paste provider API key" />
          </Field>
        )}
        {(activePreset.kind === 'openai-compatible' || activePreset.kind === 'ollama-local') && (activePreset.id === 'custom' || (activePreset.models?.length || 0) > 0) && (
          <Field
            label="Model IDs"
            hint={activePreset.id === 'custom' ? 'Optional comma-separated model ids. If the endpoint has no GET /models, Studio verifies the first id with a tiny chat call.' : 'Preset model ids are used as fallback and verified automatically. Edit or add comma-separated ids if needed.'}
          >
            <input className="input mono" id="connect-provider-models" value={connectForm.models} onChange={(event) => setConnectForm({ ...connectForm, models: event.target.value })} placeholder={activePreset.id === 'custom' ? 'model-a, model-b' : 'glm-5.4, glm-5.3-flash'} />
          </Field>
        )}
        <label className="checkbox-row" style={{ marginTop: 6 }}>
          <input type="checkbox" checked={connectForm.use_for_self} onChange={(event) => setConnectForm({ ...connectForm, use_for_self: event.target.checked })} />
          Make this provider's default model Karen's brain right away
        </label>
        {connectResult && !connectResult.result?.ok && (
          <div className="banner banner-warn" style={{ marginTop: 10 }}>
            <span>Provider saved. Test result: {connectResult.result?.error || connectResult.result?.detail || 'unavailable'}. You can edit its URL/key and test again.</span>
          </div>
        )}
        {connectResult && connectResult.result?.ok && (
          <div className="banner banner-info" style={{ marginTop: 10 }}>
            <span>Connected. Discovered {connectResult.models?.length || 0} model(s): {(connectResult.models || []).slice(0, 8).join(', ')}{(connectResult.models?.length || 0) > 8 ? '…' : ''}. No execution command was needed.</span>
          </div>
        )}
        <p className="card-sub" style={{ marginTop: 8 }}>After connecting, Studio knows how to call each discovered model: HTTP providers use OpenAI chat-completions with the selected model id (plus OpenCode session headers when needed), and CLI providers get their invocation and model flag generated automatically.</p>
      </Modal>

      {/* Edit provider */}
      <Modal
        open={Boolean(editProvider)}
        onClose={() => !editBusy && setEditProvider(null)}
        title={`Edit provider · ${editProvider?.name || ''}`}
        footer={
          <>
            <Button onClick={() => setEditProvider(null)} disabled={editBusy}>Cancel</Button>
            <Button variant="accent" onClick={() => void saveEdit()} loading={editBusy}>Save changes</Button>
          </>
        }
      >
        <ErrorNotice message={editError} onDismiss={() => setEditError('')} />
        <Field label="Provider name"><input className="input" value={editForm.name} onChange={(event) => setEditForm({ ...editForm, name: event.target.value })} autoFocus /></Field>
        {(editProvider?.kind === 'openai-compatible' || editProvider?.kind === 'ollama-local') && (
          <>
            <Field label="Base URL"><input className="input mono" value={editForm.base_url} onChange={(event) => setEditForm({ ...editForm, base_url: event.target.value })} /></Field>
            <Field label="Model IDs" hint="Comma-separated models used in model pickers when discovery is unavailable or overridden.">
              <input className="input mono" value={editForm.modelsText} onChange={(event) => setEditForm({ ...editForm, modelsText: event.target.value })} placeholder="glm-5.4, glm-5.3-flash" />
            </Field>
          </>
        )}
        <div className="form-row">
          <Field label="Default model" hint="Used by Karen and as the suggested model for new agents. The invocation is generated automatically.">
            {editProvider?.models?.length ? (
              <select className="select" value={editForm.model} onChange={(event) => setEditForm({ ...editForm, model: event.target.value })}>
                {!editProvider.models.includes(editForm.model) && editForm.model && <option value={editForm.model}>{editForm.model}</option>}
                {editProvider.models.map((model) => <option key={model} value={model}>{model}</option>)}
              </select>
            ) : (
              <input className="input mono" value={editForm.model} onChange={(event) => setEditForm({ ...editForm, model: event.target.value })} placeholder="Model label discovered after test" />
            )}
          </Field>
          <Field label="Reported subagent visibility">
            <select className="select" value={editForm.visibility} onChange={(event) => setEditForm({ ...editForm, visibility: event.target.value })}>
              <option value="unavailable">unavailable (honest default)</option>
              <option value="partial">partial</option>
              <option value="full">full</option>
            </select>
          </Field>
        </div>
      </Modal>

      {/* Set API key */}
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
          The key is sent once over the local loopback API and stored in <strong>Windows Credential Manager (DPAPI)</strong>. It is never written to SQLite, never logged, and the API only ever reports <code className="mono">has_key: true/false</code>.
        </p>
        <Field label="API key" hint="Input is masked. Leave blank to keep an existing key.">
          <input className="input" type="password" autoComplete="off" value={apiKey} onChange={(event) => setApiKey(event.target.value)} placeholder="Paste the provider key" onKeyDown={(event) => event.key === 'Enter' && void saveKey()} autoFocus />
        </Field>
      </Modal>

      {/* Create NeuroForge-assisted agent */}
      <Modal
        open={Boolean(agentModal)}
        onClose={() => !agentBusy && setAgentModal(null)}
        title={`Create NeuroForge-assisted agent · ${agentModal?.name || ''}`}
        footer={
          <>
            <Button onClick={() => setAgentModal(null)} disabled={agentBusy}>Cancel</Button>
            <Button variant="accent" onClick={() => void saveAgent()} loading={agentBusy}>Create agent</Button>
          </>
        }
      >
        <ErrorNotice message={agentError} onDismiss={() => setAgentError('')} />
        <div className="banner banner-info" style={{ marginTop: 0 }}><ShieldCheck size={15} /><span>NeuroForge is mandatory for this agent. Its selected model only supplies reasoning; every task gets NeuroForge advisory analysis automatically.</span></div>
        <div className="form-row">
          <Field label="Agent name"><input className="input" value={agentForm.name} onChange={(event) => setAgentForm({ ...agentForm, name: event.target.value })} placeholder="My reviewer agent" autoFocus /></Field>
          <Field label="Role">
            <select className="select" value={agentForm.role} onChange={(event) => setAgentForm({ ...agentForm, role: event.target.value })}>
              {['Engineer', 'Reviewer', 'Researcher', 'Developer', 'Architect', 'Security', 'Tester'].map((role) => <option key={role}>{role}</option>)}
            </select>
          </Field>
        </div>
        <Field label="Model" hint={(agentModal?.models?.length || 0) > 0 ? `${agentModal?.models.length} automatically discovered model(s); pick the one this agent should use.` : 'No model list was reported. Enter a model label; Studio still builds the invocation automatically.'}>
          {agentModal?.models?.length ? (
            <select className="select" value={agentForm.model} onChange={(event) => setAgentForm({ ...agentForm, model: event.target.value })}>
              {!agentModal.models.includes(agentForm.model) && agentForm.model && <option value={agentForm.model}>{agentForm.model}</option>}
              {agentModal.models.map((model) => <option key={model} value={model}>{model}</option>)}
            </select>
          ) : (
            <input className="input mono" value={agentForm.model} onChange={(event) => setAgentForm({ ...agentForm, model: event.target.value })} placeholder="model-id" />
          )}
        </Field>
        <p className="card-sub">Provider status is <strong>{agentModal?.status}</strong>. {agentModal?.status !== 'available' ? 'Run “Test connection” first for reliable results.' : 'Connection was verified against the real endpoint/CLI.'}</p>
      </Modal>

      {/* Use for Karen */}
      <Modal
        open={Boolean(karenModal)}
        onClose={() => !karenBusy && setKarenModal(null)}
        title={`Karen's brain · ${karenModal?.name || ''}`}
        footer={
          <>
            <Button onClick={() => setKarenModal(null)} disabled={karenBusy}>Cancel</Button>
            <Button variant="accent" disabled={!karenModel.trim()} loading={karenBusy} onClick={() => void bindKaren()}><Crown size={14} /> Bind to Karen</Button>
          </>
        }
      >
        <p className="text-sm" style={{ marginTop: 0 }}>Karen is the Super Agent. Pick which model from <strong>{karenModal?.name}</strong> powers her free-form answers. Direct tool commands (files, projects, agents, status, permissions) always work even without a model, and every model reply still passes through NeuroForge.</p>
        <Field label="Model" hint={(karenModal?.models?.length || 0) > 0 ? 'Automatically discovered models from this provider.' : 'This provider reports no model list; type the model label.'}>
          {karenModal?.models?.length ? (
            <select className="select" value={karenModel} onChange={(event) => setKarenModel(event.target.value)}>
              {!karenModal.models.includes(karenModel) && karenModel && <option value={karenModel}>{karenModel}</option>}
              {karenModal.models.map((model) => <option key={model} value={model}>{model}</option>)}
            </select>
          ) : (
            <input className="input mono" value={karenModel} onChange={(event) => setKarenModel(event.target.value)} placeholder="model-id" autoFocus />
          )}
        </Field>
      </Modal>
    </div>
  );
}
