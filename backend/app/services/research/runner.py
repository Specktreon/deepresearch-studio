"""In-process job manager for research runs (start, cancel, concurrency limit, crash recovery)."""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import ConflictError
from app.database.session import SessionLocal
from app.models import ProjectStatus, ResearchEvent, ResearchProject, ResearchTask, TaskStatus, utcnow
from app.services.integrations import build_integrations
from app.services.research.context import CancelToken
from app.services.research.engine import run_research
from app.services.research.modes import get_runtime_settings

log = logging.getLogger(__name__)


class ResearchRunner:
    def __init__(self) -> None:
        self._jobs: dict[str, tuple[asyncio.Task, CancelToken]] = {}
        self._semaphore: asyncio.Semaphore | None = None

    def _sem(self) -> asyncio.Semaphore:
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(get_settings().max_concurrent_jobs)
        return self._semaphore

    def is_running(self, project_id: str) -> bool:
        job = self._jobs.get(project_id)
        return job is not None and not job[0].done()

    def start(self, project_id: str) -> None:
        if self.is_running(project_id):
            raise ConflictError("Research is already running for this project")
        token = CancelToken()
        task = asyncio.create_task(self._run(project_id, token), name=f"research-{project_id}")
        self._jobs[project_id] = (task, token)

    async def _run(self, project_id: str, token: CancelToken) -> None:
        db = SessionLocal()
        try:
            project = db.get(ResearchProject, project_id)
            if project is None:
                return
            if self._sem().locked():
                db.add(ResearchEvent(project_id=project_id, type="queued", level="info", stage="queued",
                                     message="Waiting for another research run to finish", data={}))
                db.commit()
            async with self._sem():
                if token.cancelled:
                    project.status = ProjectStatus.CANCELLED
                    db.commit()
                    return
                limits = get_runtime_settings(db)["mode_limits"][project.mode]
                hard_timeout = limits["max_runtime_seconds"] + 600
                try:
                    await asyncio.wait_for(run_research(db, project_id, build_integrations(), token), hard_timeout)
                except TimeoutError:
                    db.rollback()
                    project = db.get(ResearchProject, project_id)
                    project.status = ProjectStatus.FAILED
                    project.error = "Hard time limit exceeded"
                    db.add(ResearchEvent(project_id=project_id, type="failed", level="error", stage=project.stage,
                                         message="Research stopped: hard time limit exceeded", data={}))
                    db.commit()
        except Exception:  # pragma: no cover - defensive
            log.exception("Runner crashed for %s", project_id)
        finally:
            db.close()
            self._jobs.pop(project_id, None)

    def cancel(self, project_id: str) -> bool:
        job = self._jobs.get(project_id)
        if not job:
            return False
        task, token = job
        token.cancel()
        # Interrupt any in-flight network call; the engine records the cancellation.
        task.cancel()
        return True

    async def shutdown(self) -> None:
        for pid in list(self._jobs):
            self.cancel(pid)
        tasks = [t for t, _ in self._jobs.values()]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


runner = ResearchRunner()


def recover_interrupted() -> int:
    """On startup, mark runs left 'running' by a previous process as interrupted (resumable)."""
    db = SessionLocal()
    try:
        rows = db.execute(
            select(ResearchProject).where(ResearchProject.status.in_(list(ProjectStatus.ACTIVE)))
        ).scalars().all()
        for p in rows:
            p.status = ProjectStatus.INTERRUPTED
            p.error = "The server stopped while this research was running. Resume to continue."
            for t in db.execute(select(ResearchTask).where(ResearchTask.project_id == p.id,
                                                           ResearchTask.status == TaskStatus.RUNNING)).scalars():
                t.status = TaskStatus.CANCELLED
                t.finished_at = utcnow()
            db.add(ResearchEvent(project_id=p.id, type="interrupted", level="warning", stage=p.stage,
                                 message="Research was interrupted by a server restart", data={}))
        db.commit()
        return len(rows)
    finally:
        db.close()
