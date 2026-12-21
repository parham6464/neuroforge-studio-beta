import { useCallback, useEffect, useState } from 'react';
import { Bot, GitBranch, RefreshCw, ShieldQuestion } from 'lucide-react';
import { formatError, get } from '../lib/api';
import { formatWhen, initials } from '../lib/format';
import type { Agent } from '../lib/types';
import { useStudioEvent } from '../state/StudioContext';
import { Badge, Button, EmptyState, ErrorNotice, PageHeader, Spinner, StatusBadge } from '../components/ui';

interface TreeResponse {
  roots: Agent[];
  total: number;
  note: string;
}

function visibilityTone(value: string) {
  if (value === 'full') return 'ok' as const;
  if (value === 'partial') return 'warn' as const;
  return 'neutral' as const;
}

function TreeNode({ node, depth = 0 }: { node: Agent; depth?: number }) {
  const children = node.children || [];
  return (
    <div className={depth === 0 ? '' : 'tree-node'}>
      <div className={`tree-card ${depth === 0 ? 'root' : ''}`}>
        <div className="agent-avatar">{initials(node.name)}</div>
        <div className="grow" style={{ minWidth: 0 }}>
          <div className="row-wrap">
            <strong style={{ fontSize: 13.5 }}>{node.name}</strong>
            {depth === 0 && <Badge tone="outline">root</Badge>}
            <Badge tone="neutral">{node.role}</Badge>
            <Badge tone={visibilityTone(node.subagent_visibility)} title="Honest subagent visibility contract">subagents: {node.subagent_visibility}</Badge>
          </div>
          <div className="card-sub">
            {node.engine} {node.model ? `· ${node.model}` : ''}
            {node.current_task ? ` · ${node.current_task}` : ''}
            {node.last_active_at ? ` · ${formatWhen(node.last_active_at)}` : ''}
          </div>
        </div>
        <StatusBadge status={node.status} />
      </div>
      {children.length > 0 ? (
        <div>
          {children.map((child) => <TreeNode key={child.id} node={child} depth={depth + 1} />)}
        </div>
      ) : node.subagent_visibility === 'unavailable' ? (
        <div className="tree-children-note">
          <ShieldQuestion size={12} style={{ display: 'inline', marginRight: 4, verticalAlign: -2 }} />
          Engine reports <span className="mono">subagent_visibility = unavailable</span>. Studio displays no invented children.
        </div>
      ) : (
        <div className="tree-children-note">No child subagents reported for this agent yet.</div>
      )}
    </div>
  );
}

export function SubagentsPage() {
  const [tree, setTree] = useState<TreeResponse | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const data = await get<TreeResponse>('/api/agents/tree');
      setTree(data);
      setError('');
    } catch (err) {
      setError(formatError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useStudioEvent((event) => {
    if (event.type === 'agents.changed' || event.type === 'timeline') {
      const timelineType = event.payload?.type || '';
      if (event.type === 'agents.changed' || timelineType.startsWith('subagent.') || timelineType.startsWith('workflow.') || timelineType.startsWith('agent.')) {
        void load();
      }
    }
  });

  const flatten = (nodes: Agent[]): Agent[] => nodes.flatMap((node) => [node, ...flatten(node.children || [])]);
  const all = tree ? flatten(tree.roots) : [];
  const visibilityCounts = all.reduce<Record<string, number>>((acc, node) => {
    acc[node.subagent_visibility] = (acc[node.subagent_visibility] || 0) + 1;
    return acc;
  }, {});

  return (
    <div className="page">
      <PageHeader
        title="Subagent Explorer"
        description="Inspect parent and child agents across engines. Lineage is shown only when an engine reports it or Studio creates it for a workflow. Engines that expose nothing report subagent_visibility = unavailable and show no children."
        actions={<Button onClick={() => void load()}><RefreshCw size={14} /> Refresh</Button>}
      />
      {error && <ErrorNotice message={error} onDismiss={() => setError('')} />}

      <div className="stat-grid" style={{ gridTemplateColumns: 'repeat(4, minmax(0, 1fr))' }}>
        <div className="stat-card"><div className="stat-label"><Bot size={13} /> Total records</div><div className="stat-value">{tree?.total ?? 0}</div><div className="stat-note">Roots + reported/created children</div></div>
        <div className="stat-card"><div className="stat-label"><GitBranch size={13} /> Roots</div><div className="stat-value">{tree?.roots.length ?? 0}</div><div className="stat-note">Top-level agents</div></div>
        <div className="stat-card"><div className="stat-label">full visibility</div><div className="stat-value">{visibilityCounts.full || 0}</div><div className="stat-note">Complete lineage</div></div>
        <div className="stat-card"><div className="stat-label">unavailable</div><div className="stat-value">{visibilityCounts.unavailable || 0}</div><div className="stat-note">No fabricated children</div></div>
      </div>

      <div className="banner banner-info">
        <GitBranch size={15} style={{ flexShrink: 0, marginTop: 1 }} />
        <span>
          <strong>How to see children:</strong> run a multi-step workflow from Workflow Builder. Studio creates a visible runner agent with <span className="mono">subagent_visibility = full</span> and one real child per executed step. An external engine may report children only after you declare its visibility capability and it returns structured lineage.
        </span>
      </div>

      {loading && !tree ? (
        <Spinner label="Loading agent tree" />
      ) : !tree || !tree.roots.length ? (
        <EmptyState icon={<GitBranch size={22} />} title="No agents to inspect" description="Add an agent or run a workflow to populate the tree." />
      ) : (
        <div className="card">
          <div className="tree">
            {tree.roots.map((node) => <TreeNode key={node.id} node={node} />)}
          </div>
          <p className="card-sub" style={{ marginTop: 12 }}>{tree.note}</p>
        </div>
      )}
    </div>
  );
}
