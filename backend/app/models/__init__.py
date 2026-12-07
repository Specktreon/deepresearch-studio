"""SQLAlchemy models.

Portable types only (String UUIDs, JSON, Text) so the schema migrates cleanly to PostgreSQL.
Deleting a project cascades to everything project-scoped; ResearchSource rows are the shared
Knowledge Library and survive project deletion.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base


def new_id() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ProjectStatus:
    DRAFT = "draft"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"

    ACTIVE = {QUEUED, RUNNING}
    RESUMABLE = {FAILED, CANCELLED, INTERRUPTED}


class TaskStatus:
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class ResearchProject(TimestampMixin, Base):
    __tablename__ = "research_projects"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    instructions: Mapped[str | None] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(String(20), nullable=False, default="standard")
    source_types: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=ProjectStatus.DRAFT, index=True)
    stage: Mapped[str | None] = mapped_column(String(40))
    plan: Mapped[dict | None] = mapped_column(JSON)
    stats: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    warnings: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    subquestions: Mapped[list[ResearchSubquestion]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="ResearchSubquestion.order_index"
    )
    tasks: Mapped[list[ResearchTask]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="ResearchTask.order_index"
    )
    project_sources: Mapped[list[ProjectSource]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )
    claims: Mapped[list[EvidenceClaim]] = relationship(back_populates="project", cascade="all, delete-orphan")
    report: Mapped[ResearchReport | None] = relationship(
        back_populates="project", cascade="all, delete-orphan", uselist=False
    )
    events: Mapped[list[ResearchEvent]] = relationship(back_populates="project", cascade="all, delete-orphan")


class ResearchSubquestion(TimestampMixin, Base):
    __tablename__ = "research_subquestions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("research_projects.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(10), nullable=False)  # SQ1, SQ2...
    question: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str] = mapped_column(String(10), default="medium")
    source_types: Mapped[list] = mapped_column(JSON, default=list)
    search_queries: Mapped[list] = mapped_column(JSON, default=list)
    evidence_needed: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    coverage: Mapped[str | None] = mapped_column(String(20))  # sufficient | partial | insufficient
    coverage_note: Mapped[str | None] = mapped_column(Text)
    iterations: Mapped[int] = mapped_column(Integer, default=0)
    order_index: Mapped[int] = mapped_column(Integer, default=0)

    project: Mapped[ResearchProject] = relationship(back_populates="subquestions")
    __table_args__ = (UniqueConstraint("project_id", "key", name="uq_subq_project_key"),)


class ResearchTask(TimestampMixin, Base):
    """A unit of workflow work. Progress is derived from these rows, never invented."""

    __tablename__ = "research_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("research_projects.id", ondelete="CASCADE"), index=True)
    subquestion_id: Mapped[str | None] = mapped_column(
        ForeignKey("research_subquestions.id", ondelete="SET NULL"), index=True
    )
    stage: Mapped[str] = mapped_column(String(30), nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    label: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=TaskStatus.PENDING, index=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    order_index: Mapped[int] = mapped_column(Integer, default=0)

    project: Mapped[ResearchProject] = relationship(back_populates="tasks")


class ResearchSource(TimestampMixin, Base):
    """Knowledge Library entry: one row per unique (normalized) URL, shared across projects."""

    __tablename__ = "research_sources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    normalized_url: Mapped[str] = mapped_column(String(2048), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
    domain: Mapped[str] = mapped_column(String(255), nullable=False, default="", index=True)
    category: Mapped[str] = mapped_column(String(20), nullable=False, default="web", index=True)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="web")
    authors: Mapped[list] = mapped_column(JSON, default=list)
    published_date: Mapped[str | None] = mapped_column(String(40))
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    snippet: Mapped[str | None] = mapped_column(Text)
    content: Mapped[str | None] = mapped_column(Text)
    # full_text | abstract | snippet | metadata — what we actually have, so the report never
    # claims to have read more than was retrieved.
    content_basis: Mapped[str] = mapped_column(String(20), default="snippet")
    content_chars: Mapped[int] = mapped_column(Integer, default=0)
    extra: Mapped[dict] = mapped_column(JSON, default=dict)
    fetch_status: Mapped[str] = mapped_column(String(20), default="pending")
    fetch_error: Mapped[str | None] = mapped_column(Text)

    project_links: Mapped[list[ProjectSource]] = relationship(back_populates="source")


class ProjectSource(TimestampMixin, Base):
    """Association of a library source with a project, plus the project-specific analysis."""

    __tablename__ = "project_sources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("research_projects.id", ondelete="CASCADE"), index=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("research_sources.id", ondelete="CASCADE"), index=True)
    subquestion_id: Mapped[str | None] = mapped_column(
        ForeignKey("research_subquestions.id", ondelete="SET NULL"), index=True
    )
    citation_key: Mapped[str] = mapped_column(String(10), nullable=False)  # S1, S2... unique per project
    discovered_by: Mapped[str | None] = mapped_column(String(500))
    search_rank: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="discovered")
    reused_from_library: Mapped[bool] = mapped_column(Boolean, default=False)
    relevance: Mapped[str | None] = mapped_column(String(10))  # high | medium | low | none
    authority: Mapped[str | None] = mapped_column(String(30))
    summary: Mapped[str | None] = mapped_column(Text)
    key_points: Mapped[list] = mapped_column(JSON, default=list)
    limitations: Mapped[str | None] = mapped_column(Text)
    raw_claims: Mapped[list] = mapped_column(JSON, default=list)

    project: Mapped[ResearchProject] = relationship(back_populates="project_sources")
    source: Mapped[ResearchSource] = relationship(back_populates="project_links")
    excerpts: Mapped[list[SourceExcerpt]] = relationship(
        back_populates="project_source", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("project_id", "source_id", name="uq_project_source"),
        UniqueConstraint("project_id", "citation_key", name="uq_project_citation_key"),
    )


class SourceExcerpt(TimestampMixin, Base):
    __tablename__ = "source_excerpts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_source_id: Mapped[str] = mapped_column(ForeignKey("project_sources.id", ondelete="CASCADE"), index=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("research_sources.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="chunk")  # chunk | quote
    chunk_index: Mapped[int | None] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, default=True)  # quote found verbatim in source text

    project_source: Mapped[ProjectSource] = relationship(back_populates="excerpts")


class EvidenceClaim(TimestampMixin, Base):
    __tablename__ = "evidence_claims"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("research_projects.id", ondelete="CASCADE"), index=True)
    subquestion_id: Mapped[str | None] = mapped_column(
        ForeignKey("research_subquestions.id", ondelete="SET NULL"), index=True
    )
    claim_key: Mapped[str] = mapped_column(String(10), nullable=False)  # C1, C2...
    text: Mapped[str] = mapped_column(Text, nullable=False)
    claim_nature: Mapped[str] = mapped_column(String(30), default="other")
    evidence_strength: Mapped[str] = mapped_column(String(20), default="limited")
    confidence: Mapped[str] = mapped_column(String(20), default="low")
    independent_sources: Mapped[int] = mapped_column(Integer, default=0)
    supporting_source_keys: Mapped[list] = mapped_column(JSON, default=list)
    contradicting_source_keys: Mapped[list] = mapped_column(JSON, default=list)
    contradictions: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)

    project: Mapped[ResearchProject] = relationship(back_populates="claims")
    evidence: Mapped[list[ClaimEvidence]] = relationship(back_populates="claim", cascade="all, delete-orphan")

    __table_args__ = (UniqueConstraint("project_id", "claim_key", name="uq_claim_key"),)


class ClaimEvidence(Base):
    __tablename__ = "claim_evidence"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    claim_id: Mapped[str] = mapped_column(ForeignKey("evidence_claims.id", ondelete="CASCADE"), index=True)
    project_source_id: Mapped[str] = mapped_column(ForeignKey("project_sources.id", ondelete="CASCADE"), index=True)
    stance: Mapped[str] = mapped_column(String(15), default="supports")  # supports | contradicts
    excerpt: Mapped[str | None] = mapped_column(Text)
    excerpt_verified: Mapped[bool] = mapped_column(Boolean, default=False)

    claim: Mapped[EvidenceClaim] = relationship(back_populates="evidence")
    project_source: Mapped[ProjectSource] = relationship()


class ResearchReport(TimestampMixin, Base):
    __tablename__ = "research_reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("research_projects.id", ondelete="CASCADE"), unique=True, index=True
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    markdown: Mapped[str] = mapped_column(Text, nullable=False)
    executive_summary: Mapped[str | None] = mapped_column(Text)
    cited_keys: Mapped[list] = mapped_column(JSON, default=list)
    citation_check: Mapped[dict] = mapped_column(JSON, default=dict)
    model: Mapped[str | None] = mapped_column(String(100))
    evidence_sufficient: Mapped[bool] = mapped_column(Boolean, default=True)

    project: Mapped[ResearchProject] = relationship(back_populates="report")


class ResearchEvent(Base):
    __tablename__ = "research_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("research_projects.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(40), nullable=False)
    level: Mapped[str] = mapped_column(String(10), default="info")
    stage: Mapped[str | None] = mapped_column(String(30))
    message: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    project: Mapped[ResearchProject] = relationship(back_populates="events")
    __table_args__ = (Index("ix_events_project_id_id", "project_id", "id"),)


class AppSettings(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
