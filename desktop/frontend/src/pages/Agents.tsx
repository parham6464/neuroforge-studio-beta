import { useMemo, useState } from 'react';
import {
  Bot,
  Eye,
  MessageSquare,
  Pause,
  Play,
  Plus,
  Send,
  Square,
  Trash2,
} from 'lucide-react';
import { del, formatError, post } from '../lib/api';
import { formatWhen, initials } from '../lib/format';
import type { Agent } from '../lib/types';
import { useStudio } from '../state/StudioContext';
import { Badge, Button, EmptyState, ErrorNotice, Field, Modal, PageHeader, StatusBadge } from '../components/ui';

export function AgentsPage() {
  const { agents, refreshAgents, refreshProviders, providers, selectedProjectId, openRoom, notify, setPage } = useStudio();
  const [addOpen, setAddOpen] = useState(false);
  const [form, setForm] = useState({ name: '', provider_id: 'prov-openai', role: 'Engineer', model: '', subagent_visibility: 'unavailable' });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [messageFor, setMessageFor] = useState<Agent | null>(null);
  const [directText, setDirectText] = useState('');
  const [directBusy, setDirectBusy] = useState(false);
  const [actionBusy, setActionBusy] = useState('');
  const [deleteFor, setDeleteFor] = useState<Agent | null>(null);

  const rootAgents = useMemo(() => agents.filter((agent) => !agent.parent_agent_id), [agents]);
  const selectedProvider = providers.find((provider) => provider.id === form.provider_id) || providers[0];

  const openAdd = () => {
    const provider = providers.find((item) => item.id === 'prov-openai') || providers.find((item) => item.kind !== 'neuroforge') || providers[0];
    setForm({
      name: '',
      provider_id: provider?.id || '',
      role: 'Engineer',
      model: provider?.config?.default_model || provider?.models?.[0] || (Array.isArray(provider?.config?.suggested_models) ? provider?.config?.suggested_models[0] : '') || (provider?.kind === 'neuroforge' ? 'neuroforge-0.4.1' : ''),
      subagent_visibility: 'unavailable',
    });
    setError('');
    setAddOpen(true);
  };

  const createAgent = async () => {
    if (!selectedProvider) return;
    setBusy(true);
    setError('');
    try {
      if (!form.name.trim()) throw new Error('Agent name is required.');
      if ((selectedProvider.kind === 'openai-compatible' || selectedProvider.kind === 'ollama-local') && !form.model.trim()) {
        throw new Error('Model name is required for HTTP model providers.');
      }
      await post('/api/agents', {
        name: form.name.trim(),
        provider_id: selectedProvider.id,
        engine: selectedProvider.kind,
        model: form.model.trim(),
        role: form.role,
        subagent_visibility: form.subagent_visibility,
        config: {},
      });
      await refreshAgents();
      setAddOpen(false);
      notify(`Agent added: ${form.name.trim()}. NeuroForge runs automatically for every task.`, 'ok');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const action = async (agent: Agent, act: string) => {
    setActionBusy(`${agent.id}:${act}`);
    try {
      await post(`/api/agents/${agent.id}/action`, { action: act });
      await refreshAgents();
      notify(`${agent.name}: ${act}`, 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setActionBusy('');
    }
  };

  const sendDirect = async () => {
    if (!messageFor || !directText.trim()) return;
    setDirectBusy(true);
    try {
      const response = await post('/api/agents/' + messageFor.id + '/message', {
        content: directText.trim(),
        project_id: selectedProjectId || undefined,
      });
      setDirectText('');
      setMessageFor(null);
      await refreshAgents();
      notify(`Direct room ready for ${messageFor.name}.`, 'ok');
      if (response?.room?.id) openRoom(response.room.id);
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setDirectBusy(false);
    }
  };

  const deleteAgent = async () => {
    if (!deleteFor) return;
    try {
      await del(`/api/agents/${deleteFor.id}`);
      await Promise.all([refreshAgents(), refreshProviders()]);
      setDeleteFor(null);
      notify(`Agent removed: ${deleteFor.name}`, 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  return (
    <div className="page">
      <PageHeader
        title="Agent Control Center"
        description="Every agent is NeuroForge-assisted: built-in NeuroForge roles and model-backed specialists all receive mandatory advisory analysis. Karen is the Super Agent above the team. Pause, resume, direct-message, or inspect subagent lineage."
        actions={
          <>
            <Button onClick={() => setPage('karen')}><Bot size={14} /> Open Karen HUD</Button>
            <Button onClick={() => setPage('subagents')}><Eye size={14} /> Subagent Explorer</Button>
            <Button variant="primary" onClick={openAdd}><Plus size={14} /> Add agent</Button>
          </>
        }
      />
      <div className="nf-mandatory-banner compact">
        <div className="nf-mandatory-icon"><Bot size={18} /></div>
        <div className="grow"><strong>NeuroForge is the base layer for every agent, not an option</strong><p>Connected providers only supply the model brain. Karen can create agents, message any room and inspect all project files automatically.</p></div>
      </div>

      {rootAgents.length === 0 ? (
        <EmptyState icon={<Bot size={22} />} title="No agents yet" description="Add an agent from a configured provider, or restart Studio to seed the built-in NeuroForge roles." action={<Button variant="accent" onClick={openAdd}>Add agent</Button>} />
      ) : (
        <div className="grid-2">
          {rootAgents.map((agent) => {
            const builtin = Boolean(agent.config?.builtin) || agent.engine === 'neuroforge';
            const usage = agent.usage || { messages: 0, actions: 0, tokens: null };
            return (
              <div className="card agent-card" key={agent.id}>
                <div className="agent-card-head">
                  <div className="agent-avatar">{initials(agent.name)}</div>
                  <div className="grow">
                    <div className="row-wrap">
                      <h2 className="card-title">{agent.name}</h2>
                      {builtin && <Badge tone="accent">built-in</Badge>}
                      <Badge tone="outline">{agent.role}</Badge>
                    </div>
                    <div className="card-sub">
                      {agent.provider_name || agent.engine} · <span className="mono">{agent.model || 'no model'}</span>
                      {agent.last_active_at && <> · active {formatWhen(agent.last_active_at)}</>}
                    </div>
                  </div>
                  <StatusBadge status={agent.status} />
                </div>

                {agent.current_task && (
                  <div className="banner" style={{ marginBottom: 0, padding: '6px 9px', fontSize: 12 }}>
                    <span className="status-dot working" style={{ marginTop: 4 }} />
                    <span className="truncate"><strong>Current task:</strong> {agent.current_task}</span>
                  </div>
                )}

                <div className="row-wrap">
                  <Badge tone="neutral">{usage.messages} message{usage.messages === 1 ? '' : 's'}</Badge>
                  <Badge tone="neutral">{usage.actions} action{usage.actions === 1 ? '' : 's'}</Badge>
                  <Badge tone="outline" title={usage.tokens === null ? 'This engine does not report token usage; Studio does not fabricate it.' : 'Reported token usage'}>
                    tokens: {usage.tokens === null ? 'not reported' : usage.tokens}
                  </Badge>
                  <Badge tone="outline">subagents: {agent.subagent_visibility}</Badge>
                  {(agent.room_ids?.length || 0) > 0 && <Badge tone="info">{agent.room_ids?.length} room(s)</Badge>}
                </div>

                <div className="row-wrap" style={{ marginTop: 'auto', paddingTop: 4 }}>
                  <Button size="sm" variant="primary" onClick={() => { setDirectText(''); setMessageFor(agent); }}>
                    <MessageSquare size={13} /> Direct message
                  </Button>
                  {agent.status === 'paused' ? (
                    <Button size="sm" onClick={() => void action(agent, 'resume')} loading={actionBusy === `${agent.id}:resume`}><Play size={13} /> Resume</Button>
                  ) : (
                    <Button size="sm" onClick={() => void action(agent, 'pause')} loading={actionBusy === `${agent.id}:pause`} disabled={agent.status === 'working'}><Pause size={13} /> Pause</Button>
                  )}
                  <Button size="sm" variant="ghost" onClick={() => void action(agent, 'stop')} loading={actionBusy === `${agent.id}:stop`}><Square size={13} /> Stop</Button>
                  <Button size="sm" variant="ghost" onClick={() => setPage('subagents')}><Eye size={13} /> Subagents</Button>
                  {!builtin && (
                    <Button size="sm" variant="danger" onClick={() => setDeleteFor(agent)} aria-label={`Delete ${agent.name}`}><Trash2 size={13} /></Button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <Modal
        open={addOpen}
        onClose={() => !busy && setAddOpen(false)}
        title="Add an agent"
        footer={
          <>
            <Button onClick={() => setAddOpen(false)} disabled={busy}>Cancel</Button>
            <Button variant="accent" onClick={() => void createAgent()} loading={busy}>Add agent</Button>
          </>
        }
      >
        <ErrorNotice message={error} onDismiss={() => setError('')} />
        <div className="form-row">
          <Field label="Agent name"><input className="input" value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} placeholder="My reviewer" autoFocus /></Field>
          <Field label="Role">
            <select className="select" value={form.role} onChange={(event) => setForm({ ...form, role: event.target.value })}>
              {['Engineer', 'Reviewer', 'Researcher', 'Developer', 'Architect', 'Security', 'Tester'].map((role) => <option key={role}>{role}</option>)}
            </select>
          </Field>
        </div>
        <Field label="Provider / engine">
          <select
            className="select"
            value={form.provider_id}
            onChange={(event) => {
              const provider = providers.find((item) => item.id === event.target.value);
              setForm({
                ...form,
                provider_id: event.target.value,
                model: provider?.config?.default_model || provider?.models?.[0] || (Array.isArray(provider?.config?.suggested_models) ? provider.config.suggested_models[0] : '') || (provider?.kind === 'neuroforge' ? 'neuroforge-0.4.1' : ''),
              });
            }}
          >
            {providers.map((provider) => <option key={provider.id} value={provider.id}>{provider.name} ({provider.kind}) · {provider.status}</option>)}
          </select>
        </Field>
        <div className="form-row">
          <Field label="Model" hint={selectedProvider?.kind === 'neuroforge' ? 'Built-in engine label.' : selectedProvider?.kind === 'openai-compatible' || selectedProvider?.kind === 'ollama-local' ? 'Required model identifier.' : 'Optional session label.'}>
            <input className="input" list="agent-page-models" value={form.model} onChange={(event) => setForm({ ...form, model: event.target.value })} />
            <datalist id="agent-page-models">
              {(selectedProvider?.models || []).map((model) => <option key={model} value={model} />)}
              {Array.isArray(selectedProvider?.config?.suggested_models) && (selectedProvider.config.suggested_models as string[]).map((model) => <option key={model} value={model} />)}
            </datalist>
          </Field>
          <Field label="Reported subagent visibility" hint="Only claim full/partial if the engine actually reports lineage.">
            <select className="select" value={form.subagent_visibility} onChange={(event) => setForm({ ...form, subagent_visibility: event.target.value })}>
              <option value="unavailable">unavailable</option>
              <option value="partial">partial</option>
              <option value="full">full</option>
            </select>
          </Field>
        </div>
        {selectedProvider && ['opencode', 'claude-code', 'codex'].includes(selectedProvider.kind) && (
          <div className="banner banner-info" style={{ padding: '7px 10px' }}>
            <span>No execution command is needed. Studio auto-detects this CLI, composes the correct non-interactive invocation and reuses its session automatically.</span>
          </div>
        )}
        {selectedProvider && (
          <p className="card-sub">
            Provider status: <strong>{selectedProvider.status}</strong>
            {selectedProvider.has_key ? ' · key stored in OS vault' : selectedProvider.kind === 'neuroforge' ? ' · bundled locally' : ' · no API key stored'}
          </p>
        )}
      </Modal>

      <Modal
        open={Boolean(messageFor)}
        onClose={() => !directBusy && setMessageFor(null)}
        title={`Message ${messageFor?.name || 'agent'}`}
        footer={
          <>
            <Button onClick={() => setMessageFor(null)} disabled={directBusy}>Cancel</Button>
            <Button variant="accent" onClick={() => void sendDirect()} loading={directBusy} disabled={!directText.trim()}><Send size={14} /> Send & open room</Button>
          </>
        }
      >
        {!selectedProjectId && <div className="banner banner-warn">Open a project first so direct messages have a workspace.</div>}
        <p className="text-sm" style={{ marginTop: 0 }}>
          Studio creates (or reuses) a personal room <strong>Direct: {messageFor?.name}</strong> in the selected project. The agent executes with its real engine and replies on the shared bus.
        </p>
        <Field label="Message">
          <textarea className="textarea" value={directText} onChange={(event) => setDirectText(event.target.value)} placeholder="Example: Analyze the architecture of this project." autoFocus />
        </Field>
      </Modal>

      <Modal
        open={Boolean(deleteFor)}
        onClose={() => setDeleteFor(null)}
        title="Remove agent?"
        footer={
          <>
            <Button onClick={() => setDeleteFor(null)}>Cancel</Button>
            <Button variant="danger" onClick={() => void deleteAgent()}>Remove agent</Button>
          </>
        }
      >
        <p className="text-sm" style={{ marginTop: 0 }}>
          Remove <strong>{deleteFor?.name}</strong> and any child records reported beneath it? Chat history stays in the local database. Built-in NeuroForge agents cannot be removed, only paused.
        </p>
      </Modal>
    </div>
  );
}
