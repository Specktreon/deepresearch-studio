"use client";

import { AlertTriangle, CheckCircle2, ChevronRight, ShieldCheck } from "lucide-react";
import { useState } from "react";

import { EmptyState, StrengthBadge } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { humanize } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { Claim } from "@/types";

export function EvidenceList({
  claims,
  onCite,
  rules,
}: {
  claims: Claim[];
  onCite: (key: string) => void;
  rules?: Record<string, string>;
}) {
  const [filter, setFilter] = useState("all");
  if (!claims.length) {
    return (
      <EmptyState icon={ShieldCheck} title="No verified claims yet"
        description="Claims are recorded after sources are analyzed and cross-checked." />
    );
  }
  const counts = claims.reduce<Record<string, number>>((acc, c) => {
    acc[c.evidence_strength] = (acc[c.evidence_strength] || 0) + 1;
    return acc;
  }, {});
  const shown = filter === "all" ? claims : claims.filter((c) => c.evidence_strength === filter);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1">
        {["all", "strong", "moderate", "limited", "contested"].map((f) => (
          <button key={f} onClick={() => setFilter(f)}
            className={cn("rounded-md px-2.5 py-1 text-xs capitalize transition-colors",
              filter === f ? "bg-accent text-foreground" : "text-muted-foreground hover:text-foreground")}>
            {f} <span className="opacity-60">{f === "all" ? claims.length : counts[f] || 0}</span>
          </button>
        ))}
      </div>
      {rules && (
        <p className="text-xs text-muted-foreground">
          Labels are assigned by transparent rules, not statistical scores: {Object.entries(rules).map(([k, v]) => `${k} — ${v}`).join(" ")}
        </p>
      )}
      <div className="space-y-2">
        {shown.map((c) => <ClaimCard key={c.id} claim={c} onCite={onCite} />)}
      </div>
    </div>
  );
}

export function ClaimCard({ claim: c, onCite }: { claim: Claim; onCite: (key: string) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-xl border border-border bg-card">
      <button onClick={() => setOpen((o) => !o)} className="flex w-full items-start gap-3 px-4 py-3 text-left">
        <ChevronRight className={cn("mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform", open && "rotate-90")} />
        <div className="min-w-0 flex-1">
          <div className="text-sm leading-relaxed">{c.text}</div>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            <StrengthBadge strength={c.evidence_strength} />
            <Badge variant="outline" className="capitalize">{c.confidence} confidence</Badge>
            <Badge variant="outline">{humanize(c.claim_nature)}</Badge>
            {c.subquestion_key && <span className="text-[11px] text-muted-foreground">{c.subquestion_key}</span>}
            <span className="text-[11px] text-muted-foreground">· {c.independent_sources} independent source{c.independent_sources === 1 ? "" : "s"}</span>
          </div>
        </div>
        <span className="font-mono text-[11px] text-muted-foreground">{c.claim_key}</span>
      </button>
      {open && (
        <div className="space-y-3 border-t border-border px-4 py-3 pl-11">
          {c.contradictions && (
            <div className="flex gap-2 rounded-md bg-destructive/10 px-3 py-2 text-xs">
              <AlertTriangle className="size-3.5 shrink-0 text-destructive" /> {c.contradictions}
            </div>
          )}
          {c.notes && <div className="text-xs text-muted-foreground">{c.notes}</div>}
          {c.evidence.map((e, i) => (
            <div key={i} className="text-sm">
              <div className="flex items-center gap-2 text-xs">
                <button onClick={() => onCite(e.citation_key)} className="citation font-mono text-primary hover:underline">
                  [{e.citation_key}]
                </button>
                <span className={e.stance === "contradicts" ? "text-destructive" : "text-success"}>{e.stance}</span>
                {e.excerpt_verified && <span className="flex items-center gap-1 text-muted-foreground"><CheckCircle2 className="size-3" /> verbatim</span>}
              </div>
              {e.excerpt && <blockquote className="mt-1 border-l-2 border-border pl-3 text-foreground/75">“{e.excerpt}”</blockquote>}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
