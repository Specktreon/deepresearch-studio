"use client";

import {
  AlertTriangle,
  CheckCircle2,
  Circle,
  CircleSlash,
  Info,
  Loader2,
  Radio,
  Search,
  XCircle,
} from "lucide-react";
import { useEffect, useMemo, useRef } from "react";

import { Badge } from "@/components/ui/badge";
import { compactNumber, formatTime, STAGE_LABEL } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { ProjectDetail, ResearchEvent, Task } from "@/types";

export function LiveProgress({
  project,
  events,
  connection,
}: {
  project: ProjectDetail;
  events: ResearchEvent[];
  connection: string;
}) {
  const active = project.status === "running" || project.status === "queued";
  const p = project.progress;
  const counters = useMemo(() => {
    const c = { searches: 0, discovered: 0, analyzed: 0, warnings: 0, errors: 0 };
    for (const e of events) {
      if (e.type === "search_completed") c.searches++;
      else if (e.type === "source_discovered") c.discovered++;
      else if (e.type === "source_analyzed") c.analyzed++;
      if (e.level === "warning") c.warnings++;
      if (e.level === "error") c.errors++;
    }
    return c;
  }, [events]);
  const currentSq = useMemo(() => {
    const running = project.tasks.find((t) => t.status === "running" && t.subquestion_id);
    const id = running?.subquestion_id;
    return id ? project.subquestions.find((s) => s.id === id) : null;
  }, [project]);
  const recentQueries = useMemo(
    () => events.filter((e) => e.type === "search_started").slice(-4).reverse(),
    [events],
  );
  const stats = project.stats || {};
  const stages = p.stages.filter((s) => s.stage !== "refining" || s.total > 0);

  return (
    <div className="grid gap-5 lg:grid-cols-5">
      <div className="space-y-5 lg:col-span-2">
        <div className="rounded-xl border border-border bg-card p-4">
          <div className="flex items-center justify-between">
            <div className="text-sm font-medium">Workflow</div>
            <div className="text-xs tabular-nums text-muted-foreground">
              {p.completed_tasks} / {p.total_tasks} tasks
            </div>
          </div>
          <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-muted">
            <div className="h-full rounded-full bg-primary transition-all duration-500"
              style={{ width: `${p.total_tasks ? (p.completed_tasks / p.total_tasks) * 100 : 0}%` }} />
          </div>
          <p className="mt-1.5 text-[11px] text-muted-foreground">Progress counts completed workflow tasks; new tasks are added if more research is needed.</p>
          <ol className="mt-4 space-y-2.5">
            {stages.map((s) => (
              <li key={s.stage} className="flex items-center gap-2.5 text-sm">
                <StageIcon status={s.status} />
                <span className={cn(s.status === "pending" && "text-muted-foreground")}>{STAGE_LABEL[s.stage] || s.stage}</span>
                {s.total > 1 && <span className="ml-auto text-xs tabular-nums text-muted-foreground">{s.completed}/{s.total}</span>}
              </li>
            ))}
          </ol>
        </div>

        <div className="grid grid-cols-3 gap-2">
          <Counter label="Searches" value={stats.searches_used ?? counters.searches} max={stats.max_search_calls} />
          <Counter label="Sources" value={project.source_count} max={stats.max_sources} />
          <Counter label="Analyzed" value={counters.analyzed} />
        </div>
        <div className="rounded-xl border border-border bg-card px-4 py-3 text-xs text-muted-foreground">
          <div className="flex justify-between"><span>Tokens used</span><span className="tabular-nums text-foreground">
            {compactNumber((stats.input_tokens || 0) + (stats.output_tokens || 0))} / {compactNumber(stats.token_budget)}</span></div>
          <div className="mt-1 flex justify-between"><span>Elapsed</span><span className="tabular-nums text-foreground">
            {Math.round(stats.elapsed_seconds || 0)}s / {stats.max_runtime_seconds || "—"}s limit</span></div>
        </div>

        {active && (currentSq || recentQueries.length > 0) && (
          <div className="rounded-xl border border-primary/30 bg-primary/5 p-4">
            {currentSq && (
              <>
                <div className="text-xs font-medium text-primary">Current subquestion · {currentSq.key}</div>
                <div className="mt-1 text-sm">{currentSq.question}</div>
              </>
            )}
            {recentQueries.length > 0 && (
              <div className={cn(currentSq && "mt-3")}>
                <div className="text-xs text-muted-foreground">Recent queries</div>
                <ul className="mt-1 space-y-1">
                  {recentQueries.map((e) => (
                    <li key={e.id} className="flex items-start gap-1.5 text-xs text-foreground/80">
                      <Search className="mt-0.5 size-3 shrink-0 text-muted-foreground" />
                      <span className="text-muted-foreground">{String(e.data.provider)}:</span> {String(e.data.query)}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        <TaskList tasks={project.tasks} subquestions={project.subquestions} />
      </div>

      <div className="lg:col-span-3">
        <ActivityFeed events={events} live={active} connection={connection} />
      </div>
    </div>
  );
}

function StageIcon({ status }: { status: string }) {
  if (status === "completed") return <CheckCircle2 className="size-4 text-success" />;
  if (status === "running") return <Loader2 className="size-4 animate-spin text-primary" />;
  if (status === "failed") return <XCircle className="size-4 text-destructive" />;
  if (status === "cancelled") return <CircleSlash className="size-4 text-warning" />;
  return <Circle className="size-4 text-muted-foreground/50" />;
}

function Counter({ label, value, max }: { label: string; value: number; max?: number }) {
  return (
    <div className="rounded-xl border border-border bg-card px-3 py-2.5">
      <div className="text-[11px] text-muted-foreground">{label}</div>
      <div className="mt-0.5 text-lg font-semibold tabular-nums">
        {value}
        {max ? <span className="text-xs font-normal text-muted-foreground"> / {max}</span> : null}
      </div>
    </div>
  );
}

function TaskList({ tasks, subquestions }: { tasks: Task[]; subquestions: ProjectDetail["subquestions"] }) {
  if (!tasks.length) return null;
  const sqKey = Object.fromEntries(subquestions.map((s) => [s.id, s.key]));
  return (
    <div className="rounded-xl border border-border bg-card">
      <div className="border-b border-border px-4 py-2.5 text-sm font-medium">Tasks</div>
      <ul className="max-h-80 divide-y divide-border overflow-y-auto">
        {tasks.map((t) => (
          <li key={t.id} className="flex items-start gap-2.5 px-4 py-2 text-xs">
            <TaskChip status={t.status} />
            <div className="min-w-0 flex-1">
              <div className={cn(t.status === "pending" ? "text-muted-foreground" : "text-foreground/90")}>{t.label}</div>
              {t.error && <div className="mt-0.5 text-destructive">{t.error}</div>}
            </div>
            {t.subquestion_id && <span className="text-muted-foreground">{sqKey[t.subquestion_id]}</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}

const CHIP: Record<string, string> = {
  completed: "text-success",
  running: "text-primary",
  pending: "text-muted-foreground",
  failed: "text-destructive",
  cancelled: "text-warning",
  skipped: "text-muted-foreground",
};

function TaskChip({ status }: { status: string }) {
  return <span className={cn("w-[74px] shrink-0 font-mono text-[10px] tracking-wide uppercase", CHIP[status])}>[{status}]</span>;
}

const LEVEL_ICON = { info: Info, success: CheckCircle2, warning: AlertTriangle, error: XCircle };
const LEVEL_COLOR = { info: "text-muted-foreground", success: "text-success", warning: "text-warning", error: "text-destructive" };
const QUIET_TYPES = new Set(["task_update"]);

function ActivityFeed({ events, live, connection }: { events: ResearchEvent[]; live: boolean; connection: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const shown = events.filter((e) => !QUIET_TYPES.has(e.type) || e.level === "error");
  useEffect(() => {
    const el = ref.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [shown.length]);
  return (
    <div className="flex h-[640px] flex-col rounded-xl border border-border bg-card">
      <div className="flex items-center justify-between border-b border-border px-4 py-2.5">
        <div className="text-sm font-medium">Activity</div>
        {live ? (
          <Badge variant="outline" className={cn("gap-1.5", connection === "open" ? "text-success" : "text-warning")}>
            <Radio className="size-3" /> {connection === "open" ? "Live" : "Reconnecting…"}
          </Badge>
        ) : (
          <span className="text-xs text-muted-foreground">{shown.length} events</span>
        )}
      </div>
      <div ref={ref} className="flex-1 overflow-y-auto px-2 py-2 font-mono text-[12px]"
        onScroll={(e) => {
          const el = e.currentTarget;
          stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
        }}>
        {shown.length === 0 && <div className="px-2 py-6 text-center font-sans text-sm text-muted-foreground">Waiting for activity…</div>}
        {shown.map((e) => {
          const Icon = LEVEL_ICON[e.level] || Info;
          return (
            <div key={e.id} className="flex items-start gap-2 rounded px-2 py-1 hover:bg-accent/30">
              <span className="shrink-0 text-muted-foreground/60 tabular-nums">{formatTime(e.created_at)}</span>
              <Icon className={cn("mt-0.5 size-3.5 shrink-0", LEVEL_COLOR[e.level])} />
              <span className={cn("min-w-0 break-words", e.level === "error" ? "text-destructive" : e.level === "warning" ? "text-warning" : "text-foreground/85")}>
                {e.message}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
