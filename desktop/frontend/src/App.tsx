import {
  Activity,
  AlertTriangle,
  Bot,
  BookMarked,
  CheckCircle2,
  ClipboardList,
  FileDiff,
  FlaskConical,
  FolderKanban,
  GitBranch,
  Info,
  LayoutDashboard,
  MessagesSquare,
  Mic,
  PlugZap,
  Plus,
  ShieldCheck,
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
import { useStudio } from './state/StudioContext';
import type { PageId } from './lib/types';

const NAV_GROUPS: Array<{ title: string; items: Array<{ id: PageId; label: string; icon: typeof LayoutDashboard }> }> = [
  {
    title: 'Workspace',
    items: [
      { id: 'dashboard', label: 'Command center', icon: LayoutDashboard },
      { id: 'projects', label: 'Projects', icon: FolderKanban },
      { id: 'chat', label: 'Shared chat', icon: MessagesSquare },
      { id: 'agents', label: 'Agent Control', icon: Bot },
      { id: 'subagents', label: 'Subagent Explorer', icon: GitBranch },
      { id: 'hub', label: 'Universal AI Hub', icon: PlugZap },
    ],
  },
  {
    title: 'Build & measure',
    items: [
      { id: 'timeline', label: 'Engineering Timeline', icon: Activity },
      { id: 'changes', label: 'Change Intelligence', icon: FileDiff },
      { id: 'tasks', label: 'Task Board', icon: ClipboardList },
      { id: 'workflows', label: 'Workflows', icon: Workflow },
      { id: 'benchmarks', label: 'Benchmark Lab', icon: FlaskConical },
    ],
  },
  {
    title: 'Intelligence & trust',
    items: [
      { id: 'memory', label: 'Memory Vault', icon: BookMarked },
      { id: 'voice', label: 'Voice Studio', icon: Mic },
      { id: 'privacy', label: 'Privacy Center', icon: ShieldCheck },
    ],
  },
];

function PageBody({ page }: { page: PageId }) {
  switch (page) {
    case 'dashboard': return <DashboardPage />;
    case 'projects': return <ProjectsPage />;
    case 'chat': return <SharedChatPage />;
    case 'hub': return <AIHubPage />;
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

  const rootAgentCount = agents.filter((agent) => !agent.parent_agent_id).length;
  const pendingApprovals = dashboard?.counts.pending_approvals || 0;
  const activePage = NAV_GROUPS.flatMap((group) => group.items).find((item) => item.id === page);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">NF</div>
          <div className="brand-text">
            <div className="brand-name">NeuroForge Studio</div>
            <div className="brand-sub">AI-First · NeuroForge-Assisted</div>
          </div>
        </div>
        <nav className="nav-scroll" aria-label="Main navigation">
          {NAV_GROUPS.map((group) => (
            <div className="nav-group" key={group.title}>
              <div className="nav-group-title">{group.title}</div>
              {group.items.map((item) => {
                const Icon = item.icon;
                const active = page === item.id;
                let count: number | null = null;
                if (item.id === 'agents') count = rootAgentCount;
                if (item.id === 'privacy' && pendingApprovals) count = pendingApprovals;
                return (
                  <button
                    key={item.id}
                    className={`nav-item ${active ? 'active' : ''}`}
                    onClick={() => setPage(item.id)}
                    aria-current={active ? 'page' : undefined}
                    aria-label={item.label}
                    title={item.label}
                  >
                    <Icon size={15} aria-hidden="true" />
                    <span className="nav-label">{item.label}</span>
                    {count !== null && count > 0 && <span className="nav-count">{count}</span>}
                  </button>
                );
              })}
            </div>
          ))}
        </nav>
        <div className="sidebar-foot">
          <div className="engine-pill" title={dashboard?.neuroforge.identity || 'AI-First, NeuroForge-Assisted'}>
            <span className="engine-dot" />
            <span className="engine-text">NeuroForge {dashboard?.neuroforge.version || '0.4.1'} embedded</span>
          </div>
          <div className="engine-text">
            {dashboard?.vault.available ? 'OS vault ready' : 'Vault unavailable'} · local-first
          </div>
        </div>
      </aside>

      <div className="main-col">
        <header className="topbar">
          <span className="topbar-title">{activePage?.label || 'NeuroForge Studio'}</span>
          <span className="topbar-sep">/</span>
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
            <button className="btn btn-sm btn-ghost" onClick={() => setPage('projects')} title="Open or add a project folder" aria-label="Open or add a project folder">
              <Plus size={14} />
            </button>
          </div>
          <div className="topbar-right">
            <span className="conn" title={connected ? 'Live WebSocket connected' : 'Reconnecting to Studio backend'}>
              <span className={`conn-dot ${connected ? '' : 'off'}`} />
              {connected ? 'Live' : 'Reconnecting'}
            </span>
            <span className="badge badge-accent" title="The real NeuroForge engine is bundled locally">AI-First</span>
          </div>
        </header>
        <main className="page-scroll">
          <PageBody page={page} />
        </main>
      </div>

      <div className="toast-stack" aria-live="polite">
        {toasts.map((toast) => (
          <div className={`toast ${toast.kind}`} key={toast.id} role={toast.kind === 'error' ? 'alert' : 'status'}>
            {toast.kind === 'error' ? <AlertTriangle size={15} style={{ flexShrink: 0, marginTop: 1 }} /> : toast.kind === 'ok' ? <CheckCircle2 size={15} style={{ flexShrink: 0, marginTop: 1 }} /> : <Info size={15} style={{ flexShrink: 0, marginTop: 1 }} />}
            <span className="grow">{toast.message}</span>
            <button onClick={() => dismissToast(toast.id)} aria-label="Dismiss notification" style={{ background: 'transparent', border: 0, color: 'inherit', padding: 0, lineHeight: 1 }}><X size={14} /></button>
          </div>
        ))}
      </div>
    </div>
  );
}
