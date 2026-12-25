import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Bot,
  Crown,
  MessageSquare,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Settings2,
  Sparkles,
  Square,
  Trash2,
} from 'lucide-react';
import { del, formatError, post } from '../lib/api';
import { formatWhen, initials } from '../lib/format';
import type { Agent, Provider } from '../lib/types';
import { useStudio } from '../state/StudioContext';
import {
  AgentContextMenu,
  AgentModelDialog,
  ConsultantFields,
  ModelPickerFields,
  PromptEnhancerFields,
  pickDefaultProvider,
  preferredModelForProvider,
  type ConsultantConfig,
  type PromptEnhancerConfig,
} from '../components/AgentModelMenu';
import { AgentAvatar, AVATAR_OPTIONS } from '../components/AgentAvatar';
import { Badge, Button, EmptyState, ErrorNotice, Field, Modal, PageHeader, StatusBadge } from '../components/ui';

function defaultAvatarForRole(role: string): string {
  const text = String(role || '').toLowerCase();
  if (text.includes('review') || text.includes('security')) return 'guardian';
  if (text.includes('test') || text.includes('qa')) return 'tester';
  if (text.includes('architect')) return 'architect';
  if (text.includes('design')) return 'designer';
  if (text.includes('research')) return 'researcher';
  if (text.includes('assistant')) return 'manager';
  return 'builder';
}

const ROLE_OPTIONS = [
  { value: 'Developer', label: 'برنامه‌نویس / Developer' },
  { value: 'Engineer', label: 'مهندس / Engineer' },
  { value: 'Reviewer', label: 'بازبین / Reviewer' },
  { value: 'Researcher', label: 'پژوهشگر / Researcher' },
  { value: 'Tester', label: 'تستر / Tester' },
  { value: 'Assistant', label: 'دستیار / Assistant' },
];

export function AgentsPage() {
  const { agents, refreshAgents, refreshProviders, providers, selectedProjectId, openAgent, notify, setPage, connected } = useStudio();
  const [addOpen, setAddOpen] = useState(false);
  const emptyConsultant: ConsultantConfig = { enabled: false, auto: true, prefer_claude: true, provider_id: '', model: '', max_tokens: 600 };
  const emptyEnhancer: PromptEnhancerConfig = { enabled: false, provider_id: '', model: '', max_tokens: 800, allow_questions: true };
  const [form, setForm] = useState({ name: '', provider_id: '', model: '', role: 'Developer', avatar: 'builder', parent_agent_id: '', consultant: emptyConsultant, prompt_enhancer: emptyEnhancer });
  const [busy, setBusy] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [modelInfo, setModelInfo] = useState('');
  const [actionBusy, setActionBusy] = useState('');
  const [editAgent, setEditAgent] = useState<Agent | null>(null);
  const [agentMenu, setAgentMenu] = useState<{ agentId: string; x: number; y: number } | null>(null);
  const [deleteFor, setDeleteFor] = useState<Agent | null>(null);
  const autoRefreshedRef = useRef<string>('');

  const rootAgents = useMemo(() => agents.filter((agent) => !agent.parent_agent_id && !agent.internal), [agents]);

  useEffect(() => {
    void refreshAgents();
    void refreshProviders();
  }, [refreshAgents, refreshProviders]);

  const refreshModels = async (targetProviderId = form.provider_id, adoptDefault = false) => {
    if (!targetProviderId) return;
    setRefreshing(true);
    setError('');
    setModelInfo('');
    try {
      const response = await post<{ provider: Provider; result: any }>(`/api/providers/${targetProviderId}/test`, {});
      const fresh = response.provider;
      await Promise.all([refreshProviders(), refreshAgents()]);
      const models = fresh?.models || [];
      setForm((current) => {
        if (current.provider_id !== targetProviderId) return current;
        if (current.model && !adoptDefault) return current;
        return { ...current, model: preferredModelForProvider(fresh) || current.model };
      });
      const result = response.result || {};
      if (result.ok) setModelInfo(models.length ? `${models.length} مدل پیدا شد. سریع‌ها با ⚡ مشخص شده‌اند.` : 'اتصال برقرار است؛ نام مدل را دستی وارد کن.');
      else setError(result.error || result.detail || 'تست پرووایدر ناموفق بود.');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setRefreshing(false);
    }
  };

  const openAdd = () => {
    const provider = pickDefaultProvider(providers);
    setForm({
      name: '',
      provider_id: provider?.id || '',
      model: preferredModelForProvider(provider),
      role: 'Developer',
      avatar: 'builder',
      parent_agent_id: '',
      consultant: { ...emptyConsultant, enabled: true, auto: true, prefer_claude: true },
      prompt_enhancer: { ...emptyEnhancer },
    });
    setError('');
    setModelInfo('');
    autoRefreshedRef.current = '';
    setAddOpen(true);
    if (provider && (provider.models?.length || 0) === 0) {
      autoRefreshedRef.current = provider.id;
      void refreshModels(provider.id, true);
    }
  };

  const changeProvider = (nextId: string) => {
    const provider = providers.find((item) => item.id === nextId) || null;
    setForm((current) => ({ ...current, provider_id: nextId, model: preferredModelForProvider(provider) }));
    setError('');
    setModelInfo('');
    if (provider && (provider.models?.length || 0) === 0) {
      autoRefreshedRef.current = nextId;
      void refreshModels(nextId, true);
    }
  };

  const createAgent = async () => {
    const provider = providers.find((item) => item.id === form.provider_id);
    if (!provider) {
      setError('اول یک پرووایدر مدل انتخاب کن. اگر پرووایدری نداری از AI Hub یکی را وصل کن.');
      return;
    }
    if (!form.name.trim()) {
      setError('یک نام برای ایجنت بنویس.');
      return;
    }
    if (!form.model.trim()) {
      setError('مدل این ایجنت را انتخاب یا وارد کن.');
      return;
    }
    if (form.consultant.enabled && !form.consultant.auto && (!form.consultant.provider_id || !form.consultant.model.trim())) {
      setError('برای مشاور پنهانی، پرووایدر و مدل مشاور را انتخاب کن یا حالت هوشمند را روشن کن.');
      return;
    }
    if (form.prompt_enhancer.enabled && (!form.prompt_enhancer.provider_id || !form.prompt_enhancer.model.trim())) {
      setError('برای Prompt Enhancer، پرووایدر و مدل را انتخاب کن یا آن را خاموش کن.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const config: Record<string, any> = {};
      if (form.consultant.enabled) config.consultant = { ...form.consultant, model: form.consultant.model.trim() };
      if (form.prompt_enhancer.enabled) config.prompt_enhancer = { ...form.prompt_enhancer, model: form.prompt_enhancer.model.trim() };
      const created = await post<Agent>('/api/agents', {
        name: form.name.trim(),
        provider_id: provider.id,
        engine: provider.kind,
        model: form.model.trim(),
        role: form.role,
        avatar: form.avatar,
        parent_agent_id: form.parent_agent_id || undefined,
        subagent_visibility: form.parent_agent_id ? 'full' : 'unavailable',
        config,
      });
      await Promise.all([refreshAgents(), refreshProviders()]);
      setAddOpen(false);
      notify(`ایجنت «${created.name}» ساخته شد و آمادهٔ گفت‌وگوست.`, 'ok');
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
      notify(`${agent.name}: ${act === 'pause' ? 'متوقف شد' : act === 'resume' ? 'ادامه یافت' : 'متوقف شد'}`, 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setActionBusy('');
    }
  };

  const deleteAgent = async () => {
    if (!deleteFor) return;
    setActionBusy(`${deleteFor.id}:delete`);
    try {
      await del(`/api/agents/${deleteFor.id}`);
      await Promise.all([refreshAgents(), refreshProviders()]);
      setDeleteFor(null);
      notify(`ایجنت «${deleteFor.name}» حذف شد.`, 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setActionBusy('');
    }
  };

  return (
    <div className="page nf-agents-page">
      <PageHeader
        title="ایجنت‌ها"
        description="ایجنت‌هایت را ساده بساز، مدلشان را عوض کن و مستقیم با هرکدام گفت‌وگو کن. NeuroForge به‌صورت داخلی و نامرئی روی همهٔ کارها فعال است؛ لازم نیست ایجنت جداگانه‌ای برایش بسازی."
        actions={
          <>
            <Badge tone={connected ? 'ok' : 'warn'}>{connected ? 'Live' : 'Reconnecting'}</Badge>
            <Button onClick={() => setPage('subagents')}><Bot size={14} /> Subagent Explorer</Button>
            <Button onClick={() => setPage('hub')}><Settings2 size={14} /> اتصال مدل‌ها در AI Hub</Button>
            <Button variant="primary" onClick={openAdd}><Plus size={14} /> ساخت ایجنت جدید</Button>
          </>
        }
      />

      <div className="nf-agents-hero">
        <div className="nf-agents-hero-icon"><Sparkles size={20} /></div>
        <div className="grow">
          <strong>ساخت ایجنت در چند ثانیه</strong>
          <p>فقط یک نام بده، پرووایدر مثل OpenCode را انتخاب کن و مدل موردنظرت (مثلاً یک مدل سریع‌تر) را بردار. روی هر ایجنت یا هر پیام او راست‌کلیک کن تا مدلش را همان‌جا عوض کنی.</p>
        </div>
        <Button variant="accent" onClick={openAdd}><Plus size={14} /> ایجنت جدید</Button>
      </div>

      {rootAgents.length === 0 ? (
        <EmptyState
          icon={<Bot size={22} />}
          title="هنوز ایجنتی نساخته‌ای"
          description="با دکمهٔ «ساخت ایجنت جدید» یک ایجنت با مدل دلخواه بساز. می‌توانی اول در AI Hub پرووایدر مثل OpenCode یا OpenAI-compatible را وصل کنی."
          action={<Button variant="accent" onClick={openAdd}><Plus size={14} /> ساخت ایجنت جدید</Button>}
        />
      ) : (
        <div className="grid-2 nf-agents-grid">
          {rootAgents.map((agent) => {
            const providerName = agent.super_agent ? agent.brain_provider_name : agent.provider_name;
            const model = agent.super_agent ? (agent.brain_model || agent.model) : agent.model;
            const usage = agent.usage || { messages: 0, actions: 0, tokens: null };
            const consultantCfg = agent.config?.consultant;
            const consultantOn = Boolean(consultantCfg && typeof consultantCfg === 'object' && consultantCfg.enabled);
            const enhancerCfg = agent.config?.prompt_enhancer;
            const enhancerOn = Boolean(enhancerCfg && typeof enhancerCfg === 'object' && enhancerCfg.enabled);
            return (
              <div
                className={`card agent-card nf-agent-card ${agent.super_agent ? 'super' : ''}`}
                key={agent.id}
                onContextMenu={(event) => { event.preventDefault(); setAgentMenu({ agentId: agent.id, x: event.clientX, y: event.clientY }); }}
              >
                <div className="agent-card-head">
                  <AgentAvatar agent={agent} size="lg" working={agent.status === 'working'} showStatus />
                  <div className="grow">
                    <div className="row-wrap">
                      <h2 className="card-title">{agent.name}</h2>
                      {agent.super_agent && <Badge tone="accent">سوپر ایجنت</Badge>}
                      <Badge tone="outline">{agent.role}</Badge>
                    </div>
                    <div className="card-sub">
                      {providerName || 'بدون پرووایدر'} · <span className="mono" dir="ltr">{model || 'بدون مدل'}</span>
                      {agent.last_active_at && <> · آخرین فعالیت {formatWhen(agent.last_active_at)}</>}
                    </div>
                  </div>
                  <StatusBadge status={agent.status} />
                </div>

                {agent.current_task && (
                  <div className="banner" style={{ marginBottom: 0, padding: '6px 9px', fontSize: 12 }}>
                    <span className="status-dot working" style={{ marginTop: 4 }} />
                    <span className="truncate"><strong>در حال انجام:</strong> {agent.current_task}</span>
                  </div>
                )}

                <div className="row-wrap">
                  <Badge tone="neutral">{usage.messages} پیام</Badge>
                  <Badge tone="neutral">{usage.actions} اقدام</Badge>
                  {(agent.room_ids?.length || 0) > 0 && <Badge tone="info">{agent.room_ids?.length} گفت‌وگو</Badge>}
                  {agent.super_agent && <Badge tone="ok">دسترسی کامل</Badge>}
                  {consultantOn && <Badge tone="accent" title={`Consultant model: ${String(consultantCfg?.model || '')}`}>مشاور پنهانی فعال</Badge>}
                  {enhancerOn && <Badge tone="info" title={`Prompt Enhancer model: ${String(enhancerCfg?.model || '')}`}>Prompt Enhancer فعال</Badge>}
                </div>

                <div className="row-wrap nf-agent-actions">
                  <Button size="sm" variant="primary" onClick={() => openAgent(agent.id, selectedProjectId || undefined)} data-agent-chat-open={agent.id}>
                    <MessageSquare size={13} /> گفت‌وگوی اختصاصی
                  </Button>
                  <Button size="sm" variant="accent" onClick={() => setEditAgent(agent)}>
                    <Settings2 size={13} /> تغییر مدل
                  </Button>
                  {!agent.super_agent && (
                    <>
                      {agent.status === 'paused' ? (
                        <Button size="sm" onClick={() => void action(agent, 'resume')} loading={actionBusy === `${agent.id}:resume`} aria-label={`ادامه ${agent.name}`}><Play size={13} /></Button>
                      ) : (
                        <Button size="sm" onClick={() => void action(agent, 'pause')} loading={actionBusy === `${agent.id}:pause`} disabled={agent.status === 'working'} aria-label={`توقف ${agent.name}`}><Pause size={13} /></Button>
                      )}
                      <Button size="sm" variant="ghost" onClick={() => void action(agent, 'stop')} loading={actionBusy === `${agent.id}:stop`} aria-label={`توقف کامل ${agent.name}`}><Square size={13} /></Button>
                      <Button size="sm" variant="danger" onClick={() => setDeleteFor(agent)} aria-label={`حذف ${agent.name}`}><Trash2 size={13} /></Button>
                    </>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <div className="nf-agents-tip">
        <Bot size={14} /> راست‌کلیک روی هر ایجنت (در این صفحه، صفحهٔ چت یا کارن): تغییر سریع مدل و پرووایدر.
      </div>

      <Modal
        open={addOpen}
        onClose={() => { if (!busy) setAddOpen(false); }}
        title="ساخت ایجنت جدید"
        footer={
          <>
            <Button onClick={() => setAddOpen(false)} disabled={busy}>انصراف</Button>
            <Button variant="accent" onClick={() => void createAgent()} loading={busy}><Plus size={14} /> ساخت ایجنت</Button>
          </>
        }
      >
        <ErrorNotice message={error} onDismiss={() => setError('')} />
        <div className="form-row">
          <Field label="نام ایجنت">
            <input className="input" value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} placeholder="مثلاً برنامه‌نویس بک‌اند" autoFocus />
          </Field>
          <Field label="نقش">
            <select className="select" value={form.role} onChange={(event) => setForm((current) => ({ ...current, role: event.target.value, avatar: defaultAvatarForRole(event.target.value) }))}>
              {ROLE_OPTIONS.map((role) => <option key={role.value} value={role.value}>{role.label}</option>)}
            </select>
          </Field>
        </div>
        <Field label="آواتار سه‌بعدی ایجنت" hint="آواتار مخصوص هر ایجنت را انتخاب کن؛ هنگام کار کردن، آواتار زنده و متحرک می‌شود.">
          <div className="nf-avatar-picker" role="radiogroup" aria-label="انتخاب آواتار ایجنت">
            {AVATAR_OPTIONS.map((item) => (
              <button
                type="button"
                key={item.id}
                role="radio"
                aria-checked={form.avatar === item.id}
                className={`nf-avatar-option ${form.avatar === item.id ? 'selected' : ''}`}
                onClick={() => setForm((current) => ({ ...current, avatar: item.id }))}
                data-avatar-option={item.id}
              >
                <AgentAvatar agent={{ name: item.label, avatar: item.id, super_agent: item.id === 'karen' }} size="lg" working={false} />
                <strong>{item.label}</strong>
                <small>{item.hint}</small>
              </button>
            ))}
          </div>
        </Field>
        <Field label="والد (اختیاری — برای ساخت subagent)" hint="ایجنت مستقل یا زیرمجموعهٔ یک Agent؛ مدل و پروایدر subagent مستقل ذخیره می‌شود.">
          <select className="select" value={form.parent_agent_id} onChange={(event) => setForm({ ...form, parent_agent_id: event.target.value })}>
            <option value="">ایجنت مستقل (بدون والد)</option>
            {rootAgents.map((agent) => <option key={agent.id} value={agent.id}>{agent.super_agent ? 'Karen (Super Agent)' : agent.name}</option>)}
          </select>
        </Field>
        <ModelPickerFields
          providers={providers}
          providerId={form.provider_id}
          model={form.model}
          onProviderChange={changeProvider}
          onModelChange={(model) => setForm((current) => ({ ...current, model }))}
          onRefresh={() => void refreshModels(form.provider_id, false)}
          refreshing={refreshing}
        />
        {modelInfo && <div className="banner banner-info" role="status">{modelInfo}</div>}
        <ConsultantFields value={form.consultant} onChange={(consultant) => setForm((current) => ({ ...current, consultant }))} providers={providers} />
        <PromptEnhancerFields value={form.prompt_enhancer} onChange={(prompt_enhancer) => setForm((current) => ({ ...current, prompt_enhancer }))} providers={providers} />
        <p className="card-sub" style={{ marginBottom: 0 }}>
          بعد از ساخت، کارت ایجنت همین‌جا ظاهر می‌شود. برای شروع گفت‌وگو دکمهٔ «گفت‌وگو» را بزن. هر زمان خواستی از راست‌کلیک یا دکمهٔ «تغییر مدل» پرووایدر و مدلش را عوض کن.
        </p>
      </Modal>

      <AgentModelDialog agent={editAgent} onClose={() => setEditAgent(null)} />

      <Modal
        open={Boolean(deleteFor)}
        onClose={() => setDeleteFor(null)}
        title="حذف ایجنت؟"
        footer={
          <>
            <Button onClick={() => setDeleteFor(null)} disabled={actionBusy.endsWith(':delete')}>انصراف</Button>
            <Button variant="danger" onClick={() => void deleteAgent()} loading={actionBusy.endsWith(':delete')}>حذف ایجنت</Button>
          </>
        }
      >
        <p className="text-sm" style={{ marginTop: 0 }}>
          ایجنت <strong>{deleteFor?.name}</strong> حذف شود؟ تاریخچهٔ گفت‌وگوها در پایگاه‌دادهٔ محلی می‌ماند. کارن و ایجنت‌های داخلی حذف نمی‌شوند.
        </p>
      </Modal>

      {agentMenu && <AgentContextMenu agentId={agentMenu.agentId} x={agentMenu.x} y={agentMenu.y} onClose={() => setAgentMenu(null)} />}
    </div>
  );
}
