"use client";

import { ArrowRight, CheckCircle2, FileText, FlaskConical, Library, Plus, Quote, Sparkles } from "lucide-react";
import Link from "next/link";
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { EmptyState, ErrorNotice, PageContainer, PageHeader, StatCard, StatusBadge } from "@/components/common";
import { IntegrationBanner } from "@/components/integration-banner";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useAsync } from "@/hooks/use-async";
import { api } from "@/lib/api";
import { MODE_LABEL, STAGE_LABEL, timeAgo } from "@/lib/format";

export default function DashboardPage() {
  const stats = useAsync(() => api.dashboard());
  const projects = useAsync(() => api.listResearch({ limit: 12 }));

  const list = projects.data || [];
  const active = list.filter((p) => p.status === "running" || p.status === "queued");
  const reports = list.filter((p) => p.has_report).slice(0, 5);
  const chart = list
    .filter((p) => p.source_count > 0)
    .slice(0, 8)
    .reverse()
    .map((p) => ({ name: p.title.length > 18 ? `${p.title.slice(0, 18)}…` : p.title, sources: p.source_count }));

  return (
    <PageContainer>
      <PageHeader
        title="Welcome back"
        description="Ask a question. DeepResearch plans, searches, reads, verifies and writes a cited report."
        actions={
          <Button asChild>
            <Link href="/research/new">
              <Plus /> New Research
            </Link>
          </Button>
        }
      />

      <div className="mt-6">
        <IntegrationBanner />
      </div>

      {stats.error && (
        <div className="mt-6">
          <ErrorNotice error={stats.error} onRetry={() => stats.reload()} />
        </div>
      )}

      <div className="mt-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {stats.loading && !stats.data ? (
          Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-[92px] rounded-xl" />)
        ) : (
          <>
            <StatCard label="Research projects" value={stats.data?.total_projects ?? 0} icon={FlaskConical}
              hint={`${stats.data?.running_projects ?? 0} running`} />
            <StatCard label="Completed" value={stats.data?.completed_projects ?? 0} icon={CheckCircle2}
              hint={`${stats.data?.failed_projects ?? 0} failed`} />
            <StatCard label="Sources analyzed" value={stats.data?.sources_analyzed ?? 0} icon={Library}
              hint={`${stats.data?.library_sources ?? 0} in library`} />
            <StatCard label="Verified claims" value={stats.data?.claims_recorded ?? 0} icon={Quote}
              hint="Across all projects" />
          </>
        )}
      </div>

      {active.length > 0 && (
        <section className="mt-8">
          <h2 className="mb-3 text-sm font-medium text-muted-foreground">In progress</h2>
          <div className="grid gap-3 md:grid-cols-2">
            {active.map((p) => (
              <Link key={p.id} href={`/research/${p.id}`}
                className="group rounded-xl border border-primary/30 bg-primary/5 p-4 transition-colors hover:bg-primary/10">
                <div className="flex items-center justify-between gap-2">
                  <StatusBadge status={p.status} />
                  <span className="text-xs text-muted-foreground">{STAGE_LABEL[p.stage || "queued"] || p.stage}</span>
                </div>
                <div className="mt-2 line-clamp-2 text-sm font-medium">{p.title}</div>
                <div className="mt-2 text-xs text-muted-foreground">
                  {p.source_count} sources discovered · started {timeAgo(p.created_at)}
                </div>
              </Link>
            ))}
          </div>
        </section>
      )}

      <div className="mt-8 grid gap-6 lg:grid-cols-5">
        <section className="lg:col-span-3">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-medium text-muted-foreground">Recent research</h2>
            <Link href="/history" className="flex items-center gap-1 text-xs text-primary hover:underline">
              View all <ArrowRight className="size-3" />
            </Link>
          </div>
          {projects.loading && !projects.data ? (
            <div className="space-y-2">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-16 rounded-lg" />)}</div>
          ) : projects.error ? (
            <ErrorNotice error={projects.error} onRetry={() => projects.reload()} />
          ) : list.length === 0 ? (
            <EmptyState
              icon={Sparkles}
              title="No research yet"
              description="Start your first research project. Try a question that needs several sources to answer well."
              action={<Button asChild size="sm"><Link href="/research/new"><Plus /> Start researching</Link></Button>}
            />
          ) : (
            <div className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card">
              {list.slice(0, 6).map((p) => (
                <Link key={p.id} href={`/research/${p.id}`} className="flex items-center gap-3 px-4 py-3 transition-colors hover:bg-accent/40">
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm font-medium">{p.title}</div>
                    <div className="mt-0.5 text-xs text-muted-foreground">
                      {MODE_LABEL[p.mode]} · {p.source_count} sources · {timeAgo(p.updated_at)}
                    </div>
                  </div>
                  <StatusBadge status={p.status} />
                </Link>
              ))}
            </div>
          )}
        </section>

        <section className="space-y-6 lg:col-span-2">
          <div>
            <h2 className="mb-3 text-sm font-medium text-muted-foreground">Recent reports</h2>
            {reports.length === 0 ? (
              <div className="rounded-xl border border-dashed border-border px-4 py-6 text-center text-sm text-muted-foreground">
                Completed reports will appear here.
              </div>
            ) : (
              <div className="space-y-2">
                {reports.map((p) => (
                  <Link key={p.id} href={`/research/${p.id}?tab=report`}
                    className="flex items-start gap-3 rounded-lg border border-border bg-card px-3 py-2.5 transition-colors hover:bg-accent/40">
                    <FileText className="mt-0.5 size-4 shrink-0 text-primary" />
                    <div className="min-w-0">
                      <div className="line-clamp-2 text-sm">{p.title}</div>
                      <div className="mt-0.5 text-xs text-muted-foreground">{timeAgo(p.completed_at || p.updated_at)}</div>
                    </div>
                  </Link>
                ))}
              </div>
            )}
          </div>
          {chart.length > 1 && (
            <div>
              <h2 className="mb-3 text-sm font-medium text-muted-foreground">Sources per project</h2>
              <div className="h-44 rounded-xl border border-border bg-card p-3">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chart} margin={{ top: 4, right: 4, bottom: 0, left: -24 }}>
                    <XAxis dataKey="name" hide />
                    <YAxis tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} axisLine={false} tickLine={false} allowDecimals={false} />
                    <Tooltip
                      cursor={{ fill: "oklch(1 0 0 / 4%)" }}
                      contentStyle={{ background: "var(--popover)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12 }}
                      labelStyle={{ color: "var(--foreground)" }}
                    />
                    <Bar dataKey="sources" fill="var(--chart-1)" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}
        </section>
      </div>
    </PageContainer>
  );
}
