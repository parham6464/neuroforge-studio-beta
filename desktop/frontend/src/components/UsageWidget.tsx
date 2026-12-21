import { useCallback, useEffect, useRef, useState } from 'react';
import { Brain, ChevronDown, Database, Gauge } from 'lucide-react';
import { formatError, get, patch } from '../lib/api';
import type { ContextUsage } from '../lib/types';
import { useStudioEvent } from '../state/StudioContext';

function compactNumber(value: number): string {
  if (!Number.isFinite(value)) return '0';
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}K`;
  return String(value);
}

export function UsageWidget({ roomId, providerId = '', model = '', dark = false }: { roomId?: string; providerId?: string; model?: string; dark?: boolean }) {
  const [usage, setUsage] = useState<ContextUsage | null>(null);
  const [memoryMode, setMemoryMode] = useState(true);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const timerRef = useRef<number | undefined>(undefined);

  const refresh = useCallback(() => {
    const params = new URLSearchParams();
    if (roomId) params.set('room_id', roomId);
    if (providerId) params.set('provider_id', providerId);
    if (model) params.set('model', model);
    get<ContextUsage>(`/api/context/usage?${params.toString()}`).then(setUsage).catch(() => undefined);
    get<{ memory_mode?: boolean }>('/api/settings').then((value) => setMemoryMode(value.memory_mode !== false)).catch(() => undefined);
  }, [roomId, providerId, model]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  useStudioEvent((event) => {
    if (!['run.updated', 'message.created', 'usage.changed', 'agent.retry', 'settings.changed'].includes(event.type)) return;
    if (timerRef.current) window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(refresh, 180);
  });

  useEffect(() => () => {
    if (timerRef.current) window.clearTimeout(timerRef.current);
  }, []);

  const toggleMemory = async () => {
    setBusy(true);
    setError('');
    try {
      const result = await patch<{ memory_mode?: boolean }>('/api/settings', { memory_mode: !memoryMode });
      setMemoryMode(result.memory_mode !== false);
    } catch (err) {
      setError(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const percent = usage ? Math.max(0, Math.min(100, usage.percent)) : 0;
  const subData = usage?.usage?.subscription?.data;
  const subText = subData ? JSON.stringify(subData).slice(0, 520) : '';

  return (
    <div className={`nf-usage ${dark ? 'dark' : ''}`}>
      <button type="button" className="nf-usage-chip" onClick={() => setOpen((value) => !value)} aria-expanded={open} aria-label="Context window, subscription usage and memory mode">
        <span className="nf-usage-ring" style={{ ['--p' as any]: `${percent}` }}><span /></span>
        <span className="nf-usage-main">
          <strong><Gauge size={12} /> Context {usage ? `${percent}%` : '—'}</strong>
          <small>{usage ? `${compactNumber(usage.used_tokens)} / ${compactNumber(usage.context_window)}` : 'optimizing'}</small>
        </span>
        <span className="nf-usage-sep" />
        <span className="nf-usage-main nf-usage-sub">
          <strong><Database size={12} /> {compactNumber(usage?.usage?.total_tokens || 0)} tokens</strong>
          <small>{usage?.usage?.cached_tokens ? `${compactNumber(usage.usage.cached_tokens)} cached` : 'session'}</small>
        </span>
        <span className={`nf-memory-dot ${memoryMode ? 'on' : 'off'}`} title={memoryMode ? 'Memory mode on' : 'Memory mode off'}><Brain size={12} /></span>
        <ChevronDown size={13} className={open ? 'rot' : ''} />
      </button>
      {open && (
        <div className="nf-usage-pop" role="dialog" aria-label="Usage details">
          <div className="nf-usage-pop-head">
            <strong>Context &amp; subscription usage</strong>
            <button type="button" className="nf-mini-link" onClick={() => void refresh()}>Refresh</button>
          </div>
          {usage ? (
            <>
              <div className="nf-usage-bar"><span style={{ width: `${percent}%` }} /></div>
              <div className="nf-usage-grid">
                <div><small>Context window</small><strong>{percent}%</strong></div>
                <div><small>Estimated context</small><strong>{compactNumber(usage.used_tokens)} / {compactNumber(usage.context_window)}</strong></div>
                <div><small>Model</small><strong title={usage.model}>{usage.model || 'not bound'}</strong></div>
                <div><small>Provider</small><strong>{usage.provider_name || 'not bound'}</strong></div>
              </div>
              <div className="nf-usage-note">Context is optimized with compact summaries, stable prefixes and CLI session reuse. The context size is an estimate.</div>
              <div className="nf-usage-section">
                <div className="nf-usage-section-title">Connected subscriptions &amp; session tokens</div>
                {usage.usage.providers.length === 0 && <div className="nf-usage-empty">No external model tokens recorded yet in this Studio data folder.</div>}
                {usage.usage.providers.map((provider) => (
                  <div className="nf-usage-row" key={provider.provider_id}>
                    <span>{provider.provider_name}</span>
                    <span>{compactNumber(provider.total_tokens)} tok · {provider.requests} req{provider.cached_tokens ? ` · ${compactNumber(provider.cached_tokens)} cached` : ''}</span>
                  </div>
                ))}
              </div>
              {usage.usage.subscription && (
                <div className="nf-usage-section">
                  <div className="nf-usage-section-title">OpenCode CLI (last 30 days)</div>
                  {subText ? <pre className="nf-usage-json mono">{subText}</pre> : <div className="nf-usage-empty">OpenCode is installed, but its local stats command returned no usage data.</div>}
                </div>
              )}
              <div className="nf-usage-note">Subscription quotas are only shown when the connected engine reports them; per-request tokens come from provider responses or conservative estimates.</div>
            </>
          ) : <div className="nf-usage-empty">Gathering usage…</div>}
          <div className="nf-usage-memory">
            <div className="grow">
              <strong><Brain size={13} /> Memory mode</strong>
              <small>Relevant long-term memories are injected into agent context automatically; off = zero memory tokens.</small>
            </div>
            <button type="button" role="switch" aria-checked={memoryMode} aria-label="Toggle memory mode" className={`nf-switch ${memoryMode ? 'on' : ''}`} disabled={busy} onClick={() => void toggleMemory()}><span /></button>
          </div>
          {error && <div className="nf-interaction-error">{error}</div>}
        </div>
      )}
    </div>
  );
}
