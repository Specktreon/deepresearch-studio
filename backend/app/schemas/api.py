"""Request/response schemas for the HTTP API."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.security import sanitize_text

Mode = Literal["quick", "standard", "deep"]
SourceCategory = Literal["web", "academic", "github", "docs"]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ResearchCreate(BaseModel):
    question: str = Field(min_length=8, max_length=4000)
    mode: Mode = "standard"
    source_types: list[SourceCategory] = Field(default_factory=lambda: ["web", "academic"])
    instructions: str | None = Field(default=None, max_length=4000)
    title: str | None = Field(default=None, max_length=300)
    start: bool = True

    @field_validator("question", "instructions", "title")
    @classmethod
    def _clean(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = sanitize_text(v)
        return cleaned or None

    @field_validator("source_types")
    @classmethod
    def _non_empty(cls, v: list[str]) -> list[str]:
        uniq = list(dict.fromkeys(v))
        if not uniq:
            raise ValueError("Select at least one source category")
        return uniq


class ResearchUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=300)

    @field_validator("title")
    @classmethod
    def _clean(cls, v: str) -> str:
        cleaned = sanitize_text(v)
        if not cleaned:
            raise ValueError("Title cannot be empty")
        return cleaned


class SubquestionOut(ORM):
    id: str
    key: str
    question: str
    priority: str
    source_types: list[str]
    search_queries: list[str]
    evidence_needed: str | None
    status: str
    coverage: str | None
    coverage_note: str | None
    iterations: int


class TaskOut(ORM):
    id: str
    subquestion_id: str | None
    stage: str
    kind: str
    label: str
    status: str
    detail: dict
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None


class ProgressOut(BaseModel):
    total_tasks: int
    completed_tasks: int
    failed_tasks: int
    running_tasks: int
    stages: list[dict]


class ProjectSummary(ORM):
    id: str
    title: str
    question: str
    mode: str
    source_types: list[str]
    status: str
    stage: str | None
    stats: dict
    error: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    has_report: bool = False
    source_count: int = 0


class ProjectDetail(ProjectSummary):
    instructions: str | None
    plan: dict | None
    warnings: list
    started_at: datetime | None
    subquestions: list[SubquestionOut]
    tasks: list[TaskOut]
    progress: ProgressOut


class SourceOut(BaseModel):
    id: str  # library source id
    project_source_id: str | None = None
    citation_key: str | None = None
    url: str
    title: str
    domain: str
    category: str
    provider: str
    authors: list
    published_date: str | None
    retrieved_at: datetime
    content_basis: str
    content_chars: int
    fetch_status: str
    fetch_error: str | None
    snippet: str | None
    extra: dict
    status: str | None = None
    relevance: str | None = None
    authority: str | None = None
    summary: str | None = None
    key_points: list = []
    limitations: str | None = None
    subquestion_key: str | None = None
    reused_from_library: bool = False


class ExcerptOut(ORM):
    id: str
    kind: str
    chunk_index: int | None
    text: str
    verified: bool


class ClaimEvidenceOut(BaseModel):
    citation_key: str
    source_id: str
    stance: str
    excerpt: str | None
    excerpt_verified: bool


class ClaimOut(BaseModel):
    id: str
    claim_key: str
    text: str
    subquestion_key: str | None
    claim_nature: str
    evidence_strength: str
    confidence: str
    independent_sources: int
    supporting_source_keys: list[str]
    contradicting_source_keys: list[str]
    contradictions: str | None
    notes: str | None
    evidence: list[ClaimEvidenceOut]


class SourceDetail(SourceOut):
    content_preview: str | None = None
    excerpts: list[ExcerptOut] = []
    claims: list[ClaimOut] = []
    raw_claims: list = []
    projects: list[dict] = []


class ReportOut(BaseModel):
    id: str
    project_id: str
    title: str
    markdown: str
    executive_summary: str | None
    cited_keys: list[str]
    citation_check: dict
    model: str | None
    evidence_sufficient: bool
    created_at: datetime
    updated_at: datetime
    sources: list[SourceOut]
    claims: list[ClaimOut]


class EventOut(ORM):
    id: int
    type: str
    level: str
    stage: str | None
    message: str
    data: dict
    created_at: datetime


class SettingsUpdate(BaseModel):
    mode_limits: dict[Mode, dict[str, int]] | None = None
    max_document_chars: int | None = Field(default=None, ge=2_000, le=200_000)
    token_budget_multiplier: float | None = Field(default=None, ge=0.25, le=4.0)


class DashboardStats(BaseModel):
    total_projects: int
    completed_projects: int
    running_projects: int
    failed_projects: int
    sources_analyzed: int
    library_sources: int
    claims_recorded: int
