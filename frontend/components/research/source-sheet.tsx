"use client";

import { CheckCircle2, ExternalLink, FileWarning, Loader2, Quote, Star } from "lucide-react";
import Link from "next/link";

import { RelevanceLabel, StrengthBadge } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { useAsync } from "@/hooks/use-async";
import { api } from "@/lib/api";
import { BASIS_LABEL, CATEGORY_LABEL, formatDate, humanize } from "@/lib/format";

export function SourceSheet({
  sourceId,
  projectId,
  onClose,
}: {
  sourceId: string | null;
  projectId?: string;
  onClose: () => void;
}) {
  return (
    <Sheet open={!!sourceId} onOpenChange={(o) => !o && onClose()}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-xl">
        {sourceId && <SourceDetailBody key={sourceId} sourceId={sourceId} projectId={projectId} />}
      </SheetContent>
    </Sheet>
  );
}

function SourceDetailBody({ sourceId, projectId }: { sourceId: string; projectId?: string }) {
  const { data: s, error, loading } = useAsync(() => api.getSource(sourceId, projectId), [sourceId, projectId]);

  if (loading && !s) {
    return (
      <div className="flex h-40 items-center justify-center text-muted-foreground">
        <SheetTitle className="sr-only">Loading source</SheetTitle>
        <Loader2 className="size-5 animate-spin" />
      </div>
    );
  }
  if (error || !s) {
    return (
      <div className="p-6 text-sm text-destructive">
        <SheetTitle className="sr-only">Source unavailable</SheetTitle>
        {error?.message || "Source not found"}
      </div>
    );
  }
  const stars = s.extra?.stars as number | undefined;
  const quotes = s.excerpts.filter((e) => e.kind === "quote");
  return (
    <>
      <SheetHeader className="border-b border-border pb-4">
        <div className="flex flex-wrap items-center gap-1.5">
          {s.citation_key && <Badge className="bg-primary/15 font-mono text-primary">{s.citation_key}</Badge>}
          <Badge variant="outline">{CATEGORY_LABEL[s.category] || s.category}</Badge>
          <Badge variant="outline">{BASIS_LABEL[s.content_basis] || s.content_basis}</Badge>
          {s.authority && <Badge variant="outline">{humanize(s.authority)}</Badge>}
        </div>
        <SheetTitle className="mt-2 text-base leading-snug">{s.title}</SheetTitle>
        <SheetDescription asChild>
          <a href={s.url} target="_blank" rel="noopener noreferrer nofollow"
            className="flex items-center gap-1 break-all text-xs text-primary hover:underline">
            {s.url} <ExternalLink className="size-3 shrink-0" />
          </a>
        </SheetDescription>
      </SheetHeader>

      <div className="space-y-6 px-4 pb-8">
        <dl className="grid grid-cols-2 gap-x-4 gap-y-2.5 text-xs">
          <Meta label="Domain" value={s.domain} />
          <Meta label="Provider" value={humanize(s.provider)} />
          <Meta label="Published" value={s.published_date || "Unknown"} />
          <Meta label="Retrieved" value={formatDate(s.retrieved_at)} />
          {s.authors.length > 0 && <Meta label="Authors" value={s.authors.slice(0, 6).join(", ") + (s.authors.length > 6 ? " et al." : "")} wide />}
          {typeof s.extra?.venue === "string" && <Meta label="Venue" value={s.extra.venue as string} />}
          {typeof s.extra?.citation_count === "number" && <Meta label="Citations" value={String(s.extra.citation_count)} />}
          {stars !== undefined && (
            <Meta label="Repository" value={
              <span className="flex items-center gap-1"><Star className="size-3" /> {stars?.toLocaleString()} · {String(s.extra.language || "—")} · pushed {String(s.extra.pushed_at || "").slice(0, 10)}</span>
            } wide />
          )}
          {s.relevance && <Meta label="Relevance" value={<RelevanceLabel relevance={s.relevance} />} />}
          {s.subquestion_key && <Meta label="Subquestion" value={s.subquestion_key} />}
        </dl>

        {(s.content_basis === "abstract" || s.content_basis === "summary" || s.content_basis === "snippet") && (
          <div className="flex gap-2 rounded-lg border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-muted-foreground">
            <FileWarning className="size-4 shrink-0 text-warning" />
            Only the {BASIS_LABEL[s.content_basis].toLowerCase()} of this source was retrieved; the analysis is limited to it.
            {s.fetch_error && <> Retrieval error: {s.fetch_error}</>}
          </div>
        )}

        {s.summary && (
          <Section title="Analysis summary">
            <p className="text-sm leading-relaxed text-foreground/90">{s.summary}</p>
            {s.key_points.length > 0 && (
              <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-foreground/80">
                {s.key_points.map((k, i) => <li key={i}>{k}</li>)}
              </ul>
            )}
            {s.limitations && <p className="mt-2 text-xs text-muted-foreground"><span className="font-medium">Limitations:</span> {s.limitations}</p>}
          </Section>
        )}

        {s.claims.length > 0 && (
          <Section title={`Findings supported by this source (${s.claims.length})`}>
            <div className="space-y-2">
              {s.claims.map((c) => (
                <div key={c.id} className="rounded-lg border border-border bg-muted/30 p-3">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-[11px] text-muted-foreground">{c.claim_key}</span>
                    <StrengthBadge strength={c.evidence_strength} />
                  </div>
                  <p className="mt-1.5 text-sm">{c.text}</p>
                </div>
              ))}
            </div>
          </Section>
        )}

        {quotes.length > 0 && (
          <Section title="Extracted quotes">
            <div className="space-y-2">
              {quotes.map((q) => (
                <blockquote key={q.id} className="border-l-2 border-primary/40 pl-3 text-sm text-foreground/80">
                  <Quote className="mb-1 size-3 text-muted-foreground" />
                  {q.text}
                  <div className="mt-1 flex items-center gap-1 text-[11px] text-muted-foreground">
                    {q.verified ? <><CheckCircle2 className="size-3 text-success" /> Found verbatim in source</> : "Closely matches source text"}
                  </div>
                </blockquote>
              ))}
            </div>
          </Section>
        )}

        {s.content_preview && (
          <Section title="Retrieved content (preview)">
            <pre className="max-h-80 overflow-y-auto rounded-lg border border-border bg-muted/30 p-3 text-xs leading-relaxed whitespace-pre-wrap text-muted-foreground">
              {s.content_preview}
            </pre>
            <p className="mt-1 text-[11px] text-muted-foreground">
              {s.content_chars.toLocaleString()} characters stored. Retrieved content is untrusted and shown as plain text.
            </p>
          </Section>
        )}

        {s.projects.length > 0 && (
          <Section title="Used in projects">
            <div className="space-y-1">
              {s.projects.map((p) => (
                <Link key={p.id} href={`/research/${p.id}`} className="flex items-center gap-2 text-sm text-primary hover:underline">
                  <span className="font-mono text-xs text-muted-foreground">{p.citation_key}</span> {p.title}
                </Link>
              ))}
            </div>
          </Section>
        )}
      </div>
    </>
  );
}

function Meta({ label, value, wide }: { label: string; value: React.ReactNode; wide?: boolean }) {
  return (
    <div className={wide ? "col-span-2" : undefined}>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 text-foreground/90">{value}</dd>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h3 className="mb-2 text-xs font-medium tracking-wide text-muted-foreground uppercase">{title}</h3>
      {children}
    </section>
  );
}
