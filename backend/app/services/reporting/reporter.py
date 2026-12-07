"""Stage 5: report generation with citation validation."""

from __future__ import annotations

import json
import logging

from sqlalchemy import select

from app.models import ProjectSource, ResearchReport, TaskStatus
from app.services.ai import prompts
from app.services.reporting.citations import (
    build_references,
    extract_section,
    extract_title,
    validate_citations,
)
from app.services.research.context import RunContext
from app.services.research.modes import LENGTH_HINTS

log = logging.getLogger(__name__)


def _source_record(link: ProjectSource) -> dict:
    s = link.source
    return {
        "title": s.title,
        "url": s.url,
        "domain": s.domain,
        "authors": s.authors or [],
        "published_date": s.published_date,
        "retrieved_at": s.retrieved_at.strftime("%Y-%m-%d") if s.retrieved_at else "",
        "content_basis": s.content_basis,
        "category": s.category,
    }


def _usable_links(ctx: RunContext) -> list[ProjectSource]:
    return list(ctx.db.execute(
        select(ProjectSource).where(ProjectSource.project_id == ctx.project.id, ProjectSource.status == "analyzed",
                                    ProjectSource.relevance != "none")
    ).scalars())


def build_report_inputs(ctx: RunContext) -> dict:
    p = ctx.project
    plan = p.plan or {}
    links = _usable_links(ctx)
    sq_key = {s.id: s.key for s in p.subquestions}
    plan_block = (
        f"Objective: {plan.get('objective', '')}\nStrategy: {plan.get('research_strategy', '')}\nSubquestions:\n"
        + "\n".join(f"- {s.key} ({s.priority}): {s.question} — coverage: {s.coverage or 'unknown'}"
                    for s in p.subquestions)
    )
    all_links = list(ctx.db.execute(select(ProjectSource).where(ProjectSource.project_id == p.id)).scalars())
    by_cat: dict[str, int] = {}
    by_basis: dict[str, int] = {}
    for l in links:
        by_cat[l.source.category] = by_cat.get(l.source.category, 0) + 1
        by_basis[l.source.content_basis] = by_basis.get(l.source.content_basis, 0) + 1
    v = (p.stats or {}).get("verification", {})
    methodology_block = json.dumps({
        "mode": p.mode,
        "source_categories_requested": p.source_types,
        "subquestions": len(p.subquestions),
        "search_calls_made": ctx.budget.searches_used,
        "sources_discovered": len(all_links),
        "sources_analyzed_and_relevant": len(links),
        "sources_by_category": by_cat,
        "content_retrieved": by_basis,
        "research_iterations": (p.stats or {}).get("iterations_done", 1),
        "verified_claims": v.get("claims", 0),
        "claims_by_strength": {k: v.get(k, 0) for k in ("strong", "moderate", "limited", "contested")},
        "integrations_unavailable": [w for w in (p.warnings or [])],
        "evidence_strength_rules": "strong = 3+ independent domains, no contradiction; moderate = 2; "
                                   "limited = 1; contested = contradicted by a retrieved source",
    }, indent=1)

    claims_lines = []
    for c in sorted(p.claims, key=lambda c: int(c.claim_key[1:])):
        cites = "".join(f"[{k}]" for k in c.supporting_source_keys)
        con = f" | contradicted by {''.join(f'[{k}]' for k in c.contradicting_source_keys)}: {c.contradictions}" \
            if c.contradicting_source_keys else ""
        claims_lines.append(
            f"{c.claim_key} [{sq_key.get(c.subquestion_id, '?')}] {c.text} — sources {cites}; "
            f"strength: {c.evidence_strength}; confidence: {c.confidence}; nature: {c.claim_nature}{con}"
            + (f" | note: {c.notes}" if c.notes else "")
        )
    sources_lines = []
    for l in sorted(links, key=lambda l: int(l.citation_key[1:])):
        s = l.source
        sources_lines.append(
            f"[{l.citation_key}] {s.title} | {s.domain} | category: {s.category} | authority: {l.authority} | "
            f"published: {s.published_date or 'unknown'} | content: {s.content_basis} | summary: {(l.summary or '')[:400]}"
        )
    gaps = [f"- {s.key}: coverage {s.coverage or 'unknown'}" + (f" — missing: {s.coverage_note}" if s.coverage_note else "")
            for s in p.subquestions if s.coverage != "sufficient"]
    return {
        "plan_block": plan_block,
        "methodology_block": methodology_block,
        "claims_block": "\n".join(claims_lines) or "(no verified claims)",
        "sources_block": "\n".join(sources_lines) or "(no sources)",
        "gaps_block": "\n".join(gaps) or "(no significant gaps identified)",
        "links": links,
    }


def insufficient_evidence_report(ctx: RunContext) -> str:
    p = ctx.project
    warnings = "\n".join(f"- {w}" for w in (p.warnings or [])) or "- None recorded."
    sqs = "\n".join(f"- **{s.key}.** {s.question}" for s in p.subquestions) or "- (planning did not complete)"
    return f"""# {p.title}

## Executive Summary

The research run did not retrieve enough verifiable evidence to answer this question. No findings are
presented, because any answer would not be traceable to retrieved sources.

## Research Question

{p.question}

## Methodology

The question was decomposed into the subquestions below, and searches were run against the configured
source integrations ({", ".join(p.source_types)}). {ctx.budget.searches_used} search call(s) were made.

{sqs}

## Scope and Limitations

Integration status and warnings during this run:

{warnings}

## Main Findings

_Insufficient evidence._ No claims could be extracted and verified from the retrieved material.

## Conclusions

Consider configuring additional integrations (see Settings), broadening the source categories, rephrasing the
question, or using a deeper research mode.
"""


async def run_report(ctx: RunContext) -> ResearchReport:
    t = ctx.task(stage="reporting", kind="report", label="Generate research report")
    ctx.start_task(t)
    p = ctx.project
    inputs = build_report_inputs(ctx)
    links = inputs.pop("links")
    sources = {l.citation_key: _source_record(l) for l in links}
    sufficient = bool(p.claims)

    if not sufficient:
        markdown = insufficient_evidence_report(ctx)
        model_name = None
    else:
        ctx.emit("report_started", f"Writing report from {len(p.claims)} verified claim(s) and "
                 f"{len(links)} source(s)", stage="reporting")
        markdown = await ctx.integrations.llm.write(
            system=prompts.REPORT_SYSTEM,
            prompt=prompts.report_prompt(question=p.question, instructions=p.instructions, mode=p.mode,
                                         length_hint=LENGTH_HINTS[p.mode], **inputs),
            max_tokens=ctx.limits["report_max_tokens"],
            on_usage=ctx.on_usage,
        )
        model_name = ctx.integrations.llm.model

    markdown, check = validate_citations(markdown, set(sources))
    if check.invalid_keys:
        ctx.emit("citations_removed", f"Removed {len(check.invalid_keys)} invalid citation key(s): "
                 f"{', '.join(check.invalid_keys[:10])}", level="warning", stage="reporting")
    full = markdown.rstrip() + "\n\n" + build_references(check.cited_keys, sources)

    report = p.report or ResearchReport(project_id=p.id, title="", markdown="")
    report.title = (extract_title(markdown) or p.title)[:500]
    report.markdown = full
    report.executive_summary = extract_section(markdown, "Executive Summary")
    report.cited_keys = check.cited_keys
    report.citation_check = check.as_dict()
    report.model = model_name
    report.evidence_sufficient = sufficient
    if p.report is None:
        ctx.db.add(report)
    ctx.db.commit()
    ctx.finish_task(t, TaskStatus.COMPLETED, cited_sources=len(check.cited_keys),
                    invalid_citations=len(check.invalid_keys))
    ctx.emit("report_ready", f"Report generated: {len(check.cited_keys)} source(s) cited, "
             f"{check.total_citations} citation(s) validated", level="success", stage="reporting",
             report_id=report.id)
    return report
