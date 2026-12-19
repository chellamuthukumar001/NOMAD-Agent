import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  type ApprovalItem,
  type MetaInfo,
  type ReplayData,
  type TaskItem
} from "./api";
import { ControlDrawer, type DrawerTab } from "./components/ControlDrawer";
import {
  BrainIcon,
  ChartIcon,
  ChevronIcon,
  ClockIcon,
  FileCodeIcon,
  PanelIcon,
  PlusIcon,
  SendIcon,
  ShieldIcon,
  SidebarIcon,
  SparkIcon,
  TerminalIcon
} from "./components/Icons";
import { Markdown } from "./components/Markdown";

const STARTERS = [
  {
    title: "Write & run Python",
    prompt:
      "Create a Python script that computes the first 10 Fibonacci numbers, run it in the sandbox, and summarize the output."
  },
  {
    title: "Dry-run a safe plan",
    prompt: "Plan how to build a CSV analytics helper script with unit tests.",
    dryRun: true
  },
  {
    title: "Inspect workspace",
    prompt: "List the files in the workspace and report what exists."
  },
  {
    title: "Stats benchmark",
    prompt:
      "Write stats.py to compute mean, median, min, and max for [12, 18, 25, 31, 44], execute it, and present a markdown table."
  }
];

function statusColor(status: string): string {
  if (status === "done") return "bg-emerald-400";
  if (status === "running" || status === "planning" || status === "verifying")
    return "bg-orange-400 animate-pulse-soft";
  if (status === "awaiting_approval") return "bg-amber-400 animate-pulse-soft";
  if (status === "failed" || status === "cancelled") return "bg-rose-400";
  return "bg-slate-500";
}

function stepAccent(kind: string): string {
  if (kind === "model.call") return "text-sky-300";
  if (kind === "tool.call") return "text-orange-300";
  if (kind === "sandbox.exec") return "text-emerald-300";
  if (kind === "policy.decision") return "text-amber-300";
  if (kind === "approval.event") return "text-purple-300";
  if (kind === "error") return "text-rose-300";
  return "text-slate-400";
}

export default function App() {
  const [meta, setMeta] = useState<MetaInfo | null>(null);
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [replay, setReplay] = useState<ReplayData | null>(null);
  const [wsLive, setWsLive] = useState(false);

  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [inspectorOpen, setInspectorOpen] = useState(
    () => typeof window === "undefined" || window.innerWidth >= 1024
  );
  const [traceExpanded, setTraceExpanded] = useState(true);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerTab, setDrawerTab] = useState<DrawerTab>("approvals");

  const [prompt, setPrompt] = useState("");
  const [dryRun, setDryRun] = useState(false);
  const [maxSteps, setMaxSteps] = useState(12);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");

  const scrollEndRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const refreshAll = useCallback(async () => {
    try {
      const [tList, aList] = await Promise.all([api.tasks(), api.approvals()]);
      setTasks(tList);
      setApprovals(aList);
    } catch {
      /* backend restarting */
    }
  }, []);

  const refreshReplay = useCallback(async (id: string | null) => {
    if (!id) {
      setReplay(null);
      return;
    }
    try {
      setReplay(await api.replay(id));
    } catch {
      setReplay(null);
    }
  }, []);

  useEffect(() => {
    void api.meta().then(setMeta).catch(() => null);
    void refreshAll();
  }, [refreshAll]);

  useEffect(() => {
    void refreshReplay(activeId);
  }, [activeId, refreshReplay]);

  // WebSocket live updates with automatic reconnect
  useEffect(() => {
    let closed = false;
    let ws: WebSocket | null = null;
    let retryTimer: number | null = null;

    const connect = () => {
      if (closed) return;
      const proto = window.location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${window.location.host}/ws/events`);
      ws.onopen = () => setWsLive(true);
      ws.onmessage = () => {
        void refreshAll();
        if (activeId) void refreshReplay(activeId);
      };
      ws.onclose = () => {
        setWsLive(false);
        if (!closed) {
          retryTimer = window.setTimeout(connect, 2000);
        }
      };
      ws.onerror = () => ws?.close();
    };

    connect();
    return () => {
      closed = true;
      if (retryTimer !== null) window.clearTimeout(retryTimer);
      ws?.close();
    };
  }, [activeId, refreshAll, refreshReplay]);

  // Gentle poll while an active task is still executing
  const activeTask = tasks.find((t) => t.id === activeId) ?? null;
  const activeRunning =
    activeTask !== null &&
    !["done", "failed", "cancelled"].includes(activeTask.status);

  useEffect(() => {
    if (!activeRunning || !activeId) return;
    const timer = setInterval(() => {
      void refreshAll();
      void refreshReplay(activeId);
    }, 1200);
    return () => clearInterval(timer);
  }, [activeRunning, activeId, refreshAll, refreshReplay]);

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [activeId, replay?.steps.length, activeTask?.status]);

  const submitPrompt = async (textOverride?: string, dryRunOverride?: boolean) => {
    const goal = (textOverride ?? prompt).trim();
    if (!goal || sending) return;
    setSending(true);
    setError("");
    try {
      const created = await api.createTask(goal, {
        dry_run: dryRunOverride ?? dryRun,
        execute: true,
        max_steps: maxSteps
      });
      setPrompt("");
      if (textareaRef.current) textareaRef.current.style.height = "auto";
      setTasks((prev) => [created, ...prev.filter((t) => t.id !== created.id)]);
      setActiveId(created.id);
      setTraceExpanded(true);
      await refreshAll();
      await refreshReplay(created.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSending(false);
    }
  };

  const pendingApprovals = approvals.filter((a) => a.status === "pending");
  const activePendingApprovals = pendingApprovals.filter((a) => a.task_id === activeId);

  const openDrawer = (tab: DrawerTab) => {
    setDrawerTab(tab);
    setDrawerOpen(true);
  };

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#070a11] text-slate-100">
      {/* === LEFT SIDEBAR (ChatGPT-style threads + Control Plane shortcuts) === */}
      {sidebarOpen && (
        <aside className="flex w-[264px] shrink-0 flex-col border-r border-white/[0.06] bg-[#0a0e18]">
          <div className="flex items-center justify-between px-4 py-3.5">
            <div className="flex items-center gap-2.5">
              <img
                src="/nomad-logo.png"
                alt="NOMAD"
                className="h-7 w-7 rounded-lg bg-white p-0.5 object-contain shadow-sm"
              />
              <div className="leading-tight">
                <div className="text-sm font-bold tracking-[0.14em] text-white">NOMAD</div>
                <div className="flex items-center gap-1.5 text-[10px] text-slate-400">
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      wsLive ? "bg-emerald-400" : "bg-slate-600"
                    }`}
                  />
                  {wsLive ? "LIVE" : "OFFLINE"} · {meta?.provider ?? "openrouter"}
                </div>
              </div>
            </div>
            <button
              onClick={() => setSidebarOpen(false)}
              title="Collapse sidebar"
              className="rounded-lg p-1.5 text-slate-400 hover:bg-white/[0.06] hover:text-white"
            >
              <SidebarIcon className="h-4 w-4" />
            </button>
          </div>

          <div className="px-3 pb-3">
            <button
              onClick={() => {
                setActiveId(null);
                setReplay(null);
                setError("");
              }}
              className="flex w-full items-center gap-2 rounded-xl border border-white/[0.1] bg-white/[0.04] px-3 py-2 text-xs font-medium text-slate-100 transition hover:border-orange-500/40 hover:bg-white/[0.07]"
            >
              <PlusIcon className="h-4 w-4 text-orange-400" />
              New session
            </button>
          </div>

          <div className="flex-1 overflow-y-auto px-2 pb-3">
            <div className="px-2 pb-1.5 text-[10px] font-medium uppercase tracking-wider text-slate-500">
              Sessions
            </div>
            <div className="space-y-0.5">
              {tasks.map((t) => {
                const selected = t.id === activeId;
                return (
                  <button
                    key={t.id}
                    onClick={() => setActiveId(t.id)}
                    className={`group flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-xs transition ${
                      selected
                        ? "bg-white/[0.09] text-white"
                        : "text-slate-400 hover:bg-white/[0.04] hover:text-slate-200"
                    }`}
                  >
                    <span className={`h-2 w-2 shrink-0 rounded-full ${statusColor(t.status)}`} />
                    <span className="truncate">{t.goal}</span>
                  </button>
                );
              })}
              {tasks.length === 0 && (
                <p className="px-2.5 py-6 text-center text-[11px] text-slate-600">
                  Start a session below
                </p>
              )}
            </div>
          </div>

          {/* Control Plane quick bar */}
          <div className="border-t border-white/[0.06] p-2.5">
            <div className="grid grid-cols-4 gap-1">
              <button
                onClick={() => openDrawer("approvals")}
                title="Approvals Inbox"
                className="relative flex flex-col items-center gap-1 rounded-lg py-2 text-[10px] text-slate-400 hover:bg-white/[0.06] hover:text-white"
              >
                <ShieldIcon className="h-4 w-4" />
                <span>Trust</span>
                {pendingApprovals.length > 0 && (
                  <span className="absolute right-1.5 top-1 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-amber-500 px-1 text-[9px] font-bold text-slate-950">
                    {pendingApprovals.length}
                  </span>
                )}
              </button>
              <button
                onClick={() => openDrawer("skills")}
                title="Skill Library"
                className="flex flex-col items-center gap-1 rounded-lg py-2 text-[10px] text-slate-400 hover:bg-white/[0.06] hover:text-white"
              >
                <SparkIcon className="h-4 w-4" />
                <span>Skills</span>
              </button>
              <button
                onClick={() => openDrawer("memory")}
                title="Memory Browser"
                className="flex flex-col items-center gap-1 rounded-lg py-2 text-[10px] text-slate-400 hover:bg-white/[0.06] hover:text-white"
              >
                <BrainIcon className="h-4 w-4" />
                <span>Memory</span>
              </button>
              <button
                onClick={() => openDrawer("audit")}
                title="Audit Log"
                className="flex flex-col items-center gap-1 rounded-lg py-2 text-[10px] text-slate-400 hover:bg-white/[0.06] hover:text-white"
              >
                <FileCodeIcon className="h-4 w-4" />
                <span>Audit</span>
              </button>
            </div>
            <div className="mt-1 grid grid-cols-3 gap-1">
              <button
                onClick={() => openDrawer("cost")}
                className="flex items-center justify-center gap-1 rounded-md py-1 text-[10px] text-slate-500 hover:bg-white/[0.05] hover:text-slate-200"
              >
                <ChartIcon className="h-3 w-3" /> Cost
              </button>
              <button
                onClick={() => openDrawer("policy")}
                className="flex items-center justify-center gap-1 rounded-md py-1 text-[10px] text-slate-500 hover:bg-white/[0.05] hover:text-slate-200"
              >
                <ShieldIcon className="h-3 w-3" /> Policy
              </button>
              <button
                onClick={() => openDrawer("scheduler")}
                className="flex items-center justify-center gap-1 rounded-md py-1 text-[10px] text-slate-500 hover:bg-white/[0.05] hover:text-slate-200"
              >
                <ClockIcon className="h-3 w-3" /> Cron
              </button>
            </div>
          </div>
        </aside>
      )}

      {/* === CENTER CHAT CANVAS (ChatGPT x Hermes Agent) === */}
      <main className="relative flex min-w-0 flex-1 flex-col bg-[#070a11]">
        {/* Top bar */}
        <header className="flex h-12 shrink-0 items-center justify-between border-b border-white/[0.05] px-4">
          <div className="flex items-center gap-2">
            {!sidebarOpen && (
              <button
                onClick={() => setSidebarOpen(true)}
                title="Open sidebar"
                className="rounded-lg p-1.5 text-slate-400 hover:bg-white/[0.06] hover:text-white"
              >
                <SidebarIcon className="h-4 w-4" />
              </button>
            )}
            <span className="rounded-full border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 font-mono text-[11px] text-slate-300">
              {meta?.model ?? "openrouter/free"}
            </span>
            <span className="hidden rounded-full border border-white/[0.06] px-2 py-0.5 text-[10px] text-slate-500 sm:inline">
              sandbox: {meta?.sandbox_backend ?? "local_dev"}
            </span>
          </div>

          <div className="flex items-center gap-2">
            {pendingApprovals.length > 0 && (
              <button
                onClick={() => openDrawer("approvals")}
                className="animate-pulse-soft rounded-full bg-amber-500/20 px-2.5 py-1 text-[11px] font-medium text-amber-300 ring-1 ring-amber-500/40"
              >
                {pendingApprovals.length} pending approval
              </button>
            )}
            <button
              onClick={() => setInspectorOpen((v) => !v)}
              title="Toggle live trace inspector"
              className={`rounded-lg p-1.5 transition ${
                inspectorOpen
                  ? "bg-white/[0.08] text-orange-300"
                  : "text-slate-400 hover:bg-white/[0.06] hover:text-white"
              }`}
            >
              <PanelIcon className="h-4 w-4" />
            </button>
          </div>
        </header>

        {/* Scrollable thread area */}
        <div
          className={`flex-1 overflow-y-auto px-4 py-6 ${activeTask === null ? "nomad-glow flex items-center" : ""}`}
        >
          {activeTask === null ? (
            <div className="mx-auto flex w-full max-w-2xl flex-col items-center text-center">
              <div className="mb-5 rounded-2xl bg-white p-3 shadow-[0_0_50px_rgba(255,106,0,0.22)]">
                <img
                  src="/nomad-logo.png"
                  alt="NOMAD"
                  className="h-14 w-14 object-contain"
                />
              </div>
              <h1 className="text-2xl font-semibold tracking-tight text-white sm:text-3xl">
                Where should NOMAD go today?
              </h1>
              <p className="mt-2 max-w-md text-sm text-slate-400">
                Trustworthy, self-improving autonomous agent running on free OpenRouter models with
                live policy approvals and deterministic replay.
              </p>

              <div className="mt-8 grid w-full gap-2.5 sm:grid-cols-2">
                {STARTERS.map((s) => (
                  <button
                    key={s.title}
                    onClick={() => void submitPrompt(s.prompt, s.dryRun)}
                    className="group rounded-xl border border-white/[0.08] bg-white/[0.025] p-3.5 text-left transition hover:border-orange-500/40 hover:bg-white/[0.05]"
                  >
                    <div className="flex items-center justify-between text-xs font-medium text-white">
                      <span>{s.title}</span>
                      {s.dryRun && (
                        <span className="rounded bg-sky-500/20 px-1.5 py-0.5 text-[10px] text-sky-300">
                          dry-run
                        </span>
                      )}
                    </div>
                    <p className="mt-1 line-clamp-2 text-xs text-slate-400 group-hover:text-slate-300">
                      {s.prompt}
                    </p>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="mx-auto w-full max-w-3xl space-y-6 pb-8">
              {/* User message */}
              <div className="flex justify-end">
                <div className="max-w-[82%] rounded-2xl rounded-tr-sm border border-sky-400/20 bg-[#0d1f3d] px-4 py-3 text-[14.5px] leading-relaxed text-slate-100 shadow-sm">
                  {activeTask.goal}
                  {activeTask.dry_run && (
                    <span className="ml-2 rounded bg-sky-500/20 px-1.5 py-0.5 text-[10px] font-medium text-sky-300">
                      DRY RUN
                    </span>
                  )}
                </div>
              </div>

              {/* Assistant stream */}
              <div className="flex gap-3.5">
                <img
                  src="/nomad-logo.png"
                  alt="NOMAD"
                  className="mt-0.5 h-8 w-8 shrink-0 rounded-xl bg-white p-1 object-contain shadow"
                />
                <div className="min-w-0 flex-1 space-y-3">
                  {/* Collapsible Hermes-style Tool & Reasoning Trace */}
                  <div className="overflow-hidden rounded-xl border border-white/[0.07] bg-white/[0.02]">
                    <button
                      onClick={() => setTraceExpanded((v) => !v)}
                      className="flex w-full items-center justify-between px-3.5 py-2 text-xs text-slate-300 hover:bg-white/[0.03]"
                    >
                      <span className="flex items-center gap-2">
                        <span className={`h-2 w-2 rounded-full ${statusColor(activeTask.status)}`} />
                        <span className="font-medium capitalize">
                          {activeTask.status.replace("_", " ")}
                        </span>
                        <span className="text-slate-500">
                          · {replay?.steps.length ?? 0} trace events
                        </span>
                      </span>
                      <ChevronIcon
                        className={`h-3.5 w-3.5 text-slate-400 transition-transform ${
                          traceExpanded ? "rotate-90" : ""
                        }`}
                      />
                    </button>
                    {traceExpanded && replay && replay.steps.length > 0 && (
                      <div className="space-y-1 border-t border-white/[0.05] px-3.5 py-2.5">
                        {replay.steps.map((s) => (
                          <div
                            key={s.seq}
                            className="flex items-start justify-between gap-3 text-[11.5px]"
                          >
                            <div className="flex min-w-0 items-center gap-2">
                              <TerminalIcon className="h-3 w-3 shrink-0 text-slate-600" />
                              <span className={`shrink-0 font-mono ${stepAccent(s.kind)}`}>
                                {s.kind}
                              </span>
                              <span className="truncate text-slate-400">{s.summary}</span>
                            </div>
                            <span className="shrink-0 font-mono text-[10px] text-slate-600">
                              {s.latency_ms > 0 ? `${s.latency_ms.toFixed(0)}ms` : ""}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Inline Interactive Approval Card (when paused) */}
                  {activePendingApprovals.map((a) => {
                    const flagged = a.taint_context.some((t) => t.injection_flagged);
                    const allowSession = a.risk_tier === "ask_once_per_session" && !flagged;
                    return (
                      <div
                        key={a.id}
                        className={`rounded-2xl border p-4 shadow-lg ${
                          flagged
                            ? "border-rose-500/60 bg-rose-950/40"
                            : "border-amber-500/40 bg-amber-950/25"
                        }`}
                      >
                        <div className="flex items-center justify-between text-xs">
                          <span className="flex items-center gap-1.5 font-semibold text-amber-300">
                            <ShieldIcon className="h-4 w-4" />
                            Approval Required — <code className="font-mono">{a.tool_name}</code>
                          </span>
                          <span className="rounded bg-white/[0.08] px-2 py-0.5 text-[10px] uppercase text-slate-300">
                            {a.risk_tier}
                          </span>
                        </div>
                        <p className="mt-2 text-xs leading-relaxed text-slate-200">{a.summary}</p>
                        {flagged && (
                          <div className="mt-2 rounded-lg border border-rose-500/40 bg-rose-950/60 px-2.5 py-1.5 text-[11px] font-medium text-rose-200">
                            Prompt-injection signal detected in untrusted data. Session bypass disabled.
                          </div>
                        )}
                        <div className="mt-3.5 flex flex-wrap gap-2">
                          <button
                            onClick={async () => {
                              await api.decideApproval(a.id, "approve_once");
                              await refreshAll();
                            }}
                            className="rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-emerald-500"
                          >
                            Approve Once
                          </button>
                          {allowSession && (
                            <button
                              onClick={async () => {
                                await api.decideApproval(a.id, "approve_session");
                                await refreshAll();
                              }}
                              className="rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-sky-500"
                            >
                              Approve Session
                            </button>
                          )}
                          <button
                            onClick={async () => {
                              await api.decideApproval(a.id, "deny");
                              await refreshAll();
                            }}
                            className="rounded-lg bg-rose-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-rose-500"
                          >
                            Deny
                          </button>
                        </div>
                      </div>
                    );
                  })}

                  {/* Final response / running indicator */}
                  {activeTask.result_summary ? (
                    <Markdown text={activeTask.result_summary} />
                  ) : activeTask.error_reason ? (
                    <div className="rounded-xl border border-rose-500/40 bg-rose-950/40 p-3.5 text-xs text-rose-200">
                      {activeTask.error_reason}
                    </div>
                  ) : activeTask.status === "queued" ? (
                    <button
                      onClick={() => void api.runTask(activeTask.id).then(refreshAll)}
                      className="nomad-btn-gradient rounded-lg px-3 py-1.5 text-xs font-medium text-white"
                    >
                      Run queued task
                    </button>
                  ) : (
                    <div className="flex items-center gap-2 py-2 text-xs text-slate-400">
                      <span className="h-2 w-2 rounded-full bg-orange-400 animate-pulse-soft" />
                      {activeTask.status === "awaiting_approval"
                        ? "Waiting for your approval above..."
                        : "NOMAD is working..."}
                    </div>
                  )}

                  {/* Footer metrics bar */}
                  <div className="flex flex-wrap items-center gap-2 pt-1 text-[11px] text-slate-500">
                    <span className="rounded bg-white/[0.04] px-2 py-0.5 font-mono">
                      {activeTask.usage.steps} steps
                    </span>
                    <span className="rounded bg-white/[0.04] px-2 py-0.5 font-mono">
                      {(activeTask.usage.input_tokens + activeTask.usage.output_tokens).toLocaleString()} tok
                    </span>
                    <span className="rounded bg-white/[0.04] px-2 py-0.5 font-mono text-emerald-400/90">
                      ${activeTask.usage.cost_usd.toFixed(4)}
                    </span>
                    <span className="rounded bg-white/[0.04] px-2 py-0.5 font-mono">
                      {activeTask.usage.wall_clock_s.toFixed(2)}s
                    </span>
                    <span className="font-mono text-slate-600">#{activeTask.id.slice(0, 8)}</span>
                  </div>
                </div>
              </div>
              <div ref={scrollEndRef} />
            </div>
          )}
        </div>

        {/* Floating ChatGPT-style Composer */}
        <div className="shrink-0 px-4 pb-4 pt-1">
          {error && (
            <div className="mx-auto mb-2 max-w-3xl rounded-lg border border-rose-500/40 bg-rose-950/60 px-3 py-1.5 text-xs text-rose-200">
              {error}
            </div>
          )}
          <div className="mx-auto max-w-3xl rounded-2xl border border-white/[0.1] bg-[#0e1422]/90 p-2.5 shadow-[0_12px_40px_rgba(0,0,0,0.45)] backdrop-blur-xl focus-within:border-orange-500/45">
            <textarea
              ref={textareaRef}
              rows={1}
              value={prompt}
              onChange={(e) => {
                setPrompt(e.target.value);
                e.target.style.height = "auto";
                e.target.style.height = `${Math.min(e.target.scrollHeight, 160)}px`;
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void submitPrompt();
                }
              }}
              placeholder="Ask NOMAD to write code, run tests, inspect files, or plan safely..."
              className="w-full resize-none bg-transparent px-2 py-1 text-sm text-slate-100 placeholder-slate-500 outline-none"
            />
            <div className="mt-1.5 flex items-center justify-between px-1">
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setDryRun((v) => !v)}
                  className={`flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
                    dryRun
                      ? "bg-sky-500/20 text-sky-300 ring-1 ring-sky-500/40"
                      : "bg-white/[0.04] text-slate-400 hover:text-slate-200"
                  }`}
                >
                  <ShieldIcon className="h-3 w-3" />
                  Dry run
                </button>
                <label className="flex items-center gap-1 rounded-full bg-white/[0.04] px-2.5 py-1 text-[11px] text-slate-400">
                  Steps:
                  <select
                    value={maxSteps}
                    onChange={(e) => setMaxSteps(Number(e.target.value))}
                    className="bg-transparent text-slate-200 outline-none"
                  >
                    {[5, 10, 12, 20, 30].map((n) => (
                      <option key={n} value={n} className="bg-slate-900">
                        {n}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <button
                disabled={sending || !prompt.trim()}
                onClick={() => void submitPrompt()}
                className="nomad-btn-gradient flex h-8 w-8 items-center justify-center rounded-full text-white transition disabled:cursor-not-allowed disabled:opacity-35"
                title="Send task"
              >
                <SendIcon className="h-4 w-4" />
              </button>
            </div>
          </div>
          <p className="mt-2 text-center text-[10px] text-slate-600">
            Policy-gated execution · Every action logged & replayable · OpenRouter free router
          </p>
        </div>
      </main>

      {/* === RIGHT INSPECTOR RAIL (Hermes-style live telemetry, responsive drawer on <lg) === */}
      {inspectorOpen && (
        <aside className="fixed inset-y-0 right-0 z-40 flex w-[290px] shrink-0 flex-col border-l border-white/[0.08] bg-[#0a0e18] shadow-2xl lg:static lg:shadow-none">
          <div className="flex h-12 items-center justify-between border-b border-white/[0.05] px-4">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Live Telemetry
            </span>
            <div className="flex items-center gap-3">
              <button
                onClick={() => {
                  void refreshAll();
                  if (activeId) void refreshReplay(activeId);
                }}
                className="text-[11px] text-orange-400 hover:underline"
              >
                Refresh
              </button>
              <button
                onClick={() => setInspectorOpen(false)}
                className="text-[11px] text-slate-400 hover:text-white lg:hidden"
              >
                Close
              </button>
            </div>
          </div>
          <div className="flex-1 space-y-4 overflow-y-auto p-4 text-xs">
            {/* System summary */}
            <div className="rounded-xl border border-white/[0.07] bg-white/[0.02] p-3 space-y-1.5">
              <div className="flex justify-between">
                <span className="text-slate-500">Policy</span>
                <span className="font-mono text-emerald-300">v{meta?.policy_version ?? "1.0"}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Sandbox</span>
                <span className="font-mono text-slate-200">{meta?.sandbox_backend ?? "local_dev"}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Pending Approvals</span>
                <span
                  className={`font-mono ${
                    pendingApprovals.length ? "text-amber-300" : "text-slate-300"
                  }`}
                >
                  {pendingApprovals.length}
                </span>
              </div>
            </div>

            {activeTask && (
              <>
                {/* Budget bars */}
                <div className="rounded-xl border border-white/[0.07] bg-white/[0.02] p-3 space-y-2.5">
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                    Session Budget
                  </div>
                  <div>
                    <div className="mb-1 flex justify-between text-[11px]">
                      <span className="text-slate-400">Steps</span>
                      <span className="font-mono text-slate-200">
                        {activeTask.usage.steps} / {activeTask.budget?.max_steps ?? 25}
                      </span>
                    </div>
                    <div className="h-1.5 rounded-full bg-white/[0.07]">
                      <div
                        className="nomad-btn-gradient h-1.5 rounded-full transition-all"
                        style={{
                          width: `${Math.min(
                            100,
                            (activeTask.usage.steps / (activeTask.budget?.max_steps ?? 25)) * 100
                          )}%`
                        }}
                      />
                    </div>
                  </div>
                  <div className="flex justify-between text-[11px]">
                    <span className="text-slate-400">Tokens</span>
                    <span className="font-mono text-slate-200">
                      {(
                        activeTask.usage.input_tokens + activeTask.usage.output_tokens
                      ).toLocaleString()}
                    </span>
                  </div>
                  <div className="flex justify-between text-[11px]">
                    <span className="text-slate-400">Cost</span>
                    <span className="font-mono text-emerald-400">
                      ${activeTask.usage.cost_usd.toFixed(4)}
                    </span>
                  </div>
                </div>

                {/* Trace summary counters */}
                {replay && (
                  <div className="rounded-xl border border-white/[0.07] bg-white/[0.02] p-3">
                    <div className="mb-2 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                      Replay Breakdown
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-center">
                      <div className="rounded-lg bg-white/[0.03] py-2">
                        <div className="font-mono text-sm font-semibold text-sky-300">
                          {replay.model_calls}
                        </div>
                        <div className="text-[10px] text-slate-500">Model calls</div>
                      </div>
                      <div className="rounded-lg bg-white/[0.03] py-2">
                        <div className="font-mono text-sm font-semibold text-orange-300">
                          {replay.tool_calls}
                        </div>
                        <div className="text-[10px] text-slate-500">Tool calls</div>
                      </div>
                      <div className="rounded-lg bg-white/[0.03] py-2">
                        <div className="font-mono text-sm font-semibold text-emerald-300">
                          {replay.sandbox_execs}
                        </div>
                        <div className="text-[10px] text-slate-500">Sandbox</div>
                      </div>
                      <div className="rounded-lg bg-white/[0.03] py-2">
                        <div className="font-mono text-sm font-semibold text-rose-300">
                          {replay.errors}
                        </div>
                        <div className="text-[10px] text-slate-500">Errors</div>
                      </div>
                    </div>
                  </div>
                )}
              </>
            )}

            <div className="space-y-1.5 pt-1">
              <button
                onClick={() => openDrawer("audit")}
                className="flex w-full items-center justify-between rounded-lg border border-white/[0.07] bg-white/[0.02] px-3 py-2 text-slate-300 hover:border-orange-500/40"
              >
                <span>Verify Audit Chain</span>
                <ChevronIcon className="h-3.5 w-3.5 text-slate-500" />
              </button>
              <button
                onClick={() => openDrawer("policy")}
                className="flex w-full items-center justify-between rounded-lg border border-white/[0.07] bg-white/[0.02] px-3 py-2 text-slate-300 hover:border-orange-500/40"
              >
                <span>Edit Policy YAML</span>
                <ChevronIcon className="h-3.5 w-3.5 text-slate-500" />
              </button>
            </div>
          </div>
        </aside>
      )}

      <ControlDrawer
        open={drawerOpen}
        tab={drawerTab}
        onTabChange={setDrawerTab}
        onClose={() => setDrawerOpen(false)}
        onMutated={() => void refreshAll()}
      />
    </div>
  );
}
