"""The research workflow: a fixed sequence of stages with checkpoints, budgets and cancellation.

    planning -> searching/collecting/analyzing (per subquestion) -> refining (bounded iterations)
             -> verifying -> reporting -> completed

Every stage is resumable: completed work is detected from the database and skipped, so an interrupted
or failed project can be resumed without repeating finished steps.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy.orm import Session

from app.models import ProjectStatus, ResearchProject, ResearchTask, TaskStatus, utcnow
from app.services.ai.ollama import AIError, AINotConfigured
from app.services.integrations import Integrations
from app.services.reporting.reporter import run_report
from app.services.research import analyzer, collector, planner, refiner
from app.services.research.context import Budget, CancelToken, ResearchCancelled, RunContext
from app.services.research.modes import get_runtime_settings
from app.services.verification.verifier import run_verification

log = logging.getLogger(__name__)

STAGES = ["planning", "searching", "collecting", "analyzing", "refining", "verifying", "reporting"]


def build_context(db: Session, project: ResearchProject, integrations: Integrations, cancel: CancelToken) -> RunContext:
    rt = get_runtime_settings(db)
    limits = rt["mode_limits"][project.mode]
    stats = project.stats or {}
    budget = Budget(
        max_search_calls=limits["max_search_calls"],
        max_sources=limits["max_sources"],
        token_budget=limits["token_budget"],
        max_runtime_seconds=limits["max_runtime_seconds"],
        # Resumed runs continue counting against the same budget.
        searches_used=int(stats.get("searches_used", 0)),
        sources_used=len(project.project_sources),
        input_tokens=int(stats.get("input_tokens", 0)),
        output_tokens=int(stats.get("output_tokens", 0)),
    )
    return RunContext(db=db, project=project, integrations=integrations, limits=limits, budget=budget,
                      cancel=cancel, max_document_chars=rt["max_document_chars"])


def _reset_stale_tasks(ctx: RunContext) -> None:
    for t in ctx.project.tasks:
        if t.status in (TaskStatus.RUNNING, TaskStatus.FAILED, TaskStatus.CANCELLED):
            t.status = TaskStatus.PENDING
            t.error = None
    ctx.db.commit()


def _cancel_open_tasks(ctx: RunContext, status: str) -> None:
    for t in ctx.project.tasks:
        if t.status in (TaskStatus.RUNNING, TaskStatus.PENDING):
            t.status = status
            t.finished_at = utcnow()
    ctx.db.commit()


def _precreate_tasks(ctx: RunContext) -> None:
    """Create the known task list up front so progress reflects the real remaining work."""
    for sq in ctx.project.subquestions:
        ctx.task(stage="searching", kind="search", label=f"{sq.key}: search sources", subquestion_id=sq.id)
        ctx.task(stage="collecting", kind="collect", label=f"{sq.key}: retrieve and store sources", subquestion_id=sq.id)
        ctx.task(stage="analyzing", kind="analyze", label=f"{sq.key}: analyze sources", subquestion_id=sq.id)
    ctx.task(stage="verifying", kind="verify", label="Cross-check evidence and verify claims")
    ctx.task(stage="reporting", kind="report", label="Generate research report")


async def run_research(db: Session, project_id: str, integrations: Integrations, cancel: CancelToken) -> None:
    project = db.get(ResearchProject, project_id)
    if project is None:
        return
    ctx = build_context(db, project, integrations, cancel)
    resumed = project.started_at is not None
    project.status = ProjectStatus.RUNNING
    project.error = None
    project.started_at = project.started_at or utcnow()
    db.commit()
    _reset_stale_tasks(ctx)
    ctx.emit("run_started", "Resuming research" if resumed else "Research started", level="info", stage="planning",
             mode=project.mode)

    try:
        if not integrations.llm.is_configured():
            raise AINotConfigured()
        available = integrations.available_source_types()
        usable = [t for t in project.source_types if available.get(t)]
        for t in project.source_types:
            if not available.get(t):
                ctx.warn_once(f"type-{t}", f"Source category '{t}' is unavailable: its integration is not configured.")
        if not usable:
            raise AIError("None of the selected source categories has a configured integration. "
                          "Select at least one available source category.")

        # ---------------- Stage 1: planning
        if not project.plan:
            ctx.set_stage("planning", "Generating research plan")
            t = ctx.task(stage="planning", kind="plan", label="Generate research plan")
            ctx.start_task(t)
            plan = await planner.run_planner(ctx)
            planner.persist_plan(ctx, plan)
            ctx.finish_task(t, TaskStatus.COMPLETED, subquestions=len(plan.subquestions))
            ctx.emit("plan_created", f"Research plan generated with {len(plan.subquestions)} subquestion(s)",
                     level="success", stage="planning", plan=plan.model_dump())
        ctx.cancel.check()
        _precreate_tasks(ctx)

        # ---------------- Stages 2-3: execute + analyze, one subquestion at a time
        n_sq = len(project.subquestions)
        for sq in project.subquestions:
            ctx.cancel.check()
            if sq.status in ("analyzed", "completed"):
                continue
            if ctx.budget.time_exhausted():
                ctx.warn_once("time-budget", "Time limit approaching; moving on to verification with the evidence collected.")
                break
            project.stage = "searching"
            db.commit()
            search_task = ctx.task(stage="searching", kind="search", label=f"{sq.key}: search sources", subquestion_id=sq.id)
            if search_task.status != TaskStatus.COMPLETED:
                await collector.execute_subquestion(ctx, sq, n_sq)
            project.stage = "analyzing"
            db.commit()
            await analyzer.analyze_subquestion(ctx, sq)
        iterations_done = int((project.stats or {}).get("iterations_done", 1))
        ctx.persist_stats(iterations_done=iterations_done)

        # ---------------- Iterative refinement (bounded)
        max_iter = ctx.limits["max_iterations"]
        while iterations_done < max_iter:
            ctx.cancel.check()
            if ctx.budget.time_exhausted() or not ctx.budget.can_search():
                break
            ctx.set_stage("refining", f"Checking evidence coverage (iteration {iterations_done + 1} of {max_iter})")
            if not refiner.find_gaps(ctx):
                ctx.emit("refine_skipped", "Evidence coverage is sufficient; no further iteration needed.",
                         stage="refining")
                break
            await refiner.refine(ctx, iterations_done + 1)
            iterations_done += 1
            ctx.persist_stats(iterations_done=iterations_done)

        # ---------------- Stage 4: verification
        ctx.cancel.check()
        ctx.set_stage("verifying", "Cross-checking evidence across sources")
        await run_verification(ctx)
        db.refresh(project)

        # ---------------- Stage 5: report
        ctx.cancel.check()
        ctx.set_stage("reporting", "Generating research report")
        await run_report(ctx)

        project.status = ProjectStatus.COMPLETED
        project.stage = "completed"
        project.completed_at = utcnow()
        _cancel_open_tasks(ctx, TaskStatus.SKIPPED)
        ctx.persist_stats()
        ctx.emit("completed", "Research completed — report is ready", level="success", stage="completed")
    except (ResearchCancelled, asyncio.CancelledError):
        db.rollback()
        project.status = ProjectStatus.CANCELLED
        project.error = "Cancelled by user"
        _cancel_open_tasks(ctx, TaskStatus.CANCELLED)
        ctx.persist_stats()
        ctx.emit("cancelled", "Research cancelled. You can resume it later.", level="warning")
    except AIError as exc:
        db.rollback()
        _fail(ctx, exc.message)
    except Exception as exc:  # noqa: BLE001 - last-resort guard so the project never stays "running"
        log.exception("Research run %s crashed", project_id)
        db.rollback()
        _fail(ctx, f"Unexpected error: {type(exc).__name__}: {exc}"[:500])


def _fail(ctx: RunContext, message: str) -> None:
    ctx.project.status = ProjectStatus.FAILED
    ctx.project.error = message
    for t in ctx.project.tasks:
        if t.status == TaskStatus.RUNNING:
            t.status = TaskStatus.FAILED
            t.error = message
            t.finished_at = utcnow()
    ctx.persist_stats()
    ctx.emit("failed", f"Research failed: {message}", level="error")


def progress_for(tasks: list[ResearchTask]) -> dict:
    """Progress derived from actual workflow tasks (no invented percentages)."""
    total = len(tasks)
    done = sum(1 for t in tasks if t.status in (TaskStatus.COMPLETED, TaskStatus.SKIPPED))
    failed = sum(1 for t in tasks if t.status == TaskStatus.FAILED)
    running = sum(1 for t in tasks if t.status == TaskStatus.RUNNING)
    stages = []
    for st in STAGES:
        ts = [t for t in tasks if t.stage == st]
        if not ts:
            stages.append({"stage": st, "status": "pending", "total": 0, "completed": 0})
            continue
        if any(t.status == TaskStatus.RUNNING for t in ts):
            status = "running"
        elif all(t.status in (TaskStatus.COMPLETED, TaskStatus.SKIPPED) for t in ts):
            status = "completed"
        elif any(t.status == TaskStatus.FAILED for t in ts):
            status = "failed"
        elif any(t.status == TaskStatus.CANCELLED for t in ts):
            status = "cancelled"
        elif any(t.status in (TaskStatus.COMPLETED,) for t in ts):
            status = "running"
        else:
            status = "pending"
        stages.append({"stage": st, "status": status, "total": len(ts),
                       "completed": sum(1 for t in ts if t.status in (TaskStatus.COMPLETED, TaskStatus.SKIPPED))})
    return {"total_tasks": total, "completed_tasks": done, "failed_tasks": failed, "running_tasks": running,
            "stages": stages}
