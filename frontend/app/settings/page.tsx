"use client";

import { CheckCircle2, CircleAlert, KeyRound, Loader2, Save, ShieldCheck, XCircle } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { ErrorNotice, PageContainer, PageHeader } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useAsync } from "@/hooks/use-async";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { AppSettings, ResearchMode } from "@/types";

const LIMIT_LABELS: Record<string, string> = {
  max_subquestions: "Max subquestions",
  queries_per_subquestion: "Queries per subquestion",
  results_per_query: "Results per query",
  max_search_calls: "Max search calls",
  max_sources: "Max sources",
  max_iterations: "Max research iterations",
  token_budget: "Token budget",
  max_runtime_seconds: "Time limit (seconds)",
  report_max_tokens: "Report max output tokens",
};

const STATUS = {
  ready: { label: "Ready", icon: CheckCircle2, className: "text-success" },
  limited: { label: "Limited", icon: CircleAlert, className: "text-warning" },
  fallback: { label: "Fallback", icon: CircleAlert, className: "text-warning" },
  missing: { label: "Not configured", icon: XCircle, className: "text-destructive" },
};

export default function SettingsPage() {
  const { data, error, loading, reload, setData } = useAsync(() => api.getSettings());
  // Local edits; null means "show the saved values".
  const [edited, setLimits] = useState<AppSettings["mode_limits"] | null>(null);
  const [editedDoc, setMaxDoc] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const limits = edited ?? data?.mode_limits ?? null;
  const maxDoc = editedDoc ?? data?.max_document_chars ?? 60000;

  const save = async () => {
    if (!limits) return;
    setSaving(true);
    try {
      const updated = await api.updateSettings({ mode_limits: limits, max_document_chars: maxDoc });
      setData(updated);
      setLimits(null);
      setMaxDoc(null);
      toast.success("Settings saved");
    } catch (e) {
      toast.error((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <PageContainer className="max-w-5xl">
      <PageHeader title="Settings" description="Integration status, model configuration and research limits. API keys are managed in the backend .env file and are never sent to the browser." />
      {error && <div className="mt-6"><ErrorNotice error={error} onRetry={() => reload()} /></div>}
      {loading && !data ? (
        <div className="mt-6 space-y-3"><Skeleton className="h-64 rounded-xl" /><Skeleton className="h-64 rounded-xl" /></div>
      ) : data && (
        <div className="mt-6 space-y-8">
          <section>
            <h2 className="mb-3 text-sm font-medium">Integrations</h2>
            <div className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card">
              {data.integrations.map((i) => {
                const st = STATUS[i.status];
                const Icon = st.icon;
                return (
                  <div key={i.id} className="flex items-start gap-3 px-4 py-3">
                    <Icon className={cn("mt-0.5 size-4 shrink-0", st.className)} />
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2 text-sm font-medium">
                        {i.name}
                        {i.required ? <Badge className="bg-primary/15 text-primary">Required</Badge> : <Badge variant="outline">Optional</Badge>}
                      </div>
                      <div className="mt-0.5 text-xs text-muted-foreground">{i.purpose}</div>
                      {i.note && <div className="mt-1 text-xs text-foreground/70">{i.note}</div>}
                    </div>
                    <div className="shrink-0 text-right">
                      <div className={cn("text-xs font-medium", st.className)}>{st.label}</div>
                      {i.env_var && <code className="mt-0.5 block text-[11px] text-muted-foreground">{i.env_var}</code>}
                    </div>
                  </div>
                );
              })}
            </div>
            <p className="mt-2 flex items-center gap-1.5 text-xs text-muted-foreground">
              <KeyRound className="size-3.5" /> Edit keys in <code className="rounded bg-muted px-1">.env</code> at the project root, then restart the backend.
            </p>
          </section>

          <section>
            <h2 className="mb-3 text-sm font-medium">Model</h2>
            <div className="grid gap-3 rounded-xl border border-border bg-card p-4 text-sm sm:grid-cols-3">
              <div><div className="text-xs text-muted-foreground">Model</div><div className="mt-0.5 font-mono text-[13px]">{data.model}</div>
                <div className="text-[11px] text-muted-foreground">{data.model_source === "default" ? "Default (set OLLAMA_MODEL to change)" : "From OLLAMA_MODEL"}</div></div>
              <div><div className="text-xs text-muted-foreground">Ollama server</div><div className="mt-0.5 font-mono text-[13px]">{data.ollama_base_url}</div></div>
              <div><div className="text-xs text-muted-foreground">Context window</div><div className="mt-0.5">{data.num_ctx.toLocaleString()} tokens</div></div>
            </div>
          </section>

          <section>
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-medium">Research limits</h2>
              <Button size="sm" onClick={save} disabled={saving}>{saving ? <Loader2 className="animate-spin" /> : <Save />} Save limits</Button>
            </div>
            <p className="mb-3 text-xs text-muted-foreground">Hard ceilings that keep every run bounded. Values are clamped to safe ranges on the server.</p>
            {limits && (
              <div className="overflow-x-auto rounded-xl border border-border bg-card">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border text-xs text-muted-foreground">
                      <th className="px-4 py-2 text-left font-medium">Limit</th>
                      {(["quick", "standard", "deep"] as ResearchMode[]).map((m) => <th key={m} className="px-3 py-2 text-left font-medium capitalize">{m}</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {Object.keys(LIMIT_LABELS).map((k) => (
                      <tr key={k} className="border-b border-border last:border-0">
                        <td className="px-4 py-2 text-xs text-muted-foreground">
                          {LIMIT_LABELS[k]}
                          {data.limit_bounds[k] && <span className="ml-1 opacity-60">({data.limit_bounds[k][0].toLocaleString()}–{data.limit_bounds[k][1].toLocaleString()})</span>}
                        </td>
                        {(["quick", "standard", "deep"] as ResearchMode[]).map((m) => (
                          <td key={m} className="px-3 py-1.5">
                            <Input type="number" className="h-8 w-28 text-sm tabular-nums" value={limits[m][k] ?? ""}
                              min={data.limit_bounds[k]?.[0]} max={data.limit_bounds[k]?.[1]}
                              onChange={(e) => setLimits({ ...limits, [m]: { ...limits[m], [k]: Number(e.target.value) } })} />
                          </td>
                        ))}
                      </tr>
                    ))}
                    <tr>
                      <td className="px-4 py-2 text-xs text-muted-foreground">Max stored characters per document <span className="opacity-60">(2,000–200,000)</span></td>
                      <td className="px-3 py-1.5" colSpan={3}>
                        <Input type="number" className="h-8 w-28 text-sm tabular-nums" value={maxDoc} min={2000} max={200000}
                          onChange={(e) => setMaxDoc(Number(e.target.value))} />
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section>
            <h2 className="mb-3 flex items-center gap-2 text-sm font-medium"><ShieldCheck className="size-4 text-success" /> Evidence labels</h2>
            <div className="grid gap-3 sm:grid-cols-2">
              <RuleCard title="Evidence strength" rules={data.evidence_rules.strength} />
              <RuleCard title="Confidence" rules={data.evidence_rules.confidence} />
            </div>
            <p className="mt-2 text-xs text-muted-foreground">Labels are qualitative and rule-based. No numeric confidence scores are produced.</p>
          </section>
        </div>
      )}
    </PageContainer>
  );
}

function RuleCard({ title, rules }: { title: string; rules: Record<string, string> }) {
  return (
    <div className="rounded-xl border border-border bg-card p-4">
      <div className="mb-2 text-xs font-medium tracking-wide text-muted-foreground uppercase">{title}</div>
      <dl className="space-y-2 text-sm">
        {Object.entries(rules).map(([k, v]) => (
          <div key={k}><dt className="font-medium capitalize">{k}</dt><dd className="text-xs text-muted-foreground">{v}</dd></div>
        ))}
      </dl>
    </div>
  );
}
