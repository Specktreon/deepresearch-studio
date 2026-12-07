"""Stage 2: research executor — search, deduplicate, prioritize, extract and store sources."""

from __future__ import annotations

import logging
import math
import re
from datetime import timedelta

from sqlalchemy import func, select

from app.core.errors import IntegrationError, IntegrationNotConfigured, UnsafeURLError
from app.core.security import domain_of, normalize_url, sanitize_text, validate_public_url
from app.models import ProjectSource, ResearchSource, ResearchSubquestion, TaskStatus, utcnow
from app.services.research.context import RunContext
from app.services.types import SearchHit

log = logging.getLogger(__name__)

LIBRARY_FRESH_DAYS = 30
_AUTHORITATIVE_TLDS = (".gov", ".edu", ".int", ".ac.uk", ".europa.eu")
_LOW_VALUE_DOMAINS = ("pinterest.", "facebook.com", "instagram.com", "tiktok.com", "quora.com", "x.com", "twitter.com")


# ------------------------------------------------------------------ dedupe & ranking
def dedupe_hits(hits: list[SearchHit], seen: set[str] | None = None) -> list[SearchHit]:
    """Remove duplicate URLs (normalized) and near-identical titles, keeping the first occurrence."""
    seen_urls = set(seen or ())
    seen_titles: set[str] = set()
    out: list[SearchHit] = []
    for h in hits:
        try:
            key = normalize_url(h.url)
        except Exception:
            continue
        title_key = re.sub(r"\W+", " ", h.title.lower()).strip()[:120]
        if key in seen_urls or (title_key and len(title_key) > 20 and title_key in seen_titles):
            continue
        seen_urls.add(key)
        if title_key:
            seen_titles.add(title_key)
        out.append(h)
    return out


def authority_score(hit: SearchHit) -> float:
    d = domain_of(hit.url)
    score = 0.0
    if hit.category == "docs":
        score += 1.5
    if d.endswith(_AUTHORITATIVE_TLDS):
        score += 1.5
    if any(x in d for x in _LOW_VALUE_DOMAINS):
        score -= 2.0
    if hit.provider in ("openalex", "crossref"):
        cites = hit.extra.get("citation_count") or 0
        score += min(2.0, math.log10(1 + cites))
        if hit.extra.get("peer_reviewed"):
            score += 0.5
    if hit.provider == "github":
        stars = hit.extra.get("stars") or 0
        score += min(2.5, math.log10(1 + stars) / 2)
        if hit.extra.get("archived"):
            score -= 1.0
        if hit.extra.get("owner_type") == "Organization":
            score += 0.3
    if hit.score is not None:
        score += float(hit.score) * 2
    if hit.content and hit.content_basis in ("abstract", "readme"):
        score += 0.3
    return score


def prioritize(hits: list[SearchHit], limit: int) -> list[SearchHit]:
    """Pick the best hits while keeping a mix of categories/providers (round-robin by provider rank)."""
    by_provider: dict[str, list[SearchHit]] = {}
    for h in hits:
        by_provider.setdefault(h.provider, []).append(h)
    for lst in by_provider.values():
        lst.sort(key=authority_score, reverse=True)
    out: list[SearchHit] = []
    while len(out) < limit and any(by_provider.values()):
        for prov in list(by_provider):
            if by_provider[prov]:
                out.append(by_provider[prov].pop(0))
                if len(out) >= limit:
                    break
    return out


# ------------------------------------------------------------------ searching
async def run_search(ctx: RunContext, source_type: str, query: str, n: int) -> list[SearchHit]:
    """Execute one search against the adapter(s) for a source type, respecting the search budget."""
    ig = ctx.integrations
    providers = []
    if source_type in ("web", "docs"):
        if not ig.web.is_configured():
            return []
        providers.append(("DuckDuckGo" + (" (docs)" if source_type == "docs" else ""),
                          lambda: ig.web.search(query, n, docs=source_type == "docs")))
    elif source_type == "academic":
        per = max(2, n // 3 + 1)
        providers.append(("arXiv", lambda: ig.arxiv.search(query, per)))
        providers.append(("OpenAlex", lambda: ig.openalex.search(query, per)))
        providers.append(("Crossref", lambda: ig.crossref.search(query, per)))
    elif source_type == "github":
        providers.append(("GitHub", lambda: ig.github.search(query, max(2, min(n, 4)))))

    results: list[SearchHit] = []
    for label, fn in providers:
        ctx.cancel.check()
        if not ctx.budget.can_search():
            ctx.warn_once("search-budget", "Search budget reached; no further searches will be made.")
            break
        ctx.budget.use_search()
        ctx.emit("search_started", f"Searching {label}: “{query}”", stage="searching", provider=label, query=query)
        try:
            hits = await fn()
        except IntegrationNotConfigured as exc:
            ctx.warn_once(f"nc-{label}", f"{exc.service} is {exc.message}.")
            continue
        except IntegrationError as exc:
            ctx.emit("search_failed", f"{label} search failed: {exc.message}", level="warning",
                     stage="searching", provider=label, query=query)
            continue
        results.extend(hits)
        if not hits and label.startswith("DuckDuckGo"):
            ctx.warn_once("ddg-empty", "DuckDuckGo returned no results. It may be blocking automated searches from "
                          "this network; if this persists, set SEARCH_BACKEND (e.g. duckduckgo,brave,mojeek,yahoo,google,yandex).",
                          integration="duckduckgo")
        ctx.emit("search_completed", f"{label} returned {len(hits)} result(s) for “{query}”",
                 stage="searching", provider=label, query=query, count=len(hits))
    return results


def project_seen_urls(ctx: RunContext) -> set[str]:
    rows = ctx.db.execute(
        select(ResearchSource.normalized_url)
        .join(ProjectSource, ProjectSource.source_id == ResearchSource.id)
        .where(ProjectSource.project_id == ctx.project.id)
    ).scalars().all()
    return set(rows)


def next_citation_key(ctx: RunContext) -> str:
    count = ctx.db.execute(
        select(func.count()).select_from(ProjectSource).where(ProjectSource.project_id == ctx.project.id)
    ).scalar_one()
    keys = set(ctx.db.execute(select(ProjectSource.citation_key).where(ProjectSource.project_id == ctx.project.id)).scalars())
    n = count + 1
    while f"S{n}" in keys:
        n += 1
    return f"S{n}"


async def search_subquestion(ctx: RunContext, sq: ResearchSubquestion, queries: list[str] | None = None) -> list[SearchHit]:
    project_types = set(ctx.project.source_types)
    types = [t for t in (sq.source_types or []) if t in project_types] or list(project_types)
    queries = queries or list(sq.search_queries or [])[: ctx.limits["queries_per_subquestion"]] or [sq.question]
    n = ctx.limits["results_per_query"]
    hits: list[SearchHit] = []
    for q in queries:
        for t in types:
            ctx.cancel.check()
            hits.extend(await run_search(ctx, t, q, n))
    return hits


# ------------------------------------------------------------------ storing & extraction
def _library_lookup(ctx: RunContext, normalized: str) -> ResearchSource | None:
    return ctx.db.execute(select(ResearchSource).where(ResearchSource.normalized_url == normalized)).scalars().first()


def _is_fresh(src: ResearchSource) -> bool:
    if src.fetch_status != "ok" or not src.content:
        return False
    retrieved = src.retrieved_at
    if retrieved.tzinfo is None:
        from datetime import timezone

        retrieved = retrieved.replace(tzinfo=timezone.utc)
    return utcnow() - retrieved < timedelta(days=LIBRARY_FRESH_DAYS)


async def _extract(ctx: RunContext, url: str):
    ig = ctx.integrations
    if not ig.extractor.is_configured():
        ctx.warn_once("fetch-disabled", "Page fetching is disabled (ALLOW_DIRECT_FETCH=false): only search snippets "
                      "are analyzed.", integration="trafilatura")
        raise IntegrationError("Extraction", "page fetching is disabled")
    return await ig.extractor.extract(url)


async def collect_hit(ctx: RunContext, hit: SearchHit, sq: ResearchSubquestion, rank: int) -> ProjectSource | None:
    """Store one search hit as a library source + project link, retrieving content if needed."""
    try:
        safe_url = validate_public_url(hit.url, resolve=False)
    except UnsafeURLError as exc:
        ctx.emit("source_skipped", f"Skipped unsafe URL {hit.url[:120]}: {exc}", level="warning", stage="collecting")
        return None
    normalized = normalize_url(safe_url)
    src = _library_lookup(ctx, normalized)
    reused = False
    if src is None:
        src = ResearchSource(
            url=safe_url,
            normalized_url=normalized,
            title=sanitize_text(hit.title, 1000) or safe_url,
            domain=domain_of(safe_url),
            category=hit.category,
            provider=hit.provider,
            authors=hit.authors,
            published_date=hit.published_date,
            snippet=sanitize_text(hit.snippet, 2000),
            extra=hit.extra,
            fetch_status="pending",
        )
        ctx.db.add(src)
        ctx.db.commit()
    elif _is_fresh(src):
        reused = True

    link = ProjectSource(
        project_id=ctx.project.id,
        source_id=src.id,
        subquestion_id=sq.id,
        citation_key=next_citation_key(ctx),
        discovered_by=f"{hit.provider}: {hit.title[:200]}",
        search_rank=rank,
        status="discovered",
        reused_from_library=reused,
    )
    ctx.db.add(link)
    ctx.db.commit()
    ctx.budget.sources_used += 1
    ctx.emit("source_discovered", f"[{link.citation_key}] {src.title[:160]}", stage="collecting",
             source_id=src.id, citation_key=link.citation_key, url=src.url, category=src.category,
             domain=src.domain, reused=reused)

    if reused:
        link.status = "fetched"
        ctx.db.commit()
        ctx.emit("source_fetched", f"[{link.citation_key}] reused from Knowledge Library", stage="collecting",
                 citation_key=link.citation_key, basis=src.content_basis)
        return link

    # Content provided directly by the provider (abstracts, READMEs, repo metadata).
    if hit.content:
        src.content = sanitize_text(hit.content, ctx.max_document_chars)
        src.content_basis = hit.content_basis or "snippet"
        src.content_chars = len(src.content)
        src.fetch_status = "ok"
        src.retrieved_at = utcnow()
    elif hit.category in ("web", "docs"):
        try:
            doc = await _extract(ctx, safe_url)
            src.content = sanitize_text(doc.text, ctx.max_document_chars)
            src.content_basis = "full_text"
            src.content_chars = len(src.content)
            src.fetch_status = "ok"
            src.fetch_error = None
            src.retrieved_at = utcnow()
            if doc.title and (not src.title or src.title == src.url):
                src.title = doc.title
            if doc.published_date and not src.published_date:
                src.published_date = doc.published_date
        except (IntegrationError, UnsafeURLError) as exc:
            msg = exc.message if isinstance(exc, IntegrationError) else str(exc)
            src.fetch_error = msg[:500]
            if src.snippet:
                src.content = src.snippet
                src.content_basis = "snippet"
                src.content_chars = len(src.snippet)
                src.fetch_status = "snippet_only"
            else:
                src.fetch_status = "failed"
            ctx.emit("source_failed", f"[{link.citation_key}] could not extract page ({msg[:160]})"
                     + ("; using search snippet" if src.snippet else ""),
                     level="warning", stage="collecting", citation_key=link.citation_key)
    else:
        src.content = src.snippet
        src.content_basis = "snippet" if src.snippet else "metadata"
        src.content_chars = len(src.content or "")
        src.fetch_status = "snippet_only" if src.snippet else "failed"

    link.status = "fetched" if src.content else "failed"
    ctx.db.commit()
    if src.content:
        ctx.emit("source_fetched", f"[{link.citation_key}] retrieved {src.content_basis.replace('_', ' ')} "
                 f"({src.content_chars:,} chars)", stage="collecting", citation_key=link.citation_key,
                 basis=src.content_basis)
    return link


async def collect_for_subquestion(ctx: RunContext, sq: ResearchSubquestion, hits: list[SearchHit],
                                  per_subquestion_cap: int) -> list[ProjectSource]:
    hits = dedupe_hits(hits, project_seen_urls(ctx))
    cap = min(per_subquestion_cap, ctx.budget.sources_remaining())
    if cap <= 0:
        ctx.warn_once("source-budget", "Source limit reached; additional results will not be retrieved.")
        return []
    selected = prioritize(hits, cap)
    links: list[ProjectSource] = []
    # Sequential storage keeps citation keys deterministic; network extraction is the slow part and
    # is bounded by per-request timeouts.
    for rank, hit in enumerate(selected, start=1):
        ctx.cancel.check()
        link = await collect_hit(ctx, hit, sq, rank)
        if link is not None:
            links.append(link)
    return links


def per_subquestion_cap(ctx: RunContext, n_subquestions: int) -> int:
    return max(2, math.ceil(ctx.limits["max_sources"] / max(1, n_subquestions)) + 1)


async def execute_subquestion(ctx: RunContext, sq: ResearchSubquestion, n_subquestions: int) -> list[ProjectSource]:
    t_search = ctx.task(stage="searching", kind="search", label=f"{sq.key}: search sources", subquestion_id=sq.id)
    ctx.start_task(t_search)
    sq.status = "researching"
    ctx.db.commit()
    ctx.emit("subquestion_started", f"{sq.key}: {sq.question}", stage="searching", subquestion=sq.key)
    hits = await search_subquestion(ctx, sq)
    ctx.finish_task(t_search, TaskStatus.COMPLETED, results=len(hits))

    t_collect = ctx.task(stage="collecting", kind="collect", label=f"{sq.key}: retrieve and store sources",
                         subquestion_id=sq.id)
    ctx.start_task(t_collect)
    links = await collect_for_subquestion(ctx, sq, hits, per_subquestion_cap(ctx, n_subquestions))
    ctx.finish_task(t_collect, TaskStatus.COMPLETED, sources=len(links))
    ctx.persist_stats()
    return links


