import { useCallback, useEffect, useRef, useState } from 'react';
import { Brain, ChevronDown, Database, Gauge } from 'lucide-react';
import { formatError, get, patch } from '../lib/api';
import type { ContextUsage, UsageSummary } from '../lib/types';
import { useStudioEvent } from '../state/StudioContext';

function compactNumber(value: number): string {
  if (!Number.isFinite(value)) return '0';
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}K`;
  return String(value);
}

function cachedPercent(summary?: UsageSummary | null): number {
  if (!summary) return 0;
  const value = summary.cache_hit_percent;
  if (typeof value === 'number' && Number.isFinite(value)) return Math.max(0, Math.min(100, value));
  const input = Number(summary.input_tokens || 0);
  return input > 0 ? Math.round((Number(summary.cached_tokens || 0) * 1000) / input) / 10 : 0;
}

/** Compact total-usage card for the AI Hub (settings-like overview): total tokens, cache hit rate and rooms. */
export function UsageOverviewCard() {
  const [summary, setSummary] = useState<UsageSummary | null>(null);
  const refresh = useCallback(() => {
    get<UsageSummary>('/api/usage').then(setSummary).catch(() => undefined);
  }, []);
  useEffect(() => {
    refresh();
  }, [refresh]);
  useStudioEvent((event) => {
    if (event.type === 'usage.changed' || event.type === 'message.created') refresh();
  });
  const rooms = (summary?.rooms || []).slice(0, 5);
  return (
    <div className="card nf-usage-overview" data-testid="usage-overview">
      <div className="row-wrap" style={{ alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
        <div className="grow">
          <strong><Database size={13} /> مصرف کل توکن‌ها</strong>
          <div className="text-xs text-muted">مجموع مصرف همهٔ گفتگوها و اتاق‌ها؛ ورودی شامل توکن‌های کش‌شده است.</div>
        </div>
        <button type="button" className="nf-mini-link" onClick={() => void refresh()}>به‌روزرسانی</button>
      </div>
      {summary ? (
        <>
          <div className="nf-usage-kpis">
            <div><small>مجموع</small><strong>{compactNumber(summary.total_tokens)}</strong></div>
            <div><small>ورودی</small><strong>{compactNumber(summary.input_tokens)}</strong></div>
            <div><small>خروجی</small><strong>{compactNumber(summary.output_tokens)}</strong></div>
            <div><small>کش‌شده</small><strong>{compactNumber(summary.cached_tokens)} · {cachedPercent(summary)}%</strong></div>
            <div><small>درخواست‌ها</small><strong>{compactNumber(Number(summary.requests || 0))}</strong></div>
          </div>
          {rooms.length > 0 && (
            <div className="nf-usage-rooms">
              {rooms.map((room) => (
                <div className="nf-usage-room-row" key={room.room_id}>
                  <span className="nf-usage-room-name" title={room.room_name}>{room.project_name ? `${room.project_name} / ` : ''}{room.room_name}</span>
                  <span className="nf-usage-room-num">{compactNumber(room.total_tokens)} tok · {cachedPercent(room as unknown as UsageSummary)}% cached</span>
                </div>
              ))}
            </div>
          )}
          {summary.note && <div className="nf-usage-note">{summary.note}</div>}
        </>
      ) : (
        <div className="nf-usage-empty">در حال خواندن مصرف…</div>
      )}
    </div>
  );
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
  const roomUsage = usage?.room_usage || null;
  const totalUsage = usage?.usage || null;
  const chipUsage = roomId ? roomUsage : totalUsage;
  const chipPercent = cachedPercent(chipUsage);
  const chipLabel = roomId ? 'این گفتگو' : 'کل برنامه';
  const chipRequests = Number(chipUsage?.requests || 0);
  const lastRequest = usage?.last_request || null;
  const rooms = (totalUsage?.rooms || []).slice(0, 8);

  return (
    <div className={`nf-usage ${dark ? 'dark' : ''}`}>
      <button
        type="button"
        className="nf-usage-chip"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        aria-label="مصرف توکن این گفتگو، مصرف کل و حالت حافظه"
        title={roomId
          ? `این گفتگو: ${compactNumber(Number(chipUsage?.total_tokens || 0))} توکن · ${chipPercent}% کش‌شده · کل برنامه: ${compactNumber(Number(totalUsage?.total_tokens || 0))} توکن`
          : `مصرف کل: ${compactNumber(Number(totalUsage?.total_tokens || 0))} توکن · ${chipPercent}% کش‌شده`}
      >
        <span className="nf-usage-ring" style={{ ['--p' as any]: `${percent}` }}><span /></span>
        <span className="nf-usage-main">
          <strong><Gauge size={12} /> Context {usage ? `${percent}%` : '—'}</strong>
          <small>{usage ? `${compactNumber(usage.used_tokens)} / ${compactNumber(usage.context_window)}${usage.estimated ? ' est.' : ''}` : 'optimizing'}</small>
        </span>
        <span className="nf-usage-sep" />
        <span className="nf-usage-main nf-usage-sub">
          <strong><Database size={12} /> {compactNumber(Number(chipUsage?.total_tokens || 0))} tokens</strong>
          <small>{chipRequests ? `${chipLabel} · ${chipPercent}% cached` : `${chipLabel} · no usage yet`}</small>
        </span>
        <span className={`nf-memory-dot ${memoryMode ? 'on' : 'off'}`} title={memoryMode ? 'Memory mode on' : 'Memory mode off'}><Brain size={12} /></span>
        <ChevronDown size={13} className={open ? 'rot' : ''} />
      </button>
      {open && (
        <div className="nf-usage-pop" role="dialog" aria-label="Usage details">
          <div className="nf-usage-pop-head">
            <strong>Context, room tokens &amp; total usage</strong>
            <button type="button" className="nf-mini-link" onClick={() => void refresh()}>Refresh</button>
          </div>
          {usage ? (
            <>
              <div className="nf-usage-bar"><span style={{ width: `${percent}%` }} /></div>
              <div className="nf-usage-grid">
                <div><small>Context window</small><strong>{percent}%</strong></div>
                <div><small>{usage.estimated ? 'Estimated context' : 'Last request context'}</small><strong>{compactNumber(usage.used_tokens)} / {compactNumber(usage.context_window)}</strong></div>
                <div><small>Model</small><strong title={usage.model}>{usage.model || 'not bound'}</strong></div>
                <div><small>Provider</small><strong>{usage.provider_name || 'not bound'}</strong></div>
              </div>
              <div className="nf-usage-note">
                {lastRequest
                  ? `آخرین درخواست این گفتگو ${compactNumber(lastRequest.input_tokens)} توکن ورودی داشت که ${compactNumber(lastRequest.cached_tokens)} توکن (${lastRequest.cache_hit_percent}%) از کش خوانده شد.`
                  : 'Context is optimized with compact summaries, stable prefixes and CLI session reuse. The context size is an estimate until the first measured request.'}
              </div>

              <div className="nf-usage-section">
                <div className="nf-usage-section-title">این گفتگو · This room</div>
                {roomUsage && Number(roomUsage.requests || 0) > 0 ? (
                  <>
                    <div className="nf-usage-kpis">
                      <div><small>Tokens</small><strong>{compactNumber(roomUsage.total_tokens)}</strong></div>
                      <div><small>Input</small><strong>{compactNumber(roomUsage.input_tokens)}</strong></div>
                      <div><small>Output</small><strong>{compactNumber(roomUsage.output_tokens)}</strong></div>
                      <div><small>Cached</small><strong>{compactNumber(roomUsage.cached_tokens)} · {cachedPercent(roomUsage)}%</strong></div>
                      <div><small>Requests</small><strong>{compactNumber(Number(roomUsage.requests || 0))}</strong></div>
                    </div>
                    <div className="nf-usage-note">Input tokens include the cached prompt prefix. Cache hit rate = cached prompt tokens ÷ all input tokens.</div>
                  </>
                ) : <div className="nf-usage-empty">هنوز مصرفی برای این گفتگو ثبت نشده است.</div>}
              </div>

              <div className="nf-usage-section">
                <div className="nf-usage-section-title">مصرف کل برنامه · All rooms</div>
                {totalUsage && (
                  <div className="nf-usage-kpis">
                    <div><small>Total</small><strong>{compactNumber(totalUsage.total_tokens)}</strong></div>
                    <div><small>Input</small><strong>{compactNumber(totalUsage.input_tokens)}</strong></div>
                    <div><small>Output</small><strong>{compactNumber(totalUsage.output_tokens)}</strong></div>
                    <div><small>Cached</small><strong>{compactNumber(totalUsage.cached_tokens)} · {cachedPercent(totalUsage)}%</strong></div>
                    <div><small>Requests</small><strong>{compactNumber(Number(totalUsage.requests || 0))}</strong></div>
                  </div>
                )}
                {rooms.length > 0 && (
                  <div className="nf-usage-rooms">
                    {rooms.map((room) => (
                      <div className="nf-usage-room-row" key={room.room_id}>
                        <span className="nf-usage-room-name" title={`${room.project_name ? `${room.project_name} / ` : ''}${room.room_name}`}>{room.project_name ? `${room.project_name} / ` : ''}{room.room_name}</span>
                        <span className="nf-usage-room-num">{compactNumber(room.total_tokens)} tok · {cachedPercent(room as unknown as UsageSummary)}% cached</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="nf-usage-section">
                <div className="nf-usage-section-title">Providers</div>
                {(!totalUsage || totalUsage.providers.length === 0) && <div className="nf-usage-empty">No external model tokens recorded yet in this Studio data folder.</div>}
                {(totalUsage?.providers || []).map((provider) => (
                  <div className="nf-usage-row" key={provider.provider_id}>
                    <span>{provider.provider_name}</span>
                    <span>{compactNumber(provider.total_tokens)} tok · {provider.requests} req · {cachedPercent(provider as unknown as UsageSummary)}% cached</span>
                  </div>
                ))}
              </div>
              <div className="nf-usage-note">Numbers come from measured provider/CLI usage when reported; CLIs that report nothing are labelled estimated. Cached tokens are never invented.</div>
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
