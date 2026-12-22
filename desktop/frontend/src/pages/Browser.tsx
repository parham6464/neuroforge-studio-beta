import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, Camera, ExternalLink, Globe, Home, Loader2, Maximize2, Minimize2, RefreshCw, Search, ShieldCheck } from 'lucide-react';
import { formatError, post } from '../lib/api';
import { usePageFullscreen } from '../hooks/usePageFullscreen';
import { useStudio } from '../state/StudioContext';
import { Badge, Button, ErrorNotice, PageHeader } from '../components/ui';

const START_HTML = `<!doctype html><html><head><meta charset="utf-8"><style>
body{margin:0;font-family:Segoe UI,system-ui,sans-serif;background:#0a1220;color:#e7f1ff;display:grid;place-items:center;height:100vh;background-image:radial-gradient(circle at 30% 20%,rgba(75,166,255,.22),transparent 45%),radial-gradient(circle at 75% 80%,rgba(123,108,255,.18),transparent 45%);}
main{max-width:560px;text-align:center;padding:32px}h1{font-size:28px;margin:12px 0 8px}p{color:#9db2cf;line-height:1.7;margin:0 0 18px}
.badge{display:inline-block;border:1px solid rgba(92,220,255,.35);color:#7de3ff;border-radius:999px;padding:4px 12px;font-size:12px;letter-spacing:.08em;text-transform:uppercase}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:18px}.card{border:1px solid rgba(255,255,255,.12);background:rgba(255,255,255,.04);border-radius:12px;padding:12px;font-size:12px;color:#b9cbe5}
</style></head><body><main><span class="badge">Studio Browser</span><h1>NeuroForge Studio Beta · Built-in Browser</h1><p>Type any address above to browse, log in to a service for an agent, or run a visual test. Screenshots are saved to Studio evidence.</p><div class="grid"><div class="card">Persistent login cookies</div><div class="card">Visual test screenshots</div><div class="card">OAuth redirects stay inside</div></div></main></body></html>`;
const START_URL = `data:text/html;charset=utf-8,${encodeURIComponent(START_HTML)}`;

function displayableUrl(input: string): string {
  const value = String(input || '').trim();
  return /^https?:\/\//i.test(value) ? value : '';
}

function normalizeUrl(input: string): string {
  const raw = input.trim();
  if (!raw) return '';
  if (/^https?:\/\//i.test(raw)) return raw;
  if (/^[\w-]+(\.[\w-]+)+(\/.*)?$/.test(raw)) return `https://${raw}`;
  return `https://www.google.com/search?q=${encodeURIComponent(raw)}`;
}

export function BrowserPage() {
  const { browserUrl, openBrowser, notify } = useStudio();
  const fullscreen = usePageFullscreen();
  const initialUrl = displayableUrl(browserUrl);
  const [address, setAddress] = useState(initialUrl);
  const [target, setTarget] = useState(initialUrl || START_URL);
  const [currentUrl, setCurrentUrl] = useState(initialUrl);
  const [title, setTitle] = useState('Studio Browser');
  const [loading, setLoading] = useState(false);
  const [canBack, setCanBack] = useState(false);
  const [canFwd, setCanFwd] = useState(false);
  const [shotBusy, setShotBusy] = useState(false);
  const [savedPath, setSavedPath] = useState('');
  const [error, setError] = useState('');
  const webviewRef = useRef<any>(null);
  // Electron 38's <webview> does not record navigation history (both goBack()
  // and navigationHistory.canGoBack() are no-ops), so Studio keeps its own
  // small history stack and navigates with webview.loadURL().
  const historyRef = useRef<string[]>([]);
  const historyIndexRef = useRef(-1);
  const pendingNavRef = useRef<{ url: string; index: number } | null>(null);
  const electron = typeof window !== 'undefined' && Boolean((window as any).studio?.isElectron && (window as any).studio?.captureBrowser);

  const syncHistoryButtons = () => {
    setCanBack(historyIndexRef.current > 0);
    setCanFwd(historyIndexRef.current >= 0 && historyIndexRef.current < historyRef.current.length - 1);
  };

  const rememberUrl = (raw: unknown) => {
    const safe = displayableUrl(String(raw || ''));
    if (safe) {
      setCurrentUrl(safe);
      setAddress(safe);
    }
  };

  const recordVisit = (raw: unknown) => {
    const safe = displayableUrl(String(raw || ''));
    if (!safe) return;
    const pending = pendingNavRef.current;
    if (pending) {
      // Back/Forward or a redirect started by Studio: keep the entry index and
      // update the stored URL to the final address.
      historyRef.current[pending.index] = safe;
      syncHistoryButtons();
      return;
    }
    if (historyIndexRef.current >= 0 && historyRef.current[historyIndexRef.current] === safe) return;
    historyRef.current = [...historyRef.current.slice(0, historyIndexRef.current + 1), safe];
    historyIndexRef.current = historyRef.current.length - 1;
    syncHistoryButtons();
  };

  useEffect(() => {
    const safe = displayableUrl(browserUrl);
    if (safe) {
      setAddress(safe);
      setTarget(safe);
      setCurrentUrl(safe);
    }
  }, [browserUrl]);

  useEffect(() => {
    const node = webviewRef.current;
    if (!electron || !node || typeof node.addEventListener !== 'function') return;
    const onStart = () => setLoading(true);
    const onStop = () => {
      setLoading(false);
      pendingNavRef.current = null;
      try {
        rememberUrl(node.getURL?.());
        const pageTitle = node.getTitle?.();
        if (pageTitle) setTitle(pageTitle);
      } catch {
        /* ignore */
      }
    };
    const onNavigate = (event: any) => {
      const url = event?.url || '';
      rememberUrl(url);
      recordVisit(url);
    };
    const onTitle = (event: any) => setTitle(event?.title || 'Studio Browser');
    node.addEventListener('did-start-loading', onStart);
    node.addEventListener('did-stop-loading', onStop);
    node.addEventListener('did-navigate', onNavigate);
    node.addEventListener('did-navigate-in-page', onNavigate);
    node.addEventListener('page-title-updated', onTitle);
    return () => {
      node.removeEventListener('did-start-loading', onStart);
      node.removeEventListener('did-stop-loading', onStop);
      node.removeEventListener('did-navigate', onNavigate);
      node.removeEventListener('did-navigate-in-page', onNavigate);
      node.removeEventListener('page-title-updated', onTitle);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [electron, target]);

  const go = (raw?: string) => {
    const normalized = normalizeUrl(raw ?? address);
    if (!normalized) return;
    setError('');
    setSavedPath('');
    setAddress(normalized);
    setCurrentUrl(normalized);
    if (normalized === target && webviewRef.current) {
      try {
        webviewRef.current.reload?.();
      } catch {
        /* ignore */
      }
    } else {
      setTarget(normalized);
      openBrowser(normalized);
    }
  };

  const goHome = () => {
    pendingNavRef.current = null;
    historyRef.current = [];
    historyIndexRef.current = -1;
    setCanBack(false);
    setCanFwd(false);
    setTarget(START_URL);
    setCurrentUrl('');
    setAddress('');
    setTitle('Studio Browser');
    setSavedPath('');
  };

  const nav = (direction: 'back' | 'forward') => {
    const node = webviewRef.current;
    if (!electron || !node) return;
    const nextIndex = historyIndexRef.current + (direction === 'back' ? -1 : 1);
    const nextUrl = historyRef.current[nextIndex];
    if (!nextUrl) return;
    historyIndexRef.current = nextIndex;
    pendingNavRef.current = { url: nextUrl, index: nextIndex };
    setError('');
    setSavedPath('');
    setAddress(nextUrl);
    setCurrentUrl(nextUrl);
    syncHistoryButtons();
    try {
      void node.loadURL(nextUrl);
    } catch {
      pendingNavRef.current = null;
    }
  };

  const reload = () => {
    try {
      webviewRef.current?.reload?.();
    } catch {
      /* ignore */
    }
  };

  const openExternal = () => {
    const url = displayableUrl(currentUrl) || displayableUrl(normalizeUrl(address));
    if (!url) return;
    (window as any).studio?.openExternal?.(url);
  };

  const screenshot = async () => {
    setShotBusy(true);
    setError('');
    try {
      const node = webviewRef.current;
      if (!node) throw new Error('The embedded browser is not ready yet.');
      const webContentsId = node.getWebContentsId?.();
      const dataUrl = await (window as any).studio.captureBrowser(webContentsId);
      if (!dataUrl || !String(dataUrl).startsWith('data:image/png;base64,')) throw new Error('Electron did not return a PNG screenshot.');
      const saved = await post<{ ok: boolean; path: string; bytes: number }>('/api/browser/screenshots', { data_url: dataUrl, url: currentUrl || address || target });
      setSavedPath(saved.path);
      notify(`Screenshot saved to Studio evidence (${saved.bytes} bytes).`, 'ok');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setShotBusy(false);
    }
  };

  const hasHttpPage = Boolean(displayableUrl(currentUrl) || displayableUrl(normalizeUrl(address)));

  return (
    <div className={`page nf-browser-page ${fullscreen.fullscreen ? 'nf-page-fullscreen' : ''}`} data-page-title={title}>
      <PageHeader
        title="Studio Browser"
        description="A real embedded browser inside the desktop app for visual tests, OAuth logins and pages an agent needs. Cookies persist between sessions; screenshots are saved in Studio evidence."
        actions={
          <>
            <Badge tone={electron ? 'ok' : 'warn'}>{electron ? 'Embedded Chromium ready' : 'Desktop app only'}</Badge>
            <Button onClick={() => void screenshot()} loading={shotBusy} disabled={!electron} title={electron ? 'Capture the current page as PNG evidence' : 'Screenshots require the NeuroForge Studio Beta desktop app'}><Camera size={14} /> Save screenshot</Button>
            <Button onClick={fullscreen.toggle} title={fullscreen.fullscreen ? 'Exit fullscreen (Esc)' : 'Fullscreen'} aria-label={fullscreen.fullscreen ? 'Exit fullscreen' : 'Enter fullscreen'}>{fullscreen.fullscreen ? <Minimize2 size={14} /> : <Maximize2 size={14} />} {fullscreen.fullscreen ? 'Exit fullscreen' : 'Fullscreen'}</Button>
          </>
        }
      />
      <ErrorNotice message={error} onDismiss={() => setError('')} />
      {!electron && (
        <div className="banner banner-warn">
          <ShieldCheck size={15} />
          <span>The embedded browser is available in the installed NeuroForge Studio Beta desktop app. You are viewing the web preview now, so the page area below is a placeholder; all browser logic and screenshot saving work in Electron.</span>
        </div>
      )}
      <div className="nf-browser-shell">
        <form
          className="nf-browser-bar"
          onSubmit={(event) => {
            event.preventDefault();
            go();
          }}
        >
          <button type="button" className="nf-icon-btn" onClick={() => nav('back')} aria-label="Back" title="Back" disabled={!electron || !canBack}><ArrowLeft size={16} /></button>
          <button type="button" className="nf-icon-btn" onClick={() => nav('forward')} aria-label="Forward" title="Forward" disabled={!electron || !canFwd}><ArrowRight size={16} /></button>
          <button type="button" className="nf-icon-btn" onClick={reload} aria-label="Reload" title="Reload" disabled={!electron}><RefreshCw size={15} /></button>
          <button type="button" className="nf-icon-btn" onClick={goHome} aria-label="Browser home" title="Start page"><Home size={15} /></button>
          <div className="nf-browser-url">
            <Globe size={14} />
            <input
              id="browser-url"
              value={address}
              onChange={(event) => setAddress(event.target.value)}
              placeholder="Enter a URL or search…"
              aria-label="Browser address"
              spellCheck={false}
            />
            {loading && <Loader2 size={14} className="spin" />}
          </div>
          <button type="button" className="nf-icon-btn" onClick={openExternal} aria-label="Open in external browser" title="Open in external browser" disabled={!hasHttpPage}><ExternalLink size={15} /></button>
          <Button size="sm" variant="primary" type="submit" aria-label="Open address"><Search size={13} /> Go</Button>
        </form>
        <div className="nf-browser-viewport">
          {electron ? (
            // @ts-expect-error Electron webview custom element
            <webview ref={webviewRef} src={target} partition="persist:studio-browser" allowpopups="true" style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', display: 'flex', flexDirection: 'column', border: 0, background: '#0a1220' }} />
          ) : (
            <div className="nf-browser-placeholder">
              <div className="nf-browser-placeholder-orb"><Globe size={30} /></div>
              <h2>Embedded Chromium browser</h2>
              <p>The desktop app opens web pages in an isolated persistent Chromium view. Log in to a provider or site there once, and the session stays available for agents and visual tests. Press “Save screenshot” to attach visual evidence to the Studio data folder.</p>
              <div className="nf-browser-placeholder-card mono">{currentUrl || 'Start page — enter a URL above'}</div>
            </div>
          )}
          {savedPath && <div className="nf-browser-saved" title={savedPath}>Saved: {savedPath}</div>}
        </div>
      </div>
    </div>
  );
}
