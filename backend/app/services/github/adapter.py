"""GitHub REST API adapter: repository search plus README retrieval.

Repository code is never executed; READMEs are treated as untrusted text.
"""

from __future__ import annotations

import base64
import logging
import re

from app.core.config import Settings, get_settings
from app.core.errors import IntegrationError
from app.core.security import sanitize_text
from app.services.http import make_client, request_with_retry
from app.services.types import SearchHit

log = logging.getLogger(__name__)
API = "https://api.github.com"


class GitHubSearch:
    name = "github"
    category = "github"

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def is_configured(self) -> bool:
        return True  # unauthenticated works at a low rate limit (10 searches/min)

    @property
    def has_token(self) -> bool:
        return bool(self.settings.secret(self.settings.github_token))

    def _headers(self) -> dict:
        h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        token = self.settings.secret(self.settings.github_token)
        if token:
            h["Authorization"] = f"Bearer {token}"
        return h

    async def search(self, query: str, max_results: int = 4, *, with_readme: bool = True) -> list[SearchHit]:
        q = re.sub(r"[^\w\s\-.+#]", " ", query).strip()[:200]
        if not q:
            return []
        params = {"q": f"{q} in:name,description,readme", "per_page": max(1, min(max_results, 10))}
        async with make_client(self.settings.http_timeout_seconds, headers=self._headers()) as client:
            resp = await request_with_retry(
                client, "GET", f"{API}/search/repositories", service="GitHub", params=params, attempts=2
            )
            try:
                items = resp.json().get("items", []) or []
            except ValueError as exc:
                raise IntegrationError("GitHub", "invalid JSON response") from exc
            hits = [self._to_hit(it) for it in items if it.get("html_url")]
            if with_readme:
                for hit in hits:
                    try:
                        readme = await self._readme(client, hit.extra["full_name"])
                    except IntegrationError as exc:
                        log.info("README unavailable for %s: %s", hit.extra.get("full_name"), exc.message)
                        readme = None
                    if readme:
                        hit.content = (
                            f"Repository: {hit.extra['full_name']}\nDescription: {hit.snippet}\n"
                            f"Stars: {hit.extra.get('stars')} | Language: {hit.extra.get('language')} | "
                            f"Last push: {hit.extra.get('pushed_at')} | License: {hit.extra.get('license')}\n\n"
                            f"README:\n{readme}"
                        )
                        hit.content_basis = "readme"
        return hits

    @staticmethod
    def _to_hit(it: dict) -> SearchHit:
        lic = (it.get("license") or {}).get("spdx_id")
        owner = (it.get("owner") or {}).get("login")
        desc = (it.get("description") or "").strip()
        return SearchHit(
            url=it["html_url"],
            title=it.get("full_name") or it["html_url"],
            category="github",
            provider="github",
            snippet=desc[:1000],
            published_date=(it.get("created_at") or "")[:10] or None,
            authors=[owner] if owner else [],
            content=(
                f"Repository: {it.get('full_name')}\nDescription: {desc}\nStars: {it.get('stargazers_count')} | "
                f"Language: {it.get('language')} | Last push: {it.get('pushed_at')}"
            ),
            content_basis="metadata",
            extra={
                "full_name": it.get("full_name"),
                "stars": it.get("stargazers_count"),
                "forks": it.get("forks_count"),
                "language": it.get("language"),
                "updated_at": it.get("updated_at"),
                "pushed_at": it.get("pushed_at"),
                "license": lic,
                "archived": it.get("archived"),
                "open_issues": it.get("open_issues_count"),
                "topics": (it.get("topics") or [])[:10],
                "owner_type": (it.get("owner") or {}).get("type"),
            },
        )

    async def _readme(self, client, full_name: str) -> str | None:
        resp = await request_with_retry(client, "GET", f"{API}/repos/{full_name}/readme", service="GitHub", attempts=1)
        data = resp.json()
        if data.get("encoding") == "base64" and data.get("content"):
            raw = base64.b64decode(data["content"]).decode("utf-8", errors="replace")
            return sanitize_text(raw, 20_000)
        return None
