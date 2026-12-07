from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.core.errors import NotFoundError
from app.database.session import get_db
from app.models import ProjectSource, ResearchProject, ResearchSource
from app.schemas.api import ExcerptOut, SourceDetail, SourceOut

router = APIRouter(prefix="/api", tags=["sources"])


@router.get("/sources", response_model=list[SourceOut])
def list_library(
    q: str | None = Query(default=None, max_length=200),
    category: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
):
    """Knowledge Library: every source ever retrieved, deduplicated by URL."""
    stmt = select(ResearchSource).order_by(ResearchSource.retrieved_at.desc()).limit(limit)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(ResearchSource.title.ilike(like), ResearchSource.url.ilike(like),
                              ResearchSource.domain.ilike(like), ResearchSource.snippet.ilike(like)))
    if category:
        stmt = stmt.where(ResearchSource.category == category)
    out = []
    for src in db.execute(stmt).scalars():
        item = ser.source_out(src)
        n = db.execute(select(func.count()).select_from(ProjectSource).where(ProjectSource.source_id == src.id)).scalar_one()
        item.extra = {**item.extra, "project_count": n}
        out.append(item)
    return out


@router.get("/sources/{source_id}", response_model=SourceDetail)
def get_source(source_id: str, project_id: str | None = None, db: Session = Depends(get_db)):
    """Source details. With project_id, includes that project's analysis, excerpts and linked claims."""
    src = db.get(ResearchSource, source_id)
    if src is None:
        raise NotFoundError("Source not found")
    links = db.execute(select(ProjectSource).where(ProjectSource.source_id == src.id)).scalars().all()
    link = next((l for l in links if l.project_id == project_id), None) if project_id else None
    sq_key = None
    if link and link.subquestion_id:
        p = db.get(ResearchProject, link.project_id)
        sq_key = next((s.key for s in p.subquestions if s.id == link.subquestion_id), None)
    base = ser.source_out(src, link, sq_key)
    detail = SourceDetail(**base.model_dump())
    detail.content_preview = (src.content or "")[:6000] or None
    projects = []
    for l in links:
        p = db.get(ResearchProject, l.project_id)
        if p:
            projects.append({"id": p.id, "title": p.title, "citation_key": l.citation_key, "status": p.status})
    detail.projects = projects
    if link:
        detail.excerpts = [ExcerptOut.model_validate(e) for e in link.excerpts]
        detail.raw_claims = link.raw_claims or []
        p = db.get(ResearchProject, link.project_id)
        sq_map = {s.id: s.key for s in p.subquestions}
        detail.claims = [ser.claim_out(c, sq_map) for c in ser.claims_for_link(db, link)]
    return detail
