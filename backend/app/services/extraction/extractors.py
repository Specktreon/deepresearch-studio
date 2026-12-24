"""Webpage extraction: pages are fetched with `requests` and the main content is extracted with Trafilatura.

Every URL (and every redirect hop) is validated against SSRF rules before any request is made, downloads
are size-capped, and retrieved text is treated strictly as untrusted data.
"""

from __future__ import annotations

import asyncio
import logging
import re
from urllib.parse import urljoin

import requests
import trafilatura

from app.core.config import Settings, get_settings
from app.core.errors import IntegrationError, UnsafeURLError
from app.core.security import sanitize_text, validate_public_url
from app.services.extraction.html_text import embedded_article_text, html_to_text
from app.services.http import USER_AGENT
from app.services.types import ExtractedDocument

log = logging.getLogger(__name__)

_BINARY_EXT = (".pdf", ".zip", ".gz", ".tar", ".exe", ".dmg", ".png", ".jpg", ".jpeg", ".gif", ".mp4", ".mp3")
_SERVICE = "Page fetch"
_MIN_TEXT_CHARS = 200
_PLACEHOLDER = re.compile(r"(enable|activate|requires?|turn on) javascript|javascript is (disabled|required)"
                          r"|activer javascript", re.I)


class TrafilaturaExtractor:
    """Follows redirects manually so every hop is SSRF-validated. No JavaScript rendering."""

    name = "trafilatura"
    max_redirects = 4

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def is_configured(self) -> bool:
        return self.settings.allow_direct_fetch

    async def extract(self, url: str) -> ExtractedDocument:
        return await asyncio.to_thread(self._extract_sync, url)

    def _fetch(self, url: str) -> tuple[str, str, str]:
        """Return (final_url, content_type, decoded body)."""
        if url.lower().split("?")[0].endswith(_BINARY_EXT):
            raise IntegrationError(_SERVICE, "binary documents are not extracted")
        current = url
        timeout = (10.0, self.settings.http_timeout_seconds)
        headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,text/plain;q=0.8"}
        with requests.Session() as session:
            for _ in range(self.max_redirects + 1):
                try:
                    current = validate_public_url(current)
                except UnsafeURLError as exc:
                    raise IntegrationError(_SERVICE, f"blocked unsafe URL: {exc}") from exc
                try:
                    resp = session.get(current, headers=headers, timeout=timeout, allow_redirects=False, stream=True)
                except requests.Timeout as exc:
                    raise IntegrationError(_SERVICE, "timed out", retryable=True) from exc
                except requests.RequestException as exc:
                    raise IntegrationError(_SERVICE, f"request failed: {type(exc).__name__}", retryable=True) from exc
                with resp:
                    if resp.status_code in (301, 302, 303, 307, 308):
                        loc = resp.headers.get("location")
                        if not loc:
                            raise IntegrationError(_SERVICE, "redirect without location")
                        current = urljoin(current, loc)
                        continue
                    if resp.status_code == 429:
                        raise IntegrationError(_SERVICE, "rate limited (HTTP 429)", retryable=True)
                    if resp.status_code >= 400:
                        blocked = resp.status_code in (401, 403)
                        raise IntegrationError(_SERVICE, f"HTTP {resp.status_code}"
                                               + (", the site does not allow automated reading" if blocked else ""))
                    ctype = resp.headers.get("content-type", "").lower()
                    if not any(t in ctype for t in ("text/html", "text/plain", "application/xhtml")):
                        raise IntegrationError(_SERVICE, f"unsupported content type: {ctype or 'unknown'}")
                    body = _read_capped(resp, self.settings.max_download_bytes)
                    encoding = resp.encoding or resp.apparent_encoding or "utf-8"
                    return current, ctype, body.decode(encoding, errors="replace")
        raise IntegrationError(_SERVICE, "too many redirects")

    def _extract_sync(self, url: str) -> ExtractedDocument:
        final_url, ctype, raw = self._fetch(url)
        title, published, description = "", None, ""
        if "html" in ctype:
            text = trafilatura.extract(raw, url=final_url, output_format="markdown", include_tables=True,
                                       include_comments=False, include_links=False, favor_recall=True) or ""
            meta = trafilatura.extract_metadata(raw, default_url=final_url)
            if meta is not None:
                title, published, description = meta.title or "", meta.date, meta.description or ""
            if not text.strip():
                # Trafilatura found no main content block: fall back to the plain built-in converter.
                text, fallback_title, fallback_meta = html_to_text(raw)
                title = title or fallback_title
                published = published or fallback_meta.get("article:published_time") or fallback_meta.get("date")
            if len(text.strip()) < _MIN_TEXT_CHARS or _is_placeholder(text):
                text = embedded_article_text(raw)
        else:
            text = raw
        text = sanitize_text(text, self.settings.max_document_chars)
        if len(text) < _MIN_TEXT_CHARS:
            raise IntegrationError(_SERVICE, "the page needs JavaScript or has almost no text")
        return ExtractedDocument(
            url=final_url,
            title=title[:500],
            text=text,
            provider=self.name,
            published_date=str(published)[:40] if published else None,
            extra={"description": description[:500]},
        )


def _is_placeholder(text: str) -> bool:
    """True for short "turn on JavaScript" notices served in place of the article."""
    return len(text) < 1_000 and bool(_PLACEHOLDER.search(text))


def _read_capped(resp: requests.Response, limit: int) -> bytes:
    buf = bytearray()
    for chunk in resp.iter_content(chunk_size=65_536):
        buf.extend(chunk)
        if len(buf) > limit:
            break
    return bytes(buf[:limit])
