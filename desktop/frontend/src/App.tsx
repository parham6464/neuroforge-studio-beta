import { useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  BookMarked,
  BookOpen,
  Bot,
  Cable,
  CalendarClock,
  CheckCircle2,
  ClipboardList,
  Command,
  Crown,
  FileDiff,
  FlaskConical,
  FolderKanban,
  GitBranch,
  Globe,
  Info,
  LayoutDashboard,
  LayoutGrid,
  MessagesSquare,
  Mic,
  Network,
  Moon,
  PlugZap,
  Plus,
  Sun,
  ShieldCheck,
  Smartphone,
  Terminal,
  Workflow,
  X,
} from 'lucide-react';
import { DashboardPage } from './pages/Dashboard';
import { ProjectsPage } from './pages/Projects';
import { SharedChatPage } from './pages/SharedChat';
import { AIHubPage } from './pages/AIHub';
import { AgentsPage } from './pages/Agents';
import { SubagentsPage } from './pages/Subagents';
import { TimelinePage } from './pages/Timeline';
import { ChangesPage } from './pages/Changes';
import { TasksPage } from './pages/Tasks';
import { WorkflowsPage } from './pages/Workflows';
import { BenchmarksPage } from './pages/Benchmarks';
import { MemoryPage } from './pages/Memory';
import { VoicePage } from './pages/Voice';
import { PrivacyPage } from './pages/Privacy';
import { WorkspacePage } from './pages/Workspace';
import { KarenPage } from './pages/Karen';
import { OperationsPage } from './pages/Operations';
import { ConnectorsPage } from './pages/Connectors';
import { EnvVaultPage } from './pages/EnvVault';
import { GraphPage } from './pages/Graph';
import { CodeEnvironmentPage } from './pages/CodeEnvironment';
import { GitFlowPage } from './pages/GitFlow';
import { Code2 as CodePageIcon, GitBranch as GitFlowIcon } from 'lucide-react';
import { ReferencesPage } from './pages/References';
import { SchedulesPage } from './pages/Schedules';
import { BrowserPage } from './pages/Browser';
import { MobilePage } from './pages/Mobile';
import { Logo } from './components/Logo';
import { CommandPalette } from './components/CommandPalette';
import { useStudio } from './state/StudioContext';
import { LanguageChooser, LanguageSwitcher, railLabelKey, useI18n } from './lib/i18n';
import type { PageId } from './lib/types';

type RailItem = { id: PageId; label: string; short: string; icon: typeof LayoutDashboard };

const PRIMARY_RAIL: RailItem[] = [
  { id: 'workspace', label: 'Workspace · chat, voice, files', short: 'Chat', icon: MessagesSquare },
  { id: 'karen', label: 'Karen · Super Agent HUD', short: 'Karen', icon: Crown },
  { id: 'operations', label: 'Operations · terminal grid', short: 'Ops', icon: Terminal },
  { id: 'graph', label: 'Causal graph · dependency map and blast radius', short: 'Graph', icon: Network },
  { id: 'code', label: 'Code Environment · editor, terminal, run & debug', short: 'Code', icon: CodePageIcon },
  { id: 'gitflow', label: 'GitFlow · simple Git and GitHub', short: 'Git', icon: GitFlowIcon },
  { id: 'agents', label: 'Agents', short: 'Agents', icon: Bot },
  { id: 'hub', label: 'Universal AI Hub · model backends', short: 'AI Hub', icon: PlugZap },
  { id: 'connectors', label: 'Integrations & coworker tools', short: 'Tools', icon: Cable },
  { id: 'env', label: 'Env Vault ? shared encrypted keys for agents', short: 'Vault', icon: ShieldCheck },
  { id: 'references', label: 'Reference Learning · books & documents', short: 'Learn', icon: BookOpen },
  { id: 'schedules', label: 'Scheduled Jobs · cron automation', short: 'Cron', icon: CalendarClock },
  { id: 'browser', label: 'Studio Browser', short: 'Browser', icon: Globe },
  { id: 'mobile', label: 'Mobile companion · QR pairing', short: 'Mobile', icon: Smartphone },
];

const LEGACY_PAGES: Array<{ id: PageId; label: string; description: string; icon: typeof LayoutDashboard; group: string }> = [
  { id: 'projects', label: 'Projects', description: 'Open folders, create projects, export/import .nfproject bundles.', icon: FolderKanban, group: 'Workspace' },
  { id: 'chat', label: 'Classic room controls', description: 'Detailed room management, linked files and agent assignments.', icon: MessagesSquare, group: 'Workspace' },
  { id: 'dashboard', label: 'Command center', description: 'Counts, pending approvals, recent timeline and quick actions.', icon: LayoutDashboard, group: 'Workspace' },
  { id: 'subagents', label: 'Subagent Explorer', description: 'Inspect subagent lineage and automatic workflow huddles.', icon: GitBranch, group: 'Team' },
  { id: 'tasks', label: 'Task Board', description: 'Project task board with owners, status and evidence.', icon: ClipboardList, group: 'Team' },
  { id: 'workflows', label: 'Workflows', description: 'Sequential multi-agent workflows with shared huddles.', icon: Workflow, group: 'Team' },
  { id: 'timeline', label: 'Engineering Timeline', description: 'Audited events across projects, rooms and agents.', icon: Activity, group: 'Intelligence' },
  { id: 'changes', label: 'Change Intelligence', description: 'Git changes, NeuroForge impact, snapshots and approval-gated restore.', icon: FileDiff, group: 'Intelligence' },
  { id: 'benchmarks', label: 'Benchmark Lab', description: 'Deterministic NeuroForge AI-first benchmark runs.', icon: FlaskConical, group: 'Intelligence' },
  { id: 'memory', label: 'Memory Vault', description: 'Long-term project memories, decisions and Infinity ideas.', icon: BookMarked, group: 'Intelligence' },
  { id: 'voice', label: 'Voice Studio', description: 'Test local Vosk STT and neural Edge voices.', icon: Mic, group: 'Trust & voice' },
  { id: 'privacy', label: 'Privacy Center', description: 'OS vault status, approvals, audit log and redaction previews.', icon: ShieldCheck, group: 'Trust & voice' },
];

const PAGE_TITLES: Record<string, string> = Object.fromEntries([...PRIMARY_RAIL.map((item) => [item.id, item.label]), ...LEGACY_PAGES.map((item) => [item.id, item.label]), ['more', 'All tools']]);

function MorePage() {
  const { setPage } = useStudio();
  const groups = Array.from(new Set(LEGACY_PAGES.map((item) => item.group)));
  return (
    <div className="page nf-more-page">
      <div className="page-head">
        <div>
          <h1 className="page-title">All tools</h1>
          <p className="page-desc">Advanced pages from the classic Studio workspace, restyled to match the new light interface. The primary workspace, Karen, Operations, AI Hub, Integrations, Browser and Mobile live in the side rail.</p>
        </div>
      </div>
      {groups.map((group) => (
        <section className="nf-more-group" key={group}>
          <h2>{group}</h2>
          <div className="nf-more-grid">
            {LEGACY_PAGES.filter((item) => item.group === group).map((item) => {
              const Icon = item.icon;
              return (
                <button type="button" className="nf-more-card" key={item.id} onClick={() => setPage(item.id)}>
                  <span className="nf-more-icon"><Icon size={18} /></span>
                  <strong>{item.label}</strong>
                  <small>{item.description}</small>
                </button>
              );
            })}
          </div>
        </section>
      ))}
    </div>
  );
}

function LegacyPageBody({ page }: { page: PageId }) {
  switch (page) {
    case 'dashboard': return <DashboardPage />;
    case 'projects': return <ProjectsPage />;
    case 'chat': return <SharedChatPage />;
    case 'agents': return <AgentsPage />;
    case 'subagents': return <SubagentsPage />;
    case 'timeline': return <TimelinePage />;
    case 'changes': return <ChangesPage />;
    case 'tasks': return <TasksPage />;
    case 'workflows': return <WorkflowsPage />;
    case 'benchmarks': return <BenchmarksPage />;
    case 'memory': return <MemoryPage />;
    case 'voice': return <VoicePage />;
    case 'privacy': return <PrivacyPage />;
    default: return <DashboardPage />;
  }
}

export default function App() {
  const {
    page,
    setPage,
    projects,
    selectedProjectId,
    setSelectedProjectId,
    agents,
    dashboard,
    connected,
    toasts,
    dismissToast,
  } = useStudio();
  const { t, needsChoice } = useI18n();
  const [hidden, setHidden] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [theme, setTheme] = useState<'dark' | 'light'>(() => (document.documentElement.dataset.theme === 'light' ? 'light' : 'dark'));
  const electron = Boolean(window.studio?.isElectron);
  const pageTitleKey = `page_${page}`;
  const translatedTitle = t(pageTitleKey);
  const pageTitle = translatedTitle === pageTitleKey ? (PAGE_TITLES[page] || 'NeuroForge Studio Beta') : translatedTitle;

  const toggleTheme = () => {
    const next = theme === 'dark' ? 'light' : 'dark';
    setTheme(next);
    document.documentElement.dataset.theme = next;
    void window.studio?.setTheme?.(next);
    try {
      window.localStorage.setItem('nf.studio.theme', next);
    } catch {
      /* storage is optional */
    }
  };

  useEffect(() => {
    const onVisibility = () => setHidden(document.hidden);
    document.addEventListener('visibilitychange', onVisibility);
    return () => document.removeEventListener('visibilitychange', onVisibility);
  }, []);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setPaletteOpen((value) => !value);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const pendingApprovals = dashboard?.counts.pending_approvals || 0;
  const isPrimaryFullBleed = page === 'workspace' || page === 'karen' || page === 'operations';
  const isLegacy = LEGACY_PAGES.some((item) => item.id === page);
  const railActive = isLegacy ? 'more' : page;
  const projectSwitch = useMemo(() => (
    <div className="project-switch">
      <label htmlFor="topbar-project" className="text-xs text-muted">Project</label>
      <select
        id="topbar-project"
        className="select"
        style={{ width: 'auto', padding: '4px 8px', fontSize: 12.5 }}
        value={selectedProjectId}
        onChange={(event) => setSelectedProjectId(event.target.value)}
        disabled={!projects.length}
      >
        {!projects.length && <option value="">No project open</option>}
        {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
      </select>
      <button type="button" className="btn btn-sm btn-ghost" onClick={() => setPage('projects')} title="Open or add a project folder" aria-label="Open or add a project folder">
        <Plus size={14} />
      </button>
    </div>
  ), [projects, selectedProjectId, setSelectedProjectId, setPage]);

  return (
    <div className={`nf-app ${isPrimaryFullBleed ? 'bleed' : ''}`} data-page={page} data-hidden={hidden ? 'true' : 'false'}>
      {electron && (
        <div className="nf-titlebar" aria-hidden="true">
          <Logo size={17} />
          <strong>NeuroForge Studio Beta</strong>
          <span className="nf-titlebar-sep">·</span>
          <span className="nf-titlebar-sub">{pageTitle || 'AI Engineering Workspace'}</span>
        </div>
      )}
      <aside className="nf-rail" aria-label="Primary navigation">
        <button type="button" className="nf-rail-logo" onClick={() => setPage('workspace')} aria-label="NeuroForge Studio Beta home" title="NeuroForge Studio Beta">
          <Logo size={34} />
        </button>
        <nav className="nf-rail-nav">
          {PRIMARY_RAIL.map((item) => {
            const Icon = item.icon;
            const active = railActive === item.id;
            return (
              <button
                type="button"
                key={item.id}
                className={`nf-rail-item ${active ? 'active' : ''} ${item.id === 'karen' ? 'karen' : ''}`}
                onClick={() => setPage(item.id)}
                aria-current={active ? 'page' : undefined}
                aria-label={item.label}
                title={item.label}
              >
                <Icon size={18} aria-hidden="true" />
                <span>{t(railLabelKey(item.id))}</span>
              </button>
            );
          })}
          <button
            type="button"
            className={`nf-rail-item ${railActive === 'more' ? 'active' : ''}`}
            onClick={() => setPage('more')}
            aria-current={railActive === 'more' ? 'page' : undefined}
            aria-label={t('nav_more')}
            title={t('nav_more')}
          >
            <LayoutGrid size={18} aria-hidden="true" />
            <span>{t('nav_more')}</span>
          </button>
        </nav>
        <div className="nf-rail-bottom">
          <button
            type="button"
            className={`nf-rail-item ${page === 'privacy' ? 'active' : ''}`}
            onClick={() => setPage('privacy')}
            aria-label={`Privacy Center${pendingApprovals ? `, ${pendingApprovals} pending` : ''}`}
            title="Privacy Center"
          >
            <ShieldCheck size={18} aria-hidden="true" />
            <span>{t('nav_privacy')}</span>
            {pendingApprovals > 0 && <span className="nf-rail-count">{pendingApprovals}</span>}
          </button>
          <button
            type="button"
            className="nf-rail-item"
            onClick={() => setPaletteOpen(true)}
            aria-label="Command Palette (Ctrl+K)"
            title="Command Palette (Ctrl+K)"
          >
            <Command size={18} aria-hidden="true" />
            <span>{t('nav_search')}</span>
          </button>
          <button
            type="button"
            className="nf-rail-item"
            onClick={toggleTheme}
            aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
            title={theme === 'dark' ? 'تم روشن' : 'تم تیره'}
          >
            {theme === 'dark' ? <Sun size={18} aria-hidden="true" /> : <Moon size={18} aria-hidden="true" />}
            <span>{theme === 'dark' ? t('nav_theme_light') : t('nav_theme_dark')}</span>
          </button>
          <div className="nf-rail-status" title={dashboard?.neuroforge.identity || 'AI-First, NeuroForge-Assisted'}>
            <span className={`nf-live-dot ${connected ? '' : 'off'}`} />
            <small>NF {dashboard?.neuroforge.version || '2.0.0-beta.1'}</small>
          </div>
        </div>
      </aside>

      <div className="nf-body">
        {page === 'workspace' && <WorkspacePage />}
        {page === 'karen' && <KarenPage />}
        {page === 'operations' && <OperationsPage />}
        {page !== 'workspace' && page !== 'karen' && page !== 'operations' && (
          <div className="nf-light-shell">
            <header className="nf-light-topbar">
              <div className="nf-light-title">
                <strong>{pageTitle}</strong>
                <span className="nf-live-pill"><i className={connected ? '' : 'off'} /> {connected ? t('live') : t('reconnecting')}</span>
                <span className="badge badge-accent" title="NeuroForge advisory layer is always on">NeuroForge always on</span>
              </div>
              <div className="nf-light-topbar-right">
                <LanguageSwitcher />
                {projectSwitch}
                <button type="button" className="btn btn-sm" onClick={() => setPage('workspace')}><MessagesSquare size={13} /> {t('workspace_button')}</button>
              </div>
            </header>
            <main className="page-scroll nf-legacy-scroll">
              {page === 'hub' && <AIHubPage />}
              {page === 'connectors' && <ConnectorsPage />}
              {page === 'env' && <EnvVaultPage />}
              {page === 'graph' && <GraphPage />}
              {page === 'code' && <CodeEnvironmentPage />}
              {page === 'gitflow' && <GitFlowPage />}
              {page === 'references' && <ReferencesPage />}
              {page === 'schedules' && <SchedulesPage />}
              {page === 'browser' && <BrowserPage />}
              {page === 'mobile' && <MobilePage />}
              {page === 'agents' && <AgentsPage />}
              {page === 'more' && <MorePage />}
              {isLegacy && <LegacyPageBody page={page} />}
            </main>
          </div>
        )}
      </div>

      {needsChoice && <LanguageChooser />}

      <div className="toast-stack" aria-live="polite">
        {toasts.map((toast) => (
          <div className={`toast ${toast.kind}`} key={toast.id} role={toast.kind === 'error' ? 'alert' : 'status'}>
            {toast.kind === 'error' ? <AlertTriangle size={15} style={{ flexShrink: 0, marginTop: 1 }} /> : toast.kind === 'ok' ? <CheckCircle2 size={15} style={{ flexShrink: 0, marginTop: 1 }} /> : <Info size={15} style={{ flexShrink: 0, marginTop: 1 }} />}
            <span className="grow">{toast.message}</span>
            <button type="button" onClick={() => dismissToast(toast.id)} aria-label="Dismiss notification" style={{ background: 'transparent', border: 0, color: 'inherit', padding: 0, lineHeight: 1 }}><X size={14} /></button>
          </div>
        ))}
      </div>

      {/* agents count is used by the dashboard; keep it referenced for live updates accessibility */}
      <span className="nf-sr-only" aria-live="polite">{agents.length} agents registered</span>
      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} theme={theme} onToggleTheme={toggleTheme} />
    </div>
  );
}
