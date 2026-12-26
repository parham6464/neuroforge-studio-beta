import { useCallback, useEffect, useRef, useState } from 'react';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';
import { PlugZap, RotateCw, Square } from 'lucide-react';
import { TOKEN } from '../lib/api';

// Latin runs (commands, paths, Ctrl+C) inside a Persian sentence are isolated LTR so the browser does not
// reorder them with the surrounding right-to-left text.
function renderHint(text: string) {
  return text.split(/([A-Za-z0-9][A-Za-z0-9 ._\-/:\\+()'"=*?%#~@$&|,<>\[\]]*)/g).map((part, index) => (
    /^[A-Za-z0-9]/.test(part) ? <code key={index} dir="ltr">{part}</code> : <span key={index}>{part}</span>
  ));
}

export function TerminalPane({ projectId, active = true }: { projectId: string; active?: boolean }) {
  const hostRef = useRef<HTMLDivElement>(null);
  const termRef = useRef<Terminal | null>(null);
  const fitRef = useRef<FitAddon | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const bufferRef = useRef('');
  const historyRef = useRef<string[]>([]);
  const historyIndexRef = useRef(-1);
  const [status, setStatus] = useState<'connecting' | 'ready' | 'closed' | 'error'>('connecting');
  const [nonce, setNonce] = useState(0);
  const [cwd, setCwd] = useState('');
  const [hint, setHint] = useState('');
  const [busy, setBusy] = useState(false);

  const sendInterrupt = useCallback(() => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    try {
      ws.send(JSON.stringify({ type: 'interrupt' }));
    } catch {
      /* ignore */
    }
  }, []);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return undefined;
    const term = new Terminal({
      convertEol: false,
      cursorBlink: true,
      fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
      fontSize: 13,
      lineHeight: 1.35,
      scrollback: 5000,
      theme: { background: '#070c17', foreground: '#d6e2f5', cursor: '#7dd3fc', selectionBackground: 'rgba(56,139,253,.35)', black: '#0b1020', brightBlack: '#64748b', green: '#86efac', brightGreen: '#4ade80', yellow: '#fcd34d', blue: '#7dd3fc', cyan: '#5eead4', red: '#fca5a5', magenta: '#c4b5fd' },
    });
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(host);
    try {
      fit.fit();
    } catch {
      /* host not measured yet */
    }
    termRef.current = term;
    fitRef.current = fit;
    bufferRef.current = '';
    historyIndexRef.current = -1;
    setBusy(false);
    setHint('');
    setStatus('connecting');
    const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
    const ws = new WebSocket(`${proto}://${window.location.host}/api/projects/${projectId}/terminal?token=${encodeURIComponent(TOKEN)}`);
    wsRef.current = ws;
    ws.onopen = () => {
      /* ready/prompt messages arrive from the server */
    };
    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(String(event.data || '{}'));
        if (data.type === 'output') {
          term.write(`${String(data.data ?? '').replace(/\r?\n/g, '\r\n')}\r\n`);
        } else if (data.type === 'prompt') {
          setBusy(false);
          term.write(String(data.prompt || ''));
        } else if (data.type === 'clear') {
          term.clear();
          term.write('\x1b[2J\x1b[H');
        } else if (data.type === 'ready') {
          setCwd(String(data.cwd || ''));
          setStatus('ready');
          // xterm cannot reorder right-to-left text, so the terminal itself only ever gets ASCII; the
          // Persian hint is rendered as HTML under the header (see .nf-term-hint).
          setHint(String(data.note || ''));
          term.write(`\x1b[36m✓ Terminal connected\x1b[0m\r\n\x1b[90m${data.cwd || ''} · ${data.shell || ''}\x1b[0m\r\n\r\n`);
        } else if (data.type === 'exit') {
          term.write('\r\n\x1b[33m[terminal session closed - press Reconnect]\x1b[0m\r\n');
          setStatus('closed');
          setBusy(false);
        }
      } catch {
        term.write(String(event.data || ''));
      }
    };
    ws.onerror = () => {
      setStatus('error');
      setBusy(false);
      term.write('\r\n\x1b[31m[terminal connection error]\x1b[0m\r\n');
    };
    ws.onclose = () => {
      if (wsRef.current === ws) setStatus((current) => (current === 'error' ? current : 'closed'));
    };

    const replaceLine = (next: string) => {
      const current = bufferRef.current;
      if (current.length > 0) term.write('\b \b'.repeat(current.length));
      bufferRef.current = next;
      if (next) term.write(next);
    };

    const disposable = term.onData((data) => {
      const sock = wsRef.current;
      if (!sock || sock.readyState !== WebSocket.OPEN) return;
      if (data === '\u001b[A' || data === '\u001b[B') {
        const history = historyRef.current;
        if (!history.length) return;
        if (data === '\u001b[A') {
          historyIndexRef.current = historyIndexRef.current < 0 ? history.length - 1 : Math.max(0, historyIndexRef.current - 1);
        } else {
          historyIndexRef.current = Math.min(history.length, historyIndexRef.current + 1);
          if (historyIndexRef.current >= history.length) {
            historyIndexRef.current = -1;
            replaceLine('');
            return;
          }
        }
        replaceLine(history[historyIndexRef.current] || '');
        return;
      }
      if (data.startsWith('\u001b')) return;
      for (const ch of Array.from(data)) {
        const code = ch.charCodeAt(0);
        if (ch === '\r' || ch === '\n') {
          term.write('\r\n');
          const line = bufferRef.current;
          bufferRef.current = '';
          historyIndexRef.current = -1;
          if (line.trim()) {
            historyRef.current.push(line);
            if (historyRef.current.length > 200) historyRef.current = historyRef.current.slice(-200);
          }
          setBusy(Boolean(line.trim()));
          try {
            sock.send(JSON.stringify({ type: 'input', line }));
          } catch {
            setBusy(false);
          }
          continue;
        }
        if (ch === '\u0003') {
          term.write('^C\r\n');
          bufferRef.current = '';
          setBusy(false);
          try {
            sock.send(JSON.stringify({ type: 'interrupt' }));
          } catch {
            /* ignore */
          }
          continue;
        }
        if (ch === '\u007f' || code === 8) {
          if (bufferRef.current.length > 0) {
            bufferRef.current = bufferRef.current.slice(0, -1);
            term.write('\b \b');
          }
          continue;
        }
        if (code >= 32) {
          bufferRef.current += ch;
          term.write(ch);
        }
      }
    });

    const onResize = () => {
      try {
        fit.fit();
      } catch {
        /* ignore */
      }
    };
    window.addEventListener('resize', onResize);
    const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(onResize) : null;
    observer?.observe(host);
    return () => {
      window.removeEventListener('resize', onResize);
      observer?.disconnect();
      disposable.dispose();
      try {
        ws.close();
      } catch {
        /* ignore */
      }
      term.dispose();
      termRef.current = null;
    };
  }, [projectId, nonce]);

  useEffect(() => {
    if (!active) return;
    window.setTimeout(() => {
      try {
        fitRef.current?.fit();
        termRef.current?.focus();
      } catch {
        /* ignore */
      }
    }, 60);
  }, [active]);

  return (
    <div className="nf-term-pane" data-testid="terminal-pane">
      <div className="nf-term-head">
        <span className={`nf-term-dot ${status}`} />
        <strong>Terminal</strong>
        <span className="nf-term-status">{status === 'ready' ? 'connected · real project shell' : status === 'connecting' ? 'connecting…' : status === 'closed' ? 'closed' : 'error'}</span>
        {cwd && <span className="nf-term-cwd mono" title={cwd}>{cwd}</span>}
        <span className="grow" />
        {busy && <span className="nf-term-running" data-testid="terminal-running">running…</span>}
        <button type="button" className="nf-term-btn" onClick={sendInterrupt} title="Send Ctrl+C to stop the running command" data-testid="terminal-interrupt" aria-label="Stop running command (Ctrl+C)">
          <Square size={12} /> Ctrl+C
        </button>
        <button type="button" className="nf-term-btn" onClick={() => setNonce((value) => value + 1)} title="Reconnect terminal">
          {status === 'closed' || status === 'error' ? <PlugZap size={13} /> : <RotateCw size={13} />} Reconnect
        </button>
      </div>
      {hint && (
        <div className="nf-term-hint" dir="rtl" data-testid="terminal-hint">
          {renderHint(hint)}
        </div>
      )}
      <div className="nf-term-host" ref={hostRef} data-testid="terminal-host" />
    </div>
  );
}
