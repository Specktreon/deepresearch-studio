"use client";

import { History, MoreHorizontal, Pencil, Plus, Search, Trash2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { EmptyState, ErrorNotice, PageContainer, PageHeader, StatusBadge } from "@/components/common";
import { DeleteDialog, RenameDialog } from "@/components/project-dialogs";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useAsync } from "@/hooks/use-async";
import { api } from "@/lib/api";
import { MODE_LABEL, timeAgo } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { ProjectSummary } from "@/types";

const FILTERS = ["all", "completed", "running", "failed", "cancelled", "interrupted", "draft"];

export default function HistoryPage() {
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [status, setStatus] = useState("all");
  useEffect(() => {
    const t = setTimeout(() => setDebounced(q.trim()), 250);
    return () => clearTimeout(t);
  }, [q]);
  const { data, error, loading, reload } = useAsync(
    () => api.listResearch({ q: debounced || undefined, status: status === "all" ? undefined : status, limit: 500 }),
    [debounced, status],
  );
  const [renaming, setRenaming] = useState<ProjectSummary | null>(null);
  const [deleting, setDeleting] = useState<ProjectSummary | null>(null);

  return (
    <PageContainer>
      <PageHeader
        title="Research History"
        description="Every research project is saved. Search titles, questions and report contents."
        actions={<Button asChild><Link href="/research/new"><Plus /> New Research</Link></Button>}
      />
      <div className="mt-6 flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="relative flex-1">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search previous research…" className="pl-9" />
        </div>
        <div className="flex flex-wrap gap-1">
          {FILTERS.map((f) => (
            <button key={f} onClick={() => setStatus(f)}
              className={cn("rounded-md px-2.5 py-1 text-xs capitalize transition-colors",
                status === f ? "bg-accent text-foreground" : "text-muted-foreground hover:text-foreground")}>
              {f}
            </button>
          ))}
        </div>
      </div>

      <div className="mt-4">
        {error ? (
          <ErrorNotice error={error} onRetry={() => reload()} />
        ) : loading && !data ? (
          <div className="space-y-2">{Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-16 rounded-lg" />)}</div>
        ) : !data?.length ? (
          <EmptyState icon={History} title={debounced || status !== "all" ? "No matching research" : "No research yet"}
            description={debounced || status !== "all" ? "Try a different search or filter." : "Projects you start will be listed here."}
            action={!debounced && status === "all" ? <Button asChild size="sm"><Link href="/research/new"><Plus /> New Research</Link></Button> : undefined} />
        ) : (
          <div className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card">
            {data.map((p) => (
              <div key={p.id} className="group flex items-center gap-3 px-4 py-3 transition-colors hover:bg-accent/30">
                <Link href={`/research/${p.id}`} className="min-w-0 flex-1">
                  <div className="truncate text-sm font-medium">{p.title}</div>
                  <div className="mt-0.5 truncate text-xs text-muted-foreground">{p.question}</div>
                  <div className="mt-1 text-[11px] text-muted-foreground/80">
                    {MODE_LABEL[p.mode]} · {p.source_count} sources · {p.has_report ? "report ready · " : ""}updated {timeAgo(p.updated_at)}
                  </div>
                </Link>
                <StatusBadge status={p.status} />
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button variant="ghost" size="icon" className="size-8" aria-label="Project actions"><MoreHorizontal /></Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    <DropdownMenuItem onSelect={() => setRenaming(p)}><Pencil /> Rename</DropdownMenuItem>
                    <DropdownMenuItem variant="destructive" disabled={p.status === "running" || p.status === "queued"}
                      onSelect={() => setDeleting(p)}><Trash2 /> Delete</DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
            ))}
          </div>
        )}
      </div>

      {renaming && (
        <RenameDialog projectId={renaming.id} currentTitle={renaming.title} open onOpenChange={(o) => !o && setRenaming(null)}
          onRenamed={() => reload(true)} />
      )}
      {deleting && (
        <DeleteDialog projectId={deleting.id} title={deleting.title} open onOpenChange={(o) => !o && setDeleting(null)}
          onDeleted={() => reload(true)} />
      )}
    </PageContainer>
  );
}
