import { useCallback, useEffect, useMemo, useState } from 'react';
import { ArrowRight, GitBranch, Play, Plus, Trash2, Workflow as WorkflowIcon } from 'lucide-react';
import { del, formatError, get, post } from '../lib/api';
import { formatWhen } from '../lib/format';
import type { Agent, Workflow, WorkflowNode, WorkflowRun } from '../lib/types';
import { useStudio, useStudioEvent } from '../state/StudioContext';
import { Badge, Button, EmptyState, ErrorNotice, Field, Modal, PageHeader, Spinner, StatusBadge } from '../components/ui';
import { MarkdownView } from '../components/MarkdownView';

interface StepForm extends WorkflowNode {
  key: string;
}

function newStep(agentId = ''): StepForm {
  return { key: Math.random().toString(36).slice(2), title: '', agent_id: agentId, instruction: '', stop_on_failure: false };
}

export function WorkflowsPage() {
  const { selectedProject, selectedProjectId, agents, openRoom, notify } = useStudio();
  const [workflows, setWorkflows] = useState<Workflow[]>([]);
  const [selectedId, setSelectedId] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [builderOpen, setBuilderOpen] = useState(false);
  const [builderForm, setBuilderForm] = useState({ name: '', description: '', steps: [newStep()] as StepForm[] });
  const [builderError, setBuilderError] = useState('');
  const [saving, setSaving] = useState(false);
  const [runningId, setRunningId] = useState('');
  const [lastRun, setLastRun] = useState<WorkflowRun | null>(null);

  const rootAgents = agents.filter((agent) => !agent.parent_agent_id);
  const selected = workflows.find((workflow) => workflow.id === selectedId) || workflows[0] || null;

  const load = useCallback(async () => {
    if (!selectedProjectId) {
      setWorkflows([]);
      return;
    }
    setLoading(true);
    try {
      const list = await get<Workflow[]>(`/api/projects/${selectedProjectId}/workflows`);
      setWorkflows(list);
      setSelectedId((current) => (current && list.some((item) => item.id === current) ? current : list[0]?.id || ''));
      setError('');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setLoading(false);
    }
  }, [selectedProjectId]);

  useEffect(() => {
    setSelectedId('');
    setLastRun(null);
    void load();
  }, [load]);

  useStudioEvent((event) => {
    if (event.type === 'workflows.changed' || event.type === 'timeline') {
      const payload = event.payload || {};
      if (event.type === 'workflows.changed' || String(payload.type || '').startsWith('workflow.')) {
        if (!selectedProjectId || !payload.project_id || payload.project_id === selectedProjectId) void load();
      }
    }
  });

  const agentName = (id: string) => agents.find((agent) => agent.id === id)?.name || id;

  const saveWorkflow = async () => {
    if (!selectedProjectId) return;
    setSaving(true);
    setBuilderError('');
    try {
      if (!builderForm.name.trim()) throw new Error('Workflow name is required.');
      if (!builderForm.steps.length) throw new Error('Add at least one step.');
      for (const step of builderForm.steps) {
        if (!step.title.trim()) throw new Error('Every step needs a title.');
        if (!step.instruction.trim()) throw new Error('Every step needs an instruction for its agent.');
      }
      const created = await post<Workflow>(`/api/projects/${selectedProjectId}/workflows`, {
        name: builderForm.name,
        description: builderForm.description,
        nodes: builderForm.steps.map(({ key: _key, ...node }) => ({ ...node, title: node.title.trim(), instruction: node.instruction.trim() })),
      });
      await load();
      setSelectedId(created.id);
      setBuilderOpen(false);
      notify(`Workflow saved: ${created.name}`, 'ok');
    } catch (err) {
      setBuilderError(formatError(err));
    } finally {
      setSaving(false);
    }
  };

  const runWorkflow = async (workflow: Workflow) => {
    setRunningId(workflow.id);
    setError('');
    try {
      const run = await post<WorkflowRun>(`/api/workflows/${workflow.id}/run`);
      setLastRun(run);
      await load();
      notify(`Workflow ${run.status}: ${workflow.name}`, run.status === 'completed' ? 'ok' : 'info');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setRunningId('');
    }
  };

  const removeWorkflow = async (workflow: Workflow) => {
    try {
      await del(`/api/workflows/${workflow.id}`);
      await load();
      notify('Workflow removed.', 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  const updateStep = (index: number, patchValue: Partial<StepForm>) => {
    setBuilderForm((form) => ({
      ...form,
      steps: form.steps.map((step, idx) => (idx === index ? { ...step, ...patchValue } : step)),
    }));
  };

  const displayRun = lastRun || selected?.recent_runs?.[0] || null;

  if (!selectedProject) {
    return (
      <div className="page">
        <PageHeader title="Multi-Agent Workflows" description="Design a sequence of steps assigned to different agents and run it with real outputs." />
        <EmptyState icon={<WorkflowIcon size={22} />} title="Open a project to build workflows" description="Workflows live inside a project and create a real task room plus a visible subagent tree when they run." />
      </div>
    );
  }

  return (
    <div className="page">
      <PageHeader
        title="Visual Workflow Builder"
        description="Compose a multi-agent workflow as a visual sequence. Each step dispatches to a real agent; Studio records one visible child agent per step, posts every reply to an Automations room and keeps the run history."
        actions={<Button variant="primary" onClick={() => { setBuilderError(''); setBuilderForm({ name: '', description: '', steps: [newStep(rootAgents[0]?.id || 'agt_karen')] }); setBuilderOpen(true); }}><Plus size={14} /> New workflow</Button>}
      />
      {error && <ErrorNotice message={error} onDismiss={() => setError('')} />}

      <div className="workflow-layout">
        <div className="card" style={{ padding: 11 }}>
          <div className="section-head">
            <h2 className="section-title">Workflows · {selectedProject.name}</h2>
            {loading && <Spinner />}
          </div>
          {!loading && !workflows.length && <div className="card-sub">No workflows yet. Create one to orchestrate research, development, review and testing steps.</div>}
          {workflows.map((workflow) => (
            <button key={workflow.id} className={`room-item ${selected?.id === workflow.id ? 'active' : ''}`} onClick={() => { setSelectedId(workflow.id); setLastRun(null); }}>
              <div className="room-item-name"><WorkflowIcon size={13} /> <span className="truncate grow">{workflow.name}</span></div>
              <div className="room-item-meta">{workflow.nodes.length} step(s){workflow.description ? ` · ${workflow.description}` : ''}</div>
            </button>
          ))}
        </div>

        <div className="stack">
          {!selected ? (
            <EmptyState
              icon={<WorkflowIcon size={22} />}
              title="No workflow selected"
              description="Create a workflow such as: Scout analyzes architecture → Reviewer scans security → Core plans a fix. Then run it and watch the timeline and subagent tree."
              action={<Button variant="accent" onClick={() => { const first = rootAgents[0]?.id || 'agt_karen'; const second = rootAgents[1]?.id || first; setBuilderForm({ name: 'Analyze and review', description: 'Two real agent steps with NeuroForge advisory analysis', steps: [newStep(first), newStep(second)] }); setBuilderOpen(true); }}>Build a starter workflow</Button>}
            />
          ) : (
            <>
              <div className="card">
                <div className="row-between" style={{ alignItems: 'flex-start', marginBottom: 10 }}>
                  <div>
                    <h2 className="card-title" style={{ fontSize: 16 }}>{selected.name}</h2>
                    {selected.description && <p className="card-sub">{selected.description}</p>}
                  </div>
                  <div className="row-wrap">
                    <Button variant="accent" onClick={() => void runWorkflow(selected)} loading={runningId === selected.id} disabled={Boolean(runningId)}>
                      <Play size={14} /> {runningId === selected.id ? 'Running steps...' : 'Run workflow'}
                    </Button>
                    <Button size="sm" variant="danger" onClick={() => void removeWorkflow(selected)} aria-label={`Delete ${selected.name}`}><Trash2 size={13} /></Button>
                  </div>
                </div>
                <div style={{ marginTop: 6 }}>
                  {selected.nodes.map((node, index) => (
                    <div key={node.id || index}>
                      <div className="workflow-node">
                        <div className="workflow-step-num">{index + 1}</div>
                        <div className="grow">
                          <div className="row-wrap" style={{ gap: 6 }}>
                            <strong>{node.title}</strong>
                            <Badge tone="neutral">{agentName(node.agent_id)}</Badge>
                            {node.stop_on_failure && <Badge tone="warn">stop on failure</Badge>}
                          </div>
                          <div className="card-sub">{node.instruction}</div>
                        </div>
                        {index < selected.nodes.length - 1 && <ArrowRight size={15} color="var(--muted)" style={{ marginTop: 4 }} />}
                      </div>
                      {index < selected.nodes.length - 1 && <div className="workflow-connector" />}
                    </div>
                  ))}
                </div>
                <p className="card-sub" style={{ marginTop: 10 }}>
                  Running creates a Studio runner agent with full subagent visibility and one child agent per executed step. Inspect them in Subagent Explorer.
                </p>
              </div>

              {displayRun && (
                <div className="card">
                  <div className="section-head">
                    <div>
                      <h3 className="card-title">Run result</h3>
                      <p className="card-sub">{displayRun.id} · {formatWhen(displayRun.finished_at || displayRun.created_at)}</p>
                    </div>
                    <div className="row-wrap">
                      <StatusBadge status={displayRun.status} />
                      {displayRun.result?.room_id && <Button size="sm" onClick={() => openRoom(displayRun.result.room_id!)}>Open run room <ArrowRight size={12} /></Button>}
                    </div>
                  </div>
                  {(displayRun.result?.steps || []).length ? (
                    <div className="stack" style={{ gap: 9 }}>
                      {(displayRun.result?.steps || []).map((step) => (
                        <div key={step.subagent_id} className="card" style={{ background: '#faf8f3', padding: '10px 12px' }}>
                          <div className="row-wrap" style={{ marginBottom: 5 }}>
                            <Badge tone={step.ok ? 'ok' : 'danger'}>{step.ok ? 'ok' : 'failed'}</Badge>
                            <strong>{step.node.title}</strong>
                            <span className="text-xs text-muted">{step.agent_name} · action {step.action}</span>
                          </div>
                          <MarkdownView text={step.reply_preview || '(no preview)'} />
                          <div className="text-xs text-muted" style={{ marginTop: 5 }}>Subagent: <span className="mono">{step.subagent_id}</span></div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="card-sub">No steps were recorded in this run.</p>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </div>

      <Modal
        open={builderOpen}
        onClose={() => !saving && setBuilderOpen(false)}
        title="Visual workflow builder"
        wide
        footer={
          <>
            <Button onClick={() => setBuilderOpen(false)} disabled={saving}>Cancel</Button>
            <Button variant="accent" onClick={() => void saveWorkflow()} loading={saving}>Save workflow</Button>
          </>
        }
      >
        <ErrorNotice message={builderError} onDismiss={() => setBuilderError('')} />
        <div className="form-row">
          <Field label="Workflow name"><input className="input" value={builderForm.name} onChange={(event) => setBuilderForm({ ...builderForm, name: event.target.value })} placeholder="Research → Develop → Review" autoFocus /></Field>
          <Field label="Description"><input className="input" value={builderForm.description} onChange={(event) => setBuilderForm({ ...builderForm, description: event.target.value })} placeholder="What is this workflow for?" /></Field>
        </div>
        <div className="section-head" style={{ marginTop: 4 }}>
          <h3 className="section-title">Steps ({builderForm.steps.length})</h3>
          <Button size="sm" onClick={() => setBuilderForm({ ...builderForm, steps: [...builderForm.steps, newStep(rootAgents[0]?.id || 'agt_karen')] })}><Plus size={13} /> Add step</Button>
        </div>
        {builderForm.steps.map((step, index) => (
          <div className="step-editor" key={step.key}>
            <div className="row-between" style={{ marginBottom: 8 }}>
              <div className="row"><span className="workflow-step-num">{index + 1}</span><strong>Step {index + 1}</strong></div>
              <Button size="sm" variant="ghost" onClick={() => setBuilderForm({ ...builderForm, steps: builderForm.steps.filter((_, idx) => idx !== index) })} disabled={builderForm.steps.length <= 1} aria-label={`Remove step ${index + 1}`}><Trash2 size={13} /></Button>
            </div>
            <div className="form-row">
              <Field label="Step title"><input className="input" value={step.title} onChange={(event) => updateStep(index, { title: event.target.value })} placeholder="Architecture scan" /></Field>
              <Field label="Assigned agent">
                <select className="select" value={step.agent_id} onChange={(event) => updateStep(index, { agent_id: event.target.value })}>
                  {rootAgents.map((agent) => <option key={agent.id} value={agent.id}>{agent.name} ({agent.role})</option>)}
                </select>
              </Field>
            </div>
            <Field label="Instruction sent to the agent">
              <textarea className="textarea" style={{ minHeight: 54 }} value={step.instruction} onChange={(event) => updateStep(index, { instruction: event.target.value })} placeholder="Example: Analyze this project architecture and list the main components." />
            </Field>
            <label className="checkbox-row">
              <input type="checkbox" checked={Boolean(step.stop_on_failure)} onChange={(event) => updateStep(index, { stop_on_failure: event.target.checked })} />
              Stop the workflow if this step fails
            </label>
          </div>
        ))}
        {!builderForm.steps.length && <div className="banner banner-warn">Add at least one step.</div>}
      </Modal>
    </div>
  );
}
