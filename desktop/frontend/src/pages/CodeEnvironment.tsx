import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle, ChevronDown, ChevronRight, CirclePlay, Code2, FileCode2, FilePlus2, Folder, FolderOpen, FolderPlus, FolderTree, Loader2, Maximize2, Minimize2, Pencil, Play, RefreshCw, Save, Search, Sparkles, SplitSquareHorizontal, Square, StopCircle, Trash2, Wand2, Wrench, X,
} from 'lucide-react';
import { formatError, get, post, put } from '../lib/api';
import { useStudio } from '../state/StudioContext';
import { CodeEditor, type CodeEditorHandle, type EditorCompletion, type EditorProblem } from '../components/CodeEditor';
import { TerminalPane } from '../components/TerminalPane';
import { Badge, Button, EmptyState, ErrorNotice, PageHeader } from '../components/ui';

type Entry = { path: string; name: string; type: 'file' | 'dir' | string };
type Tab = { path: string; name: string; content: string; savedContent: string; language: string; mtime: number | null; size: number };
type AiResult = { ok: boolean; mode?: string; explanation?: string; proposed_content?: string | null; diff?: string; has_edit?: boolean; error?: string; provider_id?: string; model?: string };
type RunState = { ok?: boolean; id?: string; label?: string; command?: string[]; cwd?: string; status?: string; running?: boolean; exit_code?: number | null; output?: string; error?: string };
type Framework = { id: string; name: string; language: string; evidence?: string[] };
type AnswerBlock = { title?: string; lines?: string[]; commands?: string[] };

function fileColorClass(name: string): string {
  const lower = name.toLowerCase();
  if (lower.startsWith('.')) {
    if (lower.includes('env')) return 'ft-env';
    if (lower.includes('git')) return 'ft-git';
    return 'ft-config';
  }
  const ext = lower.includes('.') ? lower.split('.').pop() || '' : '';
  if (['py', 'pyw', 'pyi'].includes(ext)) return 'ft-python';
  if (['js', 'mjs', 'cjs', 'jsx'].includes(ext)) return 'ft-js';
  if (['ts', 'tsx'].includes(ext)) return 'ft-ts';
  if (['html', 'htm', 'vue', 'svelte'].includes(ext)) return 'ft-html';
  if (['css', 'scss', 'sass', 'less'].includes(ext)) return 'ft-css';
  if (['json', 'jsonc'].includes(ext)) return 'ft-json';
  if (['md', 'mdx', 'txt', 'rst', 'log'].includes(ext)) return 'ft-md';
  if (['yml', 'yaml', 'toml', 'ini', 'cfg', 'conf'].includes(ext)) return 'ft-config';
  if (['sql', 'db', 'sqlite', 'sqlite3'].includes(ext)) return 'ft-db';
  if (['sh', 'bash', 'zsh', 'ps1', 'bat', 'cmd'].includes(ext)) return 'ft-shell';
  if (ext === 'php') return 'ft-php';
  if (ext === 'go') return 'ft-go';
  if (ext === 'rs') return 'ft-rust';
  if (['java', 'kt', 'kts', 'swift', 'cs'].includes(ext)) return 'ft-java';
  if (['c', 'h', 'cpp', 'hpp', 'cc', 'cxx'].includes(ext)) return 'ft-c';
  if (ext === 'rb') return 'ft-ruby';
  if (['xml', 'svg', 'plist'].includes(ext)) return 'ft-xml';
  if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'ico', 'bmp'].includes(ext)) return 'ft-image';
  if (['mp3', 'wav', 'ogg', 'mp4', 'webm', 'flac'].includes(ext)) return 'ft-media';
  return 'ft-default';
}

export function CodeEnvironmentPage() {
  const { selectedProject, selectedProjectId, notify } = useStudio();
  const [entries, setEntries] = useState<Entry[]>([]);
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  const [treeFilter, setTreeFilter] = useState('');
  const [tabs, setTabs] = useState<Tab[]>([]);
  const [activePath, setActivePath] = useState('');
  const [splitPath, setSplitPath] = useState('');
  const [problems, setProblems] = useState<EditorProblem[]>([]);
  const [diagNote, setDiagNote] = useState('');
  const [cursor, setCursor] = useState({ line: 1, col: 1, selection: 0 });
  const [lookup, setLookup] = useState<{ title: string; items: { path: string; line: number; col?: number; text?: string; kind?: string; name?: string }[] } | null>(null);
  const [rightTab, setRightTab] = useState<'ai' | 'run' | 'tools' | 'debug'>('ai');
  const [terminalOpen, setTerminalOpen] = useState(true);
  const [fullscreen, setFullscreen] = useState(false);
  const [loadingTree, setLoadingTree] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const [intel, setIntel] = useState<{ frameworks: Framework[]; completions: EditorCompletion[] }>({ frameworks: [], completions: [] });
  const mainRef = useRef<CodeEditorHandle>(null);
  const splitRef = useRef<CodeEditorHandle>(null);
  const lookupRef = useRef<HTMLDivElement>(null);

  // AI panel state
  const [aiInstruction, setAiInstruction] = useState('');
  const [aiBusy, setAiBusy] = useState(false);
  const [aiError, setAiError] = useState('');
  const [aiResult, setAiResult] = useState<AiResult | null>(null);

  // Run panel state
  const [runConfigs, setRunConfigs] = useState<any[]>([]);
  const [runMeta, setRunMeta] = useState<{ missing?: string[]; validation?: { ready?: boolean; message?: string }; policy?: any }>({});
  const [customCommand, setCustomCommand] = useState('');
  const [run, setRun] = useState<RunState | null>(null);
  const [runBusy, setRunBusy] = useState(false);

  // Debug panel state
  const [dbgMode, setDbgMode] = useState<'project' | 'file'>('project');
  const [dbgRunId, setDbgRunId] = useState('');
  const [dbgFile, setDbgFile] = useState('');
  const [dbgBreakpoints, setDbgBreakpoints] = useState('');
  const [dbgArgs, setDbgArgs] = useState('');
  const [dbgSession, setDbgSession] = useState('');
  const [dbgOutput, setDbgOutput] = useState('');
  const [dbgCommand, setDbgCommand] = useState('');
  const [dbgAlive, setDbgAlive] = useState(false);
  const [dbgBusy, setDbgBusy] = useState(false);

  // Toolchain panel state
  const [toolchain, setToolchain] = useState<any>(null);
  const [toolBusy, setToolBusy] = useState(false);
  const [overrideTool, setOverrideTool] = useState('python');
  const [overridePath, setOverridePath] = useState('');
  const [toolQuestion, setToolQuestion] = useState('');
  const [toolAnswer, setToolAnswer] = useState('');
  const [toolBlocks, setToolBlocks] = useState<AnswerBlock[]>([]);

  const activeTab = tabs.find((tab) => tab.path === activePath) || null;
  const splitTab = tabs.find((tab) => tab.path === splitPath) || null;

  const loadTree = useCallback(async () => {
    if (!selectedProjectId) return;
    setLoadingTree(true);
    try {
      const data = await get<{ entries: Entry[] }>(`/api/projects/${selectedProjectId}/nce/entries?include_hidden=true`);
      setEntries(Array.isArray(data.entries) ? data.entries : []);
      setError('');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setLoadingTree(false);
    }
  }, [selectedProjectId]);

  const loadRunConfigs = useCallback(async () => {
    if (!selectedProjectId) return;
    try {
      const data = await get<any>(`/api/projects/${selectedProjectId}/nce/run-configs`);
      setRunConfigs(Array.isArray(data.run_configs) ? data.run_configs : []);
      setRunMeta({ missing: data.missing || [], validation: data.validation || {}, policy: data.policy || '' });
    } catch (err) {
      setRunMeta({ validation: { ready: false, message: formatError(err) } });
    }
  }, [selectedProjectId]);

  const loadToolchain = useCallback(async (refresh = false) => {
    if (!selectedProjectId) return;
    setToolBusy(true);
    try {
      const data = await get<any>(`/api/projects/${selectedProjectId}/nce/toolchain?refresh=${refresh ? 'true' : 'false'}`);
      setToolchain(data);
      setError('');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setToolBusy(false);
    }
  }, [selectedProjectId]);

  useEffect(() => {
    setEntries([]);
    setTabs([]);
    setActivePath('');
    setSplitPath('');
    setProblems([]);
    setLookup(null);
    setRun(null);
    setDbgSession('');
    setDbgOutput('');
    setAiResult(null);
    setToolchain(null);
    setToolAnswer('');
    setToolBlocks([]);
    setIntel({ frameworks: [], completions: [] });
    if (!selectedProjectId) return;
    void loadTree();
    void loadRunConfigs();
  }, [selectedProjectId, loadTree, loadRunConfigs]);

  useEffect(() => {
    if (rightTab === 'tools' && selectedProjectId && !toolchain) void loadToolchain();
    if (rightTab === 'run' && selectedProjectId) void loadRunConfigs();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rightTab, selectedProjectId]);

  // Framework-aware intelligence (Django/Flask/FastAPI/React/Next/Vue/Express/Laravel + project symbols).
  useEffect(() => {
    if (!selectedProjectId) {
      setIntel({ frameworks: [], completions: [] });
      return undefined;
    }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      get<any>(`/api/projects/${selectedProjectId}/nce/intelligence${activePath ? `?path=${encodeURIComponent(activePath)}` : ''}`)
        .then((data) => {
          if (cancelled) return;
          setIntel({ frameworks: Array.isArray(data.frameworks) ? data.frameworks : [], completions: Array.isArray(data.completions) ? data.completions : [] });
        })
        .catch(() => undefined);
    }, 120);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [selectedProjectId, activePath, activeTab?.language]);

  // Default run configuration for whole-project debugging.
  useEffect(() => {
    if (!runConfigs.length || dbgRunId) return;
    const preferred = runConfigs.find((config) => config.id === 'python-main') || runConfigs.find((config) => config.language === 'python' || config.debug_supported) || runConfigs[0];
    if (preferred?.id) setDbgRunId(String(preferred.id));
  }, [runConfigs, dbgRunId]);

  useEffect(() => {
    if (!fullscreen) return undefined;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setFullscreen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [fullscreen]);

  // ---------------- files & tabs ----------------

  const openFile = useCallback(async (path: string) => {
    if (!selectedProjectId) return;
    const existing = tabs.find((tab) => tab.path === path);
    if (existing) {
      setActivePath(path);
      return;
    }
    setBusy(`open:${path}`);
    try {
      const data = await get<any>(`/api/projects/${selectedProjectId}/nce/file?path=${encodeURIComponent(path)}`);
      const normalized = String(data.content ?? '').replace(/\r\n/g, '\n');
      const tab: Tab = { path, name: data.name || path.split('/').pop() || path, content: normalized, savedContent: normalized, language: data.language || 'text', mtime: data.mtime ?? null, size: data.size ?? 0 };
      setTabs((current) => [...current, tab]);
      setActivePath(path);
      setError('');
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setBusy('');
    }
  }, [notify, selectedProjectId, tabs]);

  const updateTab = (path: string, patchValue: Partial<Tab>) => {
    setTabs((current) => current.map((tab) => (tab.path === path ? { ...tab, ...patchValue } : tab)));
  };

  const closeTab = (path: string) => {
    setTabs((current) => {
      const remaining = current.filter((tab) => tab.path !== path);
      if (activePath === path) setActivePath(remaining[0]?.path || '');
      if (splitPath === path) setSplitPath('');
      return remaining;
    });
  };

  const saveTab = useCallback(async () => {
    if (!selectedProjectId || !activeTab) return;
    if (activeTab.savedContent === activeTab.content) {
      notify('File is already saved.', 'ok');
      return;
    }
    setBusy('save');
    try {
      const res = await put<any>(`/api/projects/${selectedProjectId}/nce/file`, { path: activeTab.path, content: activeTab.content, expected_mtime: activeTab.mtime });
      updateTab(activeTab.path, { savedContent: activeTab.content, mtime: res.mtime ?? activeTab.mtime, size: res.size ?? activeTab.content.length });
      notify(`Saved ${activeTab.name}${res.created ? ' (created)' : ''}.`, 'ok');
      await loadTree();
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setBusy('');
    }
  }, [activeTab, loadTree, notify, selectedProjectId]);

  // editor Ctrl+S (global fallback when focus is outside CodeMirror)
  const saveRef = useRef(saveTab);
  saveRef.current = saveTab;
  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
        if (event.defaultPrevented) return;
        event.preventDefault();
        void saveRef.current();
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, []);

  const createEntry = async (kind: 'file' | 'dir') => {
    if (!selectedProjectId) return;
    const base = activeTab ? activeTab.path.split('/').slice(0, -1).join('/') : '';
    const suggested = base ? `${base}/` : '';
    const raw = window.prompt(kind === 'file' ? 'New file path (relative to project root):' : 'New folder path (relative to project root):', suggested);
    if (!raw || !raw.trim()) return;
    try {
      await post(`/api/projects/${selectedProjectId}/nce/entries`, { path: raw.trim(), kind: kind === 'dir' ? 'dir' : 'file', content: '' });
      await loadTree();
      if (kind === 'file') await openFile(raw.trim());
      notify(kind === 'file' ? `Created ${raw.trim()}.` : `Created folder ${raw.trim()}.`, 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  const renameEntry = async (entry: Entry) => {
    if (!selectedProjectId) return;
    const raw = window.prompt(`Rename or move ${entry.path} to:`, entry.path);
    if (!raw || !raw.trim() || raw.trim() === entry.path) return;
    try {
      await post(`/api/projects/${selectedProjectId}/nce/rename`, { from_path: entry.path, to_path: raw.trim() });
      await loadTree();
      const next = raw.trim();
      setTabs((current) => current.map((tab) => (tab.path === entry.path || tab.path.startsWith(`${entry.path}/`) ? { ...tab, path: next + tab.path.slice(entry.path.length), name: (next + tab.path.slice(entry.path.length)).split('/').pop() || tab.name } : tab)));
      if (activePath === entry.path || activePath.startsWith(`${entry.path}/`)) setActivePath(next + activePath.slice(entry.path.length));
      if (splitPath === entry.path || splitPath.startsWith(`${entry.path}/`)) setSplitPath(next + splitPath.slice(entry.path.length));
      notify(`Moved to ${next}.`, 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  const deleteEntry = async (entry: Entry) => {
    if (!selectedProjectId) return;
    if (!window.confirm(`Delete ${entry.path}${entry.type === 'dir' ? ' and everything inside it' : ''}? This cannot be undone from the editor.`)) return;
    try {
      await post(`/api/projects/${selectedProjectId}/nce/delete`, { path: entry.path, confirm: true });
      await loadTree();
      setTabs((current) => current.filter((tab) => !(tab.path === entry.path || tab.path.startsWith(`${entry.path}/`))));
      if (activePath === entry.path || activePath.startsWith(`${entry.path}/`)) setActivePath('');
      notify(`Deleted ${entry.path}.`, 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  // ---------------- diagnostics + format ----------------

  useEffect(() => {
    if (!selectedProjectId || !activeTab) {
      setProblems([]);
      setDiagNote('');
      return undefined;
    }
    const timer = window.setTimeout(async () => {
      try {
        const data = await post<any>(`/api/projects/${selectedProjectId}/nce/diagnostics`, { path: activeTab.path, content: activeTab.content });
        setProblems(Array.isArray(data.diagnostics) ? data.diagnostics : []);
        setDiagNote(String(data.note || ''));
      } catch {
        /* diagnostics are best-effort */
      }
    }, 550);
    return () => window.clearTimeout(timer);
  }, [activeTab?.path, activeTab?.content, selectedProjectId]);

  const formatActive = async () => {
    if (!selectedProjectId || !activeTab) return;
    setBusy('format');
    try {
      const data = await post<any>(`/api/projects/${selectedProjectId}/nce/format`, { path: activeTab.path, content: activeTab.content });
      if (data.ok && typeof data.content === 'string' && data.content !== activeTab.content) {
        updateTab(activeTab.path, { content: data.content });
        notify(`Formatted with ${data.formatter || 'formatter'}.`, 'ok');
      } else {
        notify(data.note || data.error || (data.content === activeTab.content ? 'Already formatted.' : 'No formatter available.'), data.ok ? 'ok' : 'error');
      }
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setBusy('');
    }
  };

  const wordAtCursor = () => {
    if (!activeTab) return '';
    const lines = activeTab.content.split('\n');
    const line = lines[Math.max(0, cursor.line - 1)] || '';
    const idx = Math.max(0, cursor.col - 1);
    const isWord = (ch: string) => /[\w$\u0600-\u06FF]/.test(ch);
    let start = idx;
    let end = idx;
    while (start > 0 && isWord(line[start - 1])) start -= 1;
    while (end < line.length && isWord(line[end])) end += 1;
    return line.slice(start, end);
  };

  const runLookup = async (mode: 'definition' | 'references') => {
    if (!selectedProjectId || !activeTab) return;
    const symbol = (mainRef.current?.getSelection() || '').trim().split(/\s+/)[0] || wordAtCursor();
    if (!symbol) {
      notify('Select a symbol or place the cursor on it first.', 'error');
      return;
    }
    try {
      const data = await get<any>(`/api/projects/${selectedProjectId}/nce/${mode}?symbol=${encodeURIComponent(symbol)}`);
      const items = Array.isArray(data.results) ? data.results : Array.isArray(data.items) ? data.items : Array.isArray(data.matches) ? data.matches : [];
      setLookup({ title: `${mode === 'definition' ? 'Definition' : 'References'} · ${symbol} (${items.length})`, items });
      window.setTimeout(() => lookupRef.current?.scrollIntoView({ block: 'nearest' }), 40);
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  // ---------------- AI ----------------

  const proposeAi = async (mode: 'edit' | 'explain' = 'edit') => {
    if (!selectedProjectId || !activeTab || !aiInstruction.trim()) return;
    setAiBusy(true);
    setAiError('');
    setAiResult(null);
    try {
      const selection = mainRef.current?.getSelection() || splitRef.current?.getSelection() || '';
      const result = await post<AiResult>(`/api/projects/${selectedProjectId}/nce/ai`, { path: activeTab.path, content: activeTab.content, instruction: aiInstruction.trim(), mode, selection, language: activeTab.language });
      setAiResult(result);
      if (!result.ok) setAiError(result.error || 'AI request failed.');
    } catch (err) {
      setAiError(formatError(err));
    } finally {
      setAiBusy(false);
    }
  };

  const applyAi = () => {
    if (!activeTab || !aiResult?.proposed_content) return;
    updateTab(activeTab.path, { content: aiResult.proposed_content });
    setAiResult((current) => (current ? { ...current, has_edit: false } : current));
    notify('AI change applied to the editor buffer — review it and press Save (Ctrl+S) to write it to disk.', 'ok');
  };

  // ---------------- run & debug ----------------

  const startRun = async (configId: string, command = '') => {
    if (!selectedProjectId) return;
    setRunBusy(true);
    try {
      const res = await post<RunState>(`/api/projects/${selectedProjectId}/nce/run`, command ? { custom_command: command } : { run_id: configId });
      if (res.ok === false) {
        setRun(res);
        notify(res.error || 'Run failed to start.', 'error');
        return;
      }
      setRun(res);
      if (res.id) pollRun(res.id);
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setRunBusy(false);
    }
  };

  const pollRun = (runId: string) => {
    if (!selectedProjectId) return;
    const tick = async (fromIndex = 0) => {
      try {
        const data = await get<RunState>(`/api/projects/${selectedProjectId}/nce/run/${runId}?from_index=${fromIndex}`);
        setRun(data);
        if (data.running) window.setTimeout(() => void tick(), 650);
      } catch {
        /* ignore transient poll errors */
      }
    };
    window.setTimeout(() => void tick(), 350);
  };

  const stopRun = async () => {
    if (!selectedProjectId || !run?.id) return;
    try {
      await post(`/api/projects/${selectedProjectId}/nce/run/${run.id}/stop`);
      await pollOnce(run.id);
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  const pollOnce = async (runId: string) => {
    if (!selectedProjectId) return;
    try {
      setRun(await get<RunState>(`/api/projects/${selectedProjectId}/nce/run/${runId}`));
    } catch {
      /* ignore */
    }
  };

  const startDebug = async () => {
    if (!selectedProjectId) return;
    setDbgBusy(true);
    setDbgOutput('');
    try {
      const breakpoints = dbgBreakpoints.split(/[\s,]+/).map((value) => Number.parseInt(value, 10)).filter((value) => Number.isFinite(value) && value > 0);
      const args = dbgArgs.trim() ? dbgArgs.trim().split(/\s+/) : [];
      const payload: Record<string, any> = { breakpoints, args, auto_continue: breakpoints.length === 0, run_id: '', file: '' };
      if (dbgMode === 'project') {
        if (!dbgRunId) {
          notify('پیکربندی اجرایی برای دیباگ پروژه پیدا نشد؛ از تب Run استفاده کن یا فایل Python را در حالت «یک فایل» انتخاب کن.', 'error');
          return;
        }
        payload.run_id = dbgRunId;
      } else {
        const file = (dbgFile || activeTab?.path || '').trim();
        if (!file || !/\.py$/i.test(file)) {
          notify('برای دیباگ یک فایل، یک فایل Python باز یا انتخاب کن؛ یا حالت «پروژه کامل» را بزن.', 'error');
          return;
        }
        payload.file = file;
      }
      const res = await post<any>(`/api/projects/${selectedProjectId}/nce/debug/start`, payload);
      if (res.session_id) {
        setDbgSession(res.session_id);
        setDbgAlive(Boolean(res.alive));
        setDbgOutput(String(res.output || res.new_output || ''));
        if (res.ok === false) notify(res.error || 'Debug session could not start.', 'error');
      } else {
        setDbgOutput(String(res.error || res.output || JSON.stringify(res)));
        notify(res.error || 'Debug session could not start.', 'error');
      }
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setDbgBusy(false);
    }
  };

  const sendDebug = async (command: string) => {
    if (!selectedProjectId || !dbgSession) return;
    setDbgBusy(true);
    try {
      const res = await post<any>(`/api/projects/${selectedProjectId}/nce/debug/command`, { session_id: dbgSession, command });
      setDbgOutput(String(res.output || res.new_output || ''));
      setDbgAlive(Boolean(res.alive));
      if (!res.alive) notify('Debug session ended.', 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setDbgBusy(false);
    }
  };

  const stopDebug = async () => {
    if (!selectedProjectId || !dbgSession) return;
    setDbgBusy(true);
    try {
      const res = await post<any>(`/api/projects/${selectedProjectId}/nce/debug/stop`, { session_id: dbgSession });
      setDbgAlive(false);
      setDbgOutput(String(res.output || ''));
      notify('نشست دیباگ متوقف شد.', 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setDbgBusy(false);
    }
  };

  // ---------------- toolchain ----------------

  const saveOverride = async (clear = false) => {
    if (!selectedProjectId) return;
    setToolBusy(true);
    try {
      const res = await post<any>(`/api/projects/${selectedProjectId}/nce/toolchain/config`, { tool_paths: { [overrideTool]: clear ? '' : overridePath.trim() } });
      if (res.ok === false) {
        notify(res.error || 'Could not save tool path.', 'error');
      } else {
        setToolchain(res.toolchain);
        setOverridePath('');
        notify(clear ? 'Manual override cleared.' : 'Manual tool path saved for this project (no PATH or system changes).', 'ok');
      }
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setToolBusy(false);
    }
  };

  const askToolAssistant = async () => {
    if (!selectedProjectId || !toolQuestion.trim()) return;
    setToolBusy(true);
    setToolAnswer('');
    setToolBlocks([]);
    try {
      const res = await post<any>(`/api/projects/${selectedProjectId}/nce/toolchain/assistant`, { text: toolQuestion.trim() });
      setToolAnswer(String(res.answer || res.text || JSON.stringify(res)));
      setToolBlocks(Array.isArray(res.blocks) ? res.blocks : []);
    } catch (err) {
      setToolAnswer(formatError(err));
    } finally {
      setToolBusy(false);
    }
  };

  // ---------------- tree view (proper nested hierarchy: children stay under their folder) ----------------

  const visibleTree = useMemo(() => {
    const filter = treeFilter.trim().toLowerCase();
    if (filter) {
      return [...entries]
        .filter((entry) => entry.path.toLowerCase().includes(filter))
        .sort((a, b) => a.path.localeCompare(b.path))
        .slice(0, 500)
        .map((entry) => ({ entry, depth: 0 }));
    }
    const byParent = new Map<string, Entry[]>();
    for (const entry of entries) {
      const idx = entry.path.lastIndexOf('/');
      const parent = idx >= 0 ? entry.path.slice(0, idx) : '';
      const list = byParent.get(parent) || [];
      list.push(entry);
      byParent.set(parent, list);
    }
    for (const list of byParent.values()) {
      list.sort((a, b) => (a.type === b.type ? a.name.localeCompare(b.name) : a.type === 'dir' ? -1 : 1));
    }
    const out: { entry: Entry; depth: number }[] = [];
    const walk = (parent: string, depth: number) => {
      for (const entry of byParent.get(parent) || []) {
        out.push({ entry, depth });
        if (out.length >= 2000) return;
        if (entry.type === 'dir' && !collapsed[entry.path]) walk(entry.path, depth + 1);
      }
    };
    walk('', 0);
    return out;
  }, [entries, collapsed, treeFilter]);

  if (!selectedProject) {
    return (
      <div className="page">
        <PageHeader title="Code Environment" description="Open a project to edit its files, use the terminal, run or debug the project, and manage its toolchain." />
        <EmptyState icon={<Code2 size={22} />} title="Open a project to start coding" description="NCE uses a real CodeMirror editor, the project's own folder, a real shell terminal, run configurations and Python pdb debugging — with no NeuroForge installation required in the target project." />
      </div>
    );
  }

  const policy = toolchain?.policy && typeof toolchain.policy === 'object' ? toolchain.policy : null;

  return (
    <div className={`page nf-code-page ${fullscreen ? 'nce-fullscreen' : ''}`} data-testid="code-page">
      <PageHeader
        title="Code Environment (NCE)"
        description={`Editor, terminal, run/debug and toolchain inside ${selectedProject.name}. Git stays optional; tools are discovered from the project first and nothing is installed or added to PATH automatically.`}
        actions={
          <>
            <Button onClick={() => setFullscreen((value) => !value)} data-testid="nce-fullscreen" title="تمام‌صفحه کردن صفحهٔ کد (Esc برای خروج)">
              {fullscreen ? <Minimize2 size={14} /> : <Maximize2 size={14} />} {fullscreen ? 'Exit full screen' : 'Full screen'}
            </Button>
            <Button onClick={() => void loadTree()} disabled={loadingTree}>{loadingTree ? <Loader2 size={14} className="spin" /> : <RefreshCw size={14} />} Refresh tree</Button>
            <Button onClick={() => setTerminalOpen((value) => !value)}>{terminalOpen ? 'Hide terminal' : 'Show terminal'}</Button>
          </>
        }
      />
      {error && <ErrorNotice message={error} onDismiss={() => setError('')} />}
      <div className={`nce-layout ${terminalOpen ? 'with-terminal' : ''}`}>
        {/* ---------------- file tree ---------------- */}
        <aside className="nce-side card" data-testid="nce-tree">
          <div className="nce-side-head">
            <strong><FolderTree size={14} /> Files</strong>
            <div className="nce-side-actions">
              <button type="button" className="nce-mini" title="New file" aria-label="New file" onClick={() => void createEntry('file')}><FilePlus2 size={14} /></button>
              <button type="button" className="nce-mini" title="New folder" aria-label="New folder" onClick={() => void createEntry('dir')}><FolderPlus size={14} /></button>
              <button type="button" className="nce-mini" title="Refresh tree" aria-label="Refresh tree" onClick={() => void loadTree()}><RefreshCw size={13} /></button>
            </div>
          </div>
          <div className="nce-side-search">
            <Search size={13} />
            <input value={treeFilter} onChange={(event) => setTreeFilter(event.target.value)} placeholder="Filter files…" aria-label="Filter files" />
            {treeFilter && <button type="button" onClick={() => setTreeFilter('')} aria-label="Clear file filter"><X size={12} /></button>}
          </div>
          <div className="nce-tree" role="tree" aria-label="Project files">
            {loadingTree && entries.length === 0 && <div className="nce-tree-empty"><Loader2 className="spin" size={14} /> Loading files…</div>}
            {!loadingTree && entries.length === 0 && <div className="nce-tree-empty">No files in this folder.</div>}
            {visibleTree.map(({ entry, depth }) => {
              const isDir = entry.type === 'dir';
              const isCollapsed = Boolean(collapsed[entry.path]);
              const isActive = entry.path === activePath;
              const colorClass = fileColorClass(entry.name);
              return (
                <div
                  key={entry.path}
                  className={`nce-tree-row ${isActive ? 'active' : ''} ${isDir ? 'dir' : 'file'}`}
                  style={{ paddingLeft: 8 + depth * 14 }}
                  role="treeitem"
                  aria-expanded={isDir ? !isCollapsed : undefined}
                  aria-selected={isActive}
                  data-path={entry.path}
                  data-depth={depth}
                  data-kind={isDir ? 'dir' : 'file'}
                  title={entry.path}
                >
                  <button
                    type="button"
                    className="nce-tree-main"
                    onClick={() => {
                      if (isDir) {
                        if (treeFilter) {
                          setTreeFilter('');
                        }
                        setCollapsed((current) => ({ ...current, [entry.path]: !current[entry.path] }));
                      } else {
                        void openFile(entry.path);
                      }
                    }}
                  >
                    {isDir ? (isCollapsed ? <ChevronRight size={12} /> : <ChevronDown size={12} />) : <span className="nce-tree-dot" />}
                    {isDir ? (isCollapsed ? <Folder size={13} className="ft-folder" /> : <FolderOpen size={13} className="ft-folder" />) : <FileCode2 size={13} className={colorClass} />}
                    <span className={`truncate ${isDir ? 'nce-dir-name' : `nce-file-name ${colorClass}`}`}>{entry.name}</span>
                  </button>
                  <span className="nce-tree-tools">
                    <button type="button" title={`Rename / move ${entry.path}`} aria-label={`Rename ${entry.path}`} onClick={() => void renameEntry(entry)}><Pencil size={11} /></button>
                    <button type="button" title={`Delete ${entry.path}`} aria-label={`Delete ${entry.path}`} onClick={() => void deleteEntry(entry)}><Trash2 size={11} /></button>
                  </span>
                </div>
              );
            })}
          </div>
        </aside>

        {/* ---------------- editor column ---------------- */}
        <section className="nce-center">
          <div className="nce-tabs" role="tablist" aria-label="Open files">
            {tabs.length === 0 && <span className="nce-tabs-empty">No file open — choose a file from the tree.</span>}
            {tabs.map((tab) => (
              <div key={tab.path} className={`nce-tab ${tab.path === activePath ? 'active' : ''} ${tab.content !== tab.savedContent ? 'dirty' : ''}`}>
                <button type="button" role="tab" aria-selected={tab.path === activePath} title={tab.path} onClick={() => setActivePath(tab.path)} onDoubleClick={() => { if (window.confirm(`Close ${tab.name}?`)) closeTab(tab.path); }}>
                  <FileCode2 size={12} className={fileColorClass(tab.name)} /> <span className={`truncate ${fileColorClass(tab.name)}`}>{tab.name}</span>{tab.content !== tab.savedContent && <span className="nce-dirty-dot" aria-label="Unsaved changes" />}
                </button>
                <button type="button" className="nce-tab-x" aria-label={`Close ${tab.name}`} onClick={() => closeTab(tab.path)}><X size={11} /></button>
              </div>
            ))}
          </div>

          <div className="nce-toolbar">
            <button type="button" className="nce-tool" onClick={() => void saveTab()} disabled={!activeTab || busy === 'save'} title="Save (Ctrl+S)"><Save size={13} /> Save</button>
            <button type="button" className="nce-tool" onClick={() => mainRef.current?.openSearch()} disabled={!activeTab} title="Find / Replace (Ctrl+F)"><Search size={13} /> Find</button>
            <button type="button" className="nce-tool" onClick={() => void formatActive()} disabled={!activeTab || busy === 'format'} title="Format document"><Wand2 size={13} /> Format</button>
            <button type="button" className="nce-tool" onClick={() => void runLookup('definition')} disabled={!activeTab} title="Go to definition of selected/cursor symbol"><Code2 size={13} /> Definition</button>
            <button type="button" className="nce-tool" onClick={() => void runLookup('references')} disabled={!activeTab} title="Find references"><Search size={13} /> References</button>
            <button type="button" className={`nce-tool ${splitPath ? 'active' : ''}`} onClick={() => setSplitPath(splitPath ? '' : (tabs.find((tab) => tab.path !== activePath)?.path || ''))} disabled={!activeTab} title="Split editor"><SplitSquareHorizontal size={13} /> Split</button>
            {splitPath && (
              <select className="nce-tool nce-select" aria-label="Split editor file" value={splitPath} onChange={(event) => setSplitPath(event.target.value)}>
                {tabs.filter((tab) => tab.path !== activePath).map((tab) => <option key={tab.path} value={tab.path}>{tab.name}</option>)}
              </select>
            )}
            <span className="grow" />
            <span className="nce-frameworks" data-testid="nce-frameworks" aria-label="Detected frameworks">
              {intel.frameworks.slice(0, 4).map((fw) => <span key={fw.id} className="nce-fw-chip" title={(fw.evidence || []).join(' · ')}>{fw.name}</span>)}
            </span>
            {activeTab && <span className="nce-cursor mono">Ln {cursor.line}, Col {cursor.col}{cursor.selection ? ` · ${cursor.selection} selected` : ''} · {activeTab.language}</span>}
          </div>

          <div className="nce-editors">
            {!activeTab && (
              <div className="nce-editor-empty">
                <Code2 size={30} />
                <strong>No file open</strong>
                <span>Select a file in the tree to edit it with syntax highlighting, autocomplete, diagnostics and find/replace.</span>
              </div>
            )}
            {activeTab && (
              <div className="nce-editor-pane" data-testid="nce-main-editor-pane">
                <CodeEditor
                  key={`main:${activeTab.path}`}
                  ref={mainRef}
                  value={activeTab.content}
                  language={activeTab.language}
                  path={activeTab.path}
                  completions={intel.completions}
                  onChange={(value) => updateTab(activeTab.path, { content: value })}
                  onSave={() => void saveTab()}
                  onCursor={setCursor}
                  problems={problems}
                />
              </div>
            )}
            {activeTab && splitTab && (
              <div className="nce-editor-pane nce-editor-split" data-testid="nce-split-editor-pane">
                <div className="nce-split-head"><span className="truncate">{splitTab.path}</span></div>
                <CodeEditor
                  key={`split:${splitTab.path}`}
                  ref={splitRef}
                  value={splitTab.content}
                  language={splitTab.language}
                  path={splitTab.path}
                  completions={intel.completions}
                  onChange={(value) => updateTab(splitTab.path, { content: value })}
                  onSave={() => { setActivePath(splitTab.path); window.setTimeout(() => void saveRef.current(), 0); }}
                  problems={[]}
                />
              </div>
            )}
          </div>

          {/* problems / lookup strip */}
          <div className="nce-problems" data-testid="nce-problems">
            <div className="nce-problems-head">
              <strong><AlertTriangle size={13} /> Problems</strong>
              <Badge tone={problems.length ? 'danger' : 'ok'}>{problems.length}</Badge>
              {diagNote && <span className="nce-note truncate" title={diagNote}>{diagNote}</span>}
            </div>
            {problems.length > 0 && (
              <div className="nce-problem-list">
                {problems.slice(0, 40).map((problem, index) => (
                  <button
                    type="button"
                    key={`${problem.line}:${problem.col}:${index}`}
                    className={`nce-problem ${problem.severity || 'error'}`}
                    onClick={() => mainRef.current?.jumpToLine(problem.line, problem.col)}
                  >
                    <span className="mono">Ln {problem.line}:{problem.col}</span> <span className="truncate">{problem.message}</span>
                    {problem.source && <small>{problem.source}</small>}
                  </button>
                ))}
              </div>
            )}
            {lookup && (
              <div className="nce-lookup" ref={lookupRef} data-testid="nce-lookup">
                <div className="row-between">
                  <strong>{lookup.title}</strong>
                  <button type="button" className="nce-mini" onClick={() => setLookup(null)} aria-label="Close lookup"><X size={12} /></button>
                </div>
                {lookup.items.length === 0 && <div className="text-xs text-muted">No matches found in the project.</div>}
                {lookup.items.slice(0, 40).map((item, index) => (
                  <button
                    type="button"
                    key={`${item.path}:${item.line}:${index}`}
                    className="nce-lookup-item"
                    onClick={() => {
                      void openFile(item.path).then(() => window.setTimeout(() => mainRef.current?.jumpToLine(item.line, item.col || 1), 300));
                    }}
                  >
                    <span className="mono">{item.path}:{item.line}</span> <span className="truncate">{item.text || item.name || item.kind || ''}</span>
                  </button>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* ---------------- right panel ---------------- */}
        <aside className="nce-right card" data-testid="nce-right">
          <div className="nce-right-tabs" role="tablist">
            <button type="button" className={rightTab === 'ai' ? 'active' : ''} onClick={() => setRightTab('ai')}><Sparkles size={13} /> AI</button>
            <button type="button" className={rightTab === 'run' ? 'active' : ''} onClick={() => setRightTab('run')}><CirclePlay size={13} /> Run</button>
            <button type="button" className={rightTab === 'debug' ? 'active' : ''} onClick={() => setRightTab('debug')}><Play size={13} /> Debug</button>
            <button type="button" className={rightTab === 'tools' ? 'active' : ''} onClick={() => setRightTab('tools')}><Wrench size={13} /> Tools</button>
          </div>

          {rightTab === 'ai' && (
            <div className="nce-panel" data-testid="nce-ai-panel">
              <p className="nce-hint">Describe the change or question. Proposed code is shown as a diff and is <strong>never written to disk</strong> until you press Apply and then Save.</p>
              <textarea className="textarea" style={{ minHeight: 74 }} value={aiInstruction} onChange={(event) => setAiInstruction(event.target.value)} placeholder={activeTab ? `e.g. Add input validation to ${activeTab.name} / این تابع را توضیح بده` : 'Open a file first…'} disabled={!activeTab} data-testid="nce-ai-instruction" />
              <div className="row-wrap" style={{ marginTop: 6 }}>
                <Button size="sm" variant="accent" onClick={() => void proposeAi('edit')} disabled={!activeTab || !aiInstruction.trim() || aiBusy} data-testid="nce-ai-propose">{aiBusy ? <Loader2 size={13} className="spin" /> : <Sparkles size={13} />} Propose edit</Button>
                <Button size="sm" onClick={() => void proposeAi('explain')} disabled={!activeTab || !aiInstruction.trim() || aiBusy}>Explain</Button>
              </div>
              {aiError && <div className="nf-reply-alert" role="alert" style={{ marginTop: 8 }}><AlertTriangle size={13} /> <span>{aiError}</span></div>}
              {aiResult?.ok && (
                <div className="nce-ai-result" data-testid="nce-ai-result">
                  {aiResult.explanation && <p className="text-sm break" style={{ whiteSpace: 'pre-wrap' }}>{aiResult.explanation}</p>}
                  {aiResult.proposed_content && (
                    <>
                      <div className="nce-ai-diff-head"><strong>Proposed diff</strong><Badge tone="accent">needs approval</Badge></div>
                      <pre className="nce-diff mono" dir="ltr" data-testid="nce-ai-diff">{aiResult.diff || 'No textual difference.'}</pre>
                      <div className="row-wrap" style={{ marginTop: 6 }}>
                        <Button size="sm" variant="accent" onClick={applyAi} disabled={!aiResult.has_edit} data-testid="nce-ai-apply">Apply to editor</Button>
                        <Button size="sm" onClick={() => setAiResult(null)} data-testid="nce-ai-reject">Reject</Button>
                      </div>
                    </>
                  )}
                  {!aiResult.proposed_content && aiResult.mode !== 'explain' && <p className="text-sm text-muted">{aiResult.explanation || 'The model did not return a code edit. Clarify the instruction or use Explain.'}</p>}
                </div>
              )}
            </div>
          )}

          {rightTab === 'run' && (
            <div className="nce-panel" data-testid="nce-run-panel">
              {runMeta.validation && (
                <div className={`nce-validate ${runMeta.validation.ready ? 'ok' : 'warn'}`}>{runMeta.validation.ready ? '✓ ' : '! '}{runMeta.validation.message}</div>
              )}
              {!runConfigs.length && <p className="nce-hint">No run configuration was detected yet. Add a Python/Node/Go/Rust entry file or use a custom command below.</p>}
              <div className="nce-run-configs">
                {runConfigs.map((config) => (
                  <div className="nce-run-config" key={config.id}>
                    <div className="grow">
                      <strong>{config.name}</strong>
                      <div className="text-xs text-muted mono">{config.command_display || (config.command || []).join(' ')}</div>
                      {config.missing_tools?.length > 0 && <div className="text-xs" style={{ color: 'var(--warning, #fbbf24)' }}>Missing: {config.missing_tools.join(', ')}</div>}
                    </div>
                    <Button size="sm" variant="accent" onClick={() => void startRun(config.id)} disabled={runBusy || config.runnable === false} data-testid={`nce-run-${config.id}`}><Play size={12} /> Run</Button>
                    {config.debug_supported && (
                      <Button size="sm" onClick={() => { setDbgMode('project'); setDbgRunId(String(config.id)); setRightTab('debug'); }} title="اجرای کامل پروژه در حالت دیباگ" data-testid={`nce-debug-config-${config.id}`}>Debug</Button>
                    )}
                  </div>
                ))}
              </div>
              <div className="nce-custom-run">
                <input className="input" value={customCommand} onChange={(event) => setCustomCommand(event.target.value)} placeholder="Custom command in project folder (e.g. python -m pytest -q)" aria-label="Custom run command" />
                <Button size="sm" onClick={() => void startRun('', customCommand.trim())} disabled={!customCommand.trim() || runBusy}>Run command</Button>
              </div>
              {run && (
                <div className="nce-run-output" data-testid="nce-run-output">
                  <div className="row-between">
                    <strong>{run.label || run.command?.join(' ') || 'Run'}</strong>
                    <span className={`nce-run-status ${run.running ? 'running' : run.exit_code === 0 ? 'ok' : 'failed'}`}>{run.running ? 'running…' : run.exit_code === null || run.exit_code === undefined ? (run.status || 'stopped') : `exit ${run.exit_code}`}</span>
                    {run.running && run.id && <Button size="sm" onClick={() => void stopRun()}><Square size={11} /> Stop</Button>}
                  </div>
                  {run.error && <div className="nf-reply-alert" role="alert">{run.error}</div>}
                  <pre className="nce-run-log mono" dir="ltr">{run.output || (run.running ? 'Starting…' : '(no output)')}</pre>
                </div>
              )}
            </div>
          )}

          {rightTab === 'debug' && (
            <div className="nce-panel" data-testid="nce-debug-panel">
              <p className="nce-hint">Python debugging with <span className="mono">pdb</span>. <strong>پروژهٔ کامل</strong> یک پیکربندی اجرا (مثل Django <span className="mono">manage.py runserver</span>) را زیر دیباگر اجرا می‌کند؛ یا یک فایل Python را جدا دیباگ کن.</p>
              <div className="nce-mode-switch" role="group" aria-label="Debug mode">
                <button type="button" className={dbgMode === 'project' ? 'active' : ''} onClick={() => setDbgMode('project')} data-testid="nce-debug-mode-project">دیباگ کل پروژه</button>
                <button type="button" className={dbgMode === 'file' ? 'active' : ''} onClick={() => setDbgMode('file')} data-testid="nce-debug-mode-file">یک فایل Python</button>
              </div>
              {dbgMode === 'project' ? (
                <label className="nce-field"><span>پیکربندی اجرای پروژه</span>
                  <select className="select" value={dbgRunId} onChange={(event) => setDbgRunId(event.target.value)} aria-label="Debug run configuration" data-testid="nce-debug-run-config">
                    {!runConfigs.length && <option value="">هنوز پیکربندی اجرایی شناسایی نشده</option>}
                    {runConfigs.map((config) => <option key={config.id} value={config.id}>{config.name} — {config.command_display || (config.command || []).join(' ')}</option>)}
                  </select>
                </label>
              ) : (
                <label className="nce-field"><span>فایل Python</span><input className="input" value={dbgFile || activeTab?.path || ''} onChange={(event) => setDbgFile(event.target.value)} placeholder="app.py یا manage.py" aria-label="Debug file" /></label>
              )}
              <div className="nce-field-row">
                <label className="nce-field"><span>Breakpointها (شماره خط)</span><input className="input" value={dbgBreakpoints} onChange={(event) => setDbgBreakpoints(event.target.value)} placeholder="12, 18" aria-label="Breakpoints" /></label>
                <label className="nce-field"><span>آرگومان‌ها</span><input className="input" value={dbgArgs} onChange={(event) => setDbgArgs(event.target.value)} placeholder="--verbose" aria-label="Debug arguments" /></label>
              </div>
              <div className="row-wrap" style={{ marginTop: 6 }}>
                <Button size="sm" variant="accent" onClick={() => void startDebug()} disabled={dbgBusy} data-testid="nce-debug-start">{dbgBusy ? <Loader2 size={13} className="spin" /> : <Play size={12} />} {dbgMode === 'project' ? 'اجرای پروژه در حالت دیباگ' : 'شروع دیباگ فایل'}</Button>
                {dbgSession && <Badge tone={dbgAlive ? 'accent' : 'neutral'}>{dbgSession} · {dbgAlive ? 'alive' : 'ended'}</Badge>}
                {dbgSession && dbgAlive && <Button size="sm" onClick={() => void stopDebug()} disabled={dbgBusy} data-testid="nce-debug-stop"><StopCircle size={12} /> توقف دیباگ</Button>}
              </div>
              {dbgSession && (
                <>
                  <div className="row-wrap nce-dbg-actions">
                    <Button size="sm" onClick={() => void sendDebug('c')} disabled={dbgBusy || !dbgAlive} title="Continue (c)">Continue</Button>
                    <Button size="sm" onClick={() => void sendDebug('n')} disabled={dbgBusy || !dbgAlive} title="Step over (n)">Step over</Button>
                    <Button size="sm" onClick={() => void sendDebug('s')} disabled={dbgBusy || !dbgAlive} title="Step into (s)">Step into</Button>
                    <Button size="sm" onClick={() => void sendDebug('r')} disabled={dbgBusy || !dbgAlive} title="Step out (r)">Step out</Button>
                    <Button size="sm" onClick={() => void sendDebug('w')} disabled={dbgBusy || !dbgAlive} title="Print call stack (w)">Where</Button>
                    <Button size="sm" onClick={() => void sendDebug('locals()')} disabled={dbgBusy || !dbgAlive} title="Show local variables">Locals</Button>
                    <Button size="sm" onClick={() => void sendDebug('quit')} disabled={dbgBusy} title="Quit debugger">Quit</Button>
                  </div>
                  <div className="nce-dbg-custom">
                    <input className="input" value={dbgCommand} onChange={(event) => setDbgCommand(event.target.value)} placeholder="p x   ·   pp locals()   ·   bt   ·   watch expression" aria-label="Debug command" onKeyDown={(event) => { if (event.key === 'Enter' && dbgCommand.trim()) { void sendDebug(dbgCommand.trim()); setDbgCommand(''); } }} />
                    <Button size="sm" onClick={() => { if (dbgCommand.trim()) { void sendDebug(dbgCommand.trim()); setDbgCommand(''); } }} disabled={dbgBusy || !dbgAlive}>Send</Button>
                  </div>
                </>
              )}
              <pre className="nce-debug-output mono" dir="ltr" data-testid="nce-debug-output">{dbgOutput || 'Debugger output appears here…'}</pre>
            </div>
          )}

          {rightTab === 'tools' && (
            <div className="nce-panel" data-testid="nce-toolchain-panel">
              <div className="row-between">
                <strong>Toolchain & runtimes</strong>
                <Button size="sm" onClick={() => void loadToolchain(true)} disabled={toolBusy}>{toolBusy ? <Loader2 size={12} className="spin" /> : <RefreshCw size={12} />} Detect</Button>
              </div>
              {!toolchain && <div className="nce-hint">{toolBusy ? 'Detecting tools…' : 'Press Detect to discover runtimes for this project.'}</div>}
              {toolchain && (
                <>
                  <div className="nce-hint" data-testid="nce-toolchain-policy">{typeof toolchain.policy === 'string' ? toolchain.policy : (policy?.note || JSON.stringify(toolchain.policy))}</div>
                  {policy && (
                    <div className="row-wrap" data-testid="nce-toolchain-policy-flags">
                      <Badge tone={policy.auto_install ? 'danger' : 'ok'}>auto-install: {policy.auto_install ? 'on' : 'off'}</Badge>
                      {typeof policy.auto_discovery !== 'undefined' && <Badge tone={policy.auto_discovery ? 'ok' : 'neutral'}>auto-discovery: {policy.auto_discovery ? 'on' : 'off'}</Badge>}
                      {typeof policy.auto_change_path !== 'undefined' && <Badge tone={policy.auto_change_path ? 'danger' : 'ok'}>PATH changes: {policy.auto_change_path ? 'on' : 'off'}</Badge>}
                    </div>
                  )}
                  <div className="nce-stack-chips">Stack: {(toolchain.stack || []).map((item: string) => <Badge key={item} tone="accent">{item}</Badge>)} <Badge tone={(toolchain.missing || []).length ? 'danger' : 'ok'}>{(toolchain.missing || []).length ? `${toolchain.missing.length} missing` : 'ready'}</Badge></div>
                  {intel.frameworks.length > 0 && <div className="nce-stack-chips" data-testid="nce-framework-list">Frameworks: {intel.frameworks.map((fw) => <Badge key={fw.id} tone="info">{fw.name}</Badge>)}</div>}
                  {toolchain.validation && <div className={`nce-validate ${toolchain.validation.ready ? 'ok' : 'warn'}`}>{toolchain.validation.message}</div>}
                  <div className="nce-tool-list">
                    {(toolchain.tools || []).map((tool: any) => (
                      <div className={`nce-tool-row ${tool.available ? 'ok' : 'missing'}`} key={tool.id}>
                        <div className="grow">
                          <strong>{tool.name}</strong> <span className="text-xs text-muted">· {tool.source_label || tool.source}</span>
                          <div className="text-xs mono truncate" title={tool.path}>{tool.path || 'not found'}</div>
                          {tool.version && <div className="text-xs text-muted truncate">{tool.version}</div>}
                        </div>
                        <Badge tone={tool.available ? 'ok' : 'danger'}>{tool.available ? 'available' : 'missing'}</Badge>
                      </div>
                    ))}
                  </div>
                  {(toolchain.missing || []).length > 0 && (
                    <div className="nce-missing-hints">
                      {(toolchain.recommendations || []).slice(0, 5).map((rec: any, index: number) => (
                        <div key={index} className="nce-missing-hint"><strong>{rec.tool || rec.id || 'Missing tool'}</strong><span>{rec.install_hint || rec.hint || rec.message || ''}</span></div>
                      ))}
                      <div className="text-xs text-muted">Nothing is installed or added to PATH automatically — follow the hint manually or set a manual path below.</div>
                    </div>
                  )}
                  <div className="nce-override">
                    <strong className="nce-subhead">Manual path override (project config only)</strong>
                    <div className="nce-field-row">
                      <select className="select" value={overrideTool} onChange={(event) => setOverrideTool(event.target.value)} aria-label="Tool to override">
                        {(toolchain.tools || []).map((tool: any) => <option key={tool.id} value={tool.id}>{tool.name}</option>)}
                      </select>
                      <input className="input grow" value={overridePath} onChange={(event) => setOverridePath(event.target.value)} placeholder="Full path to executable" aria-label="Manual tool path" />
                    </div>
                    <div className="row-wrap" style={{ marginTop: 6 }}>
                      <Button size="sm" variant="accent" onClick={() => void saveOverride(false)} disabled={!overridePath.trim() || toolBusy}>Save override</Button>
                      <Button size="sm" onClick={() => void saveOverride(true)} disabled={toolBusy}>Clear override</Button>
                    </div>
                  </div>
                  <div className="nce-override">
                    <strong className="nce-subhead">Toolchain assistant</strong>
                    <input className="input" value={toolQuestion} onChange={(event) => setToolQuestion(event.target.value)} placeholder="چطور پروژه را اجرا کنم؟ چه ابزاری کم است؟" aria-label="Toolchain question" onKeyDown={(event) => { if (event.key === 'Enter') void askToolAssistant(); }} />
                    <Button size="sm" style={{ marginTop: 6 }} onClick={() => void askToolAssistant()} disabled={!toolQuestion.trim() || toolBusy}>Ask</Button>
                    {toolBlocks.length > 0 && (
                      <div className="nce-tool-answer" data-testid="nce-tool-answer">
                        {toolBlocks.map((block, blockIndex) => (
                          <section className="nce-answer-block" key={blockIndex}>
                            {block.title && <strong className="nce-answer-title">{block.title}</strong>}
                            {(block.lines || []).map((line, lineIndex) => <p className="nce-answer-line" dir="auto" key={lineIndex}>{line}</p>)}
                            {(block.commands || []).length > 0 && (
                              <div className="nce-answer-commands">
                                {(block.commands || []).map((cmd) => <code className="nce-cmd-chip" dir="ltr" key={cmd}>{cmd}</code>)}
                              </div>
                            )}
                          </section>
                        ))}
                      </div>
                    )}
                    {toolBlocks.length === 0 && toolAnswer && <pre className="nce-tool-answer" style={{ whiteSpace: 'pre-wrap' }} dir="auto" data-testid="nce-tool-answer">{toolAnswer}</pre>}
                  </div>
                </>
              )}
            </div>
          )}
        </aside>

        {/* ---------------- terminal ---------------- */}
        {terminalOpen && selectedProjectId && (
          <div className="nce-terminal">
            <TerminalPane projectId={selectedProjectId} active={terminalOpen} />
          </div>
        )}
      </div>
    </div>
  );
}
