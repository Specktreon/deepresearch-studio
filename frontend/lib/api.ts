import type {
  AppSettings,
  Claim,
  DashboardStats,
  ProjectDetail,
  ProjectSummary,
  Report,
  ResearchEvent,
  ResearchMode,
  Source,
  SourceCategory,
  SourceDetail,
} from "@/types";

// The browser talks to the FastAPI backend directly. Only this public URL is exposed;
// API keys stay on the backend.
export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");

export class ApiError extends Error {
  status: number;
  code: string;
  constructor(message: string, status: number, code = "error") {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(
      `Cannot reach the backend at ${API_URL}. Is the API server running?`,
      0,
      "network_error",
    );
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  const body = text ? safeJson(text) : null;
  if (!res.ok) {
    const err = body?.error;
    let message: string = err?.message || res.statusText || "Request failed";
    if (err?.code === "validation_error" && Array.isArray(err.details) && err.details.length) {
      message = err.details
        .map((d: { loc: string[]; msg: string }) => `${d.loc.slice(1).join(".")}: ${d.msg}`)
        .join("; ");
    }
    throw new ApiError(message, res.status, err?.code);
  }
  return body as T;
}

function safeJson(text: string) {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

export interface CreateResearchInput {
  question: string;
  mode: ResearchMode;
  source_types: SourceCategory[];
  instructions?: string;
  title?: string;
  start?: boolean;
}

export const api = {
  dashboard: () => request<DashboardStats>("/api/dashboard"),
  listResearch: (params: { q?: string; status?: string; limit?: number } = {}) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set("q", params.q);
    if (params.status) qs.set("status", params.status);
    if (params.limit) qs.set("limit", String(params.limit));
    const s = qs.toString();
    return request<ProjectSummary[]>(`/api/research${s ? `?${s}` : ""}`);
  },
  createResearch: (input: CreateResearchInput) =>
    request<ProjectDetail>("/api/research", { method: "POST", body: JSON.stringify(input) }),
  getResearch: (id: string) => request<ProjectDetail>(`/api/research/${id}`),
  renameResearch: (id: string, title: string) =>
    request<ProjectDetail>(`/api/research/${id}`, { method: "PATCH", body: JSON.stringify({ title }) }),
  startResearch: (id: string) => request<ProjectDetail>(`/api/research/${id}/start`, { method: "POST" }),
  cancelResearch: (id: string) => request<ProjectDetail>(`/api/research/${id}/cancel`, { method: "POST" }),
  deleteResearch: (id: string) => request<void>(`/api/research/${id}`, { method: "DELETE" }),
  getReport: (id: string) => request<Report>(`/api/research/${id}/report`),
  getSources: (id: string) => request<Source[]>(`/api/research/${id}/sources`),
  getClaims: (id: string) => request<Claim[]>(`/api/research/${id}/claims`),
  getEventHistory: (id: string, after = 0) =>
    request<ResearchEvent[]>(`/api/research/${id}/events/history?after=${after}`),
  eventsUrl: (id: string, after = 0) => `${API_URL}/api/research/${id}/events?after=${after}`,
  reportMarkdownUrl: (id: string) => `${API_URL}/api/research/${id}/report.md`,
  getSource: (id: string, projectId?: string) =>
    request<SourceDetail>(`/api/sources/${id}${projectId ? `?project_id=${projectId}` : ""}`),
  library: (params: { q?: string; category?: string } = {}) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set("q", params.q);
    if (params.category) qs.set("category", params.category);
    const s = qs.toString();
    return request<Source[]>(`/api/sources${s ? `?${s}` : ""}`);
  },
  getSettings: () => request<AppSettings>("/api/settings"),
  updateSettings: (body: Partial<Pick<AppSettings, "mode_limits" | "max_document_chars" | "token_budget_multiplier">>) =>
    request<AppSettings>("/api/settings", { method: "POST", body: JSON.stringify(body) }),
};
