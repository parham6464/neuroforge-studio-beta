export type PageId =
  | 'workspace'
  | 'karen'
  | 'operations'
  | 'connectors'
  | 'env'
  | 'graph'
  | 'code'
  | 'gitflow'
  | 'references'
  | 'schedules'
  | 'browser'
  | 'mobile'
  | 'more'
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

export interface EnvVarEntry {
  id: string;
  key: string;
  project_id: string;
  scope: 'global' | 'project';
  description: string;
  shared: boolean;
  has_value: boolean;
  preview: string;
  created_by?: string;
  updated_by?: string;
  created_at?: string;
  updated_at?: string;
}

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
  super_agent?: boolean;
  builtin?: boolean;
  internal?: boolean;
  neuroforge_assisted?: boolean;
  avatar?: string;
  avatar_url?: string;
  brain_provider_id?: string;
  brain_model?: string;
  brain_provider_name?: string;
  brain_provider_kind?: string;
  brain_status?: string;
}

export interface Attachment {
  id: string;
  name: string;
  mime: string;
  size: number;
  url: string;
  download_url: string;
  kind: 'image' | 'video' | 'audio' | 'pdf' | 'file' | string;
  path?: string;
  exists?: boolean;
  created_at?: string;
}

export interface RunTask {
  id: string;
  run_id: string;
  order_index: number;
  title: string;
  detail: string;
  status: 'todo' | 'in_progress' | 'done' | 'failed' | string;
  progress: number;
  owner_agent_id?: string | null;
  result: string;
  created_at: string;
  updated_at: string;
}

export interface RunTodo {
  id: string;
  run_id: string;
  order_index: number;
  title: string;
  detail: string;
  status: 'todo' | 'in_progress' | 'done' | 'failed' | 'cancelled' | string;
  progress: number;
  source: string;
  result: string;
  created_at: string;
  updated_at: string;
}

export interface Run {
  id: string;
  project_id?: string | null;
  room_id?: string | null;
  trigger_message_id?: string | null;
  title: string;
  kind: string;
  status: string;
  progress: number;
  summary: string;
  meta: Record<string, any>;
  tasks: RunTask[];
  todos?: RunTodo[];
  task_counts?: { total: number; done: number; in_progress: number; failed: number };
  todo_counts?: { total: number; done: number; in_progress: number; failed: number };
  created_at: string;
  updated_at: string;
  finished_at?: string | null;
}

export interface GoalAttempt {
  iteration: number;
  at?: string;
  duration_ms?: number;
  status: 'reached' | 'not_reached' | 'verification_failed' | 'blocked' | 'error' | string;
  summary: string;
  evidence: string;
  next_step: string;
  verify?: { ok?: boolean; exit_code?: number; output_preview?: string };
  error?: string;
}

export interface GoalRun {
  id: string;
  project_id: string;
  room_id?: string | null;
  agent_id: string;
  title: string;
  goal: string;
  acceptance_criteria: string;
  verify_command: string;
  max_runtime_seconds: number;
  cooldown_seconds: number;
  use_model: boolean;
  provider_id: string;
  model: string;
  status: 'running' | 'pausing' | 'stopping' | 'paused' | 'achieved' | 'blocked' | 'stopped' | 'failed' | string;
  iteration: number;
  attempts: GoalAttempt[];
  last_attempt?: GoalAttempt | null;
  attempts_count?: number;
  progress_percent?: number;
  stage?: string;
  stage_label?: string;
  active_task?: { title: string; detail?: string; progress?: number } | null;
  live_run?: { id: string; status: string; progress: number } | null;
  output_path: string;
  last_error: string;
  elapsed_seconds: number;
  session_id: string;
  started_at: string;
  updated_at: string;
  stopped_at?: string | null;
  finished_at?: string | null;
  report_message_id?: string | null;
}

export interface ScheduledJob {
  id: string;
  name: string;
  project_id: string;
  room_id?: string | null;
  agent_id: string;
  prompt: string;
  schedule_kind: 'interval' | 'daily' | 'weekly' | 'cron' | string;
  interval_seconds: number;
  time_of_day: string;
  weekdays: number[];
  cron_expr: string;
  enabled: boolean;
  next_run_at: string;
  last_run_at?: string | null;
  last_status: string;
  last_error: string;
  last_message_id?: string;
  schedule_label: string;
  created_at: string;
  updated_at: string;
}

export interface Interaction {
  id: string;
  run_id?: string | null;
  room_id?: string | null;
  agent_id?: string | null;
  kind: 'question' | 'login' | 'approval' | string;
  title: string;
  prompt: string;
  url: string;
  options: any[];
  action: Record<string, any>;
  status: 'waiting' | 'answered' | 'done' | 'approved' | 'denied' | 'cancelled' | string;
  response: string;
  created_at: string;
  resolved_at?: string | null;
}

export interface ConnectorField {
  key: string;
  label: string;
  secret?: boolean;
  required?: boolean;
  placeholder?: string;
}

export interface ConnectorKind {
  label: string;
  description: string;
  fields: ConnectorField[];
  actions: string[];
}

export interface Connector {
  id: string;
  name: string;
  kind: string;
  label: string;
  description: string;
  config: Record<string, any>;
  fields: ConnectorField[];
  actions: string[];
  has_secret: Record<string, boolean>;
  configured: boolean;
  status: string;
  last_checked_at?: string | null;
  created_at: string;
}

export interface UsageRoomSummary {
  room_id: string;
  room_name: string;
  project_id?: string;
  project_name?: string;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  cached_tokens: number;
  cache_hit_percent?: number;
  estimated_tokens?: number;
  requests: number;
  last_used_at?: string | null;
}

export interface UsageSummary {
  providers: Array<{
    provider_id: string;
    provider_name: string;
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
    cached_tokens: number;
    cache_hit_percent?: number;
    estimated_tokens?: number;
    requests: number;
    last_used_at?: string | null;
  }>;
  rooms?: UsageRoomSummary[];
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  cached_tokens: number;
  cache_hit_percent?: number;
  estimated_tokens?: number;
  requests?: number;
  subscription?: Record<string, any> | null;
  note: string;
}

export interface ContextUsage {
  used_tokens: number;
  context_window: number;
  percent: number;
  model: string;
  provider_id: string;
  provider_name: string;
  estimated: boolean;
  context_tokens_budget: number;
  selection: Record<string, any>;
  last_request?: {
    input_tokens: number;
    output_tokens: number;
    cached_tokens: number;
    cache_hit_percent: number;
    source?: string;
    model?: string;
    created_at?: string;
  } | null;
  room_usage?: UsageSummary | null;
  usage: UsageSummary;
}

export interface KarenInfo {
  agent: Agent;
  brain: {
    provider_id: string;
    provider_name: string;
    kind: string;
    model: string;
    ready: boolean;
    reason: string;
  };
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
  attachments?: Attachment[];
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
  shared?: boolean;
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
  stt?: {
    engine: string;
    available: boolean;
    engine_installed: boolean;
    ready_languages: string[];
    models: Record<string, { installed: boolean; path: string; downloading: boolean; progress: number; error: string }>;
    note: string;
  };
  tts?: {
    engine: string;
    available: boolean;
    default_voices: Record<string, string>;
    voices: Array<{ id: string; label: string; language: string; gender: string }>;
    fallback: string;
    note: string;
  };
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
