export interface MetaInfo {
  name: string;
  version: string;
  provider: string;
  model: string;
  sandbox_backend: string;
  policy_version: string;
}

export interface TaskItem {
  id: string;
  goal: string;
  status: string;
  dry_run?: boolean;
  error_reason?: string | null;
  result_summary?: string | null;
  usage: {
    steps: number;
    input_tokens: number;
    output_tokens: number;
    cost_usd: number;
    wall_clock_s: number;
  };
  budget?: {
    max_steps: number;
    max_tokens: number;
    max_cost_usd: number;
    max_wall_clock_s: number;
  };
  created_at: string;
  updated_at?: string;
}

export interface ApprovalItem {
  id: string;
  task_id: string;
  tool_name: string;
  summary: string;
  risk_tier: string;
  status: string;
  args_preview?: Record<string, unknown>;
  taint_context: { injection_flagged: boolean; detector_reasons: string[] }[];
  decided_by?: string | null;
}

export interface SkillItem {
  id: string;
  slug: string;
  version: string;
  status: string;
  trigger_description: string;
  verification_score?: number | null;
  metrics: { total_uses: number; rolling_success_rate: number; avg_cost_usd: number };
}

export interface MemoryItem {
  id: string;
  subject: string;
  predicate: string;
  object_value: string;
  status: string;
  provenance_excerpt: string;
}

export interface ReplayStep {
  seq: number;
  kind: string;
  summary: string;
  tokens: number;
  cost_usd: number;
  latency_ms: number;
  detail?: Record<string, unknown>;
}

export interface ReplayData {
  task_id: string;
  goal: string;
  final_status: string;
  model_calls: number;
  tool_calls: number;
  sandbox_execs: number;
  errors: number;
  total_input_tokens: number;
  total_output_tokens: number;
  total_cost_usd: number;
  total_latency_ms: number;
  steps: ReplayStep[];
}

export interface CostMetrics {
  total_tasks: number;
  total_cost_usd: number;
  total_tokens: number;
  series: { task_id: string; cost_usd: number; tokens: number; steps: number; status: string }[];
}

export interface AuditItem {
  seq: number;
  event_type: string;
  user_id: string;
  entry_hash: string;
  created_at: string;
  payload: Record<string, unknown>;
}

export interface AuditVerifyResult {
  ok: boolean;
  entries_checked: number;
  broken_at_seq?: number | null;
  reason?: string | null;
}

export interface ScheduleData {
  jobs: {
    id: string;
    name: string;
    kind: string;
    mode: string;
    enabled: boolean;
    task_template: string;
  }[];
  events: { job_id: string; source: string; occurred_at: string }[];
}

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json() as Promise<T>;
}

export const api = {
  meta: () => req<MetaInfo>("/api/meta"),
  tasks: () => req<TaskItem[]>("/api/tasks"),
  task: (id: string) => req<TaskItem>(`/api/tasks/${id}`),
  createTask: (goal: string, opts: { dry_run?: boolean; execute?: boolean; max_steps?: number } = {}) =>
    req<TaskItem>("/api/tasks", {
      method: "POST",
      body: JSON.stringify({
        goal,
        dry_run: opts.dry_run ?? false,
        execute: opts.execute ?? true,
        max_steps: opts.max_steps
      })
    }),
  runTask: (id: string) => req(`/api/tasks/${id}/run`, { method: "POST" }),
  deleteTask: (id: string) => req<{ deleted: boolean }>(`/api/tasks/${id}`, { method: "DELETE" }),
  replay: (id: string) => req<ReplayData>(`/api/tasks/${id}/replay`),
  approvals: () => req<ApprovalItem[]>("/api/approvals"),
  decideApproval: (id: string, decision: "approve_once" | "approve_session" | "deny") =>
    req(`/api/approvals/${id}/decide`, {
      method: "POST",
      body: JSON.stringify({ decision })
    }),
  skills: () => req<SkillItem[]>("/api/skills"),
  demoteSkill: (slug: string, version: string) =>
    req(`/api/skills/${slug}/${version}/demote`, { method: "POST" }),
  memory: () => req<MemoryItem[]>("/api/memory?status=active"),
  addMemory: (subject: string, predicate: string, object_value: string) =>
    req("/api/memory", {
      method: "POST",
      body: JSON.stringify({ subject, predicate, object_value })
    }),
  deleteMemory: (id: string) => req(`/api/memory/${id}`, { method: "DELETE" }),
  cost: () => req<CostMetrics>("/api/metrics/cost"),
  audit: () => req<AuditItem[]>("/api/audit?limit=100"),
  verifyAudit: () => req<AuditVerifyResult>("/api/audit/verify"),
  policy: () => req<{ path: string; yaml_content: string }>("/api/policy"),
  savePolicy: (yaml_content: string) =>
    req<{ ok: boolean; version: string }>("/api/policy", {
      method: "PUT",
      body: JSON.stringify({ yaml_content })
    }),
  scheduler: () => req<ScheduleData>("/api/scheduler"),
  addSchedule: (name: string, cron: string, task_template: string) =>
    req("/api/scheduler", {
      method: "POST",
      body: JSON.stringify({
        name,
        kind: "cron",
        spec: { cron },
        task_template,
        mode: "suggest_only"
      })
    })
};
