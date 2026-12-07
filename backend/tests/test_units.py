"""Unit tests: planner validation, deduplication, URL safety, quote verification, citations, evidence rules."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.core.errors import UnsafeURLError
from app.core.security import normalize_url, validate_public_url
from app.schemas.ai import PlannedSubquestion, ResearchPlan
from app.services.academic.adapters import parse_arxiv_feed, parse_crossref_results, parse_openalex_results
from app.services.extraction.html_text import chunk_text, html_to_text, select_relevant_chunks
from app.services.reporting.citations import build_references, strip_model_references, validate_citations
from app.services.research.analyzer import verify_quote
from app.services.research.collector import dedupe_hits, prioritize
from app.services.research.planner import normalize_plan
from app.services.types import SearchHit
from app.services.verification.verifier import assess_strength


# ------------------------------------------------------------------ planner validation
def _plan(subqs):
    return ResearchPlan(research_title="T", objective="O", domain="D", research_strategy="S", subquestions=subqs,
                        key_information=[], authoritative_source_types=[], expected_sections=[])


def _sq(i, q, priority="medium", types=("web",), queries=("q",)):
    return PlannedSubquestion(id=f"X{i}", question=q, priority=priority, source_types=list(types),
                              search_queries=list(queries), evidence_needed="e")


def test_plan_schema_rejects_invalid_values():
    with pytest.raises(ValidationError):
        ResearchPlan.model_validate({"research_title": "T", "objective": "O", "domain": "D", "research_strategy": "S",
                                     "subquestions": [{"id": "SQ1", "question": "q", "priority": "urgent",
                                                       "source_types": ["web"], "search_queries": [],
                                                       "evidence_needed": ""}],
                                     "key_information": [], "authoritative_source_types": [], "expected_sections": []})
    with pytest.raises(ValidationError):
        ResearchPlan.model_validate({"research_title": "T"})


def test_normalize_plan_caps_renumbers_and_filters_types():
    plan = _plan([
        _sq(1, "low one", "low", ("github",)),
        _sq(2, "high one", "high", ("web", "github")),
        _sq(3, "high one", "high"),  # duplicate question
        _sq(4, "medium one", "medium", ("academic",), queries=("", "  dup  ", "dup")),
    ])
    out = normalize_plan(plan, allowed_types=["web", "academic"], max_subquestions=2)
    assert [s.id for s in out.subquestions] == ["SQ1", "SQ2"]
    assert [s.question for s in out.subquestions] == ["high one", "medium one"]  # low priority dropped, order kept
    assert out.subquestions[0].source_types == ["web"]
    assert out.subquestions[1].search_queries == ["dup"]


def test_normalize_plan_falls_back_to_allowed_types():
    out = normalize_plan(_plan([_sq(1, "q", types=("github",))]), allowed_types=["academic"], max_subquestions=5)
    assert out.subquestions[0].source_types == ["academic"]


# ------------------------------------------------------------------ deduplication
def _hit(url, title="t", provider="duckduckgo", category="web", **kw):
    return SearchHit(url=url, title=title, category=category, provider=provider, **kw)


def test_normalize_url_variants():
    assert normalize_url("https://www.Example.com/a/?utm_source=x#frag") == normalize_url("http://example.com/a")
    assert normalize_url("https://arxiv.org/pdf/2401.00001v2.pdf") == normalize_url("http://arxiv.org/abs/2401.00001")


def test_dedupe_hits_urls_titles_and_seen():
    hits = [
        _hit("https://example.com/a", "Alpha article title that is long enough"),
        _hit("https://www.example.com/a/?utm_campaign=1", "different"),
        _hit("https://other.com/b", "Alpha article title that is long enough"),
        _hit("https://seen.com/x", "seen"),
        _hit("https://new.com/y", "new"),
    ]
    out = dedupe_hits(hits, {normalize_url("https://seen.com/x")})
    assert [h.url for h in out] == ["https://example.com/a", "https://new.com/y"]


def test_prioritize_mixes_providers_and_prefers_authority():
    hits = [
        _hit("https://a.com/1", provider="duckduckgo", score=0.1),
        _hit("https://a.com/2", provider="duckduckgo", score=0.9),
        _hit("https://pinterest.com/3", provider="duckduckgo", score=0.95),
        _hit("https://github.com/x/y", provider="github", category="github", extra={"stars": 50000}),
    ]
    out = prioritize(hits, 2)
    assert {h.provider for h in out} == {"duckduckgo", "github"}
    assert out[0].url == "https://a.com/2"


# ------------------------------------------------------------------ SSRF protection
@pytest.mark.parametrize("url", [
    "http://localhost/admin", "http://127.0.0.1:80/", "http://10.0.0.5/", "http://192.168.1.1/",
    "http://169.254.169.254/latest/meta-data/", "file:///etc/passwd", "ftp://example.com/x",
    "http://user:pass@example.com/", "http://[::1]/", "http://foo.internal/", "http://example.com:22/",
    "http://[::ffff:127.0.0.1]/",
])
def test_unsafe_urls_rejected(url):
    with pytest.raises(UnsafeURLError):
        validate_public_url(url, resolve=False)


def test_public_url_accepted():
    assert validate_public_url("https://93.184.216.34/page?x=1", resolve=False).startswith("https://93.184.216.34/")


# ------------------------------------------------------------------ extraction helpers
def test_html_to_text_strips_scripts_and_gets_title():
    text, title, meta = html_to_text(
        "<html><head><title>Hi</title><meta name='description' content='d'></head><body><script>evil()</script>"
        "<nav>menu</nav><h1>Head</h1><p>Para one.</p></body></html>")
    assert title == "Hi" and "evil" not in text and "menu" not in text and "Para one." in text
    assert meta["description"] == "d"


def test_chunking_and_relevant_selection_respects_budget():
    text = "\n\n".join(f"Paragraph {i} about " + ("bananas " * 50 if i == 7 else "other things " * 50) for i in range(20))
    chunks = chunk_text(text, 800)
    assert all(len(c) <= 800 for c in chunks)
    picked = select_relevant_chunks(text, "bananas", 1700, 800)
    assert sum(len(c) for _, c in picked) <= 1700
    assert picked[0][0] == 0  # first chunk always kept
    assert any("bananas" in c for _, c in picked)


def test_academic_parsers():
    feed = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/2401.1v1</id>
    <title>Paper  Title</title><summary>An abstract.</summary><published>2024-01-02T00:00:00Z</published>
    <author><name>A. Author</name></author></entry></feed>"""
    hits = parse_arxiv_feed(feed)
    assert hits[0].title == "Paper Title" and hits[0].content_basis == "abstract"
    assert hits[0].url.startswith("https://") and hits[0].extra["peer_reviewed"] is False
    oa = parse_openalex_results({"results": [{
        "id": "https://openalex.org/W1", "doi": "https://doi.org/10.1/abc", "display_name": "Open  Paper",
        "publication_date": "2023-05-01", "cited_by_count": 12,
        "abstract_inverted_index": {"Vectors": [0], "are": [1], "fast.": [2]},
        "authorships": [{"author": {"display_name": "C"}}],
        "primary_location": {"source": {"display_name": "J. Data", "type": "journal"}}}]})
    assert oa[0].url == "https://doi.org/10.1/abc" and oa[0].title == "Open Paper"
    assert oa[0].content == "Vectors are fast." and oa[0].extra["peer_reviewed"] is True
    cr = parse_crossref_results({"message": {"items": [{
        "DOI": "10.2/xyz", "title": ["Cross Paper"], "abstract": "<jats:p>Abstract An &amp; result.</jats:p>",
        "published": {"date-parts": [[2021, 3]]}, "author": [{"given": "D", "family": "E"}],
        "container-title": ["Conf"], "type": "proceedings-article"}, {"title": ["no doi"]}]}})
    assert len(cr) == 1 and cr[0].url == "https://doi.org/10.2/xyz" and cr[0].published_date == "2021-03"
    assert cr[0].content == "An & result." and cr[0].authors == ["D E"]
    meta_only = parse_crossref_results({"message": {"items": [{"DOI": "10.3/q", "title": ["T"]}]}})
    assert meta_only[0].content_basis == "metadata" and meta_only[0].content is None


# ------------------------------------------------------------------ evidence extraction
def test_verify_quote_levels():
    content = "The **system** handles 10,000 requests per second under load.\nIt was tested in 2024."
    assert verify_quote("The system handles 10,000 requests per second", content) == "verified"
    assert verify_quote("handles 10,000 requests per second under heavy load. It was tested in 2024", content) in (
        "approximate", "unverified")
    assert verify_quote("The database was invented on the moon in 1802", content) == "unverified"
    assert verify_quote("", content) == "unverified"


# ------------------------------------------------------------------ citation validation
def test_validate_citations_normalizes_and_removes_invalid():
    md = "# T\n\nA claim [S1, S3]. Another [S2-S3]. Fake [S9]. Mixed [S1; S42].\n\n## References\n\n- invented\n"
    out, check = validate_citations(md, {"S1", "S2", "S3"})
    assert "[S1][S3]" in out and "[S2][S3]" in out
    assert "[S9]" not in out and "[S42]" not in out
    assert "invented" not in out and check.removed_model_references
    assert check.cited_keys == ["S1", "S3", "S2"]
    assert check.invalid_keys == ["S9", "S42"]
    assert check.as_dict()["valid"] is False


def test_strip_model_references_keeps_following_sections():
    md = "# T\n\n## References\n\n- x\n\n## Appendix\n\ntext\n"
    out, removed = strip_model_references(md)
    assert removed and "- x" not in out and "## Appendix" in out


def test_build_references_uses_stored_urls():
    refs = build_references(["S2", "S1"], {
        "S1": {"title": "One [x]", "url": "https://a.com", "domain": "a.com", "authors": ["A", "B", "C", "D"],
               "published_date": "2024", "retrieved_at": "2026-01-01", "content_basis": "abstract"},
        "S2": {"title": "Two", "url": "https://b.com", "domain": "b.com", "authors": [], "published_date": None,
               "retrieved_at": "2026-01-01", "content_basis": "full_text"},
    })
    assert refs.index("[S1]") < refs.index("[S2]")
    assert "(https://a.com)" in refs and "abstract only" in refs and "et al." in refs and "One \\[x\\]" in refs


# ------------------------------------------------------------------ evidence strength rules
def _link(domain, authority="official_documentation"):
    return SimpleNamespace(source=SimpleNamespace(domain=domain), authority=authority)


def test_assess_strength_rules():
    assert assess_strength(supporting=[_link("a"), _link("b"), _link("c")], contradicting=[],
                           nature="measured_result")[:3] == ("strong", "high", 3)
    assert assess_strength(supporting=[_link("a"), _link("b")], contradicting=[], nature="factual_statement")[:2] == (
        "moderate", "medium")
    # same domain twice counts as one independent source
    assert assess_strength(supporting=[_link("a"), _link("a")], contradicting=[], nature="other")[:3] == (
        "limited", "low", 1)
    assert assess_strength(supporting=[_link("a"), _link("b"), _link("c")], contradicting=[_link("d")],
                           nature="measured_result")[0] == "contested"
    s, c, _, note = assess_strength(supporting=[_link("a", "vendor_marketing"), _link("b", "vendor_marketing")],
                                    contradicting=[], nature="marketing_claim")
    assert s == "limited" and c == "low" and "marketing" in note
