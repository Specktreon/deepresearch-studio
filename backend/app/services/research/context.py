"""Run context: budgets, cancellation, event emission and task bookkeeping for one research run."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ResearchEvent, ResearchProject, ResearchTask, TaskStatus, utcnow
from app.services.integrations import Integrations

log = logging.getLogger(__name__)


class ResearchCancelled(Exception):
    pass


class BudgetExhausted(Exception):
    pass


class CancelToken:
    def __init__(self) -> None:
        self._event = asyncio.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def check(self) -> None:
        if self._event.is_set():
            raise ResearchCancelled()


@dataclass
class Budget:
    """Hard limits for one run. Every external call is checked against these before it happens."""

    max_search_calls: int
    max_sources: int
    token_budget: int
    max_runtime_seconds: int
    searches_used: int = 0
    sources_used: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    started: float = field(default_factory=time.monotonic)

    # Fraction of the token budget kept back so the report can always be written.
    report_reserve: float = 0.2

    @property
    def tokens_used(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def add_usage(self, inp: int, out: int) -> None:
        self.input_tokens += inp
        self.output_tokens += out

    def can_search(self) -> bool:
        return self.searches_used < self.max_search_calls and not self.time_exhausted()

    def use_search(self) -> None:
        if self.searches_used >= self.max_search_calls:
            raise BudgetExhausted("search call limit reached")
        self.searches_used += 1

    def sources_remaining(self) -> int:
        return max(0, self.max_sources - self.sources_used)

    def time_exhausted(self, reserve_fraction: float = 0.15) -> bool:
        """True once research should stop so verification/reporting still fit in the time limit."""
        return self.elapsed > self.max_runtime_seconds * (1 - reserve_fraction)

    def can_spend_tokens(self, *, for_report: bool = False) -> bool:
        limit = self.token_budget if for_report else self.token_budget * (1 - self.report_reserve)
        return self.tokens_used < limit

    def snapshot(self) -> dict:
        return {
            "searches_used": self.searches_used,
            "max_search_calls": self.max_search_calls,
            "sources_used": self.sources_used,
            "max_sources": self.max_sources,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "token_budget": self.token_budget,
            "elapsed_seconds": round(self.elapsed, 1),
            "max_runtime_seconds": self.max_runtime_seconds,
        }


class RunContext:
    def __init__(
        self,
        *,
        db: Session,
        project: ResearchProject,
        integrations: Integrations,
        limits: dict,
        budget: Budget,
        cancel: CancelToken,
        max_document_chars: int,
    ) -> None:
        self.db = db
        self.project = project
        self.integrations = integrations
        self.limits = limits
        self.budget = budget
        self.cancel = cancel
        self.max_document_chars = max_document_chars
        self._task_counter = self._max_task_order()
        self.warned: set[str] = set()

    @property
    def mode(self) -> str:
        return self.project.mode

    # ------------------------------------------------------------- events
    def emit(self, type_: str, message: str, *, level: str = "info", stage: str | None = None, **data) -> None:
        evt = ResearchEvent(
            project_id=self.project.id,
            type=type_,
            level=level,
            stage=stage or self.project.stage,
            message=message[:2000],
            data=data,
        )
        self.db.add(evt)
        self.db.commit()
        log.info("[%s] %s %s: %s", self.project.id[:8], level.upper(), type_, message)

    def warn_once(self, key: str, message: str, **data) -> None:
        if key in self.warned:
            return
        self.warned.add(key)
        warnings = list(self.project.warnings or [])
        if message not in warnings:
            warnings.append(message)
            self.project.warnings = warnings
        self.emit("warning", message, level="warning", **data)

    def on_usage(self, inp: int, out: int) -> None:
        self.budget.add_usage(inp, out)

    def persist_stats(self, **extra) -> None:
        stats = dict(self.project.stats or {})
        stats.update(self.budget.snapshot())
        stats.update(extra)
        self.project.stats = stats
        self.db.commit()

    def set_stage(self, stage: str, message: str) -> None:
        self.project.stage = stage
        self.db.commit()
        self.emit("stage_started", message, stage=stage)

    # ------------------------------------------------------------- tasks
    def _max_task_order(self) -> int:
        rows = self.db.execute(
            select(ResearchTask.order_index).where(ResearchTask.project_id == self.project.id)
        ).scalars().all()
        return max(rows, default=0)

    def task(self, *, stage: str, kind: str, label: str, subquestion_id: str | None = None) -> ResearchTask:
        """Get-or-create a task (idempotent, so resumed runs reuse existing rows)."""
        existing = self.db.execute(
            select(ResearchTask).where(
                ResearchTask.project_id == self.project.id,
                ResearchTask.kind == kind,
                ResearchTask.label == label,
                ResearchTask.subquestion_id.is_(None) if subquestion_id is None
                else ResearchTask.subquestion_id == subquestion_id,
            )
        ).scalars().first()
        if existing:
            return existing
        self._task_counter += 1
        t = ResearchTask(
            project_id=self.project.id,
            subquestion_id=subquestion_id,
            stage=stage,
            kind=kind,
            label=label[:500],
            order_index=self._task_counter,
        )
        self.db.add(t)
        self.db.commit()
        return t

    def start_task(self, t: ResearchTask) -> None:
        t.status = TaskStatus.RUNNING
        t.started_at = utcnow()
        t.error = None
        self.db.commit()
        self.emit("task_update", t.label, stage=t.stage, task_id=t.id, status=t.status)

    def finish_task(self, t: ResearchTask, status: str = TaskStatus.COMPLETED, *, error: str | None = None, **detail) -> None:
        t.status = status
        t.finished_at = utcnow()
        t.error = error
        if detail:
            t.detail = {**(t.detail or {}), **detail}
        self.db.commit()
        self.emit(
            "task_update",
            t.label if not error else f"{t.label}: {error}",
            level="error" if status == TaskStatus.FAILED else "info",
            stage=t.stage,
            task_id=t.id,
            status=status,
        )
