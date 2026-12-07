export type ResearchMode = "quick" | "standard" | "deep";
export type SourceCategory = "web" | "academic" | "github" | "docs";
export type ProjectStatus =
  | "draft"
  | "queued"
  | "running"
  | "completed"
  | "failed"
  | "cancelled"
  | "interrupted";

export interface ProjectStats {
  searches_used?: number;
  max_search_calls?: number;
  sources_used?: number;
  max_sources?: number;
  input_tokens?: number;
  output_tokens?: number;
  token_budget?: number;
  elapsed_seconds?: number;
  max_runtime_seconds?: number;
  iterations_done?: number;
  verification?: Record<string, number>;
  [key: string]: unknown;
}

export interface ProjectSummary {
  id: string;
  title: string;
  question: string;
  mode: ResearchMode;
  source_types: SourceCategory[];
  status: ProjectStatus;
  stage: string | null;
  stats: ProjectStats;
  error: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  has_report: boolean;
  source_count: number;
}

export interface Subquestion {
  id: string;
  key: string;
  question: string;
  priority: string;
  source_types: string[];
  search_queries: string[];
  evidence_needed: string | null;
  status: string;
  coverage: string | null;
  coverage_note: string | null;
  iterations: number;
}

export interface Task {
  id: string;
  subquestion_id: string | null;
  stage: string;
  kind: string;
  label: string;
  status: "pending" | "running" | "completed" | "failed" | "skipped" | "cancelled";
  detail: Record<string, unknown>;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface StageProgress {
  stage: string;
  status: string;
  total: number;
  completed: number;
}

export interface Progress {
  total_tasks: number;
  completed_tasks: number;
  failed_tasks: number;
  running_tasks: number;
  stages: StageProgress[];
}

export interface ResearchPlan {
  research_title: string;
  objective: string;
  domain: string;
  research_strategy: string;
  key_information: string[];
  authoritative_source_types: string[];
  expected_sections: string[];
}

export interface ProjectDetail extends ProjectSummary {
  instructions: string | null;
  plan: ResearchPlan | null;
  warnings: string[];
  started_at: string | null;
  subquestions: Subquestion[];
  tasks: Task[];
  progress: Progress;
}

export interface Source {
  id: string;
  project_source_id: string | null;
  citation_key: string | null;
  url: string;
  title: string;
  domain: string;
  category: SourceCategory;
  provider: string;
  authors: string[];
  published_date: string | null;
  retrieved_at: string;
  content_basis: string;
  content_chars: number;
  fetch_status: string;
  fetch_error: string | null;
  snippet: string | null;
  extra: Record<string, unknown>;
  status: string | null;
  relevance: string | null;
  authority: string | null;
  summary: string | null;
  key_points: string[];
  limitations: string | null;
  subquestion_key: string | null;
  reused_from_library: boolean;
}

export interface ClaimEvidence {
  citation_key: string;
  source_id: string;
  stance: "supports" | "contradicts";
  excerpt: string | null;
  excerpt_verified: boolean;
}

export interface Claim {
  id: string;
  claim_key: string;
  text: string;
  subquestion_key: string | null;
  claim_nature: string;
  evidence_strength: "strong" | "moderate" | "limited" | "contested" | string;
  confidence: string;
  independent_sources: number;
  supporting_source_keys: string[];
  contradicting_source_keys: string[];
  contradictions: string | null;
  notes: string | null;
  evidence: ClaimEvidence[];
}

export interface Excerpt {
  id: string;
  kind: "chunk" | "quote";
  chunk_index: number | null;
  text: string;
  verified: boolean;
}

export interface RawClaim {
  id: string;
  text: string;
  quote: string;
  nature: string;
  quote_status: string;
}

export interface SourceDetail extends Source {
  content_preview: string | null;
  excerpts: Excerpt[];
  claims: Claim[];
  raw_claims: RawClaim[];
  projects: { id: string; title: string; citation_key: string; status: string }[];
}

export interface Report {
  id: string;
  project_id: string;
  title: string;
  markdown: string;
  executive_summary: string | null;
  cited_keys: string[];
  citation_check: {
    cited_keys?: string[];
    invalid_keys?: string[];
    total_citations?: number;
    valid?: boolean;
  };
  model: string | null;
  evidence_sufficient: boolean;
  created_at: string;
  updated_at: string;
  sources: Source[];
  claims: Claim[];
}

export interface ResearchEvent {
  id: number;
  type: string;
  level: "info" | "success" | "warning" | "error";
  stage: string | null;
  message: string;
  data: Record<string, unknown>;
  created_at: string;
}

export interface Integration {
  id: string;
  name: string;
  env_var: string | null;
  required: boolean;
  configured: boolean;
  status: "ready" | "missing" | "fallback" | "limited";
  purpose: string;
  note: string | null;
}

export type ModeLimits = Record<string, number>;

export interface AppSettings {
  model: string;
  model_source: string;
  ollama_base_url: string;
  num_ctx: number;
  integrations: Integration[];
  mode_limits: Record<ResearchMode, ModeLimits>;
  limit_bounds: Record<string, [number, number]>;
  max_document_chars: number;
  token_budget_multiplier: number;
  evidence_rules: { strength: Record<string, string>; confidence: Record<string, string> };
}

export interface DashboardStats {
  total_projects: number;
  completed_projects: number;
  running_projects: number;
  failed_projects: number;
  sources_analyzed: number;
  library_sources: number;
  claims_recorded: number;
}
