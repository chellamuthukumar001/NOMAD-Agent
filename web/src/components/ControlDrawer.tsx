import { useCallback, useEffect, useState } from "react";
import {
  api,
  type ApprovalItem,
  type AuditItem,
  type AuditVerifyResult,
  type CostMetrics,
  type MemoryItem,
  type ScheduleData,
  type SkillItem
} from "../api";
import { XIcon } from "./Icons";

export type DrawerTab =
  | "approvals"
  | "skills"
  | "memory"
  | "cost"
  | "audit"
  | "policy"
  | "scheduler";

const DRAWER_TABS: { id: DrawerTab; label: string }[] = [
  { id: "approvals", label: "Approvals" },
  { id: "skills", label: "Skills" },
  { id: "memory", label: "Memory" },
  { id: "cost", label: "Cost" },
  { id: "audit", label: "Audit" },
  { id: "policy", label: "Policy" },
  { id: "scheduler", label: "Scheduler" }
];

interface ControlDrawerProps {
  open: boolean;
  tab: DrawerTab;
  onTabChange: (tab: DrawerTab) => void;
  onClose: () => void;
  onMutated?: () => void;
}

export function ControlDrawer({ open, tab, onTabChange, onClose, onMutated }: ControlDrawerProps) {
  const [error, setError] = useState("");
  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [skills, setSkills] = useState<SkillItem[]>([]);
  const [memory, setMemory] = useState<MemoryItem[]>([]);
  const [cost, setCost] = useState<CostMetrics | null>(null);
  const [audit, setAudit] = useState<AuditItem[]>([]);
  const [auditCheck, setAuditCheck] = useState<AuditVerifyResult | null>(null);
  const [policyYaml, setPolicyYaml] = useState("");
  const [policyMsg, setPolicyMsg] = useState("");
  const [schedule, setSchedule] = useState<ScheduleData>({ jobs: [], events: [] });
  const [memForm, setMemForm] = useState({ subject: "", predicate: "", value: "" });
  const [schedForm, setSchedForm] = useState({ name: "", cron: "0 * * * *", template: "" });

  const load = useCallback(async (t: DrawerTab) => {
    setError("");
    try {
      if (t === "approvals") setApprovals(await api.approvals());
      if (t === "skills") setSkills(await api.skills());
      if (t === "memory") setMemory(await api.memory());
      if (t === "cost") setCost(await api.cost());
      if (t === "audit") setAudit(await api.audit());
      if (t === "policy") setPolicyYaml((await api.policy()).yaml_content);
      if (t === "scheduler") setSchedule(await api.scheduler());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    if (open) void load(tab);
  }, [open, tab, load]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-[#001b4e]/25 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="flex h-full w-full max-w-2xl flex-col border-l border-slate-200 bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5">
          <div>
            <h2 className="text-sm font-bold text-[#001b4e]">NOMAD Control Plane</h2>
            <p className="text-xs text-slate-500">Trust, learning, cost, policy & audit</p>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900"
          >
            <XIcon className="h-4 w-4" />
          </button>
        </div>

        <div className="flex gap-1 overflow-x-auto border-b border-slate-200 bg-slate-50 px-4 py-2">
          {DRAWER_TABS.map((t) => (
            <button
              key={t.id}
              onClick={() => onTabChange(t.id)}
              className={`rounded-full px-3 py-1 text-xs font-medium transition whitespace-nowrap ${
                tab === t.id
                  ? "bg-orange-500 text-white shadow-sm"
                  : "text-slate-600 hover:bg-slate-200/70 hover:text-[#001b4e]"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="flex-1 overflow-y-auto bg-[#f8fafc] p-5">
          {error && (
            <div className="mb-4 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {error}
            </div>
          )}

          {tab === "approvals" && (
            <div className="space-y-2.5">
              {approvals.map((a) => {
                const flagged = a.taint_context.some((t) => t.injection_flagged);
                const allowSession = a.risk_tier === "ask_once_per_session" && !flagged;
                return (
                  <div
                    key={a.id}
                    className={`rounded-xl border p-3.5 text-xs shadow-sm ${
                      flagged ? "border-rose-300 bg-rose-50" : "border-slate-200 bg-white"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-mono font-semibold text-orange-600">{a.tool_name}</span>
                      <span className="uppercase text-slate-500">
                        {a.status} · {a.risk_tier}
                      </span>
                    </div>
                    <p className="mt-1.5 leading-relaxed text-slate-700">{a.summary}</p>
                    {flagged && (
                      <p className="mt-1.5 font-semibold text-rose-600">
                        Prompt-injection warning flagged in untrusted context.
                      </p>
                    )}
                    {a.status === "pending" && (
                      <div className="mt-3 flex gap-2">
                        <button
                          onClick={async () => {
                            await api.decideApproval(a.id, "approve_once");
                            await load("approvals");
                            onMutated?.();
                          }}
                          className="rounded-lg bg-emerald-600 px-3 py-1.5 font-medium text-white hover:bg-emerald-500"
                        >
                          Approve Once
                        </button>
                        {allowSession && (
                          <button
                            onClick={async () => {
                              await api.decideApproval(a.id, "approve_session");
                              await load("approvals");
                              onMutated?.();
                            }}
                            className="rounded-lg bg-sky-600 px-3 py-1.5 font-medium text-white hover:bg-sky-500"
                          >
                            Approve Session
                          </button>
                        )}
                        <button
                          onClick={async () => {
                            await api.decideApproval(a.id, "deny");
                            await load("approvals");
                            onMutated?.();
                          }}
                          className="rounded-lg bg-rose-600 px-3 py-1.5 font-medium text-white hover:bg-rose-500"
                        >
                          Deny
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
              {approvals.length === 0 && (
                <p className="py-10 text-center text-xs text-slate-400">No approval records yet.</p>
              )}
            </div>
          )}

          {tab === "skills" && (
            <div className="grid gap-3 sm:grid-cols-2">
              {skills.map((s) => (
                <div
                  key={s.id}
                  className="rounded-xl border border-slate-200 bg-white p-3.5 text-xs shadow-sm"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-semibold text-[#001b4e]">
                      {s.slug}@{s.version}
                    </span>
                    <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-medium uppercase text-emerald-700 ring-1 ring-emerald-200">
                      {s.status}
                    </span>
                  </div>
                  <p className="mt-1.5 text-slate-600">{s.trigger_description}</p>
                  <div className="mt-3 flex items-center justify-between text-slate-500">
                    <span>
                      {(s.metrics.rolling_success_rate * 100).toFixed(0)}% · {s.metrics.total_uses} uses
                    </span>
                    {s.status === "active" && (
                      <button
                        onClick={async () => {
                          await api.demoteSkill(s.slug, s.version);
                          await load("skills");
                        }}
                        className="font-medium text-rose-600 hover:underline"
                      >
                        Demote
                      </button>
                    )}
                  </div>
                </div>
              ))}
              {skills.length === 0 && (
                <p className="col-span-2 py-10 text-center text-xs text-slate-400">
                  No learned skills registered yet.
                </p>
              )}
            </div>
          )}

          {tab === "memory" && (
            <div className="space-y-4">
              <form
                className="grid grid-cols-1 gap-2 sm:grid-cols-4"
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (!memForm.subject || !memForm.value) return;
                  await api.addMemory(memForm.subject, memForm.predicate || "is", memForm.value);
                  setMemForm({ subject: "", predicate: "", value: "" });
                  await load("memory");
                }}
              >
                <input
                  placeholder="subject"
                  value={memForm.subject}
                  onChange={(e) => setMemForm({ ...memForm, subject: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs outline-none focus:border-orange-500"
                />
                <input
                  placeholder="predicate"
                  value={memForm.predicate}
                  onChange={(e) => setMemForm({ ...memForm, predicate: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs outline-none focus:border-orange-500"
                />
                <input
                  placeholder="value"
                  value={memForm.value}
                  onChange={(e) => setMemForm({ ...memForm, value: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs outline-none focus:border-orange-500"
                />
                <button className="nomad-btn-gradient rounded-lg px-3 py-1.5 text-xs font-medium text-white shadow-sm">
                  Remember
                </button>
              </form>
              <div className="space-y-2">
                {memory.map((m) => (
                  <div
                    key={m.id}
                    className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-xs shadow-sm"
                  >
                    <div>
                      <span className="font-mono font-medium text-orange-600">
                        {m.subject} {m.predicate}
                      </span>
                      <span className="mx-2 text-slate-400">=</span>
                      <span className="text-[#001b4e]">{m.object_value}</span>
                    </div>
                    <button
                      onClick={async () => {
                        await api.deleteMemory(m.id);
                        await load("memory");
                      }}
                      className="font-medium text-rose-600 hover:underline"
                    >
                      Delete
                    </button>
                  </div>
                ))}
                {memory.length === 0 && (
                  <p className="py-8 text-center text-xs text-slate-400">No active memories.</p>
                )}
              </div>
            </div>
          )}

          {tab === "cost" && cost && (
            <div className="space-y-4">
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                {[
                  { label: "Total Tasks", val: String(cost.total_tasks) },
                  { label: "Total Spend", val: `$${cost.total_cost_usd.toFixed(4)}`, accent: true },
                  { label: "Total Tokens", val: cost.total_tokens.toLocaleString() }
                ].map((c) => (
                  <div
                    key={c.label}
                    className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
                  >
                    <div className="text-[11px] text-slate-500">{c.label}</div>
                    <div
                      className={`mt-1 text-xl font-bold ${
                        c.accent ? "text-orange-600" : "text-[#001b4e]"
                      }`}
                    >
                      {c.val}
                    </div>
                  </div>
                ))}
              </div>
              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                <svg viewBox="0 0 600 120" className="h-32 w-full">
                  {cost.series.map((pt, i) => {
                    const maxCost = Math.max(0.001, ...cost.series.map((x) => x.cost_usd));
                    const barW = Math.max(8, 560 / Math.max(1, cost.series.length) - 4);
                    const h = Math.max(6, (pt.cost_usd / maxCost) * 90);
                    return (
                      <rect
                        key={pt.task_id + i}
                        x={20 + i * (barW + 4)}
                        y={105 - h}
                        width={barW}
                        height={h}
                        rx={3}
                        fill="#ff6a00"
                      />
                    );
                  })}
                </svg>
              </div>
            </div>
          )}

          {tab === "audit" && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs text-slate-600">Append-only SHA-256 hash chain</span>
                <button
                  onClick={async () => setAuditCheck(await api.verifyAudit())}
                  className="nomad-btn-gradient rounded-lg px-3 py-1.5 text-xs font-medium text-white shadow-sm"
                >
                  Verify Chain
                </button>
              </div>
              {auditCheck && (
                <div
                  className={`rounded-lg border px-3 py-2 text-xs font-medium ${
                    auditCheck.ok
                      ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                      : "border-rose-200 bg-rose-50 text-rose-700"
                  }`}
                >
                  {auditCheck.ok
                    ? `Integrity OK — ${auditCheck.entries_checked} entries verified.`
                    : `TAMPERED at seq=${auditCheck.broken_at_seq}: ${auditCheck.reason}`}
                </div>
              )}
              <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm">
                <table className="min-w-[420px] w-full text-xs">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>
                      <th className="p-2 text-left">Seq</th>
                      <th className="p-2 text-left">Event</th>
                      <th className="p-2 text-left">User</th>
                      <th className="p-2 text-left">Hash</th>
                    </tr>
                  </thead>
                  <tbody>
                    {audit.map((e) => (
                      <tr key={e.seq} className="border-t border-slate-100">
                        <td className="p-2 text-slate-400">{e.seq}</td>
                        <td className="p-2 font-mono font-medium text-orange-600">{e.event_type}</td>
                        <td className="p-2 text-slate-700">{e.user_id}</td>
                        <td className="p-2 font-mono text-slate-500">{e.entry_hash.slice(0, 14)}…</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {tab === "policy" && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-mono text-slate-600">policies/default.yaml</span>
                <button
                  onClick={async () => {
                    try {
                      const res = await api.savePolicy(policyYaml);
                      setPolicyMsg(`Validated & saved policy v${res.version}`);
                    } catch (e) {
                      setError(e instanceof Error ? e.message : String(e));
                    }
                  }}
                  className="nomad-btn-gradient rounded-lg px-3.5 py-1.5 text-xs font-medium text-white shadow-sm"
                >
                  Validate & Save
                </button>
              </div>
              {policyMsg && <p className="text-xs font-medium text-emerald-600">{policyMsg}</p>}
              <textarea
                value={policyYaml}
                onChange={(e) => setPolicyYaml(e.target.value)}
                rows={26}
                className="w-full rounded-xl border border-slate-300 bg-white p-3.5 font-mono text-xs leading-relaxed text-slate-800 shadow-inner outline-none focus:border-orange-500"
              />
            </div>
          )}

          {tab === "scheduler" && (
            <div className="space-y-4">
              <form
                className="grid grid-cols-1 gap-2 sm:grid-cols-4"
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (!schedForm.name || !schedForm.template) return;
                  await api.addSchedule(schedForm.name, schedForm.cron, schedForm.template);
                  setSchedForm({ name: "", cron: "0 * * * *", template: "" });
                  await load("scheduler");
                }}
              >
                <input
                  placeholder="Job name"
                  value={schedForm.name}
                  onChange={(e) => setSchedForm({ ...schedForm, name: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs outline-none focus:border-orange-500"
                />
                <input
                  placeholder="0 * * * *"
                  value={schedForm.cron}
                  onChange={(e) => setSchedForm({ ...schedForm, cron: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs outline-none focus:border-orange-500"
                />
                <input
                  placeholder="Task template"
                  value={schedForm.template}
                  onChange={(e) => setSchedForm({ ...schedForm, template: e.target.value })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs outline-none focus:border-orange-500"
                />
                <button className="nomad-btn-gradient rounded-lg px-3 py-1.5 text-xs font-medium text-white shadow-sm">
                  Add Job
                </button>
              </form>
              <div className="space-y-2">
                {schedule.jobs.map((j) => (
                  <div
                    key={j.id}
                    className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-xs shadow-sm"
                  >
                    <div>
                      <span className="font-semibold text-[#001b4e]">{j.name}</span>
                      <span className="ml-2 text-slate-500">
                        {j.kind} · {j.mode}
                      </span>
                    </div>
                    <span className="text-slate-600">{j.task_template}</span>
                  </div>
                ))}
                {schedule.jobs.length === 0 && (
                  <p className="py-8 text-center text-xs text-slate-400">No scheduled jobs.</p>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
