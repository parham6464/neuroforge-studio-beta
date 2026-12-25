import { useEffect, useRef, useState } from 'react';
import { Terminal } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import '@xterm/xterm/css/xterm.css';
import { PlugZap, RotateCw } from 'lucide-react';
import { TOKEN } from '../lib/api';

export function TerminalPane({ projectId, active = true }: { projectId: string; active?: boolean }) {
  const hostRef = useRef<HTMLDivElement>(null);
  const termRef = useRef<Terminal | null>(null);
  const fitRef = useRef<FitAddon | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const bufferRef = useRef('');
  const [status, setStatus] = useState<'connecting' | 'ready' | 'closed' | 'error'>('connecting');
  const [nonce, setNonce] = useState(0);
  const [cwd, setCwd] = useState('');

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return undefined;
    const term = new Terminal({
      convertEol: true,
      cursorBlink: true,
      fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
      fontSize: 13,
      lineHeight: 1.3,
      scrollback: 4000,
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
    setStatus('connecting');
    const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
    const ws = new WebSocket(`${proto}://${window.location.host}/api/projects/${projectId}/terminal?token=${encodeURIComponent(TOKEN)}`);
    wsRef.current = ws;
    ws.onopen = () => {
      setStatus('ready');
    };
    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(String(event.data || '{}'));
        if (data.type === 'output') {
          term.write(`${String(data.data ?? '').replace(/\r?\n/g, '\r\n')}\r\n`);
        } else if (data.type === 'ready') {
          setCwd(String(data.cwd || ''));
          term.write(`\x1b[36m✓ ${String(data.note || 'Terminal connected')}\x1b[0m\r\n\x1b[90m${data.cwd || ''} · ${data.shell || ''}\x1b[0m\r\n\r\n`);
        } else if (data.type === 'exit') {
          term.write('\r\n\x1b[33m[shell exited — press Reconnect]\x1b[0m\r\n');
          setStatus('closed');
        }
      } catch {
        term.write(String(event.data || ''));
      }
    };
    ws.onerror = () => {
      setStatus('error');
      term.write('\r\n\x1b[31m[terminal connection error]\x1b[0m\r\n');
    };
    ws.onclose = () => {
      if (wsRef.current === ws) setStatus((current) => (current === 'error' ? current : 'closed'));
    };
    const disposable = term.onData((data) => {
      if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return;
      if (data === '\r') {
        term.write('\r\n');
        const line = bufferRef.current;
        bufferRef.current = '';
        wsRef.current.send(JSON.stringify({ type: 'input', line }));
        return;
      }
      if (data === '\u007f') {
        if (bufferRef.current.length > 0) {
          bufferRef.current = bufferRef.current.slice(0, -1);
          term.write('\b \b');
        }
        return;
      }
      if (data === '\u0003') {
        term.write('^C\r\n');
        bufferRef.current = '';
        wsRef.current.send(JSON.stringify({ type: 'input', line: '' }));
        return;
      }
      if (data.startsWith('\u001b')) return; // arrow keys / escape sequences are not line-edited in basic shell mode
      if (data >= ' ') {
        bufferRef.current += data;
        term.write(data);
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
        <span className="nf-term-status">{status === 'ready' ? 'connected · real shell in project folder' : status === 'connecting' ? 'connecting…' : status === 'closed' ? 'closed' : 'error'}</span>
        {cwd && <span className="nf-term-cwd mono" title={cwd}>{cwd}</span>}
        <button type="button" className="nf-term-btn" onClick={() => setNonce((value) => value + 1)} title="Reconnect terminal">
          {status === 'closed' || status === 'error' ? <PlugZap size={13} /> : <RotateCw size={13} />} Reconnect
        </button>
      </div>
      <div className="nf-term-host" ref={hostRef} />
    </div>
  );
}
