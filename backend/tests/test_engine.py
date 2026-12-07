"""End-to-end workflow tests using fake integrations (no network, no paid calls)."""

from __future__ import annotations

import asyncio

from sqlalchemy import select

from app.models import (
    ClaimEvidence,
    EvidenceClaim,
    ProjectSource,
    ProjectStatus,
    ResearchEvent,
    ResearchProject,
    ResearchSource,
    TaskStatus,
)
from app.services.ai.ollama import AIError, ToolCall, ToolTurn
from app.services.research.context import CancelToken
from app.services.research.engine import progress_for, run_research
from tests.fakes import build_fake_integrations


def _project(db, **kw) -> ResearchProject:
    p = ResearchProject(title="t", question="Compare vector databases for production use",
                        mode=kw.pop("mode", "standard"), source_types=kw.pop("source_types", ["web", "academic", "github"]),
                        stats={"auto_title": True}, **kw)
    db.add(p)
    db.commit()
    return p


def _run(db, p, fakes, token=None):
    asyncio.run(run_research(db, p.id, fakes, token or CancelToken()))
    db.expire_all()
    return db.get(ResearchProject, p.id)


def test_full_workflow_produces_validated_report(db, fakes):
    p = _run(db, _project(db), fakes)
    assert p.status == ProjectStatus.COMPLETED, p.error
    assert p.title == "Vector Databases Compared"
    assert [s.key for s in p.subquestions] == ["SQ1", "SQ2"]

    links = db.execute(select(ProjectSource).where(ProjectSource.project_id == p.id)).scalars().all()
    assert links and all(l.citation_key.startswith("S") for l in links)
    assert len({l.citation_key for l in links}) == len(links)
    analyzed = [l for l in links if l.status == "analyzed"]
    assert analyzed
    # Fabricated quotes are dropped by quote verification; only one claim per source survives.
    assert all(len(l.raw_claims) == 1 for l in analyzed)
    # Web results were extracted; academic/github used provider-supplied content (no extraction).
    assert all("duckduckgo" in u for u in fakes.extractor.urls)
    bases = {l.source.content_basis for l in analyzed}
    assert {"full_text", "abstract", "readme"} <= bases

    claims = db.execute(select(EvidenceClaim).where(EvidenceClaim.project_id == p.id)).scalars().all()
    assert {c.claim_key for c in claims} == {"C1", "C2"}
    perf = next(c for c in claims if c.text == "Performance finding")
    assert "S999" not in "".join(perf.supporting_source_keys)  # invented claim id was dropped
    assert perf.evidence_strength in ("strong", "moderate")
    pop = next(c for c in claims if c.text == "Popularity finding")
    assert pop.evidence_strength == "contested" and pop.contradicting_source_keys
    assert db.execute(select(ClaimEvidence)).scalars().first() is not None

    r = p.report
    assert r is not None and r.evidence_sufficient
    assert "[S99]" not in r.markdown and "fake ref" not in r.markdown
    assert r.citation_check["invalid_keys"] == ["S99"]
    assert "## References" in r.markdown
    for key in r.cited_keys:
        link = next(l for l in links if l.citation_key == key)
        assert f"({link.source.url})" in r.markdown
    assert r.executive_summary and "Finding one" in r.executive_summary

    prog = progress_for(list(p.tasks))
    assert prog["total_tasks"] == prog["completed_tasks"]
    types = set(db.execute(select(ResearchEvent.type).where(ResearchEvent.project_id == p.id)).scalars())
    assert {"plan_created", "search_completed", "source_discovered", "source_analyzed", "report_ready",
            "completed"} <= types
    assert p.stats["searches_used"] <= 20 and p.stats["input_tokens"] > 0


def test_budget_limits_are_enforced(db, fakes):
    from app.services.research.modes import update_settings

    update_settings(db, mode_limits={"quick": {"max_search_calls": 2, "max_sources": 3}})
    p = _run(db, _project(db, mode="quick"), fakes)
    assert p.status == ProjectStatus.COMPLETED
    assert p.stats["searches_used"] <= 2
    assert len(p.project_sources) <= 3


def test_missing_llm_fails_gracefully(db):
    fakes = build_fake_integrations(llm_configured=False)
    p = _run(db, _project(db), fakes)
    assert p.status == ProjectStatus.FAILED
    assert "OLLAMA_BASE_URL" in p.error


def test_unavailable_web_search_disables_web_but_continues(db):
    fakes = build_fake_integrations(web_configured=False)
    p = _run(db, _project(db, source_types=["web", "academic"]), fakes)
    assert p.status == ProjectStatus.COMPLETED
    assert any("'web'" in w for w in p.warnings)
    cats = {l.source.category for l in p.project_sources}
    assert "web" not in cats and "academic" in cats


def test_only_unconfigured_categories_fails(db):
    fakes = build_fake_integrations(web_configured=False)
    p = _run(db, _project(db, source_types=["web"]), fakes)
    assert p.status == ProjectStatus.FAILED and "integration" in p.error


def test_cancellation_before_start(db, fakes):
    token = CancelToken()
    token.cancel()
    p = _run(db, _project(db), fakes, token)
    assert p.status == ProjectStatus.CANCELLED
    assert all(t.status not in (TaskStatus.RUNNING, TaskStatus.PENDING) for t in p.tasks)
    assert p.report is None


def test_cancellation_mid_run(db, fakes):
    token = CancelToken()
    original = fakes.github.search

    async def cancel_during_github(query, max_results=5, **kw):
        token.cancel()
        return await original(query, max_results, **kw)

    fakes.github.search = cancel_during_github
    p = _run(db, _project(db), fakes, token)
    assert p.status == ProjectStatus.CANCELLED
    assert p.report is None
    assert db.execute(select(ResearchEvent).where(ResearchEvent.type == "cancelled")).first()


def test_task_cancel_via_asyncio_marks_cancelled(db, fakes):
    p = _project(db)
    original = fakes.arxiv.search

    async def slow(query, max_results=5, **kw):
        await asyncio.sleep(10)
        return await original(query, max_results)

    fakes.arxiv.search = slow

    async def main():
        task = asyncio.create_task(run_research(db, p.id, fakes, CancelToken()))
        await asyncio.sleep(0.3)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(main())
    db.expire_all()
    assert db.get(ResearchProject, p.id).status == ProjectStatus.CANCELLED


def test_resume_after_failure_skips_completed_stages(db, fakes):
    p = _project(db)

    async def broken_write(**kw):
        raise AIError("simulated outage")

    good_write = fakes.llm.write
    fakes.llm.write = broken_write
    p = _run(db, p, fakes)
    assert p.status == ProjectStatus.FAILED and "simulated outage" in p.error
    n_sources = len(p.project_sources)
    plan_calls = fakes.llm.calls.count("ResearchPlan")

    fakes.llm.write = good_write
    p = _run(db, p, fakes)
    assert p.status == ProjectStatus.COMPLETED
    assert fakes.llm.calls.count("ResearchPlan") == plan_calls  # not re-planned
    assert len(p.project_sources) == n_sources  # sources not re-collected
    assert p.report is not None


def test_verification_failure_degrades_to_single_source_claims(db, fakes):
    fakes.llm.fail_on.add("VerificationResult")
    p = _run(db, _project(db), fakes)
    assert p.status == ProjectStatus.COMPLETED
    claims = p.claims
    assert claims and all(c.evidence_strength == "limited" for c in claims)


def test_no_evidence_produces_insufficient_report_without_llm(db):
    fakes = build_fake_integrations()
    for adapter in (fakes.web, fakes.arxiv, fakes.openalex, fakes.crossref, fakes.github):
        adapter.n = 0
    p = _run(db, _project(db), fakes)
    assert p.status == ProjectStatus.COMPLETED
    assert p.report.evidence_sufficient is False
    assert "Insufficient evidence" in p.report.markdown
    assert "write" not in fakes.llm.calls


def test_refinement_tool_loop_runs_bounded_searches(db, fakes):
    good = ToolCall(name="search_sources",
                    input={"subquestion_id": "SQ2", "source_type": "academic", "query": "new angle"})
    bad = ToolCall(name="search_sources", input={"subquestion_id": "SQ9", "source_type": "academic", "query": "x"})
    fakes.llm.tool_script = [ToolTurn(message={"role": "assistant", "content": "", "tool_calls": []},
                                      tool_calls=[good, bad])]
    # Force a coverage gap: GitHub returns nothing so SQ2 lacks evidence.
    fakes.github.n = 0
    p = _run(db, _project(db, source_types=["academic", "github"]), fakes)
    assert p.status == ProjectStatus.COMPLETED
    assert "new angle" in fakes.arxiv.queries
    assert "x" not in fakes.arxiv.queries  # invalid subquestion id rejected
    sq2 = next(s for s in p.subquestions if s.key == "SQ2")
    assert "new angle" in sq2.search_queries


def test_library_reuse_avoids_refetch(db, fakes):
    _run(db, _project(db, source_types=["web"]), fakes)
    first = len(fakes.extractor.urls)
    assert first > 0
    p2 = _run(db, _project(db, source_types=["web"]), fakes)
    assert p2.status == ProjectStatus.COMPLETED
    assert len(fakes.extractor.urls) == first  # identical URLs served from the Knowledge Library
    assert any(l.reused_from_library for l in p2.project_sources)
    assert db.execute(select(ResearchSource)).scalars().all()
