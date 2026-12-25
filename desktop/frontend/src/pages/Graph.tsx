import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Flame, GitCommitHorizontal, Maximize2, Network, RefreshCw, ZoomIn, ZoomOut } from 'lucide-react';
import { formatError, get, post } from '../lib/api';
import { useStudio, useStudioEvent } from '../state/StudioContext';
import { Button, ErrorNotice } from '../components/ui';

type GraphNode = {
  id: string;
  label: string;
  short: string;
  kind: string;
  language: string;
  indegree: number;
  outdegree: number;
  degree: number;
  hot: boolean;
  community: number;
  routes?: string[];
  models?: string[];
  symbols?: string[];
};

type GraphEdge = { source: string; target: string; kind: string; confidence: string; weight?: number; evidence?: string };

type GraphData = {
  ok: boolean;
  project: string;
  generated_at: string;
  fingerprint?: string;
  rebuilt?: boolean;
  cached?: boolean;
  engine?: string;
  approach?: string;
  stats: {
    files_total: number;
    files_shown: number;
    edges_shown: number;
    max_nodes: number;
    truncated: boolean;
    languages: Record<string, number>;
    communities: number;
    extracted_edges: number;
    inferred_edges: number;
  };
  nodes: GraphNode[];
  edges: GraphEdge[];
  hot_files: Array<{ path: string; label: string; indegree: number; outdegree: number; community: number; hot: boolean }>;
  god_nodes: Array<{ id: string; label: string; degree: number; indegree: number }>;
  communities: Array<{ id: number; label: string; size: number }>;
  blind_spots: string[];
  generated?: string;
};

type GitInfo = {
  status?: { is_repo?: boolean; branch?: string; head?: string; dirty?: boolean; clean?: boolean; changes?: Array<{ code: string; path: string }>; error?: string };
  identity?: { configured?: boolean; effective?: { name?: string; email?: string }; agent_like_identity?: boolean } | null;
  log?: { commits?: Array<{ sha: string; subject: string; author: string; date: string }> };
};

type PlacedNode = GraphNode & { x: number; y: number };

const W = 900;
const H = 640;

type GraphCacheEntry = { data: GraphData; lastBuiltAt: string; gitInfo: GitInfo | null };
const GRAPH_CACHE = new Map<string, GraphCacheEntry>();
function graphKey(g: GraphData): string {
  return `${g.project || ''}|${g.fingerprint || ''}|${(g as any).generated_at || ''}|${g.stats?.files_shown ?? ''}|${g.stats?.edges_shown ?? ''}`;
}

function parseDiffPaths(text: string): string[] {
  const out: string[] = [];
  for (const raw of String(text || '').split(/\r?\n/)) {
    let p = '';
    let m: RegExpMatchArray | null;
    if ((m = raw.match(/^diff --git a\/(.+?) b\/(.+)$/))) p = m[2];
    else if ((m = raw.match(/^\+\+\+ b\/(.+)$/))) p = m[1];
    else if ((m = raw.match(/^--- a\/(.+)$/))) p = m[1];
    else if ((m = raw.match(/^\*\*\* (?:Update|Add|Delete) File: (.+)$/))) p = m[1];
    else if ((m = raw.match(/^Index: (.+)$/))) p = m[1];
    if (p && p !== '/dev/null') {
      p = p.replace(/\\/g, '/').replace(/^\.\//, '');
      if (!out.includes(p)) out.push(p);
    }
  }
  return out;
}

function layoutGraph(data: GraphData): PlacedNode[] {
  const nodes: Array<GraphNode & { x: number; y: number; vx: number; vy: number }> = data.nodes.map((n, i) => {
    const a = i * 2.399963;
    const r = 22 * Math.sqrt(i + 1);
    return { ...n, x: W / 2 + Math.cos(a) * r * 1.25, y: H / 2 + Math.sin(a) * r * 0.82, vx: 0, vy: 0 };
  });
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const edges = data.edges.filter((e) => byId.has(e.source) && byId.has(e.target));
  if (edges.length === 0 && nodes.length > 0) {
    // No dependency edges yet (e.g. a folder of standalone files): show a readable grid instead of pushing
    // every isolated node to the canvas borders with the force layout.
    const cols = Math.max(1, Math.ceil(Math.sqrt(nodes.length * (W / H))));
    const rows = Math.max(1, Math.ceil(nodes.length / cols));
    const padX = 86;
    const padY = 74;
    const sorted = [...nodes].sort((a, b) => String(a.id).localeCompare(String(b.id)));
    return sorted.map((n, index) => {
      const col = index % cols;
      const row = Math.floor(index / cols);
      const x = cols === 1 ? W / 2 : padX + (col * (W - padX * 2)) / (cols - 1);
      const y = rows === 1 ? H / 2 : padY + (row * (H - padY * 2)) / (rows - 1);
      const { vx: _vx, vy: _vy, ...rest } = n;
      return { ...rest, x, y };
    });
  }
  const k = Math.sqrt((W * H) / Math.max(1, nodes.length)) * (nodes.length < 40 ? 0.34 : 0.78);
  const gravity = nodes.length < 40 ? 0.06 : 0.012;
  const iterations = nodes.length > 160 ? 70 : 140;
  for (let it = 0; it < iterations; it += 1) {
    const temp = (1 - it / iterations) * 28 + 1;
    for (const n of nodes) { n.vx = 0; n.vy = 0; }
    for (let i = 0; i < nodes.length; i += 1) {
      const a = nodes[i];
      for (let j = i + 1; j < nodes.length; j += 1) {
        const b = nodes[j];
        let dx = a.x - b.x;
        let dy = a.y - b.y;
        let d2 = dx * dx + dy * dy;
        if (d2 < 0.01) { dx = ((i * 7 + j) % 5) - 2 + 0.1; dy = ((i * 3 + j) % 7) - 3 + 0.1; d2 = dx * dx + dy * dy; }
        const d = Math.sqrt(d2);
        const rep = (k * k) / d;
        a.vx += (dx / d) * rep; a.vy += (dy / d) * rep;
        b.vx -= (dx / d) * rep; b.vy -= (dy / d) * rep;
      }
    }
    for (const e of edges) {
      const a = byId.get(e.source)!;
      const b = byId.get(e.target)!;
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const d = Math.max(0.01, Math.sqrt(dx * dx + dy * dy));
      const att = ((d * d) / k) * (e.confidence === 'INFERRED' ? 0.55 : 0.85);
      a.vx += (dx / d) * att; a.vy += (dy / d) * att;
      b.vx -= (dx / d) * att; b.vy -= (dy / d) * att;
    }
    for (const n of nodes) {
      n.vx += (W / 2 - n.x) * gravity;
      n.vy += (H / 2 - n.y) * gravity;
      const speed = Math.sqrt(n.vx * n.vx + n.vy * n.vy);
      const lim = Math.min(speed, temp);
      if (speed > 0) { n.x += (n.vx / speed) * lim; n.y += (n.vy / speed) * lim; }
      n.x = Math.max(34, Math.min(W - 34, n.x));
      n.y = Math.max(34, Math.min(H - 34, n.y));
    }
  }
  return nodes.map(({ vx: _vx, vy: _vy, ...rest }) => rest);
}

export function GraphPage() {
  const { projects, selectedProjectId, setSelectedProjectId, connected, notify } = useStudio();
  const initialProject = selectedProjectId || projects[0]?.id || '';
  const initialCache = initialProject ? GRAPH_CACHE.get(initialProject) : undefined;
  const [projectId, setProjectId] = useState(initialProject);
  const [data, setData] = useState<GraphData | null>(initialCache?.data ?? null);
  const [gitInfo, setGitInfo] = useState<GitInfo | null>(initialCache?.gitInfo ?? null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState<string | null>(null);
  const [diffText, setDiffText] = useState('');
  const [blast, setBlast] = useState<{ seeds: string[]; cone: string[]; edges: Array<[string, string]>; unknown: string[] } | null>(null);
  const [view, setView] = useState({ x: 0, y: 0, w: W, h: H });
  const [checkpointBusy, setCheckpointBusy] = useState(false);
  const [lastBuiltAt, setLastBuiltAt] = useState(initialCache?.lastBuiltAt ?? '');
  const svgRef = useRef<SVGSVGElement | null>(null);
  const dragRef = useRef<{ active: boolean; x: number; y: number }>({ active: false, x: 0, y: 0 });
  const inFlight = useRef(false);

  useEffect(() => {
    if (!projectId && projects.length) setProjectId(projects[0].id);
    if (projectId && !projects.some((p) => p.id === projectId) && projects.length) setProjectId(projects[0].id);
  }, [projects, projectId]);

  const lastKeyRef = useRef(initialCache ? graphKey(initialCache.data) : '');
  useEffect(() => {
    setSelected(null);
    setBlast(null);
    const cached = projectId ? GRAPH_CACHE.get(projectId) : undefined;
    if (cached) {
      // Re-opening the tab shows the cached graph immediately; the backend is checked quietly in the background.
      setData(cached.data);
      setGitInfo(cached.gitInfo || null);
      setLastBuiltAt(cached.lastBuiltAt);
      lastKeyRef.current = graphKey(cached.data);
    } else {
      setData(null);
      setGitInfo(null);
      setLastBuiltAt('');
      lastKeyRef.current = '';
    }
  }, [projectId]);

  const projectIdRef = useRef(projectId);
  projectIdRef.current = projectId;
  const pendingLoadRef = useRef<{ quiet?: boolean; force?: boolean } | null>(null);
  const loadRef = useRef<(opts?: { quiet?: boolean; force?: boolean }) => Promise<void>>(async () => undefined);

  const load = useCallback(async (opts: { quiet?: boolean; force?: boolean } = {}) => {
    if (!projectId || !connected) return;
    if (inFlight.current) {
      // Queue the newest request (e.g. user switched project) instead of dropping it.
      pendingLoadRef.current = opts;
      return;
    }
    const cachedEntry = GRAPH_CACHE.get(projectId);
    const quietLoad = Boolean(opts.quiet) || (Boolean(cachedEntry) && !opts.force);
    inFlight.current = true;
    if (!quietLoad) setLoading(true);
    try {
      // Auto mode: backend reuses the saved graph when no file changed and rebuilds automatically only after edits.
      // force=true (manual rebuild button) rebuilds regardless.
      const g = await get<GraphData & { rebuilt?: boolean; cached?: boolean; generated_at?: string }>(`/api/projects/${projectId}/graph?refresh=${opts.force ? 'true' : 'false'}`);
      if (projectIdRef.current !== projectId) return; // stale response after switching project
      const key = graphKey(g);
      const changed = key !== lastKeyRef.current;
      if (changed || opts.force) {
        lastKeyRef.current = key;
        setData(g);
        setSelected((cur) => (cur && g.nodes.some((n) => n.id === cur) ? cur : null));
      }
      if (!opts.quiet || changed || opts.force) {
        const built = (g as any).generated_at ? new Date(String((g as any).generated_at)).toLocaleTimeString('fa-IR') : new Date().toLocaleTimeString('fa-IR');
        setLastBuiltAt(built);
      }
      if (changed || opts.force) {
        const builtNow = (g as any).generated_at ? new Date(String((g as any).generated_at)).toLocaleTimeString('fa-IR') : new Date().toLocaleTimeString('fa-IR');
        GRAPH_CACHE.set(projectId, { data: g, lastBuiltAt: builtNow, gitInfo: cachedEntry?.gitInfo ?? GRAPH_CACHE.get(projectId)?.gitInfo ?? null });
      }
      setError('');
      if (changed || opts.force) {
        const gi = await get<GitInfo>(`/api/projects/${projectId}/git`).catch(() => null);
        if (gi && projectIdRef.current === projectId) {
          setGitInfo(gi);
          const latest = GRAPH_CACHE.get(projectId);
          if (latest) GRAPH_CACHE.set(projectId, { ...latest, gitInfo: gi });
        }
      }
    } catch (err) {
      if (!quietLoad) setError(formatError(err));
    } finally {
      inFlight.current = false;
      setLoading(false);
      const queued = pendingLoadRef.current;
      pendingLoadRef.current = null;
      if (queued) window.setTimeout(() => void loadRef.current(queued), 0);
    }
  }, [projectId, connected]);
  loadRef.current = load;

  // First open builds the graph once; later opens reuse the cache. Only project edits (auto signature) rebuild it.
  useEffect(() => {
    if (!projectId || !connected) return;
    void load({ quiet: GRAPH_CACHE.has(projectId) });
    const timer = window.setInterval(() => {
      if (typeof document !== 'undefined' && document.visibilityState === 'visible') void load({ quiet: true });
    }, 20000);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, connected, load]);

  useStudioEvent((event) => {
    if (!projectId) return;
    if (['run.updated', 'projects.changed', 'message.created', 'tasks.changed', 'audit.created'].includes(event.type)) {
      const status = String((event.payload as any)?.status || (event.payload as any)?.run?.status || '');
      if (event.type !== 'run.updated' || ['done', 'completed', 'failed', 'cancelled', 'idle'].includes(status)) {
        window.setTimeout(() => void load({ quiet: true }), 1200);
      }
    }
  });

  const placed = useMemo(() => (data ? layoutGraph(data) : []), [data]);
  const byId = useMemo(() => new Map(placed.map((n) => [n.id, n])), [placed]);
  const adjacency = useMemo(() => {
    const map = new Map<string, { out: GraphEdge[]; in: GraphEdge[] }>();
    for (const n of placed) map.set(n.id, { out: [], in: [] });
    for (const e of data?.edges || []) {
      map.get(e.source)?.out.push(e);
      map.get(e.target)?.in.push(e);
    }
    return map;
  }, [placed, data]);

  const maxIn = useMemo(() => Math.max(1, ...placed.map((n) => n.indegree)), [placed]);
  const radius = (n: GraphNode) => 3.4 + Math.sqrt(n.indegree / maxIn) * 10 + Math.min(4, n.outdegree * 0.35);

  const select = (id: string | null) => setSelected((cur) => (cur === id ? null : id));

  const analyzeDiff = (text = diffText) => {
    if (!data) return;
    const paths = parseDiffPaths(text);
    if (!paths.length) {
      notify('هیچ مسیر فایلی در diff پیدا نشد. یک diff استاندارد git بچسبان یا یکی از مثال‌ها را بزن.', 'error');
      setBlast(null);
      return;
    }
    const ids = new Set(data.nodes.map((n) => n.id));
    const byBase = new Map<string, string[]>();
    for (const n of data.nodes) {
      const key = n.short || n.id.split('/').pop() || '';
      const list = byBase.get(key) || [];
      list.push(n.id);
      byBase.set(key, list);
    }
    const reverse = new Map<string, string[]>();
    for (const e of data.edges) {
      const list = reverse.get(e.target) || [];
      list.push(e.source);
      reverse.set(e.target, list);
    }
    const seeds: string[] = [];
    const unknown: string[] = [];
    for (const raw of paths) {
      const p = raw.replace(/^[ab]\//, '');
      if (ids.has(p)) { if (!seeds.includes(p)) seeds.push(p); continue; }
      const hits = byBase.get(p.split('/').pop() || '') || [];
      if (hits.length === 1) { if (!seeds.includes(hits[0])) seeds.push(hits[0]); } else unknown.push(p);
    }
    if (!seeds.length) {
      setBlast(null);
      notify(`فایل‌های تغییرکرده در گراف نیستند: ${unknown.slice(0, 5).join('، ')}`, 'error');
      return;
    }
    const cone = new Set<string>();
    const levels = new Map<string, number>(seeds.map((s) => [s, 0]));
    const queue = [...seeds];
    const usedEdges: Array<[string, string]> = [];
    while (queue.length) {
      const t = queue.shift()!;
      const lv = levels.get(t) || 0;
      if (lv >= 6) continue;
      for (const src of reverse.get(t) || []) {
        usedEdges.push([src, t]);
        if (levels.has(src)) continue;
        levels.set(src, lv + 1);
        cone.add(src);
        queue.push(src);
      }
    }
    setBlast({ seeds, cone: [...cone], edges: usedEdges, unknown });
    setSelected((cur) => cur || seeds[0]);
    notify(`${seeds.length} فایل تغییرکرده → ${cone.size} فایل وابسته در مخروط اثر.`, 'info');
  };

  const applyZoom = (factor: number) => {
    setView((v) => {
      const nw = Math.max(180, Math.min(W * 2.4, v.w * factor));
      const nh = (nw * H) / W;
      const cx = v.x + v.w / 2;
      const cy = v.y + v.h / 2;
      return { x: cx - nw / 2, y: cy - nh / 2, w: nw, h: nh };
    });
  };

  const onWheel = (event: React.WheelEvent<SVGSVGElement>) => {
    event.preventDefault();
    const rect = svgRef.current?.getBoundingClientRect();
    if (!rect) return;
    const factor = event.deltaY > 0 ? 1.12 : 0.89;
    setView((v) => {
      const mx = v.x + ((event.clientX - rect.left) / Math.max(1, rect.width)) * v.w;
      const my = v.y + ((event.clientY - rect.top) / Math.max(1, rect.height)) * v.h;
      const nw = Math.max(180, Math.min(W * 2.4, v.w * factor));
      const nh = (nw * H) / W;
      return { x: mx - ((mx - v.x) * nw) / v.w, y: my - ((my - v.y) * nh) / v.h, w: nw, h: nh };
    });
  };

  const onPointerDown = (event: React.PointerEvent<SVGSVGElement>) => {
    if ((event.target as Element).closest('.cg-node')) return;
    dragRef.current = { active: true, x: event.clientX, y: event.clientY };
    svgRef.current?.setPointerCapture(event.pointerId);
  };

  const onPointerMove = (event: React.PointerEvent<SVGSVGElement>) => {
    if (!dragRef.current.active || !svgRef.current) return;
    const rect = svgRef.current.getBoundingClientRect();
    const dx = ((event.clientX - dragRef.current.x) * view.w) / Math.max(1, rect.width);
    const dy = ((event.clientY - dragRef.current.y) * view.h) / Math.max(1, rect.height);
    dragRef.current.x = event.clientX;
    dragRef.current.y = event.clientY;
    setView((v) => ({ ...v, x: v.x - dx, y: v.y - dy }));
  };

  const onPointerUp = () => { dragRef.current.active = false; };

  const checkpoint = async () => {
    if (!projectId) return;
    setCheckpointBusy(true);
    try {
      const res = await post<{ ok: boolean; sha?: string; error?: string; files_checkpointed?: number }>(`/api/projects/${projectId}/git/checkpoint`, {});
      if (res.ok) {
        notify(`چک‌پوینت Git ساخته شد: ${res.sha} (${res.files_checkpointed || 0} فایل) — فقط محلی، بدون push.`, 'ok');
        const gi = await get<GitInfo>(`/api/projects/${projectId}/git`).catch(() => null);
        if (gi) setGitInfo(gi);
      } else {
        notify(res.error || 'ساخت چک‌پوینت ممکن نشد.', 'error');
      }
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setCheckpointBusy(false);
    }
  };

  const selectedNode = selected ? byId.get(selected) || null : null;
  const selectedAdj = selected ? adjacency.get(selected) : undefined;
  const blastSeedSet = new Set(blast?.seeds || []);
  const blastConeSet = new Set(blast?.cone || []);
  const blastEdgeSet = new Set((blast?.edges || []).map(([a, b]) => `${a}\u0000${b}`));
  const sel = selectedNode ? { id: selectedNode.id, kind: selectedNode.kind, node: selectedNode } : null;

  return (
    <div className="page cg-page" data-page="causal-graph">
      <div className="cg-head">
        <div className="cg-brand">
          <div className="cg-mark"><Network size={20} /></div>
          <div>
            <div className="cg-eyebrow">CARTOGRAPHER · NEUROFORGE</div>
            <h1>Causal graph</h1>
            <p>هر فایل و هر import. روی یک گره کلیک کن تا همسایه‌هایش را ببینی. یک diff بچسبان تا «مخروط اثر» را ببینی — فایل‌های بالادستی که اگر تغییر باعث خطا شود، تحت تأثیر قرار می‌گیرند. یال‌ها EXTRACTED (import قطعی) یا INFERRED (حدس API) هستند؛ گراف خودکار و محلی ساخته می‌شود.</p>
          </div>
        </div>
        <div className="cg-tools">
          <select className="select" value={projectId} onChange={(event) => setProjectId(event.target.value)} aria-label="انتخاب پروژه برای گراف">
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <Button variant="primary" onClick={() => void load({ force: true })} loading={loading} data-build-graph title="ساخت دوبارهٔ گراف (فقط دستی؛ در حالت عادی گراف کش می‌شود و فقط بعد از تغییر فایل‌ها خودکار به‌روز می‌شود)">
            <RefreshCw size={14} /> ساخت / به‌روزرسانی گراف
          </Button>
          <Button onClick={() => void checkpoint()} loading={checkpointBusy} disabled={!gitInfo?.status?.is_repo} title={gitInfo?.status?.is_repo ? 'ثبت یک commit محلی با هویت موجود ریپو، بدون push' : 'این پروژه ریپوی Git نیست'} data-git-checkpoint>
            <GitCommitHorizontal size={14} /> چک‌پوینت Git
          </Button>
          <span className={`cg-live ${data ? 'on' : ''}`}><i /> {loading ? 'در حال بارگذاری…' : data ? `live · ${lastBuiltAt}` : 'offline'}</span>
        </div>
      </div>

      <ErrorNotice message={error} onDismiss={() => setError('')} />

      {gitInfo?.status?.is_repo && (
        <div className="cg-gitbar" data-git-bar>
          <span>Git: <b>{gitInfo.status.branch || '—'}</b> @ <code>{gitInfo.status.head || '—'}</code></span>
          <span>{gitInfo.status.dirty ? `تغییرات ذخیره‌نشده: ${(gitInfo.status.changes || []).length} فایل` : 'working tree تمیز است'}</span>
          {gitInfo.identity?.configured ? (
            <span>هویت commit: <b>{gitInfo.identity.effective?.name}</b> &lt;{gitInfo.identity.effective?.email}&gt; {gitInfo.identity.agent_like_identity && <em className="cg-warn">شبیه هویت ایجنت/ابزار — قبل از commit بررسی کن</em>}</span>
          ) : (
            <span className="cg-warn">هویت Git تنظیم نشده؛ NeuroForge هویت نمی‌سازد.</span>
          )}
        </div>
      )}

      {!projects.length && <div className="cg-empty-card">هنوز پروژه‌ای اضافه نشده است. اول از Workspace یک پروژه اضافه کن، بعد اینجا دکمهٔ «ساخت / به‌روزرسانی گراف» را بزن.</div>}

      {projects.length > 0 && !data && loading && (
        <div className="cg-empty-card" data-graph-loading>در حال بارگذاری گراف علّی برای پروژه… اگر گراف ذخیره نشده باشد همین حالا یک‌بار ساخته می‌شود (محلی و بدون LLM).</div>
      )}

      {data && (
        <div className="cg-grid">
          <div className="cg-col">
            <section className="cg-card">
              <h2>STATS</h2>
              <div className="cg-stats">
                <div><span>Files</span><b data-graph-files>{data.stats.files_total}</b></div>
                <div><span>Edges</span><b data-graph-edges>{data.stats.edges_shown}</b></div>
                <div><span>Shown</span><b>{data.stats.files_shown} / {data.stats.max_nodes}</b></div>
                <div><span>Inferred edges</span><b>{data.stats.inferred_edges}</b></div>
              </div>
            </section>
            <section className="cg-card">
              <h2>HOT FILES</h2>
              <div className="cg-muted" style={{ marginBottom: 8 }}>بیشترین indegree — فایل‌های باربر که تغییرشان بیشترین اثر را دارد.</div>
              <div className="cg-hotlist" data-hot-files>
                {data.hot_files.length === 0 && <div className="cg-muted">یالی پیدا نشد؛ گراف فقط فایل‌های جدا دارد.</div>}
                {data.hot_files.map((h) => (
                  <button type="button" key={h.path} className="cg-hot" onClick={() => select(h.path)} title={h.path}>
                    <Flame size={13} className="cg-flame" />
                    <span className="cg-hot-name">{h.label}</span>
                    <span className="cg-hot-count">{h.indegree}</span>
                  </button>
                ))}
              </div>
            </section>
            <section className="cg-card">
              <h2>SUBSYSTEMS</h2>
              {data.communities.slice(0, 10).map((c) => (
                <div className="cg-comm" key={c.id}><b title={c.label}>{c.label}</b><span>{c.size}</span></div>
              ))}
            </section>
          </div>

          <div className="cg-card cg-stage">
            <div className="cg-zoombar">
              <button type="button" onClick={() => applyZoom(0.82)} title="Zoom in" aria-label="Zoom in"><ZoomIn size={14} /></button>
              <button type="button" onClick={() => applyZoom(1.22)} title="Zoom out" aria-label="Zoom out"><ZoomOut size={14} /></button>
              <button type="button" onClick={() => setView({ x: 0, y: 0, w: W, h: H })} title="Fit" aria-label="Fit graph"><Maximize2 size={14} /></button>
            </div>
            <svg
              ref={svgRef}
              className="cg-svg"
              viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`}
              preserveAspectRatio="xMidYMid meet"
              role="img"
              aria-label="گراف علّی وابستگی فایل‌ها"
              onWheel={onWheel}
              onPointerDown={onPointerDown}
              onPointerMove={onPointerMove}
              onPointerUp={onPointerUp}
              data-causal-svg
            >
              <g>
                {data.edges.map((e, i) => {
                  const a = byId.get(e.source);
                  const b = byId.get(e.target);
                  if (!a || !b) return null;
                  let cls = `cg-edge ${e.confidence === 'INFERRED' ? 'inferred' : ''}`;
                  if (blast) {
                    if (blastEdgeSet.has(`${e.source}\u0000${e.target}`)) cls += ' blast';
                    else if (sel && (e.source === sel.id || e.target === sel.id)) cls += ' hot';
                    else cls += ' dim';
                  } else if (sel && (e.source === sel.id || e.target === sel.id)) cls += ' hot';
                  return <line key={`${e.source}-${e.target}-${e.kind}-${i}`} className={cls} x1={a.x} y1={a.y} x2={b.x} y2={b.y} />;
                })}
              </g>
              <g>
                {placed.map((n) => {
                  const isSeed = blastSeedSet.has(n.id);
                  const isCone = blastConeSet.has(n.id) && !isSeed;
                  const isSelected = sel?.id === n.id;
                  let fill = n.hot ? '#35d7c4' : '#4f86a8';
                  let stroke = '#08111f';
                  let sw = 1.5;
                  let r = radius(n);
                  if (blast) {
                    if (isSeed) { fill = '#ff6b5f'; stroke = '#ffd7d3'; sw = 2.2; r += 2; } else if (isCone) { fill = '#ff9a4d'; stroke = '#ffe0bd'; sw = 2; } else { fill = '#2d425e'; }
                  }
                  if (isSelected) { fill = '#ffd166'; stroke = '#fff4cf'; sw = 2.6; r = Math.max(r, radius(n) + 2.5); }
                  const showLabel = n.hot || isSeed || isCone || isSelected;
                  return (
                    <g
                      key={n.id}
                      className={`cg-node ${showLabel ? 'show-label' : ''}`}
                      transform={`translate(${n.x.toFixed(1)} ${n.y.toFixed(1)})`}
                      data-node-id={n.id}
                      onClick={(event) => { event.stopPropagation(); select(n.id); }}
                    >
                      <title>{`${n.id}\nimports: ${n.outdegree} · imported by: ${n.indegree} · ${n.language}`}</title>
                      <circle r={r} fill={fill} stroke={stroke} strokeWidth={sw} />
                      {showLabel && <text x={r + 4} y={4}>{n.label.length > 34 ? `…${n.label.slice(-33)}` : n.label}</text>}
                    </g>
                  );
                })}
              </g>
            </svg>
            <div className="cg-hint">اسکرول برای زوم · کشیدن پس‌زمینه برای جابه‌جایی · کلیک روی گره برای بررسی</div>
            <div className="cg-legend">
              <b>LEGEND</b>
              <span><i className="cg-dot" style={{ background: '#35d7c4' }} /> hot file (high indegree)</span>
              <span><i className="cg-dot" style={{ background: '#ffd166' }} /> selected</span>
              <span><i className="cg-dot" style={{ background: '#ff9a4d' }} /> blast cone</span>
              <span><i className="cg-dot" style={{ background: '#ff6b5f' }} /> seed (diff touches)</span>
              <span><i className="cg-dot" style={{ background: '#4f86a8' }} /> regular file · dashed = inferred</span>
            </div>
          </div>

          <div className="cg-col cg-right">
            <section className="cg-card" data-selected-card>
              <h2>{selectedNode ? selectedNode.short.toUpperCase() : 'NOTHING SELECTED'}</h2>
              {!selectedNode ? (
                <div className="cg-muted">روی هر گره در گراف یا هر فایل داغ در سمت چپ کلیک کن تا همسایه‌هایش را ببینی. یا پایین یک diff بچسبان تا مخروط اثر را ببینی.</div>
              ) : (
                <div data-selected-node={selectedNode.id}>
                  <div className="cg-path">{selectedNode.id}</div>
                  <div className="cg-kv">
                    <div><span>Imported by (dependents)</span><b>{selectedNode.indegree}</b></div>
                    <div><span>Imports (dependencies)</span><b>{selectedNode.outdegree}</b></div>
                    <div><span>Language / kind</span><b>{selectedNode.language} · {selectedNode.kind}</b></div>
                    <div><span>Subsystem</span><b>{data.communities.find((c) => c.id === selectedNode.community)?.label || `group ${selectedNode.community}`}</b></div>
                    <div><span>Hottest path</span><b>{selectedNode.hot ? 'yes' : 'no'}</b></div>
                  </div>
                  {(selectedNode.routes?.length || selectedNode.models?.length) ? (
                    <div className="cg-chips">
                      {selectedNode.routes?.map((r) => <span className="cg-chip" key={r}>{r}</span>)}
                      {selectedNode.models?.map((m) => <span className="cg-chip" key={m}>{m} model</span>)}
                    </div>
                  ) : null}
                  {selectedAdj?.in.length ? (
                    <>
                      <div className="cg-list-title">IMPORTED BY</div>
                      {selectedAdj.in.slice(0, 18).map((e, i) => (
                        <button type="button" className="cg-nbr" key={`in-${e.source}-${i}`} onClick={() => select(e.source)}>
                          <span className="cg-in">←</span> {e.source} <small>({e.kind}, {e.confidence})</small>
                        </button>
                      ))}
                    </>
                  ) : null}
                  {selectedAdj?.out.length ? (
                    <>
                      <div className="cg-list-title">IMPORTS</div>
                      {selectedAdj.out.slice(0, 18).map((e, i) => (
                        <button type="button" className="cg-nbr" key={`out-${e.target}-${i}`} onClick={() => select(e.target)}>
                          <span className="cg-out">→</span> {e.target} <small>({e.kind}, {e.confidence})</small>
                        </button>
                      ))}
                    </>
                  ) : null}
                </div>
              )}
            </section>

            <section className="cg-card cg-blast">
              <h2>BLAST A DIFF</h2>
              <div className="cg-muted" style={{ lineHeight: 1.65 }}>
                ببین اگر یک تغییر باعث باگ شود کدام فایل‌ها می‌شکنند.
                <br /><br /><b>چطور diff بگیرم؟</b> در ترمینال <code>git diff</code> یا <code>git diff HEAD~1</code> را اجرا کن و خروجی را کپی کن.
              </div>
              <div className="cg-list-title" style={{ marginTop: 10 }}>TRY AN EXAMPLE (CLICK TO LOAD)</div>
              <div className="cg-examples">
                {data.hot_files.slice(0, 4).map((h) => {
                  const sample = `diff --git a/${h.path} b/${h.path}\n--- a/${h.path}\n+++ b/${h.path}\n@@ -1 +1 @@\n-// old line\n+// changed line\n`;
                  return (
                    <button type="button" className="cg-ex" key={h.path} onClick={() => { setDiffText(sample); analyzeDiff(sample); }}>
                      <span>{h.label}</span><small>{h.indegree} importer{h.indegree === 1 ? '' : 's'} · click to load</small>
                    </button>
                  );
                })}
              </div>
              <textarea
                className="cg-textarea"
                aria-label="diff برای تحلیل مخروط اثر"
                placeholder="diff --git a/path/file.py b/path/file.py ..."
                value={diffText}
                onChange={(event) => setDiffText(event.target.value)}
                data-diff-input
              />
              <Button variant="primary" style={{ width: '100%', marginTop: 8 }} onClick={() => analyzeDiff()} data-analyze-diff>Analyze diff</Button>
              {blast && (
                <div className="cg-result" data-blast-result>
                  <b className="cg-ok">{blast.seeds.length} changed file(s)</b> → <b>{blast.cone.length} dependent file(s)</b>
                  {blast.unknown.length > 0 && <div className="cg-warn">Not indexed: {blast.unknown.slice(0, 6).join(', ')}</div>}
                  <div className="cg-muted" style={{ marginTop: 4 }}>قرمز = فایل‌های diff · نارنجی = مخروط اثر (فایل‌هایی که به آن‌ها وابسته‌اند)</div>
                </div>
              )}
            </section>
          </div>
        </div>
      )}
    </div>
  );
}
