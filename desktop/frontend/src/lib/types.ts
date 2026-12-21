export type PageId =
  | 'dashboard'
  | 'projects'
  | 'chat'
  | 'hub'
  | 'agents'
  | 'subagents'
  | 'timeline'
  | 'changes'
  | 'tasks'
  | 'workflows'
  | 'benchmarks'
  | 'memory'
  | 'voice'
  | 'privacy';

export interface Project {
  id: string;
  name: string;
  path: string;
  description: string;
  category: string;
  context: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  is_git: boolean;
  room_count?: number;
  room_categories?: string[];
  task_count?: number;
}

export interface LinkedFile {
  path: string;
  sha256?: string;
  commit?: string;
  linked_at?: string;
  exists?: boolean;
  current_sha256?: string;
  stale: boolean;
}

export interface Agent {
  id: string;
  name: string;
  engine: string;
  provider_id?: string | null;
  provider_name?: string;
  provider_kind?: string;
  model: string;
  role: string;
  status: string;
  current_task: string;
  parent_agent_id?: string | null;
  subagent_visibility: 'full' | 'partial' | 'unavailable' | string;
  config: Record<string, any>;
  capabilities: Record<string, any>;
  usage?: { messages: number; actions: number; tokens: number | null };
  room_ids?: string[];
  created_at?: string;
  last_active_at?: string | null;
  children?: Agent[];
}

export interface Room {
  id: string;
  project_id: string;
  name: string;
  kind: 'personal' | 'team' | 'task' | string;
  category: string;
  description: string;
  linked_files: LinkedFile[];
  auto_dispatch: boolean;
  active_session_id?: string;
  agents: Agent[];
  message_count?: number;
  last_message_at?: string | null;
  project_name?: string;
  project_path?: string;
  created_at?: string;
}

export interface Message {
  id: string;
  room_id: string;
  session_id: string;
  sender_type: 'user' | 'agent' | string;
  sender_id?: string | null;
  sender_name: string;
  recipient_id: string;
  kind: string;
  content: string;
  artifact?: any;
  requires_response?: boolean;
  created_at: string;
}

export interface TimelineEvent {
  id: number;
  project_id?: string | null;
  room_id?: string | null;
  agent_id?: string | null;
  type: string;
  title: string;
  detail: string;
  payload: Record<string, any>;
  created_at: string;
}

export interface Provider {
  id: string;
  name: string;
  kind: string;
  base_url: string;
  models: string[];
  capabilities: Record<string, any>;
  config: Record<string, any>;
  status: string;
  last_checked_at?: string | null;
  has_key: boolean;
  created_at?: string;
}

export interface Task {
  id: string;
  project_id: string;
  room_id?: string | null;
  title: string;
  description: string;
  status: 'backlog' | 'in_progress' | 'review' | 'done' | 'blocked' | string;
  owner_agent_id?: string | null;
  priority: string;
  evidence: string;
  created_at: string;
  updated_at: string;
}

export interface WorkflowNode {
  id?: string;
  title: string;
  agent_id: string;
  instruction: string;
  stop_on_failure?: boolean;
}

export interface Workflow {
  id: string;
  project_id: string;
  name: string;
  description: string;
  nodes: WorkflowNode[];
  created_at: string;
  updated_at: string;
  recent_runs?: WorkflowRun[];
}

export interface WorkflowRun {
  id: string;
  workflow_id: string;
  status: string;
  result: {
    runner_agent_id?: string;
    room_id?: string;
    all_ok?: boolean;
    steps?: Array<{
      index: number;
      node: WorkflowNode;
      agent_id: string;
      agent_name: string;
      subagent_id: string;
      ok: boolean;
      action: string;
      evidence: Record<string, any>;
      message_id: string;
      reply_preview: string;
    }>;
  };
  created_at: string;
  finished_at?: string | null;
}

export interface Snapshot {
  id: string;
  project_id: string;
  rel_path: string;
  snapshot_path: string;
  sha256: string;
  size: number;
  git_commit: string;
  note: string;
  created_at: string;
  exists_on_disk?: boolean;
}

export interface Approval {
  id: string;
  project_id?: string | null;
  kind: string;
  title: string;
  detail: string;
  payload: Record<string, any>;
  status: string;
  created_at: string;
  decided_at?: string | null;
}

export interface BenchmarkRecord {
  id: string;
  project_id: string;
  label: string;
  runs: number;
  result: Record<string, any>;
  measured_improvement: boolean | null;
  regression?: boolean;
  method?: string;
  created_at: string;
}

export interface MemoryEntry {
  id: string;
  project_id: string;
  kind: string;
  title: string;
  content: string;
  tags: string[];
  created_at: string;
}

export interface Dashboard {
  studio_version: string;
  neuroforge: {
    version: string;
    identity: string;
    decision_authority: string;
    cognitive_sovereignty: string;
    source: string;
    executable: string;
    mcp_command: string[];
  };
  vault: { available: boolean; backend: string; encrypted_at_rest: boolean; detail: string };
  counts: {
    projects: number;
    rooms: number;
    agents: number;
    all_agents: number;
    active_agents: number;
    pending_approvals: number;
    tasks_open: number;
    benchmarks: number;
  };
  projects: Project[];
  agents: Agent[];
  pending_approvals: Approval[];
  recent_timeline: TimelineEvent[];
  providers: Array<{ id: string; name: string; kind: string; status: string; has_key: boolean; models: string[] }>;
}

export interface RuntimeInfo {
  studio_version: string;
  neuroforge: Dashboard['neuroforge'];
  runtime: {
    frozen: boolean;
    executable: string;
    data_dir: string;
    static_dir?: string | null;
    neuroforge_source?: string | null;
    python: string;
  };
  vault: Dashboard['vault'];
  plugins: Array<{ kind: string; name: string; description: string; capabilities: Record<string, any>; builtin: boolean }>;
  tools: Array<{ name: string; description: string; category: string }>;
  integrations: {
    mcp_command: { command: string; args: string[] };
    source_command?: string | null;
    tool_count: number;
    tools: string[];
    clients: Record<string, any>;
    note: string;
  };
  voice: VoiceStatus;
}

export interface VoiceStatus {
  browser_tts: string;
  browser_stt: string;
  server_transcription: {
    available: boolean;
    providers: Array<{ id: string; name: string; base_url: string; has_key: boolean; usable: boolean; transcription_model: string }>;
  };
  languages: string[];
  native_provider_audio: string;
}

export interface PrivacyOverview {
  vault: Dashboard['vault'];
  keys_in_sqlite: boolean;
  providers: Array<{ id: string; name: string; kind: string; has_key: boolean; base_url: string }>;
  pending_approvals: Approval[];
  approvals: Approval[];
  audit: Array<{
    id: number;
    provider_id?: string;
    provider_name: string;
    direction: string;
    host: string;
    model: string;
    metadata: Record<string, any>;
    created_at: string;
  }>;
  protected_operations: string[];
  note: string;
}
