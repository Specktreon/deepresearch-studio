"use client";

import { Library, Search } from "lucide-react";
import { useEffect, useState } from "react";

import { EmptyState, ErrorNotice, PageContainer, PageHeader } from "@/components/common";
import { SourceSheet } from "@/components/research/source-sheet";
import { SourcesList } from "@/components/research/sources-list";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useAsync } from "@/hooks/use-async";
import { api } from "@/lib/api";
import { CATEGORY_LABEL } from "@/lib/format";
import { cn } from "@/lib/utils";

export default function LibraryPage() {
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [category, setCategory] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(q.trim()), 250);
    return () => clearTimeout(t);
  }, [q]);
  const { data, error, loading, reload } = useAsync(
    () => api.library({ q: debounced || undefined, category: category || undefined }),
    [debounced, category],
  );

  return (
    <PageContainer>
      <PageHeader
        title="Knowledge Library"
        description="Every source retrieved across your research, stored once and reused when the same URL appears again."
      />
      <div className="mt-6 flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="relative flex-1">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search titles, domains and URLs…" className="pl-9" />
        </div>
        <div className="flex flex-wrap gap-1">
          {["", "web", "academic", "github", "docs"].map((c) => (
            <button key={c || "all"} onClick={() => setCategory(c)}
              className={cn("rounded-md px-2.5 py-1 text-xs transition-colors",
                category === c ? "bg-accent text-foreground" : "text-muted-foreground hover:text-foreground")}>
              {c ? CATEGORY_LABEL[c] : "All"}
            </button>
          ))}
        </div>
      </div>
      <div className="mt-4">
        {error ? (
          <ErrorNotice error={error} onRetry={() => reload()} />
        ) : loading && !data ? (
          <div className="space-y-2">{Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-14 rounded-lg" />)}</div>
        ) : !data?.length ? (
          <EmptyState icon={Library} title={debounced || category ? "No matching sources" : "Your library is empty"}
            description={debounced || category ? "Try a different search." : "Sources are added automatically as research runs retrieve and analyze them."} />
        ) : (
          <>
            <div className="mb-2 text-xs text-muted-foreground">{data.length} source{data.length === 1 ? "" : "s"}</div>
            <SourcesList sources={data} onSelect={(s) => setOpen(s.id)} showProjectFields={false} showFilters={false} />
          </>
        )}
      </div>
      <SourceSheet sourceId={open} onClose={() => setOpen(null)} />
    </PageContainer>
  );
}
