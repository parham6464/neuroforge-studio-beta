import { useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, FileCode2, FileJson, FileText, Folder, FolderOpen } from 'lucide-react';

export type ProjectFileEntry = { path: string; size: number; dir: string };

type TreeNode = {
  name: string;
  path: string;
  type: 'folder' | 'file';
  size?: number;
  children: TreeNode[];
};

function buildTree(files: ProjectFileEntry[]): TreeNode[] {
  const root: TreeNode = { name: '', path: '', type: 'folder', children: [] };
  const folders = new Map<string, TreeNode>([['', root]]);
  const ensureFolder = (parts: string[]): TreeNode => {
    let current = root;
    let path = '';
    for (const part of parts) {
      path = path ? `${path}/${part}` : part;
      let next = folders.get(path);
      if (!next) {
        next = { name: part, path, type: 'folder', children: [] };
        folders.set(path, next);
        current.children.push(next);
      }
      current = next;
    }
    return current;
  };
  for (const file of files) {
    const parts = String(file.path || '').replace(/\\/g, '/').split('/').filter(Boolean);
    if (!parts.length) continue;
    const fileName = parts.pop() as string;
    const parent = ensureFolder(parts);
    parent.children.push({ name: fileName, path: parts.concat(fileName).join('/'), type: 'file', size: file.size, children: [] });
  }
  const sortNode = (node: TreeNode) => {
    node.children.sort((a, b) => {
      if (a.type !== b.type) return a.type === 'folder' ? -1 : 1;
      return a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' });
    });
    node.children.forEach(sortNode);
  };
  sortNode(root);
  return root.children;
}

function iconFor(name: string) {
  const lower = name.toLowerCase();
  if (lower.endsWith('.json')) return <FileJson size={14} />;
  if (/\.(md|txt|rst|log|csv)$/.test(lower)) return <FileText size={14} />;
  return <FileCode2 size={14} />;
}

function formatSize(size?: number): string {
  if (!size) return '';
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${Math.round(size / 102.4) / 10} KB`;
  return `${Math.round(size / 1024 / 102.4) / 10} MB`;
}

function TreeRow({
  node,
  depth,
  expanded,
  toggle,
  onOpen,
  activePath,
  compact,
}: {
  node: TreeNode;
  depth: number;
  expanded: Record<string, boolean>;
  toggle: (path: string, open: boolean) => void;
  onOpen: (path: string) => void;
  activePath?: string;
  compact?: boolean;
}) {
  const isFolder = node.type === 'folder';
  const open = expanded[node.path] ?? depth < 1;
  if (isFolder) {
    return (
      <div className="nf-tree-node" role="treeitem" aria-expanded={open}>
        <button
          type="button"
          className={`nf-tree-row folder ${open ? 'open' : ''}`}
          style={{ paddingInlineStart: 8 + depth * 14 }}
          onClick={() => toggle(node.path, open)}
          title={node.path}
        >
          {open ? <ChevronDown size={13} className="nf-tree-chevron" /> : <ChevronRight size={13} className="nf-tree-chevron" />}
          {open ? <FolderOpen size={15} className="nf-tree-icon folder" /> : <Folder size={15} className="nf-tree-icon folder" />}
          <span className="truncate">{node.name}</span>
          <small>{node.children.length}</small>
        </button>
        {open && (
          <div role="group">
            {node.children.map((child) => (
              <TreeRow key={`${child.type}:${child.path}`} node={child} depth={depth + 1} expanded={expanded} toggle={toggle} onOpen={onOpen} activePath={activePath} compact={compact} />
            ))}
          </div>
        )}
      </div>
    );
  }
  return (
    <button
      type="button"
      role="treeitem"
      className={`nf-tree-row file ${activePath === node.path ? 'active' : ''}`}
      style={{ paddingInlineStart: 24 + depth * 14 }}
      onClick={() => onOpen(node.path)}
      title={`${node.path} · ${formatSize(node.size)}`}
    >
      <span className="nf-tree-icon">{iconFor(node.name)}</span>
      <span className="truncate">{node.name}</span>
      {!compact && <small>{formatSize(node.size)}</small>}
    </button>
  );
}

export function FileTree({
  files,
  onOpen,
  activePath,
  compact = false,
  loading = false,
}: {
  files: ProjectFileEntry[];
  onOpen: (path: string) => void;
  activePath?: string;
  compact?: boolean;
  loading?: boolean;
}) {
  const tree = useMemo(() => buildTree(files), [files]);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const toggle = (path: string, open: boolean) => setExpanded((current) => ({ ...current, [path]: !(current[path] ?? open) }));
  if (loading && !files.length) {
    return <div className="nf-tree-empty">در حال خواندن فایل‌های پروژه…</div>;
  }
  if (!tree.length) {
    return <div className="nf-tree-empty">فایلی در این پروژه پیدا نشد.</div>;
  }
  return (
    <div className={`nf-file-tree ${compact ? 'compact' : ''}`} role="tree" aria-label="پروژه فایل‌ها">
      {tree.map((node) => (
        <TreeRow key={`${node.type}:${node.path}`} node={node} depth={0} expanded={expanded} toggle={toggle} onOpen={onOpen} activePath={activePath} compact={compact} />
      ))}
    </div>
  );
}
