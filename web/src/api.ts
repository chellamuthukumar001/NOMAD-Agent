export interface TaskItem {
  id: string;
  goal: string;
  status: string;
  usage: { steps: number; input_tokens: number; output_tokens: number; cost_usd: number; wall_clock_s: number };
  created_at: string;
  result_summary?: string | null;
}

export interface ApprovalItem {
  id: string;
  task_id: string;
  tool_name: string;
  summary: string;
  risk_tier: string;
  status: string;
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

export interface ReplayData {
  task_id: string;
  goal: string;
  final_status: string;
  total_cost_usd: number;
  steps: { seq: number; kind: string; summary: string; tokens: number; cost_usd: number; latency_ms: number }[];
}

export interface CostMetrics {
  total_tasks: number;
  total_cost_usd: number;
  total_tokens: number;
  series: { task_id: string; cost_usd: number; tokens: number; steps: number; status: string }[];
}

export interface ScheduleData {
  jobs: { id: string; name: string; kind: string; mode: string; enabled: boolean; task_template: string }[];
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
  tasks: () => req<TaskItem[]>("/api/tasks"),
  createTask: (goal: string, dry_run = false) =>
    req<TaskItem>("/api/tasks", { method: "POST", body: JSON.stringify({ goal, dry_run }) }),
  replay: (id: string) => req<ReplayData>(`/api/tasks/${id}/replay`),
  approvals: () => req<ApprovalItem[]>("/api/approvals"),
  skills: () => req<SkillItem[]>("/api/skills"),
  memory: () => req<MemoryItem[]>("/api/memory?status=active"),
  addMemory: (subject: string, predicate: string, object_value: string) =>
    req("/api/memory", { method: "POST", body: JSON.stringify({ subject, predicate, object_value }) }),
  deleteMemory: (id: string) => req(`/api/memory/${id}`, { method: "DELETE" }),
  cost: () => req<CostMetrics>("/api/metrics/cost"),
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
      body: JSON.stringify({ name, kind: "cron", spec: { cron }, task_template, mode: "suggest_only" })
    })
};
