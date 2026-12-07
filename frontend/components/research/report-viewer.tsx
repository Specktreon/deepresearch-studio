"use client";

import {
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  Download,
  FileText,
  Printer,
  Search,
  ShieldCheck,
  X,
} from "lucide-react";
import { Children, isValidElement, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { BASIS_LABEL, formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { Report, Source } from "@/types";

function slugify(text: string) {
  return text.toLowerCase().replace(/[^\w]+/g, "-").replace(/^-|-$/g, "");
}

function textOf(node: ReactNode): string {
  return Children.toArray(node)
    .map((c) => (typeof c === "string" || typeof c === "number" ? String(c) : isValidElement(c) ? textOf((c.props as { children?: ReactNode }).children) : ""))
    .join("");
}

/** Turn [S12] markers into internal links that the renderer shows as clickable citation chips. */
export function linkCitations(md: string) {
  return md.replace(/\[(S\d+)\](?!\()/g, "[$1](#cite-$1)");
}

export function ReportViewer({
  report,
  onOpenSource,
}: {
  report: Report;
  onOpenSource: (source: Source) => void;
}) {
  const byKey = useMemo(() => Object.fromEntries(report.sources.map((s) => [s.citation_key, s])), [report.sources]);
  const cited = report.cited_keys.map((k) => byKey[k]).filter(Boolean) as Source[];
  const md = useMemo(() => linkCitations(report.markdown), [report.markdown]);
  const toc = useMemo(
    () => report.markdown.split("\n").filter((l) => /^##\s/.test(l)).map((l) => l.replace(/^##\s+/, "").trim()),
    [report.markdown],
  );
  const containerRef = useRef<HTMLDivElement>(null);
  const [copied, setCopied] = useState(false);

  const openKey = (key: string) => {
    const s = byKey[key];
    if (s) onOpenSource(s);
    else toast.error(`Source ${key} not found`);
  };

  const components: Components = useMemo(
    () => ({
      a: ({ href, children }) => {
        if (href?.startsWith("#cite-")) {
          const key = href.slice(6);
          const s = byKey[key];
          return (
            <Tooltip>
              <TooltipTrigger asChild>
                <button type="button" onClick={() => openKey(key)}
                  className="citation mx-0.5 inline-flex h-[18px] -translate-y-px items-center rounded bg-primary/15 px-1 align-middle font-mono text-[11px] font-medium text-primary transition-colors hover:bg-primary/25">
                  {key}
                </button>
              </TooltipTrigger>
              {s && (
                <TooltipContent side="top" className="max-w-xs">
                  <div className="text-xs font-medium">{s.title}</div>
                  <div className="mt-0.5 text-[11px] opacity-70">{s.domain} · {BASIS_LABEL[s.content_basis] || s.content_basis}</div>
                </TooltipContent>
              )}
            </Tooltip>
          );
        }
        return (
          <a href={href} target="_blank" rel="noopener noreferrer nofollow">
            {children}
          </a>
        );
      },
      h2: ({ children }) => <h2 id={slugify(textOf(children))}>{children}</h2>,
      h3: ({ children }) => <h3 id={slugify(textOf(children))}>{children}</h3>,
      table: ({ children }) => (
        <div className="overflow-x-auto">
          <table>{children}</table>
        </div>
      ),
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [byKey],
  );

  const copy = async () => {
    await navigator.clipboard.writeText(report.markdown);
    setCopied(true);
    toast.success("Report copied as Markdown");
    setTimeout(() => setCopied(false), 1500);
  };
  const download = () => {
    const blob = new Blob([report.markdown], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${report.title.replace(/[^\w\- ]+/g, "_").slice(0, 80) || "report"}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const check = report.citation_check || {};

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_300px]">
      <div className="min-w-0">
        <div className="no-print sticky top-0 z-10 -mx-1 mb-4 flex flex-wrap items-center gap-2 bg-background/90 px-1 py-2 backdrop-blur">
          <ReportSearch containerRef={containerRef} />
          <div className="ml-auto flex items-center gap-1">
            <Button variant="ghost" size="sm" onClick={copy}>{copied ? <Check /> : <Copy />} Copy</Button>
            <Button variant="ghost" size="sm" onClick={download}><Download /> Markdown</Button>
            <Button variant="ghost" size="sm" onClick={() => window.print()}><Printer /> PDF</Button>
          </div>
        </div>

        {!report.evidence_sufficient && (
          <div className="mb-4 flex gap-2 rounded-lg border border-warning/30 bg-warning/10 px-4 py-3 text-sm">
            <AlertTriangle className="size-4 shrink-0 text-warning" />
            The evidence retrieved was insufficient to answer this question. No unsupported findings are presented.
          </div>
        )}

        <article ref={containerRef} className="print-area report-prose rounded-xl border border-border bg-card px-6 py-8 sm:px-10">
          <ReactMarkdown remarkPlugins={[remarkGfm]} components={components} skipHtml>
            {md}
          </ReactMarkdown>
        </article>

        <div className="no-print mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
          <span className="flex items-center gap-1">
            <ShieldCheck className="size-3.5 text-success" />
            {check.total_citations ?? 0} citations validated against {report.sources.length} retrieved sources
          </span>
          {!!check.invalid_keys?.length && (
            <span className="text-warning">{check.invalid_keys.length} invalid citation(s) removed: {check.invalid_keys.join(", ")}</span>
          )}
          {report.model && <span>Model: {report.model}</span>}
          <span>Generated {formatDate(report.created_at)}</span>
        </div>
      </div>

      <aside className="no-print space-y-5 xl:sticky xl:top-4 xl:max-h-[calc(100vh-2rem)] xl:overflow-y-auto">
        {toc.length > 0 && (
          <div>
            <div className="mb-2 text-xs font-medium tracking-wide text-muted-foreground uppercase">Contents</div>
            <nav className="space-y-0.5">
              {toc.map((h) => (
                <a key={h} href={`#${slugify(h)}`} className="block truncate rounded px-2 py-1 text-[13px] text-muted-foreground hover:bg-accent/40 hover:text-foreground">
                  {h}
                </a>
              ))}
            </nav>
          </div>
        )}
        <div>
          <div className="mb-2 flex items-center justify-between text-xs font-medium tracking-wide text-muted-foreground uppercase">
            <span>Cited sources</span><span>{cited.length}</span>
          </div>
          <div className="space-y-1">
            {cited.map((s) => (
              <button key={s.citation_key} onClick={() => onOpenSource(s)}
                className="flex w-full items-start gap-2 rounded-lg px-2 py-1.5 text-left transition-colors hover:bg-accent/40">
                <span className="mt-0.5 w-8 shrink-0 font-mono text-[11px] text-primary">{s.citation_key}</span>
                <span className="min-w-0">
                  <span className="line-clamp-2 text-[13px] leading-snug">{s.title}</span>
                  <span className="text-[11px] text-muted-foreground">{s.domain} · {BASIS_LABEL[s.content_basis] || s.content_basis}</span>
                </span>
              </button>
            ))}
            {!cited.length && <div className="flex items-center gap-2 px-2 text-xs text-muted-foreground"><FileText className="size-3.5" /> No sources cited.</div>}
          </div>
        </div>
      </aside>
    </div>
  );
}

/** In-report search using the CSS Custom Highlight API (no DOM mutation of the rendered markdown). */
function ReportSearch({ containerRef }: { containerRef: React.RefObject<HTMLDivElement | null> }) {
  const [q, setQ] = useState("");
  const [ranges, setRanges] = useState<Range[]>([]);
  const [idx, setIdx] = useState(0);
  const supported = typeof window !== "undefined" && "highlights" in CSS;

  // Runs from the input's change handler: the rendered report does not change while typing.
  const runSearch = (value: string) => {
    setQ(value);
    setIdx(0);
    const root = containerRef.current;
    if (!root || !supported) return;
    const needle = value.trim().toLowerCase();
    if (needle.length < 2) {
      setRanges([]);
      return;
    }
    const found: Range[] = [];
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let node: Node | null;
    while ((node = walker.nextNode())) {
      const text = node.textContent?.toLowerCase() || "";
      let i = text.indexOf(needle);
      while (i !== -1 && found.length < 500) {
        const r = new Range();
        r.setStart(node, i);
        r.setEnd(node, i + needle.length);
        found.push(r);
        i = text.indexOf(needle, i + needle.length);
      }
    }
    setRanges(found);
  };

  useEffect(() => {
    if (!supported) return;
    const registry = (CSS as unknown as { highlights: Map<string, unknown> }).highlights;
    const H = (window as unknown as { Highlight: new (...r: Range[]) => unknown }).Highlight;
    registry.set("report-search", new H(...ranges));
    registry.delete("report-search-active");
    const r = ranges[idx];
    if (!r) return;
    registry.set("report-search-active", new H(r));
    const el = r.startContainer.parentElement;
    el?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [idx, ranges, supported]);

  const step = (d: number) => ranges.length && setIdx((i) => (i + d + ranges.length) % ranges.length);

  return (
    <div className="relative flex items-center">
      <Search className="absolute left-2.5 size-3.5 text-muted-foreground" />
      <Input value={q} onChange={(e) => runSearch(e.target.value)} placeholder="Search in report"
        className="h-8 w-56 pr-24 pl-8 text-sm"
        onKeyDown={(e) => { if (e.key === "Enter") step(e.shiftKey ? -1 : 1); if (e.key === "Escape") runSearch(""); }} />
      {q && (
        <div className="absolute right-1 flex items-center gap-0.5 text-[11px] text-muted-foreground">
          <span className="tabular-nums">{ranges.length ? `${idx + 1}/${ranges.length}` : "0"}</span>
          <button className="rounded p-0.5 hover:bg-accent" onClick={() => step(-1)} aria-label="Previous match"><ChevronUp className="size-3.5" /></button>
          <button className="rounded p-0.5 hover:bg-accent" onClick={() => step(1)} aria-label="Next match"><ChevronDown className="size-3.5" /></button>
          <button className={cn("rounded p-0.5 hover:bg-accent")} onClick={() => runSearch("")} aria-label="Clear search"><X className="size-3.5" /></button>
        </div>
      )}
    </div>
  );
}
