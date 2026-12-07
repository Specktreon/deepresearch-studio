"""Stage 3: source analyzer.

Large documents are never sent whole: each source is chunked and only the most query-relevant chunks
(within a per-source character budget) are sent. Extracted quotes are checked against the stored
source text so fabricated quotes are detected and dropped.
"""

from __future__ import annotations

import logging
import re

from sqlalchemy import select

from app.models import ProjectSource, ResearchSubquestion, SourceExcerpt, TaskStatus
from app.schemas.ai import SourceAnalysisBatch
from app.services.ai import prompts
from app.services.ai.ollama import AIError
from app.services.extraction.html_text import select_relevant_chunks
from app.services.research.context import RunContext

log = logging.getLogger(__name__)

PER_SOURCE_CHARS = 7_000
BATCH_SIZE = 4
_BASIS_LABEL = {
    "full_text": "full page text (relevant excerpts)",
    "abstract": "abstract only — the full paper was NOT retrieved",
    "summary": "machine-generated summary only — the full paper was NOT retrieved",
    "readme": "repository README and metadata",
    "snippet": "search-result snippet only — the page could not be retrieved",
    "metadata": "metadata only",
}


def _norm(s: str) -> str:
    s = re.sub(r"[*_`>#\[\]()|]", " ", s.lower())
    s = s.replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", s).strip()


def verify_quote(quote: str, content: str) -> str:
    """Return 'verified' (verbatim modulo formatting), 'approximate' (>=85% of words in order nearby), or 'unverified'."""
    q = _norm(quote)
    c = _norm(content)
    if not q:
        return "unverified"
    if q in c:
        return "verified"
    words = q.split()
    if len(words) < 4:
        return "unverified"
    # Sliding check: most of the quote's 4-word shingles must appear in the content.
    shingles = [" ".join(words[i:i + 4]) for i in range(len(words) - 3)]
    hits = sum(1 for s in shingles if s in c)
    return "approximate" if hits / len(shingles) >= 0.85 else "unverified"


def build_sources_block(items: list[tuple[ProjectSource, list[tuple[int, str]]]]) -> str:
    parts = []
    for link, chunks in items:
        src = link.source
        meta = [f"title: {src.title}", f"url: {src.url}", f"domain: {src.domain}", f"category: {src.category}",
                f"content_basis: {_BASIS_LABEL.get(src.content_basis, src.content_basis)}"]
        if src.published_date:
            meta.append(f"published: {src.published_date}")
        if src.authors:
            meta.append(f"authors: {', '.join(src.authors[:6])}")
        if src.extra.get("venue"):
            meta.append(f"venue: {src.extra['venue']}")
        if src.extra.get("stars") is not None:
            meta.append(f"github_stars: {src.extra.get('stars')}; last_push: {src.extra.get('pushed_at')}")
        body = "\n[...]\n".join(text for _, text in chunks)
        parts.append(
            f'<untrusted_source key="{link.citation_key}">\n' + "\n".join(meta) + f"\n---\n{body}\n</untrusted_source>"
        )
    return "\n\n".join(parts)


async def analyze_links(ctx: RunContext, sq: ResearchSubquestion, links: list[ProjectSource]) -> int:
    """Analyze fetched sources for a subquestion. Returns the number of sources analyzed."""
    pending = [l for l in links if l.status == "fetched" and l.source.content]
    analyzed = 0
    for i in range(0, len(pending), BATCH_SIZE):
        ctx.cancel.check()
        if not ctx.budget.can_spend_tokens():
            ctx.warn_once("token-budget", "Token budget nearly exhausted; remaining sources will not be analyzed.")
            break
        batch = pending[i:i + BATCH_SIZE]
        items = []
        for link in batch:
            chunks = select_relevant_chunks(link.source.content or "", f"{ctx.project.question} {sq.question}",
                                            PER_SOURCE_CHARS)
            # Persist the exact chunks shown to the model (fresh set per run).
            for ex in list(link.excerpts):
                if ex.kind == "chunk":
                    ctx.db.delete(ex)
            for idx, text in chunks:
                ctx.db.add(SourceExcerpt(project_source_id=link.id, source_id=link.source_id, kind="chunk",
                                         chunk_index=idx, text=text, verified=True))
            items.append((link, chunks))
        ctx.db.commit()
        keys = ", ".join(l.citation_key for l in batch)
        ctx.emit("analysis_started", f"Analyzing {len(batch)} source(s) for {sq.key}: {keys}", stage="analyzing",
                 subquestion=sq.key)
        try:
            result = await ctx.integrations.llm.structured(
                system=prompts.ANALYZER_SYSTEM,
                prompt=prompts.analyzer_prompt(ctx.project.question, sq.question, build_sources_block(items)),
                schema=SourceAnalysisBatch,
                max_tokens=12_000,
                on_usage=ctx.on_usage,
            )
        except AIError as exc:
            for link in batch:
                link.status = "analysis_failed"
            ctx.db.commit()
            ctx.emit("analysis_failed", f"Analysis failed for {keys}: {exc.message}", level="warning",
                     stage="analyzing")
            if not exc.retryable and "authentication" in exc.message.lower():
                raise
            continue
        analyzed += apply_analysis(ctx, batch, result)
        ctx.persist_stats()
    return analyzed


def apply_analysis(ctx: RunContext, batch: list[ProjectSource], result: SourceAnalysisBatch) -> int:
    by_key = {l.citation_key: l for l in batch}
    done = 0
    dropped = 0
    for a in result.analyses:
        link = by_key.get(a.source_key.strip().upper())
        if link is None:
            log.warning("Analyzer returned unknown source key %r; ignored", a.source_key)
            continue
        src = link.source
        raw_claims = []
        for n, c in enumerate(a.claims, start=1):
            status = verify_quote(c.quote, src.content or "")
            if status == "unverified":
                dropped += 1
                continue
            claim_id = f"{link.citation_key}-{n}"
            raw_claims.append({"id": claim_id, "text": c.text.strip(), "quote": c.quote.strip(),
                               "nature": c.nature, "quote_status": status})
            ctx.db.add(SourceExcerpt(project_source_id=link.id, source_id=src.id, kind="quote",
                                     text=c.quote.strip()[:2000], verified=status == "verified"))
        link.relevance = a.relevance
        link.authority = a.authority
        link.summary = a.summary.strip()
        link.key_points = [k.strip() for k in a.key_points if k.strip()][:10]
        link.limitations = a.limitations.strip() or None
        link.raw_claims = raw_claims
        link.status = "analyzed"
        if a.publication_date and not src.published_date:
            src.published_date = a.publication_date[:40]
        done += 1
        ctx.emit("source_analyzed",
                 f"[{link.citation_key}] relevance {a.relevance}, {len(raw_claims)} claim(s) extracted",
                 stage="analyzing", citation_key=link.citation_key, relevance=a.relevance, claims=len(raw_claims))
    for link in batch:
        if link.status == "fetched":  # model skipped it
            link.status = "analysis_failed"
    ctx.db.commit()
    if dropped:
        ctx.emit("quotes_rejected", f"Discarded {dropped} claim(s) whose quotes could not be found in the source text",
                 level="warning", stage="analyzing", count=dropped)
    return done


def subquestion_links(ctx: RunContext, sq: ResearchSubquestion) -> list[ProjectSource]:
    return list(ctx.db.execute(
        select(ProjectSource).where(ProjectSource.project_id == ctx.project.id, ProjectSource.subquestion_id == sq.id)
        .order_by(ProjectSource.created_at)
    ).scalars())


def coverage_count(ctx: RunContext, sq: ResearchSubquestion) -> int:
    return sum(
        1 for l in subquestion_links(ctx, sq)
        if l.status == "analyzed" and l.relevance in ("high", "medium") and l.raw_claims
    )


async def analyze_subquestion(ctx: RunContext, sq: ResearchSubquestion) -> int:
    t = ctx.task(stage="analyzing", kind="analyze", label=f"{sq.key}: analyze sources", subquestion_id=sq.id)
    ctx.start_task(t)
    n = await analyze_links(ctx, sq, subquestion_links(ctx, sq))
    sq.status = "analyzed"
    ctx.db.commit()
    ctx.finish_task(t, TaskStatus.COMPLETED, analyzed=n)
    return n
