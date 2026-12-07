from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api import serializers as ser
from app.core.errors import AppError, ConflictError, NotFoundError
from app.database.session import SessionLocal, get_db
from app.models import EvidenceClaim, ProjectSource, ProjectStatus, ResearchEvent, ResearchProject, ResearchReport
from app.schemas.api import (
    ClaimOut,
    DashboardStats,
    EventOut,
    ProjectDetail,
    ProjectSummary,
    ReportOut,
    ResearchCreate,
    ResearchUpdate,
    SourceOut,
)
from app.services.integrations import build_integrations
from app.services.research.runner import runner

router = APIRouter(prefix="/api", tags=["research"])




def _get_project(db: Session, project_id: str) -> ResearchProject:
    p = db.get(ResearchProject, project_id)
    if p is None:
        raise NotFoundError("Research project not found")
    return p


def _ensure_can_start(p: ResearchProject) -> None:
    ig = build_integrations()
    if not ig.llm.is_configured():
        raise AppError("Ollama is not configured on the server (OLLAMA_BASE_URL). Set it in .env and restart the backend.",
                       code="integration_not_configured", status_code=400)
    available = ig.available_source_types()
    if not any(available.get(t) for t in p.source_types):
        raise AppError("None of the selected source categories has a configured integration. Check "
                       "ALLOW_DIRECT_FETCH and the backend logs.", code="integration_not_configured")


@router.post("/research", response_model=ProjectDetail, status_code=201)
async def create_research(body: ResearchCreate, db: Session = Depends(get_db)):
    title = body.title or (body.question[:120] + ("…" if len(body.question) > 120 else ""))
    p = ResearchProject(
        title=title,
        question=body.question,
        instructions=body.instructions,
        mode=body.mode,
        source_types=body.source_types,
        status=ProjectStatus.DRAFT,
        stats={"auto_title": body.title is None},
    )
    db.add(p)
    db.commit()
    if body.start:
        _ensure_can_start(p)
        p.status = ProjectStatus.QUEUED
        db.commit()
        runner.start(p.id)
    db.refresh(p)
    return ser.project_detail(db, p)


@router.get("/research", response_model=list[ProjectSummary])
def list_research(
    q: str | None = Query(default=None, max_length=200),
    status: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    stmt = select(ResearchProject).order_by(ResearchProject.created_at.desc()).limit(limit)
    if q:
        like = f"%{q.strip()}%"
        report_match = select(ResearchReport.project_id).where(ResearchReport.markdown.ilike(like))
        stmt = stmt.where(or_(ResearchProject.title.ilike(like), ResearchProject.question.ilike(like),
                              ResearchProject.id.in_(report_match)))
    if status:
        stmt = stmt.where(ResearchProject.status == status)
    return [ser.project_summary(db, p) for p in db.execute(stmt).scalars()]


@router.get("/dashboard", response_model=DashboardStats)
def dashboard(db: Session = Depends(get_db)):
    def count(stmt) -> int:
        return db.execute(stmt).scalar_one()

    total = count(select(func.count()).select_from(ResearchProject))
    by_status = dict(db.execute(select(ResearchProject.status, func.count()).group_by(ResearchProject.status)).all())
    from app.models import ResearchSource

    return DashboardStats(
        total_projects=total,
        completed_projects=by_status.get(ProjectStatus.COMPLETED, 0),
        running_projects=by_status.get(ProjectStatus.RUNNING, 0) + by_status.get(ProjectStatus.QUEUED, 0),
        failed_projects=by_status.get(ProjectStatus.FAILED, 0),
        sources_analyzed=count(select(func.count()).select_from(ProjectSource).where(ProjectSource.status == "analyzed")),
        library_sources=count(select(func.count()).select_from(ResearchSource)),
        claims_recorded=count(select(func.count()).select_from(EvidenceClaim)),
    )


@router.get("/research/{project_id}", response_model=ProjectDetail)
def get_research(project_id: str, db: Session = Depends(get_db)):
    return ser.project_detail(db, _get_project(db, project_id))


@router.patch("/research/{project_id}", response_model=ProjectDetail)
def rename_research(project_id: str, body: ResearchUpdate, db: Session = Depends(get_db)):
    p = _get_project(db, project_id)
    p.title = body.title
    p.stats = {**(p.stats or {}), "auto_title": False}
    if p.report:
        p.report.title = body.title
    db.commit()
    return ser.project_detail(db, p)


@router.post("/research/{project_id}/start", response_model=ProjectDetail)
async def start_research(project_id: str, db: Session = Depends(get_db)):
    """Start a draft project, or resume a failed/cancelled/interrupted one from its last checkpoint."""
    p = _get_project(db, project_id)
    if runner.is_running(project_id):
        raise ConflictError("Research is already running")
    if p.status == ProjectStatus.COMPLETED:
        raise ConflictError("This research is already completed")
    _ensure_can_start(p)
    p.status = ProjectStatus.QUEUED
    p.error = None
    db.commit()
    runner.start(p.id)
    db.refresh(p)
    return ser.project_detail(db, p)


@router.post("/research/{project_id}/cancel", response_model=ProjectDetail)
async def cancel_research(project_id: str, db: Session = Depends(get_db)):
    p = _get_project(db, project_id)
    if not runner.cancel(project_id):
        if p.status in ProjectStatus.ACTIVE:
            # Orphaned state (e.g. after restart): mark it so it can be resumed.
            p.status = ProjectStatus.CANCELLED
            db.commit()
        else:
            raise ConflictError("Research is not running")
    db.refresh(p)
    return ser.project_detail(db, p)


@router.delete("/research/{project_id}", status_code=204)
def delete_research(project_id: str, db: Session = Depends(get_db)):
    p = _get_project(db, project_id)
    if runner.is_running(project_id):
        raise ConflictError("Cancel the running research before deleting it")
    db.delete(p)
    db.commit()
    return Response(status_code=204)


@router.get("/research/{project_id}/sources", response_model=list[SourceOut])
def research_sources(project_id: str, db: Session = Depends(get_db)):
    return ser.project_sources(db, _get_project(db, project_id))


@router.get("/research/{project_id}/claims", response_model=list[ClaimOut])
def research_claims(project_id: str, db: Session = Depends(get_db)):
    return ser.project_claims(db, _get_project(db, project_id))


@router.get("/research/{project_id}/report", response_model=ReportOut)
def research_report(project_id: str, db: Session = Depends(get_db)):
    p = _get_project(db, project_id)
    r = p.report
    if r is None:
        raise NotFoundError("No report has been generated for this project yet")
    return ReportOut(
        id=r.id, project_id=p.id, title=r.title, markdown=r.markdown, executive_summary=r.executive_summary,
        cited_keys=r.cited_keys or [], citation_check=r.citation_check or {}, model=r.model,
        evidence_sufficient=r.evidence_sufficient, created_at=r.created_at, updated_at=r.updated_at,
        sources=ser.project_sources(db, p), claims=ser.project_claims(db, p),
    )


@router.get("/research/{project_id}/report.md")
def research_report_markdown(project_id: str, db: Session = Depends(get_db)):
    p = _get_project(db, project_id)
    if p.report is None:
        raise NotFoundError("No report has been generated for this project yet")
    safe = "".join(ch if ch.isalnum() or ch in "-_ " else "_" for ch in p.title)[:80].strip() or "report"
    return Response(content=p.report.markdown, media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{safe}.md"'})


@router.get("/research/{project_id}/events/history", response_model=list[EventOut])
def research_event_history(project_id: str, after: int = 0, limit: int = Query(500, le=2000),
                           db: Session = Depends(get_db)):
    _get_project(db, project_id)
    rows = db.execute(select(ResearchEvent).where(ResearchEvent.project_id == project_id, ResearchEvent.id > after)
                      .order_by(ResearchEvent.id).limit(limit)).scalars()
    return [EventOut.model_validate(e) for e in rows]


@router.get("/research/{project_id}/events")
async def research_events(project_id: str, request: Request, after: int = 0):
    """Server-Sent Events stream of research events. Supports Last-Event-ID for reconnection."""
    with SessionLocal() as db:
        _get_project(db, project_id)
    last_id = after
    header = request.headers.get("last-event-id")
    if header and header.isdigit():
        last_id = max(last_id, int(header))

    async def stream():
        nonlocal last_id
        idle_ticks = 0
        yield "retry: 3000\n\n"
        while True:
            if await request.is_disconnected():
                break
            # Checked before reading so no event written by a finishing run can be missed.
            was_running = runner.is_running(project_id)
            with SessionLocal() as db:
                rows = db.execute(
                    select(ResearchEvent).where(ResearchEvent.project_id == project_id, ResearchEvent.id > last_id)
                    .order_by(ResearchEvent.id).limit(200)
                ).scalars().all()
                project = db.get(ResearchProject, project_id)
                status = project.status if project else None
            for e in rows:
                last_id = e.id
                payload = EventOut.model_validate(e).model_dump(mode="json")
                yield f"id: {e.id}\nevent: research\ndata: {json.dumps(payload)}\n\n"
            if rows:
                idle_ticks = 0
            else:
                idle_ticks += 1
                if idle_ticks % 15 == 0:
                    yield ": keep-alive\n\n"
            if status is None or (not rows and not was_running and status not in ProjectStatus.ACTIVE):
                yield f"event: end\ndata: {json.dumps({'status': status})}\n\n"
                break
            await asyncio.sleep(0.8)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"})
