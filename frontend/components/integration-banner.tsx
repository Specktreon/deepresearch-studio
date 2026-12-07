"use client";

import { AlertTriangle, KeyRound } from "lucide-react";
import Link from "next/link";

import { useAsync } from "@/hooks/use-async";
import { api } from "@/lib/api";

/** Shows a warning when required or important integrations are not configured on the backend. */
export function IntegrationBanner() {
  const { data, error } = useAsync(() => api.getSettings());
  if (error) {
    return (
      <div className="flex items-start gap-3 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm">
        <AlertTriangle className="mt-0.5 size-4 shrink-0 text-destructive" />
        <div>
          <div className="font-medium">Backend unreachable</div>
          <div className="text-muted-foreground">{error.message}</div>
        </div>
      </div>
    );
  }
  if (!data) return null;
  const llm = data.integrations.find((i) => i.id === "ollama");
  if (!llm || llm.configured) return null;
  return (
    <div className="flex items-start gap-3 rounded-lg border border-warning/30 bg-warning/10 px-4 py-3 text-sm">
      <KeyRound className="mt-0.5 size-4 shrink-0 text-warning" />
      <div className="flex-1">
        <div className="font-medium">Local model not ready</div>
        <div className="text-muted-foreground">
          {llm.note} Research cannot run until Ollama is running with the model{" "}
          <code className="rounded bg-muted px-1">{data.model}</code> pulled.
        </div>
      </div>
      <Link href="/settings" className="shrink-0 text-xs font-medium text-primary hover:underline">
        View status
      </Link>
    </div>
  );
}
