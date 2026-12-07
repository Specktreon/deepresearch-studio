"use client";

import { AlertTriangle, CheckCircle2, CircleDashed, Loader2, PauseCircle, XCircle } from "lucide-react";
import type { ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { ProjectStatus } from "@/types";

export function PageHeader({
  title,
  description,
  actions,
  className,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between", className)}>
      <div className="min-w-0">
        <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">{title}</h1>
        {description && <p className="mt-1 text-sm text-muted-foreground">{description}</p>}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </div>
  );
}

export function PageContainer({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn("mx-auto w-full max-w-6xl px-4 pt-14 pb-10 sm:px-8 md:pt-8", className)}>{children}</div>;
}

const STATUS_STYLE: Record<string, { label: string; className: string; icon: typeof Loader2; spin?: boolean }> = {
  draft: { label: "Draft", className: "bg-muted text-muted-foreground", icon: CircleDashed },
  queued: { label: "Queued", className: "bg-primary/10 text-primary", icon: Loader2, spin: true },
  running: { label: "Running", className: "bg-primary/15 text-primary", icon: Loader2, spin: true },
  completed: { label: "Completed", className: "bg-success/15 text-success", icon: CheckCircle2 },
  failed: { label: "Failed", className: "bg-destructive/15 text-destructive", icon: XCircle },
  cancelled: { label: "Cancelled", className: "bg-warning/15 text-warning", icon: PauseCircle },
  interrupted: { label: "Interrupted", className: "bg-warning/15 text-warning", icon: AlertTriangle },
};

export function StatusBadge({ status, className }: { status: ProjectStatus | string; className?: string }) {
  const s = STATUS_STYLE[status] || STATUS_STYLE.draft;
  const Icon = s.icon;
  return (
    <Badge className={cn("gap-1 border-0 font-medium", s.className, className)}>
      <Icon className={cn("size-3", s.spin && "animate-spin")} />
      {s.label}
    </Badge>
  );
}

const STRENGTH_STYLE: Record<string, string> = {
  strong: "bg-success/15 text-success",
  moderate: "bg-primary/15 text-primary",
  limited: "bg-warning/15 text-warning",
  contested: "bg-destructive/15 text-destructive",
};

export function StrengthBadge({ strength }: { strength: string }) {
  return (
    <Badge className={cn("border-0 capitalize", STRENGTH_STYLE[strength] || "bg-muted text-muted-foreground")}>
      {strength} evidence
    </Badge>
  );
}

const RELEVANCE_STYLE: Record<string, string> = {
  high: "text-success",
  medium: "text-primary",
  low: "text-muted-foreground",
  none: "text-muted-foreground/60 line-through",
};

export function RelevanceLabel({ relevance }: { relevance: string | null }) {
  if (!relevance) return null;
  return <span className={cn("text-xs font-medium capitalize", RELEVANCE_STYLE[relevance])}>{relevance} relevance</span>;
}

export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
}: {
  icon: typeof Loader2;
  title: string;
  description: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border px-6 py-14 text-center">
      <div className="mb-3 flex size-10 items-center justify-center rounded-full bg-muted">
        <Icon className="size-5 text-muted-foreground" />
      </div>
      <div className="text-sm font-medium">{title}</div>
      <div className="mt-1 max-w-sm text-sm text-muted-foreground">{description}</div>
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function ErrorNotice({ error, onRetry }: { error: Error; onRetry?: () => void }) {
  return (
    <div className="flex items-start gap-3 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm">
      <AlertTriangle className="mt-0.5 size-4 shrink-0 text-destructive" />
      <div className="flex-1">
        <div className="font-medium text-destructive">Something went wrong</div>
        <div className="mt-0.5 text-muted-foreground">{error.message}</div>
      </div>
      {onRetry && (
        <button onClick={onRetry} className="text-xs font-medium text-primary hover:underline">
          Retry
        </button>
      )}
    </div>
  );
}

export function StatCard({
  label,
  value,
  hint,
  icon: Icon,
}: {
  label: string;
  value: ReactNode;
  hint?: string;
  icon: typeof Loader2;
}) {
  return (
    <div className="rounded-xl border border-border bg-card px-4 py-3.5">
      <div className="flex items-center justify-between text-xs text-muted-foreground">
        {label}
        <Icon className="size-3.5" />
      </div>
      <div className="mt-2 text-2xl font-semibold tabular-nums tracking-tight">{value}</div>
      {hint && <div className="mt-0.5 text-xs text-muted-foreground">{hint}</div>}
    </div>
  );
}
