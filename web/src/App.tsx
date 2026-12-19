import { useCallback, useEffect, useState } from "react";
import {
  api,
  type ApprovalItem,
  type AuditItem,
  type AuditVerifyResult,
  type CostMetrics,
  type MemoryItem,
  type ReplayData,
  type ScheduleData,
  type SkillItem,
  type TaskItem
} from "./api";

type Tab =
  | "tasks"
  | "approvals"
  | "skills"
  | "memory"
  | "traces"
  | "cost"
  | "audit"
  | "policy"
  | "scheduler";

const TABS: { id: Tab; label: string }[] = [
  { id: "tasks", label: "Live Tasks" },
  { id: "approvals", label: "Approvals" },
  { id: "skills", label: "Skill Library" },
  { id: "memory", label: "Memory" },
  { id: "traces", label: "Traces & Replay" },
  { id: "cost", label: "Cost" },
  { id: "audit", label: "Audit Log" },
  { id: "policy", label: "Policy Editor" },
  { id: "scheduler", label: "Scheduler" }
];

export default function App() {
  const [tab, setTab] = useState<Tab>("tasks");
  const [wsLive, setWsLive] = useState(false);
  const [error, setError] = useState("");
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [skills, setSkills] = useState<SkillItem[]>([]);
  const [memory, setMemory] = useState<MemoryItem[]>([]);
  const [cost, setCost] = useState<CostMetrics | null>(null);
  const [audit, setAudit] = useState<AuditItem[]>([]);
  const [auditCheck, setAuditCheck] = useState<AuditVerifyResult | null>(null);
  const [policyYaml, setPolicyYaml] = useState("");
  const [policyMsg, setPolicyMsg] = useState("");
  const [schedule, setSchedule] = useState<ScheduleData>({ jobs: [], events: [] });
  const [replay, setReplay] = useState<ReplayData | null>(null);
  const [newGoal, setNewGoal] = useState("");
  const [memForm, setMemForm] = useState({ subject: "", predicate: "", value: "" });
  const [schedForm, setSchedForm] = useState({ name: "", cron: "0 * * * *", template: "" });

  const loadTab = useCallback(async (active: Tab) => {
    setError("");
    try {
      if (active === "tasks" || active === "traces") setTasks(await api.tasks());
      if (active === "approvals") setApprovals(await api.approvals());
      if (active === "skills") setSkills(await api.skills());
      if (active === "memory") setMemory(await api.memory());
      if (active === "cost") setCost(await api.cost());
      if (active === "audit") setAudit(await api.audit());
      if (active === "policy") setPolicyYaml((await api.policy()).yaml_content);
      if (active === "scheduler") setSchedule(await api.scheduler());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void loadTab(tab);
  }, [tab, loadTab]);

  useEffect(() => {
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${window.location.host}/ws/events`);
    ws.onopen = () => setWsLive(true);
    ws.onclose = () => setWsLive(false);
    ws.onmessage = () => {
      if (tab === "tasks" || tab === "approvals" || tab === "audit" || tab === "cost") {
        void loadTab(tab);
      }
    };
    return () => ws.close();
  }, [tab, loadTab]);

  const pendingCount = approvals.filter((a) => a.status === "pending").length;

  return (
    <div className="min-h-screen flex bg-slate-950 text-slate-100">
      <aside className="w-56 border-r border-slate-800 p-4 flex flex-col gap-1">
        <div className="mb-4 px-2">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <img
                src="/nomad-logo.png"
                alt="NOMAD logo"
                className="h-7 w-7 rounded bg-white p-0.5 object-contain"
              />
              <h1 className="text-xl font-bold tracking-wider text-orange-400">NOMAD</h1>
            </div>
            <span
              className={`h-2 w-2 rounded-full ${wsLive ? "bg-emerald-400" : "bg-slate-600"}`}
              title={wsLive ? "WebSocket connected" : "WebSocket disconnected"}
            />
          </div>
          <p className="mt-1 text-xs text-slate-400">Trust · Verified Learning · Replay</p>
        </div>
        {TABS.map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={`text-left px-3 py-2 rounded-md text-sm transition flex justify-between items-center ${
              tab === t.id
                ? "bg-emerald-500/20 text-emerald-300 font-medium"
                : "text-slate-300 hover:bg-slate-800"
            }`}
          >
            <span>{t.label}</span>
            {t.id === "approvals" && pendingCount > 0 && (
              <span className="rounded-full bg-amber-500 px-1.5 py-0.5 text-[10px] font-bold text-slate-950">
                {pendingCount}
              </span>
            )}
          </button>
        ))}
      </aside>

      <main className="flex-1 p-6 overflow-auto">
        {error && (
          <div className="mb-4 rounded border border-rose-500/40 bg-rose-950/50 px-3 py-2 text-sm text-rose-200">
            {error}
          </div>
        )}

        {tab === "tasks" && (
          <section className="space-y-4">
            <h2 className="text-lg font-semibold">Live Tasks</h2>
            <form
              className="flex gap-2"
              onSubmit={async (e) => {
                e.preventDefault();
                if (!newGoal.trim()) return;
                await api.createTask(newGoal.trim());
                setNewGoal("");
                void loadTab("tasks");
              }}
            >
              <input
                value={newGoal}
                onChange={(e) => setNewGoal(e.target.value)}
                placeholder="Queue a new task goal..."
                className="flex-1 rounded bg-slate-900 border border-slate-700 px-3 py-2 text-sm"
              />
              <button className="rounded bg-emerald-600 hover:bg-emerald-500 px-4 py-2 text-sm font-medium">
                Queue
              </button>
            </form>
            <div className="rounded border border-slate-800 overflow-hidden">
              <table className="w-full text-sm">
                <thead className="bg-slate-900 text-slate-400">
                  <tr>
                    <th className="p-2 text-left">ID</th>
                    <th className="p-2 text-left">Status</th>
                    <th className="p-2 text-right">Steps</th>
                    <th className="p-2 text-right">Cost</th>
                    <th className="p-2 text-left">Goal</th>
                    <th className="p-2 text-right">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {tasks.map((t) => (
                    <tr key={t.id} className="border-t border-slate-800">
                      <td className="p-2 font-mono text-xs text-slate-400">{t.id.slice(0, 8)}</td>
                      <td className="p-2">{t.status}</td>
                      <td className="p-2 text-right">{t.usage.steps}</td>
                      <td className="p-2 text-right">${t.usage.cost_usd.toFixed(4)}</td>
                      <td className="p-2">{t.goal}</td>
                      <td className="p-2 text-right">
                        {t.status === "queued" && (
                          <button
                            onClick={async () => {
                              try {
                                await api.runTask(t.id);
                                void loadTab("tasks");
                              } catch (e) {
                                setError(e instanceof Error ? e.message : String(e));
                              }
                            }}
                            className="rounded bg-slate-800 hover:bg-emerald-600 px-2 py-1 text-xs"
                          >
                            Run
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                  {tasks.length === 0 && (
                    <tr>
                      <td colSpan={6} className="p-4 text-center text-slate-500">
                        No tasks yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {tab === "approvals" && (
          <section className="space-y-4">
            <h2 className="text-lg font-semibold">Approvals Inbox</h2>
            <div className="space-y-2">
              {approvals.map((a) => {
                const flagged = a.taint_context.some((t) => t.injection_flagged);
                const allowSession = a.risk_tier === "ask_once_per_session" && !flagged;
                return (
                  <div
                    key={a.id}
                    className={`rounded border p-3 text-sm ${
                      flagged
                        ? "border-rose-500/50 bg-rose-950/30"
                        : "border-slate-800 bg-slate-900/60"
                    }`}
                  >
                    <div className="flex justify-between">
                      <span className="font-medium text-amber-300">{a.tool_name}</span>
                      <span className="text-xs uppercase text-slate-400">
                        {a.status} · {a.risk_tier}
                      </span>
                    </div>
                    <p className="mt-1 text-slate-300">{a.summary}</p>
                    {flagged && (
                      <p className="mt-1 text-xs text-rose-300 font-medium">
                        Prompt-injection warning flagged in untrusted context.
                      </p>
                    )}
                    {a.status === "pending" && (
                      <div className="mt-3 flex gap-2">
                        <button
                          onClick={async () => {
                            await api.decideApproval(a.id, "approve_once");
                            void loadTab("approvals");
                          }}
                          className="rounded bg-emerald-600 hover:bg-emerald-500 px-3 py-1 text-xs font-medium"
                        >
                          Approve Once
                        </button>
                        {allowSession && (
                          <button
                            onClick={async () => {
                              await api.decideApproval(a.id, "approve_session");
                              void loadTab("approvals");
                            }}
                            className="rounded bg-sky-600 hover:bg-sky-500 px-3 py-1 text-xs font-medium"
                          >
                            Approve Session
                          </button>
                        )}
                        <button
                          onClick={async () => {
                            await api.decideApproval(a.id, "deny");
                            void loadTab("approvals");
                          }}
                          className="rounded bg-rose-600 hover:bg-rose-500 px-3 py-1 text-xs font-medium"
                        >
                          Deny
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
              {approvals.length === 0 && (
                <p className="text-sm text-slate-500">No approval records.</p>
              )}
            </div>
          </section>
        )}

        {tab === "skills" && (
          <section className="space-y-4">
            <h2 className="text-lg font-semibold">Verified Skill Library</h2>
            <div className="grid gap-3 md:grid-cols-2">
              {skills.map((s) => (
                <div key={s.id} className="rounded border border-slate-800 bg-slate-900/60 p-4 text-sm">
                  <div className="flex justify-between items-center">
                    <span className="font-semibold">
                      {s.slug}@{s.version}
                    </span>
                    <span className="text-xs px-2 py-0.5 rounded bg-slate-800 text-emerald-300">
                      {s.status}
                    </span>
                  </div>
                  <p className="mt-1 text-slate-400">{s.trigger_description}</p>
                  <div className="mt-2 flex justify-between items-center text-xs text-slate-500">
                    <span>
                      verify={s.verification_score ?? "n/a"} · rolling=
                      {(s.metrics.rolling_success_rate * 100).toFixed(0)}% · uses=
                      {s.metrics.total_uses}
                    </span>
                    {s.status === "active" && (
                      <button
                        onClick={async () => {
                          await api.demoteSkill(s.slug, s.version);
                          void loadTab("skills");
                        }}
                        className="text-rose-400 hover:underline"
                      >
                        Demote
                      </button>
                    )}
                  </div>
                </div>
              ))}
              {skills.length === 0 && (
                <p className="text-sm text-slate-500">No skills registered.</p>
              )}
            </div>
          </section>
        )}

        {tab === "memory" && (
          <section className="space-y-4">
            <h2 className="text-lg font-semibold">Semantic Memory Browser</h2>
            <form
              className="grid grid-cols-4 gap-2"
              onSubmit={async (e) => {
                e.preventDefault();
                await api.addMemory(memForm.subject, memForm.predicate, memForm.value);
                setMemForm({ subject: "", predicate: "", value: "" });
                void loadTab("memory");
              }}
            >
              <input
                placeholder="subject"
                value={memForm.subject}
                onChange={(e) => setMemForm({ ...memForm, subject: e.target.value })}
                className="rounded bg-slate-900 border border-slate-700 px-2 py-1.5 text-sm"
              />
              <input
                placeholder="predicate"
                value={memForm.predicate}
                onChange={(e) => setMemForm({ ...memForm, predicate: e.target.value })}
                className="rounded bg-slate-900 border border-slate-700 px-2 py-1.5 text-sm"
              />
              <input
                placeholder="value"
                value={memForm.value}
                onChange={(e) => setMemForm({ ...memForm, value: e.target.value })}
                className="rounded bg-slate-900 border border-slate-700 px-2 py-1.5 text-sm"
              />
              <button className="rounded bg-emerald-600 px-3 py-1.5 text-sm">Remember</button>
            </form>
            <div className="space-y-2">
              {memory.map((m) => (
                <div
                  key={m.id}
                  className="flex justify-between items-center rounded border border-slate-800 bg-slate-900/60 p-3 text-sm"
                >
                  <div>
                    <span className="font-mono text-emerald-300">
                      {m.subject} {m.predicate}
                    </span>
                    <span className="mx-2 text-slate-500">=</span>
                    <span>{m.object_value}</span>
                  </div>
                  <button
                    onClick={async () => {
                      await api.deleteMemory(m.id);
                      void loadTab("memory");
                    }}
                    className="text-xs text-rose-400 hover:underline"
                  >
                    Delete
                  </button>
                </div>
              ))}
            </div>
          </section>
        )}

        {tab === "traces" && (
          <section className="space-y-4">
            <h2 className="text-lg font-semibold">Traces & Deterministic Replay</h2>
            <div className="flex gap-2 flex-wrap">
              {tasks.slice(0, 8).map((t) => (
                <button
                  key={t.id}
                  onClick={async () => setReplay(await api.replay(t.id))}
                  className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs font-mono hover:border-emerald-500"
                >
                  {t.id.slice(0, 8)} · {t.status}
                </button>
              ))}
            </div>
            {replay && (
              <div className="rounded border border-slate-800 overflow-hidden">
                <div className="bg-slate-900 px-3 py-2 text-sm">
                  <span className="font-medium">{replay.goal}</span>
                  <span className="ml-3 text-xs text-slate-400">
                    cost=${replay.total_cost_usd.toFixed(4)}
                  </span>
                </div>
                <table className="w-full text-xs">
                  <tbody>
                    {replay.steps.map((s) => (
                      <tr key={s.seq} className="border-t border-slate-800">
                        <td className="p-2 text-slate-500 w-10">{s.seq}</td>
                        <td className="p-2 font-mono text-emerald-300 w-36">{s.kind}</td>
                        <td className="p-2">{s.summary}</td>
                        <td className="p-2 text-right text-slate-400">
                          {s.latency_ms.toFixed(1)}ms
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}

        {tab === "cost" && cost && (
          <section className="space-y-4">
            <h2 className="text-lg font-semibold">Cost Over Time</h2>
            <div className="grid grid-cols-3 gap-3 text-sm">
              <div className="rounded border border-slate-800 bg-slate-900 p-4">
                <div className="text-slate-400">Total Tasks</div>
                <div className="text-2xl font-bold">{cost.total_tasks}</div>
              </div>
              <div className="rounded border border-slate-800 bg-slate-900 p-4">
                <div className="text-slate-400">Total Cost</div>
                <div className="text-2xl font-bold text-emerald-400">
                  ${cost.total_cost_usd.toFixed(4)}
                </div>
              </div>
              <div className="rounded border border-slate-800 bg-slate-900 p-4">
                <div className="text-slate-400">Total Tokens</div>
                <div className="text-2xl font-bold">{cost.total_tokens.toLocaleString()}</div>
              </div>
            </div>
            <div className="rounded border border-slate-800 bg-slate-900/60 p-4">
              <svg viewBox="0 0 600 120" className="w-full h-32">
                {cost.series.map((pt, i) => {
                  const maxCost = Math.max(0.001, ...cost.series.map((x) => x.cost_usd));
                  const barW = Math.max(6, 560 / Math.max(1, cost.series.length) - 4);
                  const h = Math.max(4, (pt.cost_usd / maxCost) * 90);
                  return (
                    <rect
                      key={pt.task_id + i}
                      x={20 + i * (barW + 4)}
                      y={105 - h}
                      width={barW}
                      height={h}
                      rx={2}
                      fill="#10b981"
                    />
                  );
                })}
              </svg>
            </div>
          </section>
        )}

        {tab === "audit" && (
          <section className="space-y-4">
            <div className="flex justify-between items-center">
              <h2 className="text-lg font-semibold">Immutable Hash-Chained Audit Log</h2>
              <button
                onClick={async () => setAuditCheck(await api.verifyAudit())}
                className="rounded bg-emerald-600 hover:bg-emerald-500 px-3 py-1.5 text-xs font-medium"
              >
                Verify Chain Integrity
              </button>
            </div>
            {auditCheck && (
              <div
                className={`rounded border px-3 py-2 text-xs ${
                  auditCheck.ok
                    ? "border-emerald-500/40 bg-emerald-950/40 text-emerald-200"
                    : "border-rose-500/40 bg-rose-950/40 text-rose-200"
                }`}
              >
                {auditCheck.ok
                  ? `Chain intact: ${auditCheck.entries_checked} entries verified.`
                  : `TAMPERED at seq=${auditCheck.broken_at_seq}: ${auditCheck.reason}`}
              </div>
            )}
            <div className="rounded border border-slate-800 overflow-hidden">
              <table className="w-full text-xs">
                <thead className="bg-slate-900 text-slate-400">
                  <tr>
                    <th className="p-2 text-left">Seq</th>
                    <th className="p-2 text-left">Event</th>
                    <th className="p-2 text-left">User</th>
                    <th className="p-2 text-left">Hash</th>
                  </tr>
                </thead>
                <tbody>
                  {audit.map((e) => (
                    <tr key={e.seq} className="border-t border-slate-800">
                      <td className="p-2 text-slate-500">{e.seq}</td>
                      <td className="p-2 font-mono text-emerald-300">{e.event_type}</td>
                      <td className="p-2">{e.user_id}</td>
                      <td className="p-2 font-mono text-slate-400">{e.entry_hash.slice(0, 16)}…</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {tab === "policy" && (
          <section className="space-y-3">
            <div className="flex justify-between items-center">
              <h2 className="text-lg font-semibold">Declarative Policy Editor</h2>
              <button
                onClick={async () => {
                  try {
                    const res = await api.savePolicy(policyYaml);
                    setPolicyMsg(`Saved policy v${res.version}`);
                  } catch (e) {
                    setError(e instanceof Error ? e.message : String(e));
                  }
                }}
                className="rounded bg-emerald-600 hover:bg-emerald-500 px-4 py-1.5 text-sm"
              >
                Validate & Save
              </button>
            </div>
            {policyMsg && <p className="text-xs text-emerald-400">{policyMsg}</p>}
            <textarea
              value={policyYaml}
              onChange={(e) => setPolicyYaml(e.target.value)}
              rows={24}
              className="w-full rounded bg-slate-900 border border-slate-700 p-3 font-mono text-xs"
            />
          </section>
        )}

        {tab === "scheduler" && (
          <section className="space-y-4">
            <h2 className="text-lg font-semibold">Scheduler & Event Triggers</h2>
            <form
              className="grid grid-cols-4 gap-2"
              onSubmit={async (e) => {
                e.preventDefault();
                await api.addSchedule(schedForm.name, schedForm.cron, schedForm.template);
                setSchedForm({ name: "", cron: "0 * * * *", template: "" });
                void loadTab("scheduler");
              }}
            >
              <input
                placeholder="Job name"
                value={schedForm.name}
                onChange={(e) => setSchedForm({ ...schedForm, name: e.target.value })}
                className="rounded bg-slate-900 border border-slate-700 px-2 py-1.5 text-sm"
              />
              <input
                placeholder="Cron (e.g. 0 * * * *)"
                value={schedForm.cron}
                onChange={(e) => setSchedForm({ ...schedForm, cron: e.target.value })}
                className="rounded bg-slate-900 border border-slate-700 px-2 py-1.5 text-sm font-mono"
              />
              <input
                placeholder="Task template"
                value={schedForm.template}
                onChange={(e) => setSchedForm({ ...schedForm, template: e.target.value })}
                className="rounded bg-slate-900 border border-slate-700 px-2 py-1.5 text-sm"
              />
              <button className="rounded bg-emerald-600 px-3 py-1.5 text-sm">Add Job</button>
            </form>
            <div className="space-y-2">
              {schedule.jobs.map((j) => (
                <div
                  key={j.id}
                  className="rounded border border-slate-800 bg-slate-900/60 p-3 text-sm flex justify-between"
                >
                  <span>
                    {j.name}{" "}
                    <span className="text-xs text-slate-400">
                      ({j.kind} · {j.mode})
                    </span>
                  </span>
                  <span className="text-xs text-slate-400">{j.task_template}</span>
                </div>
              ))}
              {schedule.jobs.length === 0 && (
                <p className="text-sm text-slate-500">No scheduled jobs.</p>
              )}
            </div>
          </section>
        )}
      </main>
    </div>
  );
}
