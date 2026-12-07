from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    ClaimEvidence,
    EvidenceClaim,
    ProjectSource,
    ResearchProject,
    ResearchReport,
    ResearchSource,
)
from app.schemas.api import (
    ClaimEvidenceOut,
    ClaimOut,
    ProgressOut,
    ProjectDetail,
    ProjectSummary,
    SourceOut,
    SubquestionOut,
    TaskOut,
)
from app.services.research.engine import progress_for


def project_summary(db: Session, p: ResearchProject) -> ProjectSummary:
    count = db.execute(select(func.count()).select_from(ProjectSource).where(ProjectSource.project_id == p.id)).scalar_one()
    has_report = db.execute(select(ResearchReport.id).where(ResearchReport.project_id == p.id)).first() is not None
    data = ProjectSummary.model_validate(p)
    data.has_report = has_report
    data.source_count = count
    return data


def project_detail(db: Session, p: ResearchProject) -> ProjectDetail:
    summary = project_summary(db, p)
    return ProjectDetail(
        **summary.model_dump(),
        instructions=p.instructions,
        plan=p.plan,
        warnings=p.warnings or [],
        started_at=p.started_at,
        subquestions=[SubquestionOut.model_validate(s) for s in p.subquestions],
        tasks=[TaskOut.model_validate(t) for t in p.tasks],
        progress=ProgressOut(**progress_for(list(p.tasks))),
    )


def source_out(src: ResearchSource, link: ProjectSource | None = None, sq_key: str | None = None) -> SourceOut:
    data = SourceOut(
        id=src.id,
        url=src.url,
        title=src.title,
        domain=src.domain,
        category=src.category,
        provider=src.provider,
        authors=src.authors or [],
        published_date=src.published_date,
        retrieved_at=src.retrieved_at,
        content_basis=src.content_basis,
        content_chars=src.content_chars or 0,
        fetch_status=src.fetch_status,
        fetch_error=src.fetch_error,
        snippet=src.snippet,
        extra=src.extra or {},
    )
    if link is not None:
        data.project_source_id = link.id
        data.citation_key = link.citation_key
        data.status = link.status
        data.relevance = link.relevance
        data.authority = link.authority
        data.summary = link.summary
        data.key_points = link.key_points or []
        data.limitations = link.limitations
        data.subquestion_key = sq_key
        data.reused_from_library = link.reused_from_library
    return data


def project_sources(db: Session, p: ResearchProject) -> list[SourceOut]:
    sq_key = {s.id: s.key for s in p.subquestions}
    links = db.execute(select(ProjectSource).where(ProjectSource.project_id == p.id)).scalars().all()
    links = sorted(links, key=lambda l: int(l.citation_key[1:]) if l.citation_key[1:].isdigit() else 0)
    return [source_out(l.source, l, sq_key.get(l.subquestion_id)) for l in links]


def claim_out(c: EvidenceClaim, sq_key: dict[str, str]) -> ClaimOut:
    evidence = []
    for e in c.evidence:
        link: ProjectSource = e.project_source
        evidence.append(ClaimEvidenceOut(citation_key=link.citation_key, source_id=link.source_id, stance=e.stance,
                                         excerpt=e.excerpt, excerpt_verified=e.excerpt_verified))
    return ClaimOut(
        id=c.id,
        claim_key=c.claim_key,
        text=c.text,
        subquestion_key=sq_key.get(c.subquestion_id) if c.subquestion_id else None,
        claim_nature=c.claim_nature,
        evidence_strength=c.evidence_strength,
        confidence=c.confidence,
        independent_sources=c.independent_sources,
        supporting_source_keys=c.supporting_source_keys or [],
        contradicting_source_keys=c.contradicting_source_keys or [],
        contradictions=c.contradictions,
        notes=c.notes,
        evidence=evidence,
    )


def project_claims(db: Session, p: ResearchProject) -> list[ClaimOut]:
    sq_key = {s.id: s.key for s in p.subquestions}
    claims = sorted(p.claims, key=lambda c: int(c.claim_key[1:]) if c.claim_key[1:].isdigit() else 0)
    return [claim_out(c, sq_key) for c in claims]


def claims_for_link(db: Session, link: ProjectSource) -> list[EvidenceClaim]:
    return list(db.execute(
        select(EvidenceClaim).join(ClaimEvidence, ClaimEvidence.claim_id == EvidenceClaim.id)
        .where(ClaimEvidence.project_source_id == link.id).distinct()
    ).scalars())
