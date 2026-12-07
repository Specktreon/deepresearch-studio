"use client";

import {
  AlertTriangle,
  ArrowLeft,
  FileText,
  ListChecks,
  Loader2,
  MoreHorizontal,
  Pencil,
  Play,
  RotateCcw,
  ShieldCheck,
  Square,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { ErrorNotice, PageContainer, StatusBadge } from "@/components/common";
import { DeleteDialog, RenameDialog } from "@/components/project-dialogs";
import { EvidenceList } from "@/components/research/evidence-list";
import { LiveProgress } from "@/components/research/live-progress";
import { ReportViewer } from "@/components/research/report-viewer";
import { SourceSheet } from "@/components/research/source-sheet";
import { SourcesList } from "@/components/research/sources-list";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAsync } from "@/hooks/use-async";
import { useResearchEvents } from "@/hooks/use-research-events";
import { api } from "@/lib/api";
import { CATEGORY_LABEL, MODE_LABEL, timeAgo } from "@/lib/format";
import type { ProjectDetail, ResearchEvent, Source } from "@/types";

export default function ResearchPage() {
  return (
    <Suspense fallback={<PageContainer><Skeleton className="h-40 rounded-xl" /></PageContainer>}>
      <Workspace />
    </Suspense>
  );
}

const RESUMABLE = new Set(["failed", "cancelled", "interrupted"]);

function Workspace() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const search = useSearchParams();
  const project = useAsync(() => api.getResearch(id), [id]);
  const p = project.data;
  const active = p?.status === "running" || p?.status === "queued";
  const completed = p?.status === "completed";

  const report = useAsync(() => (completed ? api.getReport(id) : Promise.resolve(null)), [id, completed]);
  const sources = useAsync(() => api.getSources(id), [id]);
  const claims = useAsync(() => api.getClaims(id), [id]);
  const reloadProject = project.reload;
  const reloadSources = sources.reload;
  const reloadClaims = claims.reload;

  const [tab, setTab] = useState<string | null>(search.get("tab"));
  const [openSource, setOpenSource] = useState<string | null>(null);
  const [renameOpen, setRenameOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  // Debounced refresh triggered by live events.
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const refresh = useCallback(() => {
    if (timer.current) return;
    timer.current = setTimeout(() => {
      timer.current = null;
      void reloadProject(true);
      void reloadSources(true);
    }, 600);
  }, [reloadProject, reloadSources]);

  const onEvent = useCallback(
    (e: ResearchEvent) => {
      if (e.type === "completed") {
        toast.success("Research completed — your report is ready");
        void reloadProject(true);
        void reloadSources(true);
        void reloadClaims(true);
        setTab("report");
      } else if (e.type === "failed") {
        toast.error(e.message);
        void reloadProject(true);
      } else if (e.type === "cancelled") {
        toast.warning("Research cancelled");
        void reloadProject(true);
      } else if (e.level === "error") {
        toast.error(e.message);
      } else if (e.type === "verification_completed") {
        void reloadClaims(true);
      }
      if (e.type !== "search_started") refresh();
    },
    [reloadProject, reloadSources, reloadClaims, refresh],
  );

  const { events, state } = useResearchEvents(id, { live: !!active, onEvent });

  // Fallback polling while active (in case the event stream is interrupted).
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => void reloadProject(true), 5000);
    return () => clearInterval(t);
  }, [active, reloadProject]);

  const currentTab = tab || (completed ? "report" : "progress");

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    try {
      await fn();
      toast.success(ok);
      await project.reload(true);
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const selectSource = (s: Source) => setOpenSource(s.id);
  const openByKey = (key: string) => {
    const s = (sources.data || report.data?.sources || []).find((x) => x.citation_key === key);
    if (s) setOpenSource(s.id);
  };

  if (project.error && !p) {
    return (
      <PageContainer>
        <ErrorNotice error={project.error} onRetry={() => project.reload()} />
        <Button asChild variant="ghost" className="mt-4"><Link href="/history"><ArrowLeft /> Back to history</Link></Button>
      </PageContainer>
    );
  }
  if (!p) {
    return (
      <PageContainer>
        <Skeleton className="h-8 w-2/3" />
        <Skeleton className="mt-3 h-4 w-1/3" />
        <Skeleton className="mt-8 h-96 rounded-xl" />
      </PageContainer>
    );
  }

  return (
    <PageContainer className="max-w-7xl">
      <Link href="/history" className="no-print mb-4 inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-3" /> Research history
      </Link>
      <div className="no-print flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge status={p.status} />
            <Badge variant="outline">{MODE_LABEL[p.mode]}</Badge>
            {p.source_types.map((t) => <Badge key={t} variant="outline" className="text-muted-foreground">{CATEGORY_LABEL[t]}</Badge>)}
            <span className="text-xs text-muted-foreground">Created {timeAgo(p.created_at)}</span>
          </div>
          <h1 className="mt-2 text-xl font-semibold tracking-tight sm:text-2xl">{p.title}</h1>
          <p className="mt-1.5 max-w-3xl text-sm text-muted-foreground">{p.question}</p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {active && (
            <Button variant="outline" disabled={busy} onClick={() => act(() => api.cancelResearch(id), "Stopping research…")}>
              {busy ? <Loader2 className="animate-spin" /> : <Square />} Stop research
            </Button>
          )}
          {p.status === "draft" && (
            <Button disabled={busy} onClick={() => act(() => api.startResearch(id), "Research started")}>
              <Play /> Start research
            </Button>
          )}
          {RESUMABLE.has(p.status) && (
            <Button disabled={busy} onClick={() => act(() => api.startResearch(id), "Resuming research")}>
              <RotateCcw /> Resume
            </Button>
          )}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon" aria-label="More actions"><MoreHorizontal /></Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onSelect={() => setRenameOpen(true)}><Pencil /> Rename</DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem variant="destructive" disabled={active} onSelect={() => setDeleteOpen(true)}>
                <Trash2 /> Delete
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>

      {p.error && p.status !== "completed" && (
        <div className="no-print mt-4 flex items-start gap-3 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-destructive" />
          <div className="flex-1">
            <div className="font-medium">{p.status === "cancelled" ? "Research stopped" : p.status === "interrupted" ? "Research interrupted" : "Research failed"}</div>
            <div className="text-muted-foreground">{p.error}</div>
            {RESUMABLE.has(p.status) && <div className="mt-1 text-xs text-muted-foreground">Resume continues from the last completed step; finished work is not repeated.</div>}
          </div>
        </div>
      )}
      {p.warnings.length > 0 && (
        <div className="no-print mt-3 space-y-1 rounded-lg border border-warning/25 bg-warning/5 px-4 py-2.5 text-xs text-muted-foreground">
          {p.warnings.map((w, i) => (
            <div key={i} className="flex items-start gap-2"><AlertTriangle className="mt-0.5 size-3 shrink-0 text-warning" /> {w}</div>
          ))}
        </div>
      )}

      <Tabs value={currentTab} onValueChange={setTab} className="mt-6">
        <TabsList className="no-print">
          <TabsTrigger value="progress"><ListChecks /> Progress</TabsTrigger>
          <TabsTrigger value="report" disabled={!completed}><FileText /> Report</TabsTrigger>
          <TabsTrigger value="sources">Sources <span className="opacity-60">{sources.data?.length ?? p.source_count}</span></TabsTrigger>
          <TabsTrigger value="evidence"><ShieldCheck /> Evidence <span className="opacity-60">{claims.data?.length ?? 0}</span></TabsTrigger>
          <TabsTrigger value="plan">Plan</TabsTrigger>
        </TabsList>

        <TabsContent value="progress" className="mt-4">
          <LiveProgress project={p} events={events} connection={state} />
        </TabsContent>

        <TabsContent value="report" className="mt-4">
          {report.data ? (
            <ReportViewer report={report.data} onOpenSource={selectSource} />
          ) : report.error ? (
            <ErrorNotice error={report.error} onRetry={() => report.reload()} />
          ) : (
            <Skeleton className="h-96 rounded-xl" />
          )}
        </TabsContent>

        <TabsContent value="sources" className="mt-4">
          <SourcesList sources={sources.data || []} onSelect={selectSource} />
        </TabsContent>

        <TabsContent value="evidence" className="mt-4">
          <EvidenceList claims={claims.data || []} onCite={openByKey} />
        </TabsContent>

        <TabsContent value="plan" className="mt-4">
          <PlanView project={p} />
        </TabsContent>
      </Tabs>

      <SourceSheet sourceId={openSource} projectId={id} onClose={() => setOpenSource(null)} />
      <RenameDialog projectId={id} currentTitle={p.title} open={renameOpen} onOpenChange={setRenameOpen}
        onRenamed={() => { void project.reload(true); void report.reload(true); }} />
      <DeleteDialog projectId={id} title={p.title} open={deleteOpen} onOpenChange={setDeleteOpen}
        onDeleted={() => router.push("/history")} />
    </PageContainer>
  );
}

function PlanView({ project: p }: { project: ProjectDetail }) {
  if (!p.plan) {
    return <div className="rounded-xl border border-dashed border-border px-4 py-10 text-center text-sm text-muted-foreground">The research plan will appear once planning completes.</div>;
  }
  const COVER: Record<string, string> = { sufficient: "text-success", partial: "text-warning", insufficient: "text-destructive" };
  return (
    <div className="grid gap-5 lg:grid-cols-3">
      <div className="space-y-4 rounded-xl border border-border bg-card p-5 lg:col-span-1">
        <Field label="Objective" value={p.plan.objective} />
        <Field label="Domain" value={p.plan.domain} />
        <Field label="Strategy" value={p.plan.research_strategy} />
        {p.plan.key_information?.length > 0 && <ListField label="Key information to investigate" items={p.plan.key_information} />}
        {p.plan.authoritative_source_types?.length > 0 && <ListField label="Authoritative source types" items={p.plan.authoritative_source_types} />}
        {p.instructions && <Field label="Your instructions" value={p.instructions} />}
      </div>
      <div className="space-y-2 lg:col-span-2">
        {p.subquestions.map((s) => (
          <div key={s.id} className="rounded-xl border border-border bg-card p-4">
            <div className="flex items-start gap-3">
              <span className="mt-0.5 font-mono text-xs text-primary">{s.key}</span>
              <div className="min-w-0 flex-1">
                <div className="text-sm font-medium">{s.question}</div>
                {s.evidence_needed && <div className="mt-1 text-xs text-muted-foreground">Evidence needed: {s.evidence_needed}</div>}
                <div className="mt-2 flex flex-wrap gap-1">
                  {s.search_queries.map((q) => <Badge key={q} variant="outline" className="font-normal text-muted-foreground">{q}</Badge>)}
                </div>
                {s.coverage_note && <div className="mt-2 text-xs text-muted-foreground">Missing: {s.coverage_note}</div>}
              </div>
              <div className="flex flex-col items-end gap-1 text-xs">
                <span className="capitalize text-muted-foreground">{s.priority} priority</span>
                {s.coverage && <span className={`capitalize ${COVER[s.coverage] || ""}`}>{s.coverage} coverage</span>}
                {s.iterations > 0 && <span className="text-muted-foreground">{s.iterations} extra iteration{s.iterations > 1 ? "s" : ""}</span>}
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{label}</div>
      <div className="mt-1 text-sm leading-relaxed">{value}</div>
    </div>
  );
}

function ListField({ label, items }: { label: string; items: string[] }) {
  return (
    <div>
      <div className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{label}</div>
      <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm">{items.map((i) => <li key={i}>{i}</li>)}</ul>
    </div>
  );
}
