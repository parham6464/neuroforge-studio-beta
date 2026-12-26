import { useEffect, useRef, useState } from 'react';
import {
  Archive,
  BriefcaseBusiness,
  CheckCircle2,
  FolderInput,
  FolderKanban,
  FolderOpen,
  GitBranch,
  MessagesSquare,
  Pencil,
  Plus,
  Trash2,
  Upload,
} from 'lucide-react';
import { del, downloadJson, formatError, get, patch, post } from '../lib/api';
import { formatWhen } from '../lib/format';
import type { Project } from '../lib/types';
import { useStudio } from '../state/StudioContext';
import { Badge, Button, EmptyState, ErrorNotice, Field, Modal, PageHeader } from '../components/ui';

export function ProjectsPage() {
  const {
    projects,
    selectedProjectId,
    selectedProject,
    setSelectedProjectId,
    refreshProjects,
    refreshDashboard,
    notify,
    setPage,
  } = useStudio();
  const [open, setOpen] = useState(false);
  const [path, setPath] = useState('');
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [category, setCategory] = useState('General');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [deleteTarget, setDeleteTarget] = useState<Project | null>(null);
  const [editTarget, setEditTarget] = useState<Project | null>(null);
  const [editForm, setEditForm] = useState({ name: '', description: '', category: 'General' });
  const [editBusy, setEditBusy] = useState(false);
  const [editError, setEditError] = useState('');
  const fileRef = useRef<HTMLInputElement>(null);

  const openEdit = (project: Project) => {
    setEditError('');
    setEditForm({ name: project.name || '', description: project.description || '', category: project.category || 'General' });
    setEditTarget(project);
  };

  const saveEdit = async () => {
    if (!editTarget) return;
    if (!editForm.name.trim()) {
      setEditError('نام پروژه نمی‌تواند خالی باشد.');
      return;
    }
    setEditBusy(true);
    setEditError('');
    try {
      const updated = await patch<Project>(`/api/projects/${editTarget.id}`, {
        name: editForm.name.trim(),
        description: editForm.description,
        category: editForm.category.trim() || 'General',
      });
      await Promise.all([refreshProjects(), refreshDashboard()]);
      notify(`نام پروژه به «${updated.name}» تغییر کرد.`, 'ok');
      setEditTarget(null);
    } catch (err) {
      setEditError(formatError(err));
    } finally {
      setEditBusy(false);
    }
  };

  useEffect(() => {
    const off = window.studio?.onProjectFolderPicked?.((folder) => {
      setPath(folder);
      setName(folder.split(/[\\/]/).filter(Boolean).pop() || '');
      setError('');
      setOpen(true);
    });
    return () => {
      if (typeof off === 'function') off();
    };
  }, []);

  const browse = async () => {
    try {
      const picked = await window.studio?.selectFolder();
      if (picked) {
        setPath(picked);
        if (!name) setName(picked.split(/[\\/]/).filter(Boolean).pop() || '');
      }
    } catch (err) {
      setError(formatError(err));
    }
  };

  const create = async () => {
    setBusy(true);
    setError('');
    try {
      const project = await post<Project>('/api/projects', {
        name: name.trim() || undefined,
        path,
        description,
        category,
      });
      await Promise.all([refreshProjects(), refreshDashboard()]);
      setSelectedProjectId(project.id);
      notify(`Project opened: ${project.name}`, 'ok');
      setOpen(false);
      setPath('');
      setName('');
      setDescription('');
      setCategory('General');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const exportProject = async (project: Project) => {
    try {
      const payload = await get(`/api/projects/${project.id}/export?full=true`);
      downloadJson(`${project.name.replace(/[^A-Za-z0-9_-]+/g, '-')}.nfproject`, payload);
      notify('Exported .nfproject manifest with full bundle.', 'ok');
    } catch (err) {
      notify(formatError(err), 'error');
    }
  };

  const importFile = async (file: File) => {
    try {
      const payload = JSON.parse(await file.text());
      const result = await post('/api/projects/import', payload);
      await Promise.all([refreshProjects(), refreshDashboard()]);
      setSelectedProjectId(result.project.id);
      notify(`Imported ${result.project.name}: ${result.rooms_created} room(s), ${result.messages_imported} message(s).`, 'ok');
    } catch (err) {
      notify(`Import failed: ${formatError(err)}`, 'error');
    } finally {
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const remove = async () => {
    if (!deleteTarget) return;
    setBusy(true);
    try {
      await del(`/api/projects/${deleteTarget.id}`);
      await Promise.all([refreshProjects(), refreshDashboard()]);
      notify(`Removed ${deleteTarget.name} from Studio. Files on disk were not touched.`, 'ok');
      setDeleteTarget(null);
    } catch (err) {
      notify(formatError(err), 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page">
      <PageHeader
        title="Projects"
        description="Every project is a local folder plus its own workspace of categorized rooms, tasks, workflows, snapshots, benchmarks and engineering memory. The .nfproject manifest can be exported and imported anywhere."
        actions={
          <>
            <input
              ref={fileRef}
              type="file"
              accept=".nfproject,.json,application/json"
              style={{ display: 'none' }}
              onChange={(event) => {
                const file = event.target.files?.[0];
                if (file) void importFile(file);
              }}
            />
            <Button onClick={() => fileRef.current?.click()}>
              <Upload size={14} /> Import .nfproject
            </Button>
            <Button variant="primary" onClick={() => { setError(''); setOpen(true); }}>
              <Plus size={14} /> Open project folder
            </Button>
          </>
        }
      />

      {!projects.length ? (
        <EmptyState
          icon={<FolderKanban size={22} />}
          title="No projects yet"
          description="Open a folder containing code, docs or anything you work on. Studio reads it locally; NeuroForge tools run against that exact path."
          action={<Button variant="accent" onClick={() => setOpen(true)}><FolderOpen size={14} /> Open project folder</Button>}
        />
      ) : (
        <div className="stack">
          <div className="grid-2">
            {projects.map((project) => {
              const active = project.id === selectedProjectId;
              return (
                <div className="card" key={project.id} style={active ? { borderColor: 'var(--accent)', boxShadow: 'inset 3px 0 0 var(--accent)' } : undefined}>
                  <div className="row-between" style={{ alignItems: 'flex-start' }}>
                    <div className="row" style={{ alignItems: 'flex-start' }}>
                      <div className="agent-avatar"><BriefcaseBusiness size={15} /></div>
                      <div>
                        <h2 className="card-title">{project.name}</h2>
                        <div className="card-sub break mono" style={{ fontSize: 11.5 }}>{project.path}</div>
                      </div>
                    </div>
                    {active && <Badge tone="accent"><CheckCircle2 size={11} /> selected</Badge>}
                  </div>
                  {project.description && <p className="text-sm" style={{ margin: '9px 0 4px' }}>{project.description}</p>}
                  <div className="row-wrap" style={{ marginTop: 8 }}>
                    <Badge tone="neutral">{project.category}</Badge>
                    {project.is_git ? <Badge tone="info"><GitBranch size={11} /> git</Badge> : <Badge tone="outline">no git</Badge>}
                    <Badge tone="neutral">{project.room_count ?? 0} rooms</Badge>
                    <Badge tone="neutral">{project.task_count ?? 0} tasks</Badge>
                    {(project.room_categories || []).slice(0, 4).map((cat) => (
                      <Badge key={cat} tone="outline">{cat}</Badge>
                    ))}
                  </div>
                  <div className="row-wrap" style={{ marginTop: 12 }}>
                    <Button
                      size="sm"
                      variant={active ? 'default' : 'primary'}
                      onClick={() => {
                        setSelectedProjectId(project.id);
                        notify(`Selected ${project.name}`, 'ok');
                      }}
                    >
                      {active ? 'Selected' : 'Select'}
                    </Button>
                    <Button size="sm" onClick={() => { setSelectedProjectId(project.id); setPage('chat'); }}>
                      <MessagesSquare size={13} /> Workspace rooms
                    </Button>
                    <Button size="sm" onClick={() => openEdit(project)} data-testid="project-edit" aria-label={`ویرایش ${project.name}`}>
                      <Pencil size={13} /> ویرایش
                    </Button>
                    <Button size="sm" onClick={() => void exportProject(project)}>
                      <Archive size={13} /> Export .nfproject
                    </Button>
                    <Button size="sm" variant="danger" onClick={() => setDeleteTarget(project)} aria-label={`Remove ${project.name}`}>
                      <Trash2 size={13} />
                    </Button>
                  </div>
                </div>
              );
            })}
          </div>

          {selectedProject && (
            <div className="card">
              <div className="section-head">
                <h2 className="section-title">Project workspace · {selectedProject.name}</h2>
                <Button size="sm" variant="ghost" onClick={() => setPage('memory')}>Engineering memory <FolderInput size={13} /></Button>
              </div>
              <p className="card-sub" style={{ marginBottom: 10 }}>
                A project holds categorized rooms (Personal, Team, Task), file-scoped context, agents, workflows, task boards, snapshots and a portable manifest.
              </p>
              <div className="grid-3">
                <button className="card card-flat" style={{ textAlign: 'left' }} onClick={() => setPage('chat')}>
                  <MessagesSquare size={17} color="var(--accent)" />
                  <div className="card-title" style={{ marginTop: 6 }}>Shared chat rooms</div>
                  <div className="card-sub">Create personal, team or task rooms grouped by Backend, Frontend, Security, Research and more.</div>
                </button>
                <button className="card card-flat" style={{ textAlign: 'left' }} onClick={() => setPage('changes')}>
                  <GitBranch size={17} color="var(--amber)" />
                  <div className="card-title" style={{ marginTop: 6 }}>Change intelligence</div>
                  <div className="card-sub">See file changes, NeuroForge impact, snapshots and approval-gated restore.</div>
                </button>
                <button className="card card-flat" style={{ textAlign: 'left' }} onClick={() => setPage('benchmarks')}>
                  <Archive size={17} color="var(--accent)" />
                  <div className="card-title" style={{ marginTop: 6 }}>Benchmark lab</div>
                  <div className="card-sub">Run the real native-vs-assisted NeuroForge benchmark on this project and keep the history.</div>
                </button>
              </div>
              <p className="card-sub" style={{ marginTop: 10 }}>
                Selected {formatWhen(selectedProject.updated_at)} · {selectedProject.path}
              </p>
            </div>
          )}
        </div>
      )}

      <Modal
        open={open}
        onClose={() => !busy && setOpen(false)}
        title="Open a project folder"
        footer={
          <>
            <Button onClick={() => setOpen(false)} disabled={busy}>Cancel</Button>
            <Button variant="accent" onClick={() => void create()} loading={busy} disabled={!path.trim()}>Open project</Button>
          </>
        }
      >
        <ErrorNotice message={error} onDismiss={() => setError('')} />
        <Field label="Folder path" hint="Use Browse in the desktop app, or paste any absolute local folder path.">
          <div className="row">
            <input className="input grow" value={path} onChange={(event) => setPath(event.target.value)} placeholder="D:\projects\my-app" aria-label="Project folder path" />
            {window.studio?.selectFolder && (
              <Button onClick={() => void browse()}><FolderOpen size={14} /> Browse</Button>
            )}
          </div>
        </Field>
        <div className="form-row">
          <Field label="Display name" hint="Optional; defaults to folder name.">
            <input className="input" value={name} onChange={(event) => setName(event.target.value)} placeholder="My project" />
          </Field>
          <Field label="Category">
            <select className="select" value={category} onChange={(event) => setCategory(event.target.value)}>
              <option>General</option>
              <option>Web application</option>
              <option>Backend / API</option>
              <option>Mobile</option>
              <option>Desktop</option>
              <option>Research</option>
              <option>Automation</option>
            </select>
          </Field>
        </div>
        <Field label="Description" hint="What is this project for? Stored in Studio and in the .nfproject manifest.">
          <textarea className="textarea" value={description} onChange={(event) => setDescription(event.target.value)} placeholder="Short description of the project and current goal." />
        </Field>
      </Modal>

      <Modal
        open={Boolean(editTarget)}
        onClose={() => !editBusy && setEditTarget(null)}
        title="ویرایش پروژه"
        footer={
          <>
            <Button onClick={() => setEditTarget(null)} disabled={editBusy}>انصراف</Button>
            <Button variant="accent" onClick={() => void saveEdit()} loading={editBusy} data-testid="project-edit-save">ذخیرهٔ تغییرات</Button>
          </>
        }
      >
        <ErrorNotice message={editError} onDismiss={() => setEditError('')} />
        <Field label="نام پروژه" hint="نام نمایشی پروژه در استودیو؛ پوشهٔ روی دیسک تغییر نمی‌کند.">
          <input className="input" value={editForm.name} onChange={(event) => setEditForm({ ...editForm, name: event.target.value })} placeholder="My project" autoFocus data-testid="project-edit-name" />
        </Field>
        <Field label="دسته‌بندی">
          <input className="input" value={editForm.category} onChange={(event) => setEditForm({ ...editForm, category: event.target.value })} placeholder="General" />
        </Field>
        <Field label="توضیح">
          <textarea className="textarea" value={editForm.description} onChange={(event) => setEditForm({ ...editForm, description: event.target.value })} placeholder="این پروژه برای چیست؟" />
        </Field>
      </Modal>

      <Modal
        open={Boolean(deleteTarget)}
        onClose={() => !busy && setDeleteTarget(null)}
        title="Remove project from Studio?"
        footer={
          <>
            <Button onClick={() => setDeleteTarget(null)} disabled={busy}>Cancel</Button>
            <Button variant="danger" onClick={() => void remove()} loading={busy}>Remove from Studio</Button>
          </>
        }
      >
        <p className="text-sm">
          This removes <strong>{deleteTarget?.name}</strong> and its Studio rooms, chats, tasks, snapshots and memory from the local Studio database. <strong>No files in the project folder on disk are deleted.</strong>
        </p>
      </Modal>
    </div>
  );
}
