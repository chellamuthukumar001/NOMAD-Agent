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
  CopyIcon,
  FileCodeIcon,
  PanelIcon,
  PlusIcon,
  SendIcon,
  ShieldIcon,
  SidebarIcon,
  SparkIcon,
  TerminalIcon,
  TrashIcon,
  XIcon
} from "./components/Icons";
import { Markdown } from "./components/Markdown";

const STARTERS = [
  {
    title: "Write & run Python",
    tag: "sandbox",
    prompt:
      "Create a Python script that computes the first 10 Fibonacci numbers, run it in the sandbox, and summarize the output."
  },
  {
    title: "Dry-run a safe plan",
    tag: "dry-run",
    prompt: "Plan how to build a CSV analytics helper script with unit tests.",
    dryRun: true
  },
  {
    title: "Inspect workspace",
    tag: "files",
    prompt: "List the files in the workspace and report what exists."
  },
  {
    title: "Stats benchmark",
    tag: "analysis",
    prompt:
      "Write stats.py to compute mean, median, min, and max for [12, 18, 25, 31, 44], execute it, and present a markdown table."
  }
];

function statusColor(status: string): string {
  if (status === "done") return "bg-emerald-500";
  if (status === "running" || status === "planning" || status === "verifying")
    return "bg-orange-500 animate-pulse-soft";
  if (status === "awaiting_approval") return "bg-amber-500 animate-pulse-soft";
  if (status === "failed" || status === "cancelled") return "bg-rose-500";
  return "bg-slate-400";
}

function stepAccent(kind: string): string {
  if (kind === "model.call") return "text-sky-700";
  if (kind === "tool.call") return "text-orange-600";
  if (kind === "sandbox.exec") return "text-emerald-700";
  if (kind === "policy.decision") return "text-amber-700";
  if (kind === "approval.event") return "text-purple-700";
  if (kind === "error") return "text-rose-600";
  return "text-slate-600";
}

export default function App() {
  const [meta, setMeta] = useState<MetaInfo | null>(null);
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [replay, setReplay] = useState<ReplayData | null>(null);
  const [wsLive, setWsLive] = useState(false);

  const [sidebarOpen, setSidebarOpen] = useState(
    () => typeof window === "undefined" || window.innerWidth >= 768
  );
  const [inspectorOpen, setInspectorOpen] = useState(
    () => typeof window === "undefined" || window.innerWidth >= 1024
  );
  const [traceExpanded, setTraceExpanded] = useState(true);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerTab, setDrawerTab] = useState<DrawerTab>("approvals");
  const [copiedAnswer, setCopiedAnswer] = useState(false);

  const [prompt, setPrompt] = useState("");
  const [dryRun, setDryRun] = useState(false);
  const [maxSteps, setMaxSteps] = useState(12);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");

  const scrollEndRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const closeSidebarOnMobile = () => {
    if (typeof window !== "undefined" && window.innerWidth < 768) {
      setSidebarOpen(false);
    }
  };

  const refreshAll = useCallback(async () => {
    try {
      const [tList, aList] = await Promise.all([api.tasks(), api.approvals()]);
      setTasks(tList);
      setApprovals(aList);
    } catch {
      /* backend waking or restarting */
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
      ws.onmessage = (ev) => {
        try {
          const data = JSON.parse(String(ev.data)) as { type?: string; task_id?: string };
          if (data.type === "task.deleted" && data.task_id === activeId) {
            setActiveId(null);
            setReplay(null);
            void refreshAll();
            return;
          }
        } catch {
          /* ignore non-JSON frame */
        }
        void refreshAll();
        if (activeId) void refreshReplay(activeId);
      };
      ws.onclose = () => {
        setWsLive(false);
        if (!closed) retryTimer = window.setTimeout(connect, 2000);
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

  const activeTask = tasks.find((t) => t.id === activeId) ?? null;
  const activeRunning =
    activeTask !== null && !["done", "failed", "cancelled"].includes(activeTask.status);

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
      closeSidebarOnMobile();
      await refreshAll();
      await refreshReplay(created.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSending(false);
    }
  };

  const handleDeleteSession = async (id: string) => {
    setError("");
    try {
      await api.deleteTask(id);
      setTasks((prev) => prev.filter((t) => t.id !== id));
      if (activeId === id) {
        setActiveId(null);
        setReplay(null);
      }
      await refreshAll();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const pendingApprovals = approvals.filter((a) => a.status === "pending");
  const activePendingApprovals = pendingApprovals.filter((a) => a.task_id === activeId);

  const openDrawer = (tab: DrawerTab) => {
    setDrawerTab(tab);
    setDrawerOpen(true);
    closeSidebarOnMobile();
  };

  return (
    <div className="h-dvh-safe flex w-screen overflow-hidden bg-[#f7f9fc] text-slate-900">
      {/* Mobile backdrop for sidebar drawer */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-30 bg-[#001b4e]/25 backdrop-blur-[2px] md:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      {/* === LEFT SIDEBAR (Slide-over drawer on mobile, docked on md+) === */}
      {sidebarOpen && (
        <aside className="fixed inset-y-0 left-0 z-40 flex w-[276px] shrink-0 flex-col border-r border-slate-200 bg-white shadow-2xl md:static md:w-[264px] md:shadow-none">
          <div className="flex items-center justify-between px-4 py-3.5">
            <div className="flex items-center gap-2.5">
              <img
                src="/nomad-logo.png"
                alt="NOMAD"
                className="h-8 w-8 rounded-lg object-contain ring-1 ring-slate-200/80"
              />
              <div className="leading-tight">
                <div className="text-sm font-bold tracking-[0.14em] text-[#001b4e]">NOMAD</div>
                <div className="flex items-center gap-1.5 text-[10px] font-medium text-slate-500">
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      wsLive ? "bg-emerald-500" : "bg-slate-400"
                    }`}
                  />
                  {wsLive ? "LIVE" : "OFFLINE"} · {meta?.provider ?? "openrouter"}
                </div>
              </div>
            </div>
            <button
              onClick={() => setSidebarOpen(false)}
              title="Close sidebar"
              className="rounded-lg p-2 text-slate-400 hover:bg-slate-100 hover:text-[#001b4e]"
            >
              <XIcon className="h-4 w-4 md:hidden" />
              <SidebarIcon className="hidden h-4 w-4 md:block" />
            </button>
          </div>

          <div className="px-3 pb-3">
            <button
              onClick={() => {
                setActiveId(null);
                setReplay(null);
                setError("");
                closeSidebarOnMobile();
              }}
              className="nomad-btn-gradient flex min-h-[40px] w-full items-center justify-center gap-2 rounded-xl px-3 py-2 text-xs font-semibold text-white shadow-sm transition active:scale-[0.99]"
            >
              <PlusIcon className="h-4 w-4" />
              New session
            </button>
          </div>

          <div className="flex-1 overflow-y-auto px-2 pb-3">
            <div className="px-2 pb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              Sessions ({tasks.length})
            </div>
            <div className="space-y-1">
              {tasks.map((t) => {
                const selected = t.id === activeId;
                return (
                  <div
                    key={t.id}
                    className={`group flex w-full items-center gap-1 rounded-xl px-2 py-1.5 transition ${
                      selected
                        ? "bg-orange-50 text-[#001b4e] ring-1 ring-orange-200/80"
                        : "text-slate-600 hover:bg-slate-100 hover:text-[#001b4e]"
                    }`}
                  >
                    <button
                      onClick={() => {
                        setActiveId(t.id);
                        closeSidebarOnMobile();
                      }}
                      className="flex min-h-[34px] min-w-0 flex-1 items-center gap-2 text-left text-xs font-medium"
                    >
                      <span className={`h-2 w-2 shrink-0 rounded-full ${statusColor(t.status)}`} />
                      <span className="truncate">{t.goal}</span>
                    </button>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleDeleteSession(t.id);
                      }}
                      title="Delete session"
                      aria-label={`Delete session ${t.goal}`}
                      className={`rounded-lg p-1.5 text-slate-400 transition hover:bg-rose-50 hover:text-rose-600 ${
                        selected
                          ? "opacity-100"
                          : "opacity-75 md:opacity-0 md:group-hover:opacity-100"
                      }`}
                    >
                      <TrashIcon className="h-3.5 w-3.5" />
                    </button>
                  </div>
                );
              })}
              {tasks.length === 0 && (
                <p className="px-2.5 py-6 text-center text-[11px] text-slate-400">
                  Start a session below
                </p>
              )}
            </div>
          </div>

          {/* Control Plane quick bar */}
          <div className="border-t border-slate-200 bg-slate-50/80 p-2.5">
            <div className="grid grid-cols-4 gap-1">
              <button
                onClick={() => openDrawer("approvals")}
                title="Approvals Inbox"
                className="relative flex flex-col items-center gap-1 rounded-lg py-2 text-[10px] font-medium text-slate-600 hover:bg-white hover:text-[#001b4e] hover:shadow-sm"
              >
                <ShieldIcon className="h-4 w-4 text-orange-500" />
                <span>Trust</span>
                {pendingApprovals.length > 0 && (
                  <span className="absolute right-1.5 top-1 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-amber-500 px-1 text-[9px] font-bold text-white">
                    {pendingApprovals.length}
                  </span>
                )}
              </button>
              <button
                onClick={() => openDrawer("skills")}
                title="Skill Library"
                className="flex flex-col items-center gap-1 rounded-lg py-2 text-[10px] font-medium text-slate-600 hover:bg-white hover:text-[#001b4e] hover:shadow-sm"
              >
                <SparkIcon className="h-4 w-4 text-sky-600" />
                <span>Skills</span>
              </button>
              <button
                onClick={() => openDrawer("memory")}
                title="Memory Browser"
                className="flex flex-col items-center gap-1 rounded-lg py-2 text-[10px] font-medium text-slate-600 hover:bg-white hover:text-[#001b4e] hover:shadow-sm"
              >
                <BrainIcon className="h-4 w-4 text-indigo-600" />
                <span>Memory</span>
              </button>
              <button
                onClick={() => openDrawer("audit")}
                title="Audit Log"
                className="flex flex-col items-center gap-1 rounded-lg py-2 text-[10px] font-medium text-slate-600 hover:bg-white hover:text-[#001b4e] hover:shadow-sm"
              >
                <FileCodeIcon className="h-4 w-4 text-emerald-600" />
                <span>Audit</span>
              </button>
            </div>
            <div className="mt-1 grid grid-cols-3 gap-1">
              <button
                onClick={() => openDrawer("cost")}
                className="flex items-center justify-center gap-1 rounded-md py-1.5 text-[10px] font-medium text-slate-500 hover:bg-white hover:text-[#001b4e]"
              >
                <ChartIcon className="h-3 w-3" /> Cost
              </button>
              <button
                onClick={() => openDrawer("policy")}
                className="flex items-center justify-center gap-1 rounded-md py-1.5 text-[10px] font-medium text-slate-500 hover:bg-white hover:text-[#001b4e]"
              >
                <ShieldIcon className="h-3 w-3" /> Policy
              </button>
              <button
                onClick={() => openDrawer("scheduler")}
                className="flex items-center justify-center gap-1 rounded-md py-1.5 text-[10px] font-medium text-slate-500 hover:bg-white hover:text-[#001b4e]"
              >
                <ClockIcon className="h-3 w-3" /> Cron
              </button>
            </div>
          </div>
        </aside>
      )}

      {/* === CENTER CHAT CANVAS (Responsive mobile-first ChatGPT x Hermes) === */}
      <main className="relative flex min-w-0 flex-1 flex-col bg-[#f7f9fc]">
        {/* Top bar */}
        <header className="flex h-13 min-h-[48px] shrink-0 items-center justify-between border-b border-slate-200 bg-white/85 px-3 backdrop-blur-md sm:px-4">
          <div className="flex min-w-0 items-center gap-2">
            {!sidebarOpen && (
              <button
                onClick={() => setSidebarOpen(true)}
                title="Open sidebar"
                aria-label="Open sidebar"
                className="flex items-center gap-1.5 rounded-lg p-1.5 text-slate-600 hover:bg-slate-100 hover:text-[#001b4e]"
              >
                <SidebarIcon className="h-4 w-4" />
                <img
                  src="/nomad-logo.png"
                  alt="NOMAD"
                  className="h-5 w-5 rounded object-contain md:hidden"
                />
              </button>
            )}
            <span className="max-w-[140px] truncate rounded-full border border-orange-200 bg-orange-50 px-2.5 py-0.5 font-mono text-[11px] font-medium text-orange-700 sm:max-w-none">
              {meta?.model ?? "openrouter/free"}
            </span>
            <span className="hidden rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[10px] font-medium text-slate-500 sm:inline">
              sandbox: {meta?.sandbox_backend ?? "local_dev"}
            </span>
          </div>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            {activeTask && (
              <button
                onClick={() => void handleDeleteSession(activeTask.id)}
                title="Delete current session"
                className="flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] font-medium text-slate-600 transition hover:border-rose-300 hover:bg-rose-50 hover:text-rose-600"
              >
                <TrashIcon className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Delete</span>
              </button>
            )}
            {pendingApprovals.length > 0 && (
              <button
                onClick={() => openDrawer("approvals")}
                className="animate-pulse-soft rounded-full bg-amber-100 px-2.5 py-1 text-[11px] font-semibold text-amber-800 ring-1 ring-amber-300"
              >
                {pendingApprovals.length} pending
              </button>
            )}
            <button
              onClick={() => setInspectorOpen((v) => !v)}
              title="Toggle live trace inspector"
              aria-label="Toggle live trace inspector"
              className={`rounded-lg p-2 transition ${
                inspectorOpen
                  ? "bg-orange-50 text-orange-600 ring-1 ring-orange-200"
                  : "text-slate-500 hover:bg-slate-100 hover:text-[#001b4e]"
              }`}
            >
              <PanelIcon className="h-4 w-4" />
            </button>
          </div>
        </header>

        {/* Scrollable thread area */}
        <div
          className={`flex-1 overflow-y-auto px-3 py-4 sm:px-5 sm:py-6 ${
            activeTask === null ? "nomad-glow flex items-center" : ""
          }`}
        >
          {activeTask === null ? (
            <div className="mx-auto flex w-full max-w-2xl flex-col items-center text-center">
              <div className="mb-4 rounded-3xl bg-white p-3 shadow-[0_14px_45px_rgba(255,106,0,0.18)] ring-1 ring-slate-200/80 sm:mb-5 sm:p-3.5">
                <img
                  src="/nomad-logo.png"
                  alt="NOMAD"
                  className="h-12 w-12 object-contain sm:h-16 sm:w-16"
                />
              </div>
              <h1 className="text-xl font-bold tracking-tight text-[#001b4e] sm:text-3xl">
                Where should NOMAD go today?
              </h1>
              <p className="mt-2 max-w-md px-2 text-xs leading-relaxed text-slate-600 sm:text-sm">
                Trustworthy, self-improving autonomous agent running on free OpenRouter models with
                live policy approvals and deterministic replay.
              </p>

              {/* Trust & capability highlights */}
              <div className="mt-4 flex flex-wrap justify-center gap-1.5 px-2">
                {["Policy-Gated", "Prompt-Injection Defense", "Verified Skills", "Free Router"].map(
                  (pill) => (
                    <span
                      key={pill}
                      className="rounded-full border border-slate-200/90 bg-white/90 px-2.5 py-0.5 text-[10px] font-medium text-slate-600 shadow-2xs"
                    >
                      {pill}
                    </span>
                  )
                )}
              </div>

              <div className="mt-6 grid w-full grid-cols-1 gap-2.5 sm:mt-8 sm:grid-cols-2 sm:gap-3">
                {STARTERS.map((s) => (
                  <button
                    key={s.title}
                    onClick={() => void submitPrompt(s.prompt, s.dryRun)}
                    className="group rounded-2xl border border-slate-200 bg-white p-3.5 text-left shadow-sm transition hover:-translate-y-0.5 hover:border-orange-300 hover:shadow-md active:scale-[0.99] sm:p-4"
                  >
                    <div className="flex items-center justify-between text-xs font-semibold text-[#001b4e]">
                      <span>{s.title}</span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                          s.dryRun
                            ? "bg-sky-100 text-sky-700"
                            : "bg-orange-50 text-orange-600"
                        }`}
                      >
                        {s.tag}
                      </span>
                    </div>
                    <p className="mt-1 line-clamp-2 text-xs text-slate-500 group-hover:text-slate-700">
                      {s.prompt}
                    </p>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="mx-auto w-full max-w-3xl space-y-5 pb-6 sm:space-y-6">
              {/* User message */}
              <div className="flex justify-end">
                <div className="nomad-navy-bubble max-w-[90%] rounded-2xl rounded-tr-sm px-3.5 py-2.5 text-sm leading-relaxed text-white shadow-md sm:max-w-[82%] sm:px-4 sm:py-3 sm:text-[14.5px]">
                  {activeTask.goal}
                  {activeTask.dry_run && (
                    <span className="ml-2 rounded bg-sky-400/25 px-1.5 py-0.5 text-[10px] font-semibold text-sky-100">
                      DRY RUN
                    </span>
                  )}
                </div>
              </div>

              {/* Assistant stream */}
              <div className="flex gap-2.5 sm:gap-3.5">
                <img
                  src="/nomad-logo.png"
                  alt="NOMAD"
                  className="mt-0.5 h-7 w-7 shrink-0 rounded-xl bg-white p-1 object-contain shadow-sm ring-1 ring-slate-200 sm:h-8 sm:w-8"
                />
                <div className="min-w-0 flex-1 space-y-3">
                  {/* Collapsible Hermes-style Tool & Reasoning Trace */}
                  <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
                    <button
                      onClick={() => setTraceExpanded((v) => !v)}
                      className="flex w-full items-center justify-between px-3 py-2 text-xs text-slate-700 hover:bg-slate-50 sm:px-3.5"
                    >
                      <span className="flex items-center gap-2">
                        <span className={`h-2 w-2 rounded-full ${statusColor(activeTask.status)}`} />
                        <span className="font-semibold capitalize text-[#001b4e]">
                          {activeTask.status.replace("_", " ")}
                        </span>
                        <span className="text-slate-400">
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
                      <div className="space-y-1.5 border-t border-slate-100 bg-slate-50/70 px-3 py-2.5 sm:px-3.5">
                        {replay.steps.map((s) => (
                          <div
                            key={s.seq}
                            className="flex items-start justify-between gap-2 text-[11px] sm:gap-3 sm:text-[11.5px]"
                          >
                            <div className="flex min-w-0 items-center gap-1.5 sm:gap-2">
                              <TerminalIcon className="h-3 w-3 shrink-0 text-slate-400" />
                              <span className={`shrink-0 font-mono font-medium ${stepAccent(s.kind)}`}>
                                {s.kind}
                              </span>
                              <span className="truncate text-slate-600">{s.summary}</span>
                            </div>
                            <span className="shrink-0 font-mono text-[10px] text-slate-400">
                              {s.latency_ms > 0 ? `${s.latency_ms.toFixed(0)}ms` : ""}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Inline Interactive Approval Card */}
                  {activePendingApprovals.map((a) => {
                    const flagged = a.taint_context.some((t) => t.injection_flagged);
                    const allowSession = a.risk_tier === "ask_once_per_session" && !flagged;
                    return (
                      <div
                        key={a.id}
                        className={`rounded-2xl border p-3.5 shadow-md sm:p-4 ${
                          flagged
                            ? "border-rose-300 bg-rose-50"
                            : "border-amber-300 bg-amber-50"
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                          <span className="flex items-center gap-1.5 font-semibold text-amber-800">
                            <ShieldIcon className="h-4 w-4 text-orange-600" />
                            Approval Required — <code className="font-mono">{a.tool_name}</code>
                          </span>
                          <span className="rounded bg-white px-2 py-0.5 text-[10px] font-medium uppercase text-slate-600 ring-1 ring-slate-200">
                            {a.risk_tier}
                          </span>
                        </div>
                        <p className="mt-2 text-xs leading-relaxed text-slate-800">{a.summary}</p>
                        {flagged && (
                          <div className="mt-2 rounded-lg border border-rose-300 bg-rose-100 px-2.5 py-1.5 text-[11px] font-semibold text-rose-700">
                            Prompt-injection signal detected in untrusted data. Session bypass disabled.
                          </div>
                        )}
                        <div className="mt-3.5 flex flex-wrap gap-2">
                          <button
                            onClick={async () => {
                              await api.decideApproval(a.id, "approve_once");
                              await refreshAll();
                            }}
                            className="min-h-[36px] rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-medium text-white shadow-sm hover:bg-emerald-500"
                          >
                            Approve Once
                          </button>
                          {allowSession && (
                            <button
                              onClick={async () => {
                                await api.decideApproval(a.id, "approve_session");
                                await refreshAll();
                              }}
                              className="min-h-[36px] rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-medium text-white shadow-sm hover:bg-sky-500"
                            >
                              Approve Session
                            </button>
                          )}
                          <button
                            onClick={async () => {
                              await api.decideApproval(a.id, "deny");
                              await refreshAll();
                            }}
                            className="min-h-[36px] rounded-lg bg-rose-600 px-3.5 py-1.5 text-xs font-medium text-white shadow-sm hover:bg-rose-500"
                          >
                            Deny
                          </button>
                        </div>
                      </div>
                    );
                  })}

                  {/* Final response / running indicator */}
                  {activeTask.result_summary ? (
                    <div className="relative rounded-2xl border border-slate-200 bg-white px-4 py-3 shadow-sm sm:px-5 sm:py-3.5">
                      <button
                        onClick={() => {
                          void navigator.clipboard.writeText(activeTask.result_summary ?? "");
                          setCopiedAnswer(true);
                          setTimeout(() => setCopiedAnswer(false), 1400);
                        }}
                        title="Copy answer"
                        className="float-right ml-2 flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[10px] font-medium text-slate-500 hover:bg-slate-100 hover:text-[#001b4e]"
                      >
                        <CopyIcon className="h-3 w-3" />
                        {copiedAnswer ? "Copied" : "Copy"}
                      </button>
                      <Markdown text={activeTask.result_summary} />
                    </div>
                  ) : activeTask.error_reason ? (
                    <div className="rounded-xl border border-rose-200 bg-rose-50 p-3.5 text-xs text-rose-700">
                      {activeTask.error_reason}
                    </div>
                  ) : activeTask.status === "queued" ? (
                    <button
                      onClick={() => void api.runTask(activeTask.id).then(refreshAll)}
                      className="nomad-btn-gradient rounded-lg px-3.5 py-2 text-xs font-medium text-white shadow-sm"
                    >
                      Run queued task
                    </button>
                  ) : (
                    <div className="flex items-center gap-2 py-2 text-xs font-medium text-slate-600">
                      <span className="h-2.5 w-2.5 rounded-full bg-orange-500 animate-pulse-soft" />
                      {activeTask.status === "awaiting_approval"
                        ? "Waiting for your approval above..."
                        : "NOMAD is working..."}
                    </div>
                  )}

                  {/* Footer metrics bar */}
                  <div className="flex flex-wrap items-center gap-1.5 pt-1 text-[10.5px] text-slate-500 sm:gap-2 sm:text-[11px]">
                    <span className="rounded-full bg-white px-2.5 py-0.5 font-mono ring-1 ring-slate-200">
                      {activeTask.usage.steps} steps
                    </span>
                    <span className="rounded-full bg-white px-2.5 py-0.5 font-mono ring-1 ring-slate-200">
                      {(activeTask.usage.input_tokens + activeTask.usage.output_tokens).toLocaleString()} tok
                    </span>
                    <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 font-mono font-medium text-emerald-700 ring-1 ring-emerald-200">
                      ${activeTask.usage.cost_usd.toFixed(4)}
                    </span>
                    <span className="rounded-full bg-white px-2.5 py-0.5 font-mono ring-1 ring-slate-200">
                      {activeTask.usage.wall_clock_s.toFixed(2)}s
                    </span>
                    <span className="font-mono text-slate-400">#{activeTask.id.slice(0, 8)}</span>
                  </div>
                </div>
              </div>
              <div ref={scrollEndRef} />
            </div>
          )}
        </div>

        {/* Floating Bright Composer (mobile safe-area aware) */}
        <div className="shrink-0 px-3 pt-1 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:px-4 sm:pb-4">
          {error && (
            <div className="mx-auto mb-2 max-w-3xl rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs text-rose-700">
              {error}
            </div>
          )}
          <div className="mx-auto max-w-3xl rounded-2xl border border-slate-200 bg-white p-2 shadow-[0_10px_35px_rgba(0,27,78,0.08)] focus-within:border-orange-400 focus-within:ring-2 focus-within:ring-orange-100 sm:p-2.5">
            <textarea
              ref={textareaRef}
              rows={1}
              value={prompt}
              onChange={(e) => {
                setPrompt(e.target.value);
                e.target.style.height = "auto";
                e.target.style.height = `${Math.min(e.target.scrollHeight, 140)}px`;
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void submitPrompt();
                }
              }}
              placeholder="Ask NOMAD to write code, run tests, or plan safely..."
              className="w-full resize-none bg-transparent px-2 py-1 text-sm text-slate-900 placeholder-slate-400 outline-none"
            />
            <div className="mt-1.5 flex items-center justify-between px-1">
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setDryRun((v) => !v)}
                  className={`flex min-h-[30px] items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
                    dryRun
                      ? "bg-sky-100 text-sky-700 ring-1 ring-sky-300"
                      : "bg-slate-100 text-slate-600 hover:bg-slate-200 hover:text-[#001b4e]"
                  }`}
                >
                  <ShieldIcon className="h-3 w-3" />
                  Dry run
                </button>
                <label className="flex min-h-[30px] items-center gap-1 rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-medium text-slate-600">
                  Steps:
                  <select
                    value={maxSteps}
                    onChange={(e) => setMaxSteps(Number(e.target.value))}
                    className="bg-transparent text-[#001b4e] outline-none"
                  >
                    {[5, 10, 12, 20, 30].map((n) => (
                      <option key={n} value={n}>
                        {n}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <button
                disabled={sending || !prompt.trim()}
                onClick={() => void submitPrompt()}
                className="nomad-btn-gradient flex h-9 w-9 items-center justify-center rounded-full text-white shadow-sm transition active:scale-95 disabled:cursor-not-allowed disabled:opacity-35"
                title="Send task"
                aria-label="Send task"
              >
                <SendIcon className="h-4 w-4" />
              </button>
            </div>
          </div>
          <p className="mt-1.5 hidden text-center text-[10px] text-slate-400 sm:block">
            Policy-gated execution · Every action logged & replayable · OpenRouter free router
          </p>
        </div>
      </main>

      {/* Mobile/tablet backdrop for Telemetry drawer */}
      {inspectorOpen && (
        <div
          className="fixed inset-0 z-30 bg-[#001b4e]/25 backdrop-blur-[2px] lg:hidden"
          onClick={() => setInspectorOpen(false)}
        />
      )}

      {/* === RIGHT INSPECTOR RAIL (Responsive bright telemetry drawer) === */}
      {inspectorOpen && (
        <aside className="fixed inset-y-0 right-0 z-40 flex w-full max-w-[310px] shrink-0 flex-col border-l border-slate-200 bg-white shadow-2xl lg:static lg:w-[290px] lg:shadow-none">
          <div className="flex h-12 items-center justify-between border-b border-slate-200 px-4">
            <span className="text-xs font-bold uppercase tracking-wider text-[#001b4e]">
              Live Telemetry
            </span>
            <div className="flex items-center gap-3">
              <button
                onClick={() => {
                  void refreshAll();
                  if (activeId) void refreshReplay(activeId);
                }}
                className="text-[11px] font-medium text-orange-600 hover:underline"
              >
                Refresh
              </button>
              <button
                onClick={() => setInspectorOpen(false)}
                className="rounded-md p-1 text-slate-500 hover:bg-slate-100 hover:text-[#001b4e] lg:hidden"
                aria-label="Close telemetry"
              >
                <XIcon className="h-4 w-4" />
              </button>
            </div>
          </div>
          <div className="flex-1 space-y-4 overflow-y-auto bg-[#f8fafc] p-4 text-xs">
            <div className="space-y-1.5 rounded-xl border border-slate-200 bg-white p-3 shadow-sm">
              <div className="flex justify-between">
                <span className="text-slate-500">Policy</span>
                <span className="font-mono font-semibold text-emerald-700">
                  v{meta?.policy_version ?? "1.0"}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Sandbox</span>
                <span className="font-mono text-[#001b4e]">{meta?.sandbox_backend ?? "local_dev"}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Pending Approvals</span>
                <span
                  className={`font-mono font-semibold ${
                    pendingApprovals.length ? "text-amber-600" : "text-slate-600"
                  }`}
                >
                  {pendingApprovals.length}
                </span>
              </div>
            </div>

            {activeTask && (
              <>
                <div className="space-y-2.5 rounded-xl border border-slate-200 bg-white p-3 shadow-sm">
                  <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
                    Session Budget
                  </div>
                  <div>
                    <div className="mb-1 flex justify-between text-[11px]">
                      <span className="text-slate-500">Steps</span>
                      <span className="font-mono font-medium text-[#001b4e]">
                        {activeTask.usage.steps} / {activeTask.budget?.max_steps ?? 25}
                      </span>
                    </div>
                    <div className="h-2 rounded-full bg-slate-100">
                      <div
                        className="nomad-btn-gradient h-2 rounded-full transition-all"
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
                    <span className="text-slate-500">Tokens</span>
                    <span className="font-mono font-medium text-[#001b4e]">
                      {(
                        activeTask.usage.input_tokens + activeTask.usage.output_tokens
                      ).toLocaleString()}
                    </span>
                  </div>
                  <div className="flex justify-between text-[11px]">
                    <span className="text-slate-500">Cost</span>
                    <span className="font-mono font-semibold text-emerald-700">
                      ${activeTask.usage.cost_usd.toFixed(4)}
                    </span>
                  </div>
                </div>

                {replay && (
                  <div className="rounded-xl border border-slate-200 bg-white p-3 shadow-sm">
                    <div className="mb-2 text-[10px] font-bold uppercase tracking-wider text-slate-400">
                      Replay Breakdown
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-center">
                      <div className="rounded-lg bg-sky-50 py-2 ring-1 ring-sky-100">
                        <div className="font-mono text-sm font-bold text-sky-700">
                          {replay.model_calls}
                        </div>
                        <div className="text-[10px] text-sky-600">Model calls</div>
                      </div>
                      <div className="rounded-lg bg-orange-50 py-2 ring-1 ring-orange-100">
                        <div className="font-mono text-sm font-bold text-orange-600">
                          {replay.tool_calls}
                        </div>
                        <div className="text-[10px] text-orange-600">Tool calls</div>
                      </div>
                      <div className="rounded-lg bg-emerald-50 py-2 ring-1 ring-emerald-100">
                        <div className="font-mono text-sm font-bold text-emerald-700">
                          {replay.sandbox_execs}
                        </div>
                        <div className="text-[10px] text-emerald-600">Sandbox</div>
                      </div>
                      <div className="rounded-lg bg-rose-50 py-2 ring-1 ring-rose-100">
                        <div className="font-mono text-sm font-bold text-rose-600">
                          {replay.errors}
                        </div>
                        <div className="text-[10px] text-rose-600">Errors</div>
                      </div>
                    </div>
                  </div>
                )}
              </>
            )}

            <div className="space-y-1.5 pt-1">
              <button
                onClick={() => {
                  setInspectorOpen(false);
                  openDrawer("audit");
                }}
                className="flex w-full items-center justify-between rounded-lg border border-slate-200 bg-white px-3 py-2 font-medium text-[#001b4e] shadow-sm hover:border-orange-300"
              >
                <span>Verify Audit Chain</span>
                <ChevronIcon className="h-3.5 w-3.5 text-slate-400" />
              </button>
              <button
                onClick={() => {
                  setInspectorOpen(false);
                  openDrawer("policy");
                }}
                className="flex w-full items-center justify-between rounded-lg border border-slate-200 bg-white px-3 py-2 font-medium text-[#001b4e] shadow-sm hover:border-orange-300"
              >
                <span>Edit Policy YAML</span>
                <ChevronIcon className="h-3.5 w-3.5 text-slate-400" />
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
