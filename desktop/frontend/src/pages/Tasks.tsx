import { useCallback, useEffect, useMemo, useState } from 'react';
import { Plus, Trash2 } from 'lucide-react';
import { del, formatError, get, patch, post } from '../lib/api';
import type { Run, Task } from '../lib/types';
import { useStudio, useStudioEvent } from '../state/StudioContext';
import { Badge, Button, EmptyState, ErrorNotice, Field, Modal, PageHeader } from '../components/ui';
import { TaskPanel } from '../components/TaskPanel';

const COLUMNS: Array<{ key: string; label: string; tone: 'neutral' | 'info' | 'warn' | 'ok' | 'danger' }> = [
  { key: 'backlog', label: 'Backlog', tone: 'neutral' },
  { key: 'in_progress', label: 'In progress', tone: 'info' },
  { key: 'review', label: 'Review', tone: 'warn' },
  { key: 'done', label: 'Done', tone: 'ok' },
  { key: 'blocked', label: 'Blocked', tone: 'danger' },
];

export function TasksPage() {
  const { selectedProject, selectedProjectId, agents, notify } = useStudio();
  const [tasks, setTasks] = useState<Task[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [error, setError] = useState('');
  const [addOpen, setAddOpen] = useState(false);
  const [form, setForm] = useState({ title: '', description: '', status: 'backlog', priority: 'normal', owner_agent_id: '', evidence: '' });
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!selectedProjectId) {
      setTasks([]);
      setRuns([]);
      return;
    }
    try {
      const [taskList, runList] = await Promise.all([
        get<Task[]>(`/api/projects/${selectedProjectId}/tasks`),
        get<Run[]>(`/api/runs?project_id=${encodeURIComponent(selectedProjectId)}&limit=8`).catch(() => [] as Run[]),
      ]);
      setTasks(taskList);
      setRuns(runList);
      setError('');
    } catch (err) {
      setError(formatError(err));
    }
  }, [selectedProjectId]);

  useEffect(() => {
    void load();
  }, [load]);

  useStudioEvent((event) => {
    if (event.type === 'tasks.changed' || event.type === 'timeline') {
      const payload = event.payload || {};
      if (event.type === 'tasks.changed' || String(payload.type || '').startsWith('task.')) {
        if (!selectedProjectId || !payload.project_id || payload.project_id === selectedProjectId) void load();
      }
    }
    if (event.type === 'run.updated') {
      const updated = event.payload?.run as Run | undefined;
      if (updated && updated.project_id === selectedProjectId) void load();
    }
  });

  const ownerName = (id?: string | null) => agents.find((agent) => agent.id === id)?.name || '';

  const createTask = async () => {
    if (!selectedProjectId) return;
    setBusy(true);
    try {
      await post(`/api/projects/${selectedProjectId}/tasks`, {
        title: form.title,
        description: form.description,
        status: form.status,
        priority: form.priority,
        owner_agent_id: form.owner_agent_id || null,
        evidence: form.evidence,
      });
      await load();
      setAddOpen(false);
      setForm({ title: '', description: '', status: 'backlog', priority: 'normal', owner_agent_id: '', evidence: '' });
      notify('Task created on the shared board.', 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  const moveTask = async (task: Task, status: string) => {
    try {
      await patch(`/api/tasks/${task.id}`, { status });
      await load();
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  const removeTask = async (task: Task) => {
    try {
      await del(`/api/tasks/${task.id}`);
      await load();
      notify('Task removed.', 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  const grouped = useMemo(() => {
    const map: Record<string, Task[]> = Object.fromEntries(COLUMNS.map((column) => [column.key, []]));
    for (const task of tasks) {
      if (!map[task.status]) map[task.status] = [];
      map[task.status].push(task);
    }
    return map;
  }, [tasks]);

  if (!selectedProject) {
    return (
      <div className="page">
        <PageHeader title="Shared Task Board" description="Tasks that agents and people can see, own, move and hand off with evidence." />
        <EmptyState icon={<Plus size={22} />} title="Open a project to use the task board" description="Tasks live in the selected project workspace." />
      </div>
    );
  }

  return (
    <div className="page">
      <PageHeader
        title="Shared Task Board"
        description="A shared Kanban board for the project. Agents are real records; assign an owner, move status and attach evidence so humans and other agents can review it."
        actions={<Button variant="primary" onClick={() => setAddOpen(true)}><Plus size={14} /> New task</Button>}
      />
      {error && <ErrorNotice message={error} onDismiss={() => setError('')} />}

      <section className="nf-prompt-todos-section" aria-label="Prompt todo lists">
        <div className="nf-prompt-todos-head">
          <div className="grow">
            <strong>Todo هر پرامپت</strong>
            <small>هر نوبت گفتگو یک کار جداست: اول todo کلی همان پرامپت را می‌بینی و زیرش مراحل واقعی انجام کار (فکر کردن، ابزارها و پاسخ) باز می‌شوند.</small>
          </div>
          <Badge tone={runs.some((run) => run.status === 'running' || run.status === 'queued') ? 'info' : 'neutral'}>{runs.length} نوبت اخیر</Badge>
        </div>
        {runs.length === 0 && <div className="nf-todo-empty">برای این پروژه هنوز گفتگویی با todo ثبت نشده است. از Workspace یک پیام بفرست.</div>}
        <div className="ws-run-prompt-list nf-prompt-todos-list">
          {runs.slice(0, 6).map((run, index) => {
            const doneTodos = (run.todos || []).filter((todo) => todo.status === 'done').length;
            return (
              <details className={`ws-run-prompt ${run.status === 'running' ? 'active' : ''} status-${run.status}`} key={run.id} open={run.status === 'running' || run.status === 'queued' || index === 0}>
                <summary className="ws-run-prompt-head">
                  <span className="ws-run-prompt-dot" aria-hidden="true" />
                  <span className="grow">
                    <strong className="truncate">{run.title || 'این نوبت'}</strong>
                    <small>
                      {run.status === 'running' ? 'در حال انجام' : run.status === 'queued' ? 'در صف اجرا' : run.status === 'completed' ? 'تمام شد' : run.status === 'failed' ? 'ناموفق' : run.status === 'waiting_input' ? 'منتظر جواب' : run.status}
                      {' · '}todo {doneTodos}/{(run.todos || []).length}
                    </small>
                  </span>
                  <span className="nf-run-prompt-pct">{run.progress}%</span>
                </summary>
                <TaskPanel run={run} title="todo و مراحل این پرامپت" />
              </details>
            );
          })}
        </div>
      </section>

      <div className="nf-tasks-board-head">
        <strong>تختهٔ کارهای پروژه (Task Board)</strong>
        <small>کارت‌های مستقل پروژه برای مالک، اولویت و شاهد؛ جدا از todo هر پرامپت.</small>
      </div>
      <div className="kanban">
        {COLUMNS.map((column) => (
          <div className="kanban-col" key={column.key}>
            <div className="kanban-col-head">
              <span>{column.label}</span>
              <Badge tone={column.tone}>{grouped[column.key]?.length || 0}</Badge>
            </div>
            {(grouped[column.key] || []).map((task) => (
              <div className="kanban-card" key={task.id}>
                <div className="row-between" style={{ alignItems: 'flex-start' }}>
                  <div className="kanban-card-title">{task.title}</div>
                  <Badge tone={task.priority === 'high' ? 'danger' : task.priority === 'low' ? 'outline' : 'neutral'}>{task.priority}</Badge>
                </div>
                {task.description && <div className="kanban-card-desc">{task.description}</div>}
                {task.evidence && <div className="text-xs text-muted" style={{ marginBottom: 5 }}><strong>Evidence:</strong> {task.evidence}</div>}
                {task.owner_agent_id && <div className="text-xs text-muted">Owner: {ownerName(task.owner_agent_id) || task.owner_agent_id}</div>}
                <div className="kanban-card-foot">
                  <select className="select" style={{ width: 'auto', padding: '3px 6px', fontSize: 11.5 }} value={task.status} onChange={(event) => void moveTask(task, event.target.value)} aria-label={`Move ${task.title}`}>
                    {COLUMNS.map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}
                  </select>
                  <Button size="sm" variant="ghost" onClick={() => void removeTask(task)} aria-label={`Delete ${task.title}`}><Trash2 size={13} /></Button>
                </div>
              </div>
            ))}
            {!(grouped[column.key] || []).length && <div className="text-xs text-muted" style={{ padding: '8px 2px' }}>No tasks here.</div>}
          </div>
        ))}
      </div>

      <Modal
        open={addOpen}
        onClose={() => !busy && setAddOpen(false)}
        title="New task"
        footer={
          <>
            <Button onClick={() => setAddOpen(false)} disabled={busy}>Cancel</Button>
            <Button variant="accent" onClick={() => void createTask()} loading={busy} disabled={!form.title.trim()}>Create task</Button>
          </>
        }
      >
        <Field label="Title"><input className="input" value={form.title} onChange={(event) => setForm({ ...form, title: event.target.value })} placeholder="Fix the calculation bug" autoFocus /></Field>
        <Field label="Description"><textarea className="textarea" value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} placeholder="What needs to happen and why?" /></Field>
        <div className="form-row-3">
          <Field label="Status">
            <select className="select" value={form.status} onChange={(event) => setForm({ ...form, status: event.target.value })}>
              {COLUMNS.map((column) => <option key={column.key} value={column.key}>{column.label}</option>)}
            </select>
          </Field>
          <Field label="Priority">
            <select className="select" value={form.priority} onChange={(event) => setForm({ ...form, priority: event.target.value })}>
              <option value="low">low</option>
              <option value="normal">normal</option>
              <option value="high">high</option>
            </select>
          </Field>
          <Field label="Owner agent">
            <select className="select" value={form.owner_agent_id} onChange={(event) => setForm({ ...form, owner_agent_id: event.target.value })}>
              <option value="">Unassigned</option>
              {agents.filter((agent) => !agent.parent_agent_id).map((agent) => <option key={agent.id} value={agent.id}>{agent.name}</option>)}
            </select>
          </Field>
        </div>
        <Field label="Evidence (optional)" hint="Link or describe the real evidence for this task, e.g. a test result or review output.">
          <input className="input" value={form.evidence} onChange={(event) => setForm({ ...form, evidence: event.target.value })} placeholder="pytest output, commit, review note..." />
        </Field>
      </Modal>
    </div>
  );
}
