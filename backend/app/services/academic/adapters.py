"""Academic search adapters: arXiv (Atom API), OpenAlex and Crossref (all free public APIs).

Only metadata and abstracts are retrieved. Sources are marked content_basis="abstract" so the
report never claims a full paper was read.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from html import unescape

from app.core.config import Settings, get_settings
from app.core.errors import IntegrationError
from app.core.security import sanitize_text
from app.services.http import MinIntervalLimiter, make_client, request_with_retry
from app.services.types import SearchHit

ARXIV_URL = "https://export.arxiv.org/api/query"
OPENALEX_URL = "https://api.openalex.org/works"
CROSSREF_URL = "https://api.crossref.org/works"
_ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}

_arxiv_limiter = MinIntervalLimiter(3.0)  # arXiv asks for one request every 3 seconds
_openalex_limiter = MinIntervalLimiter(0.2)  # OpenAlex allows ~10 req/s
_crossref_limiter = MinIntervalLimiter(1.0)


def _clean_query(query: str) -> str:
    return re.sub(r"[^\w\s\-.:+]", " ", query).strip()[:300]


class ArxivSearch:
    name = "arxiv"
    category = "academic"

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def is_configured(self) -> bool:
        return True  # public API, no key

    async def search(self, query: str, max_results: int = 5) -> list[SearchHit]:
        words = _clean_query(query).split()
        if not words:
            return []
        search_query = " AND ".join(f"all:{w}" for w in words[:8])
        params = {"search_query": search_query, "start": 0, "max_results": max(1, min(max_results, 20)),
                  "sortBy": "relevance", "sortOrder": "descending"}
        await _arxiv_limiter.wait()
        async with make_client(self.settings.http_timeout_seconds, follow_redirects=True) as client:
            resp = await request_with_retry(client, "GET", ARXIV_URL, service="arXiv", params=params, base_delay=3.0)
        return parse_arxiv_feed(resp.text)


def parse_arxiv_feed(xml_text: str) -> list[SearchHit]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise IntegrationError("arXiv", "invalid XML response") from exc
    hits: list[SearchHit] = []
    for entry in root.findall("a:entry", _ATOM):
        title = " ".join((entry.findtext("a:title", "", _ATOM) or "").split())
        abstract = sanitize_text(" ".join((entry.findtext("a:summary", "", _ATOM) or "").split()))
        url = (entry.findtext("a:id", "", _ATOM) or "").strip()
        if not url or not title or "arxiv.org" not in url:
            continue
        url = url.replace("http://", "https://")
        authors = [a.findtext("a:name", "", _ATOM).strip() for a in entry.findall("a:author", _ATOM)]
        published = (entry.findtext("a:published", "", _ATOM) or "")[:10] or None
        cats = [c.get("term") for c in entry.findall("a:category", _ATOM) if c.get("term")]
        hits.append(
            SearchHit(
                url=url,
                title=title,
                category="academic",
                provider="arxiv",
                snippet=abstract[:600],
                published_date=published,
                authors=[a for a in authors if a][:20],
                content=abstract or None,
                content_basis="abstract" if abstract else "metadata",
                extra={"venue": "arXiv (preprint)", "categories": cats[:6], "peer_reviewed": False},
            )
        )
    return hits


def _polite_params(settings: Settings) -> dict:
    email = settings.contact_email.strip()
    return {"mailto": email} if email else {}


def _json(resp, service: str) -> dict:
    try:
        return resp.json()
    except ValueError as exc:
        raise IntegrationError(service, "invalid JSON response") from exc


class OpenAlexSearch:
    name = "openalex"
    category = "academic"
    fields = ("id,doi,display_name,publication_date,authorships,abstract_inverted_index,primary_location,"
              "cited_by_count,type,ids")

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def is_configured(self) -> bool:
        return True  # public API; a free key is optional

    async def search(self, query: str, max_results: int = 5) -> list[SearchHit]:
        params = {"search": _clean_query(query), "per_page": max(1, min(max_results, 25)), "select": self.fields,
                  **_polite_params(self.settings)}
        key = self.settings.secret(self.settings.openalex_api_key)
        if key:
            params["api_key"] = key
        await _openalex_limiter.wait()
        async with make_client(self.settings.http_timeout_seconds) as client:
            resp = await request_with_retry(client, "GET", OPENALEX_URL, service="OpenAlex", params=params,
                                            base_delay=2.0)
        return parse_openalex_results(_json(resp, "OpenAlex"))


def _openalex_abstract(inverted: dict | None) -> str:
    """OpenAlex ships abstracts as an inverted index {word: [positions]}; rebuild the text."""
    if not inverted:
        return ""
    words: dict[int, str] = {}
    for word, positions in inverted.items():
        for pos in positions or []:
            words[int(pos)] = word
    return " ".join(words[i] for i in sorted(words))


def parse_openalex_results(data: dict) -> list[SearchHit]:
    hits: list[SearchHit] = []
    for w in data.get("results", []) or []:
        title = " ".join((w.get("display_name") or "").split())
        doi = (w.get("doi") or "").replace("https://doi.org/", "") or None
        url = f"https://doi.org/{doi}" if doi else (w.get("id") or "")
        if not title or not url:
            continue
        abstract = sanitize_text(_openalex_abstract(w.get("abstract_inverted_index")))
        source = ((w.get("primary_location") or {}).get("source") or {})
        venue = source.get("display_name")
        authors = [((a.get("author") or {}).get("display_name") or "") for a in (w.get("authorships") or [])]
        hits.append(
            SearchHit(
                url=url,
                title=title[:500],
                category="academic",
                provider="openalex",
                snippet=abstract[:600],
                published_date=w.get("publication_date"),
                authors=[a for a in authors if a][:20],
                content=abstract or None,
                content_basis="abstract" if abstract else "metadata",
                extra={
                    "venue": venue,
                    "citation_count": w.get("cited_by_count"),
                    "doi": doi,
                    "openalex_id": w.get("id"),
                    "peer_reviewed": bool(venue) and source.get("type") == "journal",
                },
            )
        )
    return hits


class CrossrefSearch:
    name = "crossref"
    category = "academic"
    fields = "DOI,title,author,abstract,published,container-title,URL,type,is-referenced-by-count"

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def is_configured(self) -> bool:
        return True  # public API, no key

    async def search(self, query: str, max_results: int = 5) -> list[SearchHit]:
        params = {"query": _clean_query(query), "rows": max(1, min(max_results, 20)), "select": self.fields,
                  **_polite_params(self.settings)}
        await _crossref_limiter.wait()
        async with make_client(self.settings.http_timeout_seconds) as client:
            resp = await request_with_retry(client, "GET", CROSSREF_URL, service="Crossref", params=params,
                                            base_delay=2.0)
        return parse_crossref_results(_json(resp, "Crossref"))


_JATS_TAG = re.compile(r"<[^>]+>")


def parse_crossref_results(data: dict) -> list[SearchHit]:
    hits: list[SearchHit] = []
    for it in ((data.get("message") or {}).get("items") or []):
        title = " ".join(" ".join(it.get("title") or []).split())
        doi = it.get("DOI")
        if not title or not doi:
            continue
        # Crossref abstracts are JATS XML fragments: strip tags and the leading "Abstract" heading.
        abstract = sanitize_text(" ".join(unescape(_JATS_TAG.sub(" ", it.get("abstract") or "")).split()))
        abstract = re.sub(r"^abstract\s*[:.]?\s*", "", abstract, flags=re.I)
        parts = ((it.get("published") or {}).get("date-parts") or [[None]])[0]
        published = "-".join(f"{p:02d}" if i else str(p) for i, p in enumerate(parts) if p) or None
        authors = [" ".join(x for x in (a.get("given"), a.get("family")) if x) for a in (it.get("author") or [])]
        venue = (it.get("container-title") or [None])[0]
        hits.append(
            SearchHit(
                url=f"https://doi.org/{doi}",
                title=title[:500],
                category="academic",
                provider="crossref",
                snippet=abstract[:600],
                published_date=published,
                authors=[a for a in authors if a][:20],
                content=abstract or None,
                content_basis="abstract" if abstract else "metadata",
                extra={
                    "venue": venue,
                    "citation_count": it.get("is-referenced-by-count"),
                    "doi": doi,
                    "peer_reviewed": it.get("type") == "journal-article",
                },
            )
        )
    return hits
