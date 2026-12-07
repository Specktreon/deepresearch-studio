export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : `${iso}Z`);
  const diff = (Date.now() - date.getTime()) / 1000;
  if (diff < 45) return "just now";
  if (diff < 3600) return `${Math.round(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.round(diff / 3600)}h ago`;
  if (diff < 86400 * 7) return `${Math.round(diff / 86400)}d ago`;
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : `${iso}Z`);
  return date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function formatTime(iso: string): string {
  const date = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : `${iso}Z`);
  return date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function compactNumber(n: number | undefined): string {
  if (n === undefined || n === null) return "0";
  return new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 }).format(n);
}

export const MODE_LABEL: Record<string, string> = { quick: "Quick", standard: "Standard", deep: "Deep" };

export const CATEGORY_LABEL: Record<string, string> = {
  web: "General web",
  academic: "Academic papers",
  github: "GitHub",
  docs: "Documentation",
};

export const BASIS_LABEL: Record<string, string> = {
  full_text: "Full text",
  abstract: "Abstract only",
  summary: "Summary only",
  readme: "README",
  snippet: "Snippet only",
  metadata: "Metadata only",
};

export const STAGE_LABEL: Record<string, string> = {
  planning: "Planning",
  searching: "Searching",
  collecting: "Retrieving sources",
  analyzing: "Analyzing sources",
  refining: "Filling evidence gaps",
  verifying: "Cross-checking evidence",
  reporting: "Writing report",
  completed: "Completed",
  queued: "Queued",
};

export function humanize(s: string | null | undefined): string {
  if (!s) return "";
  return s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}
