"""Pydantic schemas for LLM structured outputs.

These are the contracts between the research engine and the model. Every model response is
validated against them; anything that references an ID is re-validated against the database
before use (the model can never introduce a source or claim ID that does not exist).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SourceType = Literal["web", "academic", "github", "docs"]
Priority = Literal["high", "medium", "low"]


# ---------------------------------------------------------------- Stage 1: planner
class PlannedSubquestion(BaseModel):
    id: str = Field(description="Identifier such as SQ1, SQ2")
    question: str
    priority: Priority
    source_types: list[SourceType]
    search_queries: list[str] = Field(description="2-4 concise search-engine queries for this subquestion")
    evidence_needed: str = Field(description="What evidence would answer this subquestion")


class ResearchPlan(BaseModel):
    research_title: str
    objective: str
    domain: str
    research_strategy: str
    subquestions: list[PlannedSubquestion]
    key_information: list[str]
    authoritative_source_types: list[str]
    expected_sections: list[str]


# ---------------------------------------------------------------- Stage 3: analyzer
Relevance = Literal["high", "medium", "low", "none"]
Authority = Literal[
    "official_documentation",
    "peer_reviewed",
    "preprint",
    "government_or_standards_body",
    "reputable_media",
    "vendor_marketing",
    "community",
    "personal_blog",
    "code_repository",
    "unknown",
]
ClaimNature = Literal[
    "measured_result",
    "official_statement",
    "marketing_claim",
    "community_report",
    "expert_opinion",
    "factual_statement",
    "other",
]


class ExtractedClaim(BaseModel):
    text: str = Field(description="One self-contained factual claim made by the source")
    quote: str = Field(description="Short verbatim quote from the provided source text that supports the claim")
    nature: ClaimNature


class SourceAnalysis(BaseModel):
    source_key: str = Field(description="The source key exactly as given, e.g. S4")
    relevance: Relevance
    authority: Authority
    summary: str
    key_points: list[str]
    claims: list[ExtractedClaim]
    limitations: str
    publication_date: str = Field(description="Publication date if stated in the source, else empty string")


class SourceAnalysisBatch(BaseModel):
    analyses: list[SourceAnalysis]


# ---------------------------------------------------------------- Stage 4: verification
class ConsolidatedClaim(BaseModel):
    subquestion_id: str
    statement: str = Field(description="Neutral, precise statement of the finding")
    supporting_claim_ids: list[str] = Field(description="IDs of extracted claims that support this statement")
    contradicting_claim_ids: list[str] = Field(description="IDs of extracted claims that contradict it")
    nature: ClaimNature
    contradiction_note: str = Field(description="Explain any contradiction; empty string if none")
    assessment_note: str = Field(description="Brief qualitative note on evidence quality")


class SubquestionCoverage(BaseModel):
    subquestion_id: str
    coverage: Literal["sufficient", "partial", "insufficient"]
    missing_evidence: str


class VerificationResult(BaseModel):
    claims: list[ConsolidatedClaim]
    coverage: list[SubquestionCoverage]
