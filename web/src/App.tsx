import { useEffect, useState } from "react";
import {
  api,
  type ApprovalItem,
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
  | "policy"
  | "scheduler";

const TABS: { id: Tab; label: string }[] = [
  { id: "tasks", label: "Live Tasks" },
  { id: "approvals", label: "Approvals" },
  { id: "skills", label: "Skill Library" },
  { id: "memory", label: "Memory" },
  { id: "traces", label: "Traces & Replay" },
  { id: "cost", label: "Cost" },
  { id: "policy", label: "Policy Editor" },
  { id: "scheduler", label: "Scheduler" }
];

export default function App() {
  const [tab, setTab] = useState<Tab>("tasks");
  const [error, setError] = useState("");
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [skills, setSkills] = useState<SkillItem[]>([]);
  const [memory, setMemory] = useState<MemoryItem[]>([]);
  const [cost, setCost] = useState<CostMetrics | null>(null);
  const [policyYaml, setPolicyYaml] = useState("");
  const [policyMsg, setPolicyMsg] = useState("");
  const [schedule, setSchedule] = useState<ScheduleData>({ jobs: [], events: [] });
  const [replay, setReplay] = useState<ReplayData | null>(null);
  const [newGoal, setNewGoal] = useState("");
  const [memForm, setMemForm] = useState({ subject: "", predicate: "", value: "" });
  const [schedForm, setSchedForm] = useState({ name: "", cron: "0 * * * *", template: "" });

  async function loadTab(active: Tab) {
    setError("");
    try {
      if (active === "tasks" || active === "traces") setTasks(await api.tasks());
      if (active === "approvals") setApprovals(await api.approvals());
      if (active === "skills") setSkills(await api.skills());
      if (active === "memory") setMemory(await api.memory());
      if (active === "cost") setCost(await api.cost());
      if (active === "policy") setPolicyYaml((await api.policy()).yaml_content);
      if (active === "scheduler") setSchedule(await api.scheduler());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  useEffect(() => {
    void loadTab(tab);
  }, [tab]);

  return (
    <div className="min-h-screen flex bg-slate-950 text-slate-100">
      <aside className="w-56 border-r border-slate-800 p-4 flex flex-col gap-1">
        <div className="mb-4 px-2">
          <h1 className="text-xl font-bold tracking-wider text-emerald-400">AEGIS</h1>
          <p className="text-xs text-slate-400">Trust · Verified Learning · Replay</p>
        </div>
        {TABS.map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={`text-left px-3 py-2 rounded-md text-sm transition ${
              tab === t.id
                ? "bg-emerald-500/20 text-emerald-300 font-medium"
                : "text-slate-300 hover:bg-slate-800"
            }`}
          >
            {t.label}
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
                    </tr>
                  ))}
                  {tasks.length === 0 && (
                    <tr><td colSpan={5} className="p-4 text-center text-slate-500">No tasks yet.</td></tr>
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
              {approvals.map((a) => (
                <div key={a.id} className="rounded border border-slate-800 bg-slate-900/60 p-3 text-sm">
                  <div className="flex justify-between">
                    <span className="font-medium text-amber-300">{a.tool_name}</span>
                    <span className="text-xs uppercase text-slate-400">{a.status} · {a.risk_tier}</span>
                  </div>
                  <p className="mt-1 text-slate-300">{a.summary}</p>
                </div>
              ))}
              {approvals.length === 0 && <p className="text-sm text-slate-500">No approval records.</p>}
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
                    <span className="font-semibold">{s.slug}@{s.version}</span>
                    <span className="text-xs px-2 py-0.5 rounded bg-slate-800 text-emerald-300">{s.status}</span>
                  </div>
                  <p className="mt-1 text-slate-400">{s.trigger_description}</p>
                  <p className="mt-2 text-xs text-slate-500">
                    verify={s.verification_score ?? "n/a"} · rolling={(s.metrics.rolling_success_rate * 100).toFixed(0)}% · uses={s.metrics.total_uses}
                  </p>
                </div>
              ))}
              {skills.length === 0 && <p className="text-sm text-slate-500">No skills registered.</p>}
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
              <input placeholder="subject" value={memForm.subject} onChange={(e) => setMemForm({ ...memForm, subject: e.target.value })} className="rounded bg-slate-900 border border-slate-700 px-2 py-1.5 text-sm" />
              <input placeholder="predicate" value={memForm.predicate} onChange={(e) => setMemForm({ ...memForm, predicate: e.target.value })} className="rounded bg-slate-900 border border-slate-700 px-2 py-1.5 text-sm" />
              <input placeholder="value" value={memForm.value} onChange={(e) => setMemForm({ ...memForm, value: e.target.value })} className="rounded bg-slate-900 border border-slate-700 px-2 py-1.5 text-sm" />
              <button className="rounded bg-emerald-600 px-3 py-1.5 text-sm">Remember</button>
            </form>
            <div className="space-y-2">
              {memory.map((m) => (
                <div key={m.id} className="flex justify-between items-center rounded border border-slate-800 bg-slate-900/60 p-3 text-sm">
                  <div>
                    <span className="font-mono text-emerald-300">{m.subject} {m.predicate}</span>
                    <span className="mx-2 text-slate-500">=</span>
                    <span>{m.object_value}</span>
                  </div>
                  <button
                    onClick={async () => { await api.deleteMemory(m.id); void loadTab("memory"); }}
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
                  <span className="ml-3 text-xs text-slate-400">cost=${replay.total_cost_usd.toFixed(4)}</span>
                </div>
                <table className="w-full text-xs">
                  <tbody>
                    {replay.steps.map((s) => (
                      <tr key={s.seq} className="border-t border-slate-800">
                        <td className="p-2 text-slate-500 w-10">{s.seq}</td>
                        <td className="p-2 font-mono text-emerald-300 w-36">{s.kind}</td>
                        <td className="p-2">{s.summary}</td>
                        <td className="p-2 text-right text-slate-400">{s.latency_ms.toFixed(1)}ms</td>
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
                <div className="text-2xl font-bold text-emerald-400">${cost.total_cost_usd.toFixed(4)}</div>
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
              <input placeholder="Job name" value={schedForm.name} onChange={(e) => setSchedForm({ ...schedForm, name: e.target.value })} className="rounded bg-slate-900 border border-slate-700 px-2 py-1.5 text-sm" />
              <input placeholder="Cron (e.g. 0 * * * *)" value={schedForm.cron} onChange={(e) => setSchedForm({ ...schedForm, cron: e.target.value })} className="rounded bg-slate-900 border border-slate-700 px-2 py-1.5 text-sm font-mono" />
              <input placeholder="Task template" value={schedForm.template} onChange={(e) => setSchedForm({ ...schedForm, template: e.target.value })} className="rounded bg-slate-900 border border-slate-700 px-2 py-1.5 text-sm" />
              <button className="rounded bg-emerald-600 px-3 py-1.5 text-sm">Add Job</button>
            </form>
            <div className="space-y-2">
              {schedule.jobs.map((j) => (
                <div key={j.id} className="rounded border border-slate-800 bg-slate-900/60 p-3 text-sm flex justify-between">
                  <span>{j.name} <span className="text-xs text-slate-400">({j.kind} · {j.mode})</span></span>
                  <span className="text-xs text-slate-400">{j.task_template}</span>
                </div>
              ))}
              {schedule.jobs.length === 0 && <p className="text-sm text-slate-500">No scheduled jobs.</p>}
            </div>
          </section>
        )}
      </main>
    </div>
  );
}
