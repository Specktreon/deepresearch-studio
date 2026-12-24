"""DuckDuckGo web search adapter (free, no API key), via the `ddgs` package.

DuckDuckGo throttles automated clients, so calls are spaced by a minimum interval and retried with
backoff on rate-limit/timeout errors. Results keep the same `SearchHit` structure as before.
"""

from __future__ import annotations

import asyncio
import logging
import re

from ddgs import DDGS
from ddgs.exceptions import DDGSException, RatelimitException, TimeoutException

from app.core.config import Settings, get_settings
from app.core.errors import IntegrationError
from app.core.security import domain_of
from app.services.http import MinIntervalLimiter
from app.services.types import SearchHit

log = logging.getLogger(__name__)

_DOCS_PATTERN = re.compile(r"(^docs?\.|\.readthedocs\.|^developer\.|^developers\.|^learn\.|/docs?/|/documentation/|/reference/|/api/)")
_limiter: MinIntervalLimiter | None = None
# Ad/redirect links some engines return (e.g. bing.com/aclick via Yahoo); they are not content pages.
_SEARCH_ENGINE_HOSTS = {"bing.com", "duckduckgo.com", "search.yahoo.com", "r.search.yahoo.com", "google.com",
                        "yandex.ru", "yandex.com", "search.brave.com"}


def looks_like_docs(url: str) -> bool:
    host = domain_of(url)
    path = url.split(host, 1)[-1] if host in url else url
    return bool(_DOCS_PATTERN.search(host) or _DOCS_PATTERN.search(path))


def _is_content_url(url: str | None) -> bool:
    return bool(url) and url.startswith(("http://", "https://")) and domain_of(url) not in _SEARCH_ENGINE_HOSTS


class DuckDuckGoSearch:
    name = "duckduckgo"
    category = "web"
    attempts = 5  # empty results are often transient, so allow several tries
    throttle_attempts = 3  # rate limits and timeouts: give up sooner

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def is_configured(self) -> bool:
        return True  # free, no key

    def _limiter(self) -> MinIntervalLimiter:
        global _limiter
        if _limiter is None:
            _limiter = MinIntervalLimiter(self.settings.search_min_interval_seconds)
        return _limiter

    def _search_sync(self, query: str, max_results: int) -> list[dict]:
        with DDGS(timeout=int(self.settings.http_timeout_seconds)) as ddgs:
            return ddgs.text(query, max_results=max_results, backend=self.settings.search_backend or "duckduckgo") or []

    async def search(self, query: str, max_results: int = 6, *, docs: bool = False) -> list[SearchHit]:
        q = f"{query} official documentation" if docs and "doc" not in query.lower() else query
        n = max(1, min(max_results, 20))
        rows: list[dict] = []
        for attempt in range(1, self.attempts + 1):
            await self._limiter().wait()
            try:
                found = await asyncio.to_thread(self._search_sync, q[:400], n)
                # Some engines return only ads or opaque relative links: treat that like an empty result.
                rows = [r for r in found if _is_content_url(r.get("href") or r.get("url"))]
                if not rows:
                    raise DDGSException("No results found.")
                break
            except (RatelimitException, TimeoutException) as exc:
                if attempt >= self.throttle_attempts:
                    raise IntegrationError("DuckDuckGo", f"rate limited or timed out after {attempt} attempts; "
                                           "try again later", retryable=True) from exc
                delay = 2.0 * 2 ** (attempt - 1)
                log.info("DuckDuckGo %s; retrying in %.0fs", type(exc).__name__, delay)
                await asyncio.sleep(delay)
            except DDGSException as exc:
                # ddgs reports "No results found." also when an engine serves a bot challenge, which happens
                # intermittently; a retry usually succeeds. Give up quietly (empty result) after the last attempt.
                if "no results" not in str(exc).lower():
                    raise IntegrationError("DuckDuckGo", str(exc)[:200]) from exc
                if attempt == self.attempts:
                    return []
                log.info("DuckDuckGo returned no results; retrying (attempt %d/%d)", attempt, self.attempts)
                await asyncio.sleep(1.0 * attempt)
        hits: list[SearchHit] = []
        for item in rows:
            url = item.get("href") or item.get("url")
            category = "docs" if (docs or looks_like_docs(url)) else "web"
            hits.append(
                SearchHit(
                    url=url,
                    title=(item.get("title") or url)[:500],
                    category=category,
                    provider=self.name,
                    snippet=(item.get("body") or "")[:2000],
                    published_date=item.get("date"),
                )
            )
        return hits
