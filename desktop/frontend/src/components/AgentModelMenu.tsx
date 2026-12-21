import { useEffect, useMemo, useRef, useState } from 'react';
import { Check, Crown, MessageSquare, RefreshCw, Settings2 } from 'lucide-react';
import { formatError, patch, post } from '../lib/api';
import type { Agent, Provider } from '../lib/types';
import { useStudio } from '../state/StudioContext';
import { Button, ErrorNotice, Field, Modal } from './ui';

const FAST_MODEL_RE = /flash|mini|haiku|lite|nano|fast|instant|quick|small|free|grok-code-fast/i;

export function isFastModel(model: string): boolean {
  return FAST_MODEL_RE.test(model);
}

export function modelProviders(providers: Provider[]): Provider[] {
  return providers.filter((provider) => provider.kind !== 'neuroforge');
}

export function pickDefaultProvider(providers: Provider[]): Provider | null {
  const usable = modelProviders(providers);
  return (
    usable.find((provider) => provider.status === 'available' && (provider.models?.length || 0) > 0)
    || usable.find((provider) => provider.kind === 'opencode')
    || usable.find((provider) => provider.status === 'available')
    || usable.find((provider) => provider.kind === 'openai-compatible' || provider.kind === 'ollama-local')
    || usable[0]
    || null
  );
}

export function preferredModelForProvider(provider: Provider | null): string {
  if (!provider) return '';
  const models = provider.models || [];
  const preferred = models.find((model) => isFastModel(model) && model.startsWith('opencode-go/'))
    || models.find((model) => isFastModel(model))
    || models[0]
    || '';
  return String(provider.config?.default_model || preferred || '');
}

function providerLabel(provider: Provider): string {
  const status = provider.status === 'available' ? 'آماده' : provider.status === 'unknown' ? 'تست‌نشده' : 'در دسترس نیست';
  const count = provider.models?.length ? ` · ${provider.models.length} مدل` : '';
  return `${provider.name} (${provider.kind}) · ${status}${count}`;
}

function ModelOptions({ models, value }: { models: string[]; value: string }) {
  const unique = useMemo(() => {
    const list = Array.from(new Set(models));
    if (value && !list.includes(value)) list.unshift(value);
    return list;
  }, [models, value]);
  const fast = unique.filter(isFastModel);
  const rest = unique.filter((model) => !isFastModel(model));
  const currentOutside = value && !models.includes(value) ? [value] : [];
  const render = (items: string[]) => items.map((model) => <option key={model} value={model}>{isFastModel(model) ? `⚡ ${model}` : model}</option>);
  return (
    <>
      {currentOutside.length > 0 && <optgroup label="مدل فعلی">{render(currentOutside)}</optgroup>}
      {fast.length > 0 && <optgroup label="پیشنهاد سریع و سبک">{render(fast.filter((model) => !currentOutside.includes(model)))}</optgroup>}
      {rest.length > 0 && <optgroup label="سایر مدل‌ها">{render(rest.filter((model) => !currentOutside.includes(model)))}</optgroup>}
    </>
  );
}

export function ModelPickerFields({
  providers,
  providerId,
  model,
  onProviderChange,
  onModelChange,
  onRefresh,
  refreshing,
}: {
  providers: Provider[];
  providerId: string;
  model: string;
  onProviderChange: (providerId: string) => void;
  onModelChange: (model: string) => void;
  onRefresh: () => void;
  refreshing: boolean;
}) {
  const usable = modelProviders(providers);
  const selected = usable.find((provider) => provider.id === providerId) || null;
  const models = selected?.models || [];
  const hasSelectable = models.length > 0;

  return (
    <div className="nf-model-picker">
      <Field label="پرووایدر / مغز مدل" hint="برای ایجنت یکی از سرویس‌های مدل را انتخاب کن؛ NeuroForge خودکار در پس‌زمینه روی همهٔ کارها فعال می‌ماند.">
        <select className="select" value={providerId} onChange={(event) => onProviderChange(event.target.value)} aria-label="پرووایدر مدل">
          {usable.length === 0 && <option value="">هیچ پرووایدری وصل نیست</option>}
          {usable.map((provider) => <option key={provider.id} value={provider.id}>{providerLabel(provider)}</option>)}
        </select>
      </Field>
      <Field
        label="مدل"
        hint={hasSelectable
          ? 'مدل‌های سریع‌تر با ⚡ مشخص شده‌اند. اگر مدل جدیدی اضافه شده، دکمهٔ دریافت مدل‌ها را بزن.'
          : selected?.kind === 'opencode' || selected?.kind === 'claude-code' || selected?.kind === 'codex'
            ? 'برای دیدن مدل‌های این CLI دکمهٔ دریافت مدل‌ها را بزن، یا نام مدل را دستی بنویس.'
            : 'نام مدل را وارد کن یا بعد از تست پرووایدر لیست را دریافت کن.'}
      >
        {hasSelectable ? (
          <select className="select nf-model-select" value={model} onChange={(event) => onModelChange(event.target.value)} aria-label="مدل ایجنت" dir="ltr">
            {!model && <option value="">انتخاب مدل…</option>}
            <ModelOptions models={models} value={model} />
          </select>
        ) : (
          <input className="input" dir="ltr" value={model} onChange={(event) => onModelChange(event.target.value)} placeholder="مثلاً opencode-go/deepseek-v4.1-flash" aria-label="نام مدل ایجنت" />
        )}
      </Field>
      <div className="nf-model-picker-actions">
        <Button type="button" size="sm" onClick={onRefresh} loading={refreshing} disabled={!selected}>
          <RefreshCw size={13} /> دریافت / به‌روزرسانی مدل‌ها
        </Button>
        {selected && <span className="text-xs text-muted">وضعیت پرووایدر: <strong>{selected.status}</strong>{selected.has_key ? ' · کلید در Vault' : selected.kind === 'openai-compatible' ? ' · کلید ثبت نشده' : ' · بدون نیاز به کلید'}</span>}
      </div>
    </div>
  );
}

export type ConsultantConfig = { enabled: boolean; provider_id: string; model: string; max_tokens: number };

export function consultantFromAgent(agent: Agent | null): ConsultantConfig {
  const raw = agent?.config?.consultant;
  if (raw && typeof raw === 'object') {
    return {
      enabled: Boolean(raw.enabled),
      provider_id: String(raw.provider_id || ''),
      model: String(raw.model || ''),
      max_tokens: Math.max(64, Math.min(600, Number(raw.max_tokens) || 220)),
    };
  }
  return { enabled: false, provider_id: '', model: '', max_tokens: 220 };
}

export function ConsultantFields({ value, onChange, providers }: { value: ConsultantConfig; onChange: (next: ConsultantConfig) => void; providers: Provider[] }) {
  const usable = providers.filter((provider) => provider.kind === 'openai-compatible' || provider.kind === 'ollama-local' || provider.kind === 'opencode');
  const selected = usable.find((provider) => provider.id === value.provider_id) || null;
  const models = Array.from(new Set(selected?.models || []));
  const update = (patch: Partial<ConsultantConfig>) => {
    const next = { ...value, ...patch };
    if (next.enabled && !next.provider_id && usable.length) {
      next.provider_id = usable[0].id;
      next.model = preferredModelForProvider(usable[0]);
    }
    onChange(next);
  };
  return (
    <div className={`nf-consultant-box ${value.enabled ? 'on' : ''}`}>
      <label className="checkbox-row nf-consultant-toggle">
        <input type="checkbox" checked={value.enabled} onChange={(event) => update({ enabled: event.target.checked })} />
        <span>
          <strong>مشاور پنهانی ایجنت (Agent Consultant)</strong>
          <small>یک مدل سبک و کم‌مصرف که پشت صحنه و قبل از ادامهٔ کار، مسیر، ریسک‌ها و اطلاعات کم را در چند خط بررسی می‌کند. پاسخ مشاور به شما نشان داده نمی‌شود و سقف مصرف هر نوبت به‌صورت پیش‌فرض ۲۲۰ توکن است.</small>
        </span>
      </label>
      {value.enabled && (
        usable.length === 0 ? (
          <div className="banner banner-warn" style={{ marginTop: 8 }}>
            <span>برای مشاور به یک پرووایدر HTTP مثل Z.AI، DeepSeek، OpenRouter یا Custom، یا OpenCode CLI نیاز است. اول از AI Hub یکی را وصل کن.</span>
          </div>
        ) : (
          <>
            <div className="form-row" style={{ marginTop: 8 }}>
              <Field label="پرووایدر مشاور">
                <select
                  className="select"
                  aria-label="پرووایدر مشاور"
                  value={value.provider_id}
                  onChange={(event) => {
                    const provider = usable.find((item) => item.id === event.target.value) || null;
                    update({ provider_id: event.target.value, model: preferredModelForProvider(provider) });
                  }}
                >
                  {!selected && <option value="">انتخاب پرووایدر…</option>}
                  {usable.map((provider) => <option key={provider.id} value={provider.id}>{providerLabel(provider)}</option>)}
                </select>
              </Field>
              <Field label="مدل مشاور" hint={models.length ? 'مدل‌های سریع‌تر با ⚡ اول لیست آمده‌اند. OpenCode CLI ایزوله، بدون ابزار و آرشیوی اجرا می‌شود.' : 'این پرووایدر لیست مدل ندارد؛ نام مدل را دستی بنویس.'}>
                {models.length ? (
                  <select className="select" dir="ltr" aria-label="مدل مشاور" value={value.model} onChange={(event) => update({ model: event.target.value })}>
                    {!value.model && <option value="">انتخاب مدل…</option>}
                    {value.model && !models.includes(value.model) && <option value={value.model}>{value.model}</option>}
                    {models.map((model) => <option key={model} value={model}>{isFastModel(model) ? `⚡ ${model}` : model}</option>)}
                  </select>
                ) : (
                  <input className="input" dir="ltr" aria-label="مدل مشاور" value={value.model} onChange={(event) => update({ model: event.target.value })} placeholder="مثلاً glm-5.3-flash یا claude-haiku" />
                )}
              </Field>
              <Field label="سقف توکن مشاور" hint="۶۴ تا ۶۰۰؛ پیش‌فرض ۲۲۰ توکن برای هر بررسی.">
                <input
                  className="input"
                  type="number"
                  min={64}
                  max={600}
                  value={value.max_tokens}
                  onChange={(event) => update({ max_tokens: Math.max(64, Math.min(600, Number(event.target.value) || 220)) })}
                />
              </Field>
            </div>
            <p className="card-sub" style={{ marginBottom: 0 }}>مشاور فقط راهنمای کوتاه تولید می‌کند و همان راهنما مخفیانه به ایجنت اصلی می‌رسد؛ در چت چیزی از او دیده نمی‌شود. اگر مشاور در دسترس نباشد، ایجنت اصلی بدون او ادامه می‌دهد.</p>
          </>
        )
      )}
    </div>
  );
}

export function AgentModelDialog({ agent, onClose }: { agent: Agent | null; onClose: () => void }) {
  const { providers, refreshProviders, refreshAgents, notify, setPage } = useStudio();
  const [providerId, setProviderId] = useState('');
  const [model, setModel] = useState('');
  const [consultant, setConsultant] = useState<ConsultantConfig>({ enabled: false, provider_id: '', model: '', max_tokens: 220 });
  const [refreshing, setRefreshing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [info, setInfo] = useState('');
  const autoRefreshedRef = useRef<string>('');

  useEffect(() => {
    if (!agent) return;
    const currentProviderId = agent.super_agent ? (agent.brain_provider_id || agent.provider_id || '') : (agent.provider_id || '');
    const fallback = pickDefaultProvider(providers);
    const chosenId = currentProviderId || fallback?.id || '';
    const chosen = providers.find((provider) => provider.id === chosenId) || fallback;
    setProviderId(chosen?.id || '');
    setModel(agent.super_agent ? String(agent.brain_model || agent.model || '') : String(agent.model || ''));
    setConsultant(consultantFromAgent(agent));
    setError('');
    setInfo('');
    autoRefreshedRef.current = '';
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [agent?.id]);

  const refreshModels = async (targetProviderId = providerId, adoptDefault = false) => {
    if (!targetProviderId) return;
    setRefreshing(true);
    setError('');
    setInfo('');
    try {
      const response = await post<{ provider: Provider; result: any }>(`/api/providers/${targetProviderId}/test`, {});
      const fresh = response.provider;
      await refreshProviders();
      const models = fresh?.models || [];
      if (fresh) {
        setModel((current) => {
          if (current && !adoptDefault) return current;
          if (current && model) {
            const known = models;
            if (!known.length || known.includes(current)) return current;
          }
          return preferredModelForProvider(fresh);
        });
      }
      const result = response.result || {};
      if (result.ok) setInfo(models.length ? `${models.length} مدل دریافت شد؛ مدل‌های سریع با ⚡ مشخص شده‌اند.` : 'اتصال برقرار است، ولی این پرووایدر لیست مدل برنمی‌گرداند؛ نام مدل را دستی وارد کن.');
      else setError(result.error || result.detail || 'تست پرووایدر ناموفق بود.');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setRefreshing(false);
    }
  };

  useEffect(() => {
    if (!agent || !providerId) return;
    const provider = providers.find((item) => item.id === providerId);
    if (!provider || (provider.models?.length || 0) > 0) return;
    if (autoRefreshedRef.current === providerId) return;
    autoRefreshedRef.current = providerId;
    void refreshModels(providerId, !model);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [agent?.id, providerId, providers]);

  const changeProvider = (nextId: string) => {
    setProviderId(nextId);
    const provider = providers.find((item) => item.id === nextId) || null;
    setModel(preferredModelForProvider(provider));
    setError('');
    setInfo('');
    if (provider && (provider.models?.length || 0) === 0) {
      autoRefreshedRef.current = nextId;
      void refreshModels(nextId, true);
    }
  };

  const save = async () => {
    if (!agent) return;
    if (!providerId) {
      setError('اول یک پرووایدر مدل وصل کن.');
      return;
    }
    if (!model.trim()) {
      setError('یک مدل انتخاب یا وارد کن.');
      return;
    }
    if (consultant.enabled && (!consultant.provider_id || !consultant.model.trim())) {
      setError('برای مشاور پنهانی، پرووایدر و مدل مشاور را انتخاب کن یا آن را خاموش کن.');
      return;
    }
    setSaving(true);
    setError('');
    try {
      const consultantPayload = consultant.enabled ? { ...consultant, model: consultant.model.trim() } : { enabled: false };
      await patch(`/api/agents/${agent.id}`, { provider_id: providerId, model: model.trim(), consultant: consultantPayload });
      await Promise.all([refreshAgents(), refreshProviders()]);
      notify(`مدل ${agent.name} به ${model.trim()} تغییر کرد.`, 'ok');
      onClose();
    } catch (err) {
      setError(formatError(err));
    } finally {
      setSaving(false);
    }
  };

  const currentProvider = providers.find((item) => item.id === providerId);
  const noProviders = modelProviders(providers).length === 0;

  return (
    <Modal
      open={Boolean(agent)}
      onClose={() => { if (!saving) onClose(); }}
      title={agent ? `تغییر مدل ${agent.name}` : 'تغییر مدل ایجنت'}
      footer={
        <>
          <Button type="button" onClick={onClose} disabled={saving}>انصراف</Button>
          <Button type="button" variant="accent" onClick={() => void save()} loading={saving} disabled={noProviders || !providerId}>
            <Check size={14} /> ذخیرهٔ مدل
          </Button>
        </>
      }
    >
      <ErrorNotice message={error} onDismiss={() => setError('')} />
      {noProviders && (
        <div className="banner banner-warn">
          <Settings2 size={15} />
          <span className="grow">هنوز پرووایدر مدلی وصل نیست. از AI Hub می‌توانی OpenCode یا یک API دیگر را وصل کنی.</span>
          <Button size="sm" variant="accent" onClick={() => { onClose(); setPage('hub'); }}>رفتن به AI Hub</Button>
        </div>
      )}
      {agent && (
        <div className="nf-agent-current">
          <span className={`nf-avatar small tone-${agent.super_agent ? 'karen' : 'blue'}`} aria-hidden="true">{agent.super_agent ? <Crown size={13} /> : agent.name.slice(0, 2)}</span>
          <div className="grow">
            <strong>{agent.name}</strong>
            <small>مدل فعلی: <span className="mono" dir="ltr">{agent.super_agent ? (agent.brain_model || agent.model || '—') : (agent.model || '—')}</span>{agent.super_agent ? ` · ${agent.brain_provider_name || 'بدون پرووایدر'}` : agent.provider_name ? ` · ${agent.provider_name}` : ''}</small>
          </div>
        </div>
      )}
      {!noProviders && (
        <ModelPickerFields
          providers={providers}
          providerId={providerId}
          model={model}
          onProviderChange={changeProvider}
          onModelChange={setModel}
          onRefresh={() => void refreshModels(providerId, false)}
          refreshing={refreshing}
        />
      )}
      <ConsultantFields value={consultant} onChange={setConsultant} providers={providers} />
      {info && <div className="banner banner-info" role="status">{info}</div>}
      {currentProvider && <p className="card-sub" style={{ marginBottom: 0 }}>مدل انتخابی فقط برای همین ایجنت ذخیره می‌شود و تغییرش به بقیهٔ ایجنت‌ها دست نمی‌زند. اگر پرووایدر OpenCode باشد، مدل‌های سریع مثل Flash/Mini/Haiku در گروه «پیشنهاد سریع و سبک» می‌آیند.</p>}
    </Modal>
  );
}

export function AgentContextMenu({ agentId, x, y, onClose }: { agentId: string; x: number; y: number; onClose: () => void }) {
  const { agents, providers, openAgent, setPage } = useStudio();
  const [dialogOpen, setDialogOpen] = useState(false);
  const agent = agents.find((item) => item.id === agentId) || null;

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !dialogOpen) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [dialogOpen, onClose]);

  if (!agent) return null;
  const provider = providers.find((item) => item.id === (agent.super_agent ? (agent.brain_provider_id || agent.provider_id) : agent.provider_id));
  const model = agent.super_agent ? (agent.brain_model || agent.model) : agent.model;
  const left = Math.max(8, Math.min(x, (typeof window !== 'undefined' ? window.innerWidth : 1200) - 286));
  const top = Math.max(8, Math.min(y, (typeof window !== 'undefined' ? window.innerHeight : 800) - 210));

  return (
    <>
      {!dialogOpen && (
        <>
          <div className="nf-agent-menu-backdrop" onClick={onClose} onContextMenu={(event) => { event.preventDefault(); onClose(); }} />
          <div className="nf-agent-menu" role="menu" aria-label={`منوی ${agent.name}`} style={{ left, top }}>
            <div className="nf-agent-menu-head">
              <span className={`nf-avatar small tone-${agent.super_agent ? 'karen' : 'blue'}`} aria-hidden="true">{agent.super_agent ? <Crown size={12} /> : agent.name.slice(0, 2)}</span>
              <div className="grow">
                <strong>{agent.name}</strong>
                <small className="mono" dir="ltr">{model || 'بدون مدل'}</small>
                <small>{provider?.name || (agent.super_agent ? agent.brain_provider_name : agent.provider_name) || 'پرووایدر نامشخص'}</small>
              </div>
            </div>
            <button type="button" role="menuitem" className="nf-agent-menu-item primary" onClick={() => setDialogOpen(true)}>
              <Settings2 size={14} />
              <span><strong>تغییر مدل / اتصال به پرووایدر</strong><small>انتخاب بین مدل‌های OpenCode و بقیه</small></span>
            </button>
            <button type="button" role="menuitem" className="nf-agent-menu-item" onClick={() => { onClose(); openAgent(agent.id); }}>
              <MessageSquare size={14} />
              <span><strong>باز کردن گفت‌وگوی مستقیم</strong><small>چت فقط با {agent.name}</small></span>
            </button>
            <button type="button" role="menuitem" className="nf-agent-menu-item" onClick={() => { onClose(); setPage('agents'); }}>
              <Crown size={14} />
              <span><strong>مدیریت ایجنت‌ها</strong><small>ساخت، حذف یا توقف ایجنت</small></span>
            </button>
          </div>
        </>
      )}
      <AgentModelDialog agent={dialogOpen ? agent : null} onClose={() => { setDialogOpen(false); onClose(); }} />
    </>
  );
}
