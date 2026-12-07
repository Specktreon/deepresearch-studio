"use client";

import { Code2, FileCode2, Globe, GraduationCap, Library, Search } from "lucide-react";
import { useMemo, useState } from "react";

import { EmptyState, RelevanceLabel } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { BASIS_LABEL } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { Source } from "@/types";

export const CATEGORY_ICON = { web: Globe, academic: GraduationCap, github: Code2, docs: FileCode2 } as const;

const STATUS_TEXT: Record<string, string> = {
  discovered: "Discovered",
  fetched: "Retrieved",
  analyzed: "Analyzed",
  failed: "Retrieval failed",
  analysis_failed: "Analysis failed",
};

export function SourcesList({
  sources,
  onSelect,
  showProjectFields = true,
  showFilters = true,
}: {
  sources: Source[];
  onSelect: (s: Source) => void;
  showProjectFields?: boolean;
  /** Hide the built-in filter bar when the parent page already filters (e.g. the Knowledge Library). */
  showFilters?: boolean;
}) {
  const [q, setQ] = useState("");
  const [cat, setCat] = useState<string>("all");
  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return sources.filter(
      (s) =>
        (cat === "all" || s.category === cat) &&
        (!needle || `${s.title} ${s.domain} ${s.url} ${s.citation_key}`.toLowerCase().includes(needle)),
    );
  }, [sources, q, cat]);

  if (!sources.length) {
    return <EmptyState icon={Library} title="No sources yet" description="Sources appear here as they are discovered and analyzed." />;
  }
  const cats = Array.from(new Set(sources.map((s) => s.category)));

  return (
    <div className="space-y-3">
      {showFilters && <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-48 flex-1">
          <Search className="absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter sources" className="h-8 pl-8 text-sm" />
        </div>
        <div className="flex gap-1">
          {["all", ...cats].map((c) => (
            <button key={c} onClick={() => setCat(c)}
              className={cn("rounded-md px-2.5 py-1 text-xs capitalize transition-colors",
                cat === c ? "bg-accent text-foreground" : "text-muted-foreground hover:text-foreground")}>
              {c} {c !== "all" && <span className="opacity-60">{sources.filter((s) => s.category === c).length}</span>}
            </button>
          ))}
        </div>
      </div>}
      <div className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card">
        {filtered.map((s) => {
          const Icon = CATEGORY_ICON[s.category] || Globe;
          return (
            <button key={s.project_source_id || s.id} onClick={() => onSelect(s)}
              className="flex w-full items-start gap-3 px-4 py-3 text-left transition-colors hover:bg-accent/40">
              {showProjectFields && s.citation_key ? (
                <span className="mt-0.5 w-9 shrink-0 font-mono text-xs text-primary">{s.citation_key}</span>
              ) : (
                <Icon className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
              )}
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium">{s.title}</div>
                <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
                  <span className="flex items-center gap-1"><Icon className="size-3" />{s.domain}</span>
                  <span>·</span>
                  <span>{BASIS_LABEL[s.content_basis] || s.content_basis}</span>
                  {s.published_date && <><span>·</span><span>{s.published_date.slice(0, 10)}</span></>}
                  {showProjectFields && s.subquestion_key && <><span>·</span><span>{s.subquestion_key}</span></>}
                  {s.reused_from_library && <Badge variant="outline" className="h-4 px-1.5 text-[10px]">from library</Badge>}
                  {!showProjectFields && typeof s.extra?.project_count === "number" && (
                    <><span>·</span><span>used in {String(s.extra.project_count)} project{s.extra.project_count === 1 ? "" : "s"}</span></>
                  )}
                </div>
              </div>
              {showProjectFields && (
                <div className="flex shrink-0 flex-col items-end gap-1">
                  <RelevanceLabel relevance={s.relevance} />
                  <span className={cn("text-[11px]", s.status === "failed" || s.status === "analysis_failed" ? "text-destructive" : "text-muted-foreground")}>
                    {STATUS_TEXT[s.status || ""] || s.status}
                  </span>
                </div>
              )}
            </button>
          );
        })}
        {!filtered.length && <div className="px-4 py-6 text-center text-sm text-muted-foreground">No sources match.</div>}
      </div>
    </div>
  );
}
