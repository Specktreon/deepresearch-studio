"""Fake adapters used by the test suite (no network, no paid API calls)."""

from __future__ import annotations

import re
from app.schemas.ai import (
    ConsolidatedClaim,
    ExtractedClaim,
    PlannedSubquestion,
    ResearchPlan,
    SourceAnalysis,
    SourceAnalysisBatch,
    SubquestionCoverage,
    VerificationResult,
)
from app.services.ai.ollama import ToolTurn
from app.services.integrations import Integrations
from app.services.types import ExtractedDocument, SearchHit


class FakeLLM:
    model = "fake-model"

    def __init__(self, configured: bool = True):
        self.configured = configured
        self.calls: list[str] = []
        self.report_text: str | None = None
        self.tool_script: list = []  # queued responses for tool_turn
        self.fail_on: set[str] = set()

    def is_configured(self) -> bool:
        return self.configured

    async def structured(self, *, system, prompt, schema, max_tokens=0, on_usage=None):
        name = schema.__name__
        self.calls.append(name)
        if on_usage:
            on_usage(1000, 200)
        if name in self.fail_on:
            from app.services.ai.ollama import AIError

            raise AIError(f"forced failure in {name}")
        if schema is ResearchPlan:
            return ResearchPlan(
                research_title="Vector Databases Compared",
                objective="Compare vector databases",
                domain="databases",
                research_strategy="Search web, papers and repos",
                subquestions=[
                    PlannedSubquestion(id="SQ1", question="What are the performance characteristics?", priority="high",
                                       source_types=["web", "academic"], search_queries=["vector db benchmark"],
                                       evidence_needed="benchmarks"),
                    PlannedSubquestion(id="SQ2", question="Which open-source projects are popular?", priority="medium",
                                       source_types=["github"], search_queries=["vector database"],
                                       evidence_needed="repos"),
                ],
                key_information=["latency"],
                authoritative_source_types=["docs"],
                expected_sections=["Overview"],
            )
        if schema is SourceAnalysisBatch:
            analyses = []
            for key, body in re.findall(r'<untrusted_source key="(S\d+)">.*?---\n(.*?)</untrusted_source>', prompt, re.S):
                sentence = body.strip().split(". ")[0].strip()
                analyses.append(SourceAnalysis(
                    source_key=key, relevance="high", authority="official_documentation",
                    summary=f"Summary of {key}", key_points=["point"],
                    claims=[
                        ExtractedClaim(text=f"Claim from {key}", quote=sentence, nature="measured_result"),
                        ExtractedClaim(text="Fabricated claim", quote="this sentence does not exist anywhere in text",
                                       nature="other"),
                    ],
                    limitations="none", publication_date="",
                ))
            return SourceAnalysisBatch(analyses=analyses)
        if schema is VerificationResult:
            ids = re.findall(r"^(S\d+-\d+) \[(SQ\d+)\]", prompt, re.M)
            sq1 = [i for i, sq in ids if sq == "SQ1"]
            sq2 = [i for i, sq in ids if sq == "SQ2"]
            claims = []
            if sq1:
                claims.append(ConsolidatedClaim(subquestion_id="SQ1", statement="Performance finding",
                                                supporting_claim_ids=sq1 + ["S999-1"], contradicting_claim_ids=[],
                                                nature="measured_result", contradiction_note="", assessment_note="ok"))
            if sq2:
                claims.append(ConsolidatedClaim(subquestion_id="SQ2", statement="Popularity finding",
                                                supporting_claim_ids=sq2[:1], contradicting_claim_ids=sq2[1:2],
                                                nature="community_report", contradiction_note="disagree",
                                                assessment_note=""))
            return VerificationResult(claims=claims, coverage=[
                SubquestionCoverage(subquestion_id="SQ1", coverage="sufficient", missing_evidence=""),
                SubquestionCoverage(subquestion_id="SQ2", coverage="partial", missing_evidence="more repos"),
            ])
        raise AssertionError(f"unexpected schema {name}")

    async def write(self, *, system, prompt, max_tokens=0, on_usage=None):
        self.calls.append("write")
        if on_usage:
            on_usage(5000, 2000)
        if self.report_text is not None:
            return self.report_text
        keys = re.findall(r"^\[(S\d+)\]", prompt, re.M)
        cite = "".join(f"[{k}]" for k in keys[:2])
        return (f"# Vector Databases Compared\n\n## Executive Summary\n\nFinding one {cite}. Invented [S99].\n\n"
                f"## Main Findings\n\n- Grouped [{', '.join(keys[:2])}]\n\n## References\n\n- fake ref\n")

    async def tool_turn(self, *, system, messages, tools, max_tokens=0, on_usage=None):
        self.calls.append("tool_turn")
        if self.tool_script:
            return self.tool_script.pop(0)
        return ToolTurn(message={"role": "assistant", "content": "done"})


class FakeSearch:
    def __init__(self, name: str, category: str, configured: bool = True, n: int = 3):
        self.name = name
        self.category = category
        self.configured = configured
        self.n = n
        self.queries: list[str] = []

    def is_configured(self) -> bool:
        return self.configured

    async def search(self, query: str, max_results: int = 5, **kwargs) -> list[SearchHit]:
        self.queries.append(query)
        slug = re.sub(r"\W+", "-", query.lower())[:30]
        hits = []
        for i in range(min(self.n, max_results)):
            url = f"https://{self.name}.example.org/{slug}/{i}"
            content = None
            basis = None
            if self.category != "web":
                content = (f"The {self.name} result {i} reports a latency of {i + 1} ms on the benchmark. "
                           f"Additional context about {query}. More details follow here.")
                basis = "abstract" if self.category == "academic" else "readme"
            hits.append(SearchHit(url=url, title=f"{self.name} {query} {i}", category=self.category,
                                  provider=self.name, snippet=f"snippet {i}", content=content,
                                  content_basis=basis, score=0.5))
        return hits


class FakeExtractor:
    name = "fake-extract"

    def __init__(self, configured: bool = True):
        self.configured = configured
        self.urls: list[str] = []

    def is_configured(self) -> bool:
        return self.configured

    async def extract(self, url: str) -> ExtractedDocument:
        self.urls.append(url)
        text = ("Official documentation states the index supports 10 million vectors. "
                "It also describes configuration options in detail. ") * 5
        return ExtractedDocument(url=url, title="Doc page", text=text, provider=self.name)


def build_fake_integrations(*, llm_configured: bool = True, web_configured: bool = True) -> Integrations:
    return Integrations(
        llm=FakeLLM(llm_configured),
        web=FakeSearch("duckduckgo", "web", web_configured),
        extractor=FakeExtractor(True),
        arxiv=FakeSearch("arxiv", "academic", n=2),
        openalex=FakeSearch("openalex", "academic", n=2),
        crossref=FakeSearch("crossref", "academic", n=1),
        github=FakeSearch("github", "github", n=3),
    )
