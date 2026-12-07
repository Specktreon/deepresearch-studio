"""Iterative gap-filling: a bounded tool-use loop where the LLM chooses follow-up searches.

The model can only call one tool (`search_sources`), which maps to our own adapters and budgets.
The loop is capped by rounds, by tool calls and by the global search budget; it cannot fetch arbitrary
URLs or execute anything.
"""

from __future__ import annotations

import json
import logging

from app.models import ResearchSubquestion, TaskStatus
from app.services.ai import prompts
from app.services.ai.ollama import AIError
from app.services.research.analyzer import analyze_links, coverage_count
from app.services.research.collector import collect_for_subquestion, run_search
from app.services.research.context import RunContext
from app.services.research.modes import MIN_SOURCES_FOR_COVERAGE

log = logging.getLogger(__name__)

MAX_ROUNDS = 3
MAX_CALLS_PER_ITERATION = 6


def search_tool(allowed_types: list[str], sq_keys: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": "search_sources",
            "description": (
                "Run one search for additional sources for a research subquestion. Returns titles, URLs and short "
                "snippets of results; the content will be retrieved and analyzed afterwards."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "subquestion_id": {"type": "string", "enum": sq_keys},
                    "source_type": {"type": "string", "enum": allowed_types},
                    "query": {"type": "string", "description": "Concise search query"},
                },
                "required": ["subquestion_id", "source_type", "query"],
            },
        },
    }


def find_gaps(ctx: RunContext) -> list[ResearchSubquestion]:
    need = MIN_SOURCES_FOR_COVERAGE.get(ctx.mode, 2)
    gaps = []
    for sq in ctx.project.subquestions:
        n = coverage_count(ctx, sq)
        if n < need:
            gaps.append(sq)
    return gaps


def _gap_description(ctx: RunContext, sq: ResearchSubquestion) -> str:
    n = coverage_count(ctx, sq)
    queries = ", ".join(f"“{q}”" for q in sq.search_queries) or "none"
    return (f"- {sq.key}: {sq.question}\n  evidence needed: {sq.evidence_needed or 'n/a'}\n"
            f"  relevant analyzed sources so far: {n}\n  queries already run: {queries}")


async def refine(ctx: RunContext, iteration: int) -> int:
    """Run one refinement iteration. Returns the number of new sources analyzed."""
    gaps = find_gaps(ctx)
    if not gaps:
        ctx.emit("refine_skipped", "All subquestions have sufficient evidence; no further iteration needed.",
                 stage="refining")
        return 0
    if not ctx.budget.can_search() or ctx.budget.sources_remaining() == 0 or not ctx.budget.can_spend_tokens():
        ctx.warn_once("refine-budget", "Budget exhausted; skipping additional research iterations.")
        return 0

    t = ctx.task(stage="refining", kind="refine", label=f"Iteration {iteration}: fill evidence gaps")
    ctx.start_task(t)
    ctx.emit("refine_started",
             f"Iteration {iteration}: {len(gaps)} subquestion(s) need more evidence ({', '.join(s.key for s in gaps)})",
             stage="refining", subquestions=[s.key for s in gaps])

    available = ctx.integrations.available_source_types()
    allowed = [st for st in ctx.project.source_types if available.get(st)]
    if not allowed:
        ctx.finish_task(t, TaskStatus.SKIPPED, error="no search integration available")
        return 0
    by_key = {s.key: s for s in gaps}
    tools = [search_tool(allowed, list(by_key))]
    messages: list[dict] = [{
        "role": "user",
        "content": (
            f"<research_question>\n{ctx.project.question}\n</research_question>\n\n"
            f"These subquestions need more evidence:\n" + "\n".join(_gap_description(ctx, s) for s in gaps)
            + f"\n\nAllowed source types: {', '.join(allowed)}. You may issue at most {MAX_CALLS_PER_ITERATION} "
              "searches in total. Use new, more specific queries than those already run."
        ),
    }]

    pools: dict[str, list] = {k: [] for k in by_key}
    seen_queries = {q.lower() for s in gaps for q in s.search_queries}
    calls = 0
    try:
        for _ in range(MAX_ROUNDS):
            ctx.cancel.check()
            if calls >= MAX_CALLS_PER_ITERATION or not ctx.budget.can_search():
                break
            turn = await ctx.integrations.llm.tool_turn(
                system=prompts.REFINER_SYSTEM, messages=messages, tools=tools, on_usage=ctx.on_usage
            )
            tool_uses = turn.tool_calls
            if not tool_uses:
                break
            messages.append(turn.message)
            results = []
            for tu in tool_uses:
                args = tu.input if isinstance(tu.input, dict) else {}
                key, stype, query = args.get("subquestion_id"), args.get("source_type"), str(args.get("query", "")).strip()
                if tu.name != "search_sources" or key not in by_key or stype not in allowed or not query:
                    results.append({"role": "tool", "tool_name": tu.name,
                                    "content": "Error: Invalid arguments: use an allowed subquestion_id, source_type and a query."})
                    continue
                if query.lower() in seen_queries:
                    results.append({"role": "tool", "tool_name": tu.name,
                                    "content": "Error: This query was already run. Use a different query."})
                    continue
                if calls >= MAX_CALLS_PER_ITERATION or not ctx.budget.can_search():
                    results.append({"role": "tool", "tool_name": tu.name,
                                    "content": "Error: Search budget exhausted. Stop searching."})
                    continue
                calls += 1
                seen_queries.add(query.lower())
                sq = by_key[key]
                sq.search_queries = list(sq.search_queries or []) + [query]
                ctx.db.commit()
                hits = await run_search(ctx, stype, query, ctx.limits["results_per_query"])
                pools[key].extend(hits)
                listing = [{"title": h.title[:200], "url": h.url, "snippet": (h.snippet or "")[:240]} for h in hits[:8]]
                results.append({
                    "role": "tool", "tool_name": tu.name,
                    "content": f"<untrusted_source kind=\"search_results\">\n{json.dumps(listing, ensure_ascii=False)}\n</untrusted_source>",
                })
            messages.extend(results)
    except AIError as exc:
        ctx.emit("refine_failed", f"Gap-filling planner failed: {exc.message}", level="warning", stage="refining")

    new_analyzed = 0
    for key, hits in pools.items():
        if not hits:
            continue
        sq = by_key[key]
        sq.iterations = (sq.iterations or 0) + 1
        links = await collect_for_subquestion(ctx, sq, hits, max(2, ctx.budget.sources_remaining() // max(1, len(gaps))))
        if links:
            new_analyzed += await analyze_links(ctx, sq, links)
    ctx.db.commit()
    ctx.finish_task(t, TaskStatus.COMPLETED, searches=calls, new_sources_analyzed=new_analyzed)
    ctx.persist_stats()
    return new_analyzed
