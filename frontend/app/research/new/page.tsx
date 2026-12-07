"use client";

import { BookOpen, Code2, FileCode2, Globe, GraduationCap, Loader2, Rocket, Zap, Layers, Microscope } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { PageContainer, PageHeader } from "@/components/common";
import { IntegrationBanner } from "@/components/integration-banner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useAsync } from "@/hooks/use-async";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { ResearchMode, SourceCategory } from "@/types";

const MODES: { id: ResearchMode; label: string; icon: typeof Zap; blurb: string }[] = [
  { id: "quick", label: "Quick", icon: Zap, blurb: "A few targeted searches and a concise report." },
  { id: "standard", label: "Standard", icon: Layers, blurb: "Multiple subquestions and a detailed report." },
  { id: "deep", label: "Deep", icon: Microscope, blurb: "Iterative research with cross-source verification." },
];

const SOURCES: { id: SourceCategory; label: string; icon: typeof Globe; blurb: string; needs?: string }[] = [
  { id: "web", label: "General web", icon: Globe, blurb: "News, articles, blogs and reference pages", needs: "duckduckgo" },
  { id: "academic", label: "Academic papers", icon: GraduationCap, blurb: "arXiv, OpenAlex and Crossref (abstracts)" },
  { id: "github", label: "GitHub repositories", icon: Code2, blurb: "Repository metadata and READMEs" },
  { id: "docs", label: "Technical documentation", icon: FileCode2, blurb: "Official docs and API references", needs: "duckduckgo" },
];

const EXAMPLES = [
  "How do the leading open-source vector databases compare for production RAG workloads?",
  "What does current research say about the effectiveness of retrieval-augmented generation versus fine-tuning?",
  "What are the trade-offs between WebAssembly and containers for edge computing?",
];

export default function NewResearchPage() {
  const router = useRouter();
  const settings = useAsync(() => api.getSettings());
  const [question, setQuestion] = useState("");
  const [mode, setMode] = useState<ResearchMode>("standard");
  const [sources, setSources] = useState<SourceCategory[]>(["web", "academic"]);
  const [instructions, setInstructions] = useState("");
  const [title, setTitle] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const integ = Object.fromEntries((settings.data?.integrations || []).map((i) => [i.id, i]));
  const limits = settings.data?.mode_limits;
  const llmReady = integ.ollama?.configured ?? true;
  const toggle = (id: SourceCategory) =>
    setSources((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));

  const canSubmit = question.trim().length >= 8 && sources.length > 0 && !submitting;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!canSubmit) return;
    setSubmitting(true);
    try {
      const p = await api.createResearch({
        question: question.trim(),
        mode,
        source_types: sources,
        instructions: instructions.trim() || undefined,
        title: title.trim() || undefined,
        start: true,
      });
      toast.success("Research started");
      router.push(`/research/${p.id}`);
    } catch (err) {
      toast.error((err as Error).message);
      setSubmitting(false);
    }
  }

  return (
    <PageContainer className="max-w-3xl">
      <PageHeader title="New Research" description="Describe what you want to investigate. Be specific about scope and what a good answer looks like." />
      <div className="mt-5">
        <IntegrationBanner />
      </div>

      <form onSubmit={submit} className="mt-6 space-y-7">
        <div className="space-y-2">
          <Label htmlFor="question">Research question</Label>
          <Textarea
            id="question"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="e.g. What are the most reliable techniques for reducing hallucinations in LLM-based question answering, and what evidence supports them?"
            className="min-h-36 resize-y text-[15px] leading-relaxed"
            maxLength={4000}
            autoFocus
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) submit(e);
            }}
          />
          <div className="flex flex-wrap gap-2">
            {EXAMPLES.map((ex) => (
              <button key={ex} type="button" onClick={() => setQuestion(ex)}
                className="rounded-full border border-border px-2.5 py-1 text-left text-xs text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground">
                {ex.length > 70 ? `${ex.slice(0, 70)}…` : ex}
              </button>
            ))}
          </div>
        </div>

        <div className="space-y-2">
          <Label>Research mode</Label>
          <div className="grid gap-2 sm:grid-cols-3">
            {MODES.map(({ id, label, icon: Icon, blurb }) => {
              const l = limits?.[id];
              return (
                <button key={id} type="button" onClick={() => setMode(id)}
                  className={cn("rounded-xl border p-3.5 text-left transition-colors",
                    mode === id ? "border-primary/60 bg-primary/10" : "border-border bg-card hover:border-border hover:bg-accent/40")}>
                  <div className="flex items-center gap-2 text-sm font-medium">
                    <Icon className={cn("size-4", mode === id ? "text-primary" : "text-muted-foreground")} /> {label}
                  </div>
                  <div className="mt-1.5 text-xs leading-relaxed text-muted-foreground">{blurb}</div>
                  {l && (
                    <div className="mt-2 text-[11px] text-muted-foreground/80">
                      up to {l.max_sources} sources · {l.max_search_calls} searches · {l.max_iterations} iteration{l.max_iterations > 1 ? "s" : ""}
                    </div>
                  )}
                </button>
              );
            })}
          </div>
          <p className="text-xs text-muted-foreground">Source counts are maximum targets; the actual number depends on what can be found.</p>
        </div>

        <div className="space-y-2">
          <Label>Sources</Label>
          <div className="grid gap-2 sm:grid-cols-2">
            {SOURCES.map(({ id, label, icon: Icon, blurb, needs }) => {
              const on = sources.includes(id);
              const unavailable = needs ? integ[needs] && !integ[needs].configured : false;
              return (
                <button key={id} type="button" onClick={() => toggle(id)}
                  className={cn("flex items-start gap-3 rounded-xl border p-3 text-left transition-colors",
                    on ? "border-primary/60 bg-primary/10" : "border-border bg-card hover:bg-accent/40")}>
                  <div className={cn("mt-0.5 flex size-4 shrink-0 items-center justify-center rounded border",
                    on ? "border-primary bg-primary text-primary-foreground" : "border-muted-foreground/40")}>
                    {on && <svg viewBox="0 0 12 12" className="size-3"><path d="M2.5 6.5l2.2 2.2 4.8-5" stroke="currentColor" strokeWidth="1.6" fill="none" /></svg>}
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 text-sm font-medium">
                      <Icon className="size-3.5 text-muted-foreground" /> {label}
                    </div>
                    <div className="mt-0.5 text-xs text-muted-foreground">{blurb}</div>
                    {unavailable && <div className="mt-1 text-[11px] text-warning">Unavailable: web search is disabled</div>}
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        <div className="grid gap-5 sm:grid-cols-2">
          <div className="space-y-2 sm:col-span-2">
            <Label htmlFor="instructions">
              Instructions <span className="font-normal text-muted-foreground">(optional)</span>
            </Label>
            <Textarea id="instructions" value={instructions} onChange={(e) => setInstructions(e.target.value)} maxLength={4000}
              placeholder="e.g. Focus on results published since 2023. Prioritize peer-reviewed sources. Compare at least three options."
              className="min-h-20" />
          </div>
          <div className="space-y-2 sm:col-span-2">
            <Label htmlFor="title">
              Project title <span className="font-normal text-muted-foreground">(optional, generated if empty)</span>
            </Label>
            <Input id="title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={300} />
          </div>
        </div>

        <div className="flex items-center justify-between gap-4 border-t border-border pt-5">
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <BookOpen className="size-3.5" /> Reports cite only sources actually retrieved.
          </div>
          <Button type="submit" size="lg" disabled={!canSubmit || !llmReady}>
            {submitting ? <Loader2 className="animate-spin" /> : <Rocket />}
            Start Research
          </Button>
        </div>
      </form>
    </PageContainer>
  );
}
