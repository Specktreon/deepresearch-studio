"""Stage 1: research planner."""

from __future__ import annotations

import re

from app.models import ResearchSubquestion
from app.schemas.ai import ResearchPlan
from app.services.ai import prompts
from app.services.research.context import RunContext

_VALID_TYPES = {"web", "academic", "github", "docs"}


def normalize_plan(plan: ResearchPlan, *, allowed_types: list[str], max_subquestions: int) -> ResearchPlan:
    """Enforce limits and allowed source types on a model-produced plan, renumbering IDs."""
    allowed = [t for t in allowed_types if t in _VALID_TYPES] or ["web"]
    cleaned = []
    seen_questions: set[str] = set()
    for sq in plan.subquestions:
        q = sq.question.strip()
        key = re.sub(r"\W+", " ", q.lower()).strip()
        if not q or key in seen_questions:
            continue
        seen_questions.add(key)
        types = [t for t in dict.fromkeys(sq.source_types) if t in allowed] or list(allowed)
        queries = [" ".join(x.split())[:300] for x in sq.search_queries if x and x.strip()]
        queries = list(dict.fromkeys(queries)) or [q[:300]]
        cleaned.append(sq.model_copy(update={"question": q, "source_types": types, "search_queries": queries}))
    # Keep the most important subquestions if the model produced too many.
    order = {"high": 0, "medium": 1, "low": 2}
    if len(cleaned) > max_subquestions:
        ranked = sorted(enumerate(cleaned), key=lambda p: (order.get(p[1].priority, 1), p[0]))[:max_subquestions]
        cleaned = [sq for _, sq in sorted(ranked, key=lambda p: p[0])]
    for i, sq in enumerate(cleaned, start=1):
        sq.id = f"SQ{i}"
    return plan.model_copy(update={"subquestions": cleaned})


async def run_planner(ctx: RunContext) -> ResearchPlan:
    p = ctx.project
    max_sq = ctx.limits["max_subquestions"]
    plan = await ctx.integrations.llm.structured(
        system=prompts.PLANNER_SYSTEM,
        prompt=prompts.planner_prompt(p.question, p.instructions, p.mode, max_sq, list(p.source_types)),
        schema=ResearchPlan,
        max_tokens=8_000,
        on_usage=ctx.on_usage,
    )
    plan = normalize_plan(plan, allowed_types=list(p.source_types), max_subquestions=max_sq)
    if not plan.subquestions:
        # The model must produce something usable; fall back to the question itself.
        from app.schemas.ai import PlannedSubquestion

        plan.subquestions = [
            PlannedSubquestion(
                id="SQ1", question=p.question, priority="high", source_types=list(p.source_types),
                search_queries=[p.question[:300]], evidence_needed="Direct evidence answering the question",
            )
        ]
    return plan


def persist_plan(ctx: RunContext, plan: ResearchPlan) -> None:
    p = ctx.project
    p.plan = plan.model_dump()
    if p.title.strip() == "" or p.stats.get("auto_title", True):
        p.title = plan.research_title[:300] or p.title
    for existing in list(p.subquestions):
        ctx.db.delete(existing)
    ctx.db.flush()
    for i, sq in enumerate(plan.subquestions):
        ctx.db.add(
            ResearchSubquestion(
                project_id=p.id,
                key=sq.id,
                question=sq.question,
                priority=sq.priority,
                source_types=sq.source_types,
                search_queries=sq.search_queries,
                evidence_needed=sq.evidence_needed,
                order_index=i,
            )
        )
    ctx.db.commit()
    ctx.db.refresh(p)
