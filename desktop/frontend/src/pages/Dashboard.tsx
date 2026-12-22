import { useEffect, useState } from 'react';
import {
  Activity,
  ArrowRight,
  Bot,
  ClipboardCheck,
  FlaskConical,
  FolderKanban,
  KeyRound,
  MessagesSquare,
  Mic,
  PlugZap,
  ShieldAlert,
  Sparkles,
} from 'lucide-react';
import { get } from '../lib/api';
import { formatWhen } from '../lib/format';
import type { RuntimeInfo } from '../lib/types';
import { useStudio } from '../state/StudioContext';
import { Badge, Button, Card, CopyButton, EmptyState, Modal, PageHeader, StatusBadge } from '../components/ui';

function feedClass(type: string): string {
  if (type.startsWith('message') || type.startsWith('review')) return 'message';
  if (type.startsWith('agent') || type.startsWith('subagent') || type.startsWith('workflow')) return 'agent';
  if (type.startsWith('provider')) return 'provider';
  if (type.startsWith('change')) return 'change';
  if (type.startsWith('approval')) return 'approval';
  if (type.startsWith('benchmark')) return 'benchmark';
  return '';
}

export function DashboardPage() {
  const { dashboard, timeline, agents, projects, setPage, selectedProject } = useStudio();
  const [runtimeOpen, setRuntimeOpen] = useState(false);
  const [runtime, setRuntime] = useState<RuntimeInfo | null>(null);
  const [runtimeError, setRuntimeError] = useState('');

  useEffect(() => {
    if (!runtimeOpen || runtime) return;
    get<RuntimeInfo>('/api/runtime/info')
      .then(setRuntime)
      .catch((err) => setRuntimeError(String(err?.message || err)));
  }, [runtimeOpen, runtime]);

  const counts = dashboard?.counts;
  const recent = (timeline.length ? timeline : dashboard?.recent_timeline || []).slice(-9).reverse();
  const rootAgents = agents.filter((agent) => !agent.parent_agent_id).slice(0, 5);

  return (
    <div className="page">
      <PageHeader
        title="Command center"
        description={
          selectedProject
            ? `Working on ${selectedProject.name}. NeuroForge ${dashboard?.neuroforge.version || '2.0.0-beta.1'} is embedded behind the scenes; pick any agent or bring your own.`
            : 'A local workspace for multiple AI agents with the real NeuroForge engine bundled. Open a project folder to begin.'
        }
        actions={
          <>
            <Button onClick={() => setPage('voice')}>
              <Mic size={14} /> Voice Studio
            </Button>
            <Button variant="primary" onClick={() => setPage('projects')}>
              <FolderKanban size={14} /> {projects.length ? 'Manage projects' : 'Open project folder'}
            </Button>
          </>
        }
      />

      {!projects.length && (
        <div className="card" style={{ marginBottom: 16, borderLeft: '3px solid var(--accent)' }}>
          <div className="row-between" style={{ alignItems: 'flex-start', flexWrap: 'wrap' }}>
            <div style={{ maxWidth: 720 }}>
              <h2 className="card-title">Start with a project folder</h2>
              <p className="card-sub" style={{ marginTop: 4 }}>
                Point Studio at any folder on this computer. It becomes the shared context for rooms, agents, timelines, benchmarks, change snapshots and the project vault. No Git or Python installation is required on the target machine once Studio is installed.
              </p>
              <div className="row-wrap" style={{ marginTop: 10 }}>
                <Badge tone="accent">NeuroForge backend active</Badge>
                <Badge tone="neutral">Shared team rooms</Badge>
                <Badge tone="neutral">Voice فارسی / English</Badge>
                <Badge tone="neutral">OS-backed API keys</Badge>
              </div>
            </div>
            <Button variant="accent" onClick={() => setPage('projects')}>
              Choose folder <ArrowRight size={14} />
            </Button>
          </div>
        </div>
      )}

      <div className="stat-grid">
        <div className="stat-card">
          <div className="stat-label"><FolderKanban size={13} /> Projects</div>
          <div className="stat-value">{counts?.projects ?? projects.length}</div>
          <div className="stat-note">Local folders registered</div>
        </div>
        <div className="stat-card">
          <div className="stat-label"><Bot size={13} /> Agents</div>
          <div className="stat-value">{counts?.agents ?? 3}</div>
          <div className="stat-note">{counts?.all_agents ?? 3} including subagents</div>
        </div>
        <div className="stat-card">
          <div className="stat-label"><MessagesSquare size={13} /> Rooms</div>
          <div className="stat-value">{counts?.rooms ?? 0}</div>
          <div className="stat-note">Categorized shared chats</div>
        </div>
        <div className="stat-card">
          <div className="stat-label"><ClipboardCheck size={13} /> Open tasks</div>
          <div className="stat-value">{counts?.tasks_open ?? 0}</div>
          <div className="stat-note">Shared task board</div>
        </div>
        <div className="stat-card">
          <div className="stat-label"><ShieldAlert size={13} /> Approvals</div>
          <div className="stat-value">{counts?.pending_approvals ?? 0}</div>
          <div className="stat-note">Pending human decisions</div>
        </div>
      </div>

      <div className="two-col">
        <div className="stack">
          <Card>
            <div className="section-head">
              <h2 className="section-title"><Activity size={14} style={{ display: 'inline', marginRight: 5 }} /> Live engineering timeline</h2>
              <Button size="sm" variant="ghost" onClick={() => setPage('timeline')}>Open timeline <ArrowRight size={12} /></Button>
            </div>
            {recent.length ? (
              <div className="feed">
                {recent.map((event) => (
                  <div className="feed-item" key={event.id}>
                    <span className={`feed-dot ${feedClass(event.type)}`} />
                    <div className="grow">
                      <div className="feed-title">{event.title}</div>
                      {event.detail && <div className="feed-detail">{event.detail}</div>}
                    </div>
                    <span className="feed-time">{formatWhen(event.created_at)}</span>
                  </div>
                ))}
              </div>
            ) : (
              <EmptyState
                icon={<Activity size={20} />}
                title="No activity yet"
                description="Open a project and send a message in a shared room. Real tool runs, agent replies, decisions and approvals will appear here live."
                action={<Button size="sm" onClick={() => setPage('projects')}>Open a project</Button>}
              />
            )}
          </Card>

          <Card>
            <div className="section-head">
              <h2 className="section-title"><Sparkles size={14} style={{ display: 'inline', marginRight: 5 }} /> Quick actions</h2>
            </div>
            <div className="grid-3">
              <button className="card" style={{ textAlign: 'left' }} onClick={() => setPage('chat')}>
                <MessagesSquare size={17} color="var(--accent)" />
                <div className="card-title" style={{ marginTop: 6 }}>Shared room</div>
                <div className="card-sub">Put multiple agents in one room and let them share evidence.</div>
              </button>
              <button className="card" style={{ textAlign: 'left' }} onClick={() => setPage('hub')}>
                <PlugZap size={17} color="var(--amber)" />
                <div className="card-title" style={{ marginTop: 6 }}>Connect a model</div>
                <div className="card-sub">OpenAI-compatible APIs, Ollama, OpenCode, Claude Code or Codex.</div>
              </button>
              <button className="card" style={{ textAlign: 'left' }} onClick={() => setPage('privacy')}>
                <KeyRound size={17} color="var(--accent)" />
                <div className="card-title" style={{ marginTop: 6 }}>Privacy center</div>
                <div className="card-sub">OS vault, approvals and what would be sent to providers.</div>
              </button>
            </div>
          </Card>
        </div>

        <div className="stack">
          <Card>
            <div className="section-head">
              <h2 className="section-title">NeuroForge engine</h2>
              <Badge tone="ok">embedded</Badge>
            </div>
            <div className="kv">
              <dt>Identity</dt>
              <dd>{dashboard?.neuroforge.identity || 'AI-First, NeuroForge-Assisted'}</dd>
              <dt>Engine version</dt>
              <dd className="mono">{dashboard?.neuroforge.version || '2.0.0-beta.1'}</dd>
              <dt>Decision authority</dt>
              <dd>AI, with human approval for protected operations</dd>
              <dt>Runtime</dt>
              <dd>{dashboard?.neuroforge.source === 'bundled-runtime' ? 'Bundled in the Studio executable' : 'Installed Python package (development)'}</dd>
              <dt>Credential vault</dt>
              <dd>{dashboard?.vault.backend || 'checking...'}</dd>
            </div>
            <div className="row-wrap" style={{ marginTop: 11 }}>
              <Button size="sm" onClick={() => setRuntimeOpen(true)}>Runtime & integrations</Button>
              <Button size="sm" variant="ghost" onClick={() => setPage('benchmarks')}>
                <FlaskConical size={13} /> Benchmark Lab
              </Button>
            </div>
          </Card>

          <Card>
            <div className="section-head">
              <h2 className="section-title">Agents in the workspace</h2>
              <Button size="sm" variant="ghost" onClick={() => setPage('agents')}>Control center <ArrowRight size={12} /></Button>
            </div>
            <div className="stack" style={{ gap: 8 }}>
              {rootAgents.map((agent) => (
                <div className="row" key={agent.id}>
                  <div className="agent-avatar">{agent.name.split(' ').map((part) => part[0]).join('').slice(0, 2)}</div>
                  <div className="grow">
                    <div style={{ fontWeight: 650, fontSize: 13 }}>{agent.name}</div>
                    <div className="card-sub">{agent.role} · {agent.engine} · {agent.model || 'no model'}</div>
                  </div>
                  <StatusBadge status={agent.status} />
                </div>
              ))}
            </div>
          </Card>

          <Card>
            <div className="section-head">
              <h2 className="section-title">Local-first privacy</h2>
              <Badge tone={dashboard?.vault.available ? 'ok' : 'warn'}>{dashboard?.vault.available ? 'vault ready' : 'vault unavailable'}</Badge>
            </div>
            <p className="card-sub" style={{ marginBottom: 8 }}>
              Chats, sessions, tasks and memory stay in your local Studio database. Provider API keys go to the OS credential vault, never into SQLite. External model calls happen only when you configure and use a provider.
            </p>
            <Button size="sm" onClick={() => setPage('privacy')}>Review privacy controls</Button>
          </Card>
        </div>
      </div>

      <Modal open={runtimeOpen} onClose={() => setRuntimeOpen(false)} title="Runtime & integrations" wide>
        {runtimeError && <div className="banner banner-danger">{runtimeError}</div>}
        {!runtime && !runtimeError && <div className="text-muted">Loading runtime details...</div>}
        {runtime && (
          <div className="stack">
            <div className="kv">
              <dt>Studio</dt><dd>{runtime.studio_version}</dd>
              <dt>NeuroForge</dt><dd>{runtime.neuroforge.version} · {runtime.neuroforge.identity}</dd>
              <dt>Bundled runtime</dt><dd>{runtime.runtime.frozen ? 'Yes (single executable)' : 'No (development source)'}</dd>
              <dt>Backend executable</dt><dd className="mono break">{runtime.runtime.executable}</dd>
              <dt>Data folder</dt><dd className="mono break">{runtime.runtime.data_dir}</dd>
              <dt>Vault</dt><dd>{runtime.vault.backend} · encrypted at rest: {String(runtime.vault.encrypted_at_rest)}</dd>
              <dt>Plugins</dt><dd>{runtime.plugins.length} registered services and adapters</dd>
              <dt>Input tools</dt><dd>{runtime.integrations.tool_count} NeuroForge MCP tools</dd>
            </div>
            <div>
              <div className="section-head" style={{ marginTop: 4 }}>
                <h3 className="section-title">MCP command for OpenCode / Claude Code / Codex</h3>
                <CopyButton text={JSON.stringify(runtime.integrations.mcp_command)} label="Copy command" />
              </div>
              <pre className="code-block">{JSON.stringify(runtime.integrations.mcp_command, null, 2)}</pre>
              <p className="card-sub" style={{ marginTop: 6 }}>{runtime.integrations.note}</p>
            </div>
            <div>
              <h3 className="section-title" style={{ marginBottom: 6 }}>Registered plugins</h3>
              <div className="row-wrap">
                {runtime.plugins.map((plugin) => (
                  <Badge key={`${plugin.kind}:${plugin.name}`} tone="neutral" title={plugin.description}>{plugin.kind}: {plugin.name}</Badge>
                ))}
              </div>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
