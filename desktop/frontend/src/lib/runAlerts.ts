// Windows/in-app run completion alerts: a short chime plus a desktop notification when real work finishes.

export type RunAlertKind = 'completed' | 'failed';

export interface RunAlertPayload {
  runId: string;
  kind: RunAlertKind;
  title: string;
  body: string;
  roomId: string;
  projectId: string;
}

export interface RunAlertText {
  title: string;
  body: string;
  toast: string;
}

const LIVE_RUN_STATUSES = new Set(['queued', 'running']);

/** Only a run that was actively working and then reached a terminal state triggers an alert. */
export function runAlertForTransition(previous: string | undefined, next: string | undefined): RunAlertKind | null {
  if (!previous || !next || previous === next) return null;
  if (!LIVE_RUN_STATUSES.has(previous)) return null;
  if (next === 'completed') return 'completed';
  if (next === 'failed') return 'failed';
  return null;
}

function cleanTitle(value: unknown): string {
  const text = String(value || '').replace(/\s+/g, ' ').trim();
  return text ? (text.length > 90 ? `${text.slice(0, 89)}…` : text) : '';
}

export function buildRunAlert(run: { title?: string }, kind: RunAlertKind, language = 'fa'): RunAlertText {
  const name = cleanTitle(run.title);
  const fa = String(language || '').toLowerCase().startsWith('fa');
  if (kind === 'failed') {
    return fa
      ? {
          title: 'کار ناموفق تمام شد',
          body: name ? `«${name}» کامل نشد؛ جزئیات را در اتاق ببین.` : 'کار کامل نشد؛ جزئیات را در اتاق ببین.',
          toast: name ? `کار ناموفق تمام شد: ${name}` : 'کار ناموفق تمام شد',
        }
      : {
          title: 'Work failed',
          body: name ? `"${name}" did not finish. Open the room for details.` : 'Work did not finish. Open the room for details.',
          toast: name ? `Work failed: ${name}` : 'Work failed',
        };
  }
  return fa
    ? {
        title: 'کار تمام شد',
        body: name ? `«${name}» کامل انجام شد.` : 'کار کامل انجام شد.',
        toast: name ? `کار تمام شد: ${name}` : 'کار تمام شد',
      }
    : {
        title: 'Work finished',
        body: name ? `"${name}" is complete.` : 'The work is complete.',
        toast: name ? `Work finished: ${name}` : 'Work finished',
      };
}

/** Play a soft three-note chime with Web Audio (works without bundling any audio asset). */
export function playCompletionChime(kind: RunAlertKind = 'completed'): boolean {
  try {
    const ctor = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!ctor) return false;
    const context = new ctor();
    const now = context.currentTime + 0.03;
    const master = context.createGain();
    master.gain.value = 0.16;
    master.connect(context.destination);
    const notes = kind === 'completed' ? [523.25, 659.25, 783.99] : [392.0, 329.63, 261.63];
    notes.forEach((frequency, index) => {
      const oscillator = context.createOscillator();
      const envelope = context.createGain();
      oscillator.type = 'sine';
      oscillator.frequency.value = frequency;
      const start = now + index * 0.14;
      envelope.gain.setValueAtTime(0.0001, start);
      envelope.gain.exponentialRampToValueAtTime(0.9, start + 0.03);
      envelope.gain.exponentialRampToValueAtTime(0.0001, start + 0.55);
      oscillator.connect(envelope);
      envelope.connect(master);
      oscillator.start(start);
      oscillator.stop(start + 0.6);
    });
    if (context.state === 'suspended') void context.resume().catch(() => undefined);
    window.setTimeout(() => {
      try {
        void context.close().catch(() => undefined);
      } catch {
        /* already closed */
      }
    }, 1500);
    return true;
  } catch {
    return false;
  }
}
