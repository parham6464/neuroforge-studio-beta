import { useEffect, useState } from 'react';
import { Check, CircleHelp, LogIn, Send, ShieldAlert, X } from 'lucide-react';
import { formatError, get, post } from '../lib/api';
import type { Interaction } from '../lib/types';
import { useStudio } from '../state/StudioContext';
import { Button } from './ui';

export function InteractionCard({ initial, onDone, dark = false }: { initial: Interaction; onDone?: () => void; dark?: boolean }) {
  const { openBrowser, setPage, notify } = useStudio();
  const [interaction, setInteraction] = useState<Interaction>(initial);
  const [response, setResponse] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    setInteraction(initial);
  }, [initial]);

  useEffect(() => {
    if (!initial.room_id) return;
    let cancelled = false;
    get<Interaction>(`/api/interactions/${initial.id}`)
      .then((full) => {
        if (!cancelled && full && full.id) setInteraction((current) => ({ ...current, ...full }));
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [initial.id, initial.room_id]);

  const waiting = interaction.status === 'waiting';
  const openTarget = () => {
    const page = String(interaction.action?.page || '');
    if (page === 'integrations' || page === 'connectors') {
      setPage('connectors');
      return;
    }
    if (page === 'aihub' || /provider|deepseek|opencode|openai|z\.?ai|glm|custom/i.test(`${interaction.title} ${interaction.prompt}`)) {
      setPage('hub');
      return;
    }
    if (/^https?:\/\//i.test(interaction.url || '')) {
      openBrowser(interaction.url);
    } else {
      setPage('connectors');
    }
  };

  const resolve = async (decision: string, text = '') => {
    setBusy(true);
    setError('');
    try {
      const result = await post<{ interaction: Interaction; continuation_queued: boolean }>(`/api/interactions/${interaction.id}/respond`, { decision, response: text });
      setInteraction((current) => ({ ...current, ...(result.interaction || {}), status: result.interaction?.status || current.status }));
      setResponse('');
      notify(decision === 'deny' ? 'Request denied.' : decision === 'approve' ? 'Approved. Studio is running the action.' : 'Sent. The agent is continuing.', 'ok');
      onDone?.();
    } catch (err) {
      setError(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const kind = interaction.kind;
  const icon = kind === 'approval' ? <ShieldAlert size={16} /> : kind === 'login' ? <LogIn size={16} /> : <CircleHelp size={16} />;
  const statusLabel: Record<string, string> = { waiting: 'Waiting for you', answered: 'Answered', done: 'Done', approved: 'Approved', denied: 'Denied', cancelled: 'Cancelled' };

  return (
    <div className={`nf-interaction nf-interaction-${kind} ${dark ? 'dark' : ''} ${waiting ? 'waiting' : 'resolved'}`} data-interaction-id={interaction.id}>
      <div className="nf-interaction-head">
        <span className="nf-interaction-icon">{icon}</span>
        <div className="grow">
          <strong>{interaction.title || (kind === 'approval' ? 'Permission needed' : kind === 'login' ? 'Connection needed' : 'Question')}</strong>
          <div className="nf-interaction-state">{waiting ? 'Waiting for you' : statusLabel[interaction.status] || interaction.status}</div>
        </div>
      </div>
      <div className="nf-interaction-prompt">{interaction.prompt}</div>
      {!waiting && interaction.response && <div className="nf-interaction-response">Your answer: {interaction.response}</div>}
      {waiting && kind === 'question' && (
        <div className="nf-interaction-form">
          <textarea
            className="input"
            rows={2}
            value={response}
            onChange={(event) => setResponse(event.target.value)}
            placeholder="Type your answer…"
            aria-label="Answer the agent's question"
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey && response.trim()) {
                event.preventDefault();
                void resolve('answer', response.trim());
              }
            }}
          />
          <Button variant="accent" size="sm" loading={busy} disabled={!response.trim()} onClick={() => void resolve('answer', response.trim())}><Send size={13} /> Send answer</Button>
        </div>
      )}
      {waiting && kind === 'login' && (
        <div className="nf-interaction-actions">
          <Button variant="primary" size="sm" onClick={openTarget}><LogIn size={13} /> Open {String(interaction.action?.page || '').includes('aihub') ? 'AI Hub' : 'connection page'}</Button>
          <Button variant="accent" size="sm" loading={busy} onClick={() => void resolve('done')}><Check size={13} /> Done</Button>
          <Button variant="ghost" size="sm" loading={busy} onClick={() => void resolve('cancel')}><X size={13} /> Cancel</Button>
        </div>
      )}
      {waiting && kind === 'approval' && (
        <>
          <pre className="nf-interaction-command mono">{interaction.prompt}</pre>
          <div className="nf-interaction-actions">
            <Button variant="accent" size="sm" loading={busy} onClick={() => void resolve('approve')}><Check size={13} /> Approve &amp; run</Button>
            <Button variant="ghost" size="sm" loading={busy} onClick={() => void resolve('deny')}><X size={13} /> Deny</Button>
          </div>
        </>
      )}
      {error && <div className="nf-interaction-error" role="alert">{error}</div>}
    </div>
  );
}
