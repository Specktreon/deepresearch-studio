"""Registry of external-service adapters and their configuration status.

Adapters are constructed here so they can be swapped (or mocked in tests) in one place.
All integrations are free: a local Ollama model, DuckDuckGo, Trafilatura, arXiv, OpenAlex, Crossref
and the GitHub REST API.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.config import Settings, get_settings
from app.services.academic.adapters import ArxivSearch, CrossrefSearch, OpenAlexSearch
from app.services.ai.ollama import OllamaClient, check_ollama
from app.services.extraction.extractors import TrafilaturaExtractor
from app.services.github.adapter import GitHubSearch
from app.services.search.duckduckgo import DuckDuckGoSearch


@dataclass
class Integrations:
    llm: OllamaClient
    web: DuckDuckGoSearch
    extractor: TrafilaturaExtractor
    arxiv: ArxivSearch
    openalex: OpenAlexSearch
    crossref: CrossrefSearch
    github: GitHubSearch

    def available_source_types(self) -> dict[str, bool]:
        return {
            "web": self.web.is_configured(),
            "docs": self.web.is_configured(),
            "academic": self.arxiv.is_configured() or self.openalex.is_configured() or self.crossref.is_configured(),
            "github": self.github.is_configured(),
        }


_override: Integrations | None = None


def build_integrations(settings: Settings | None = None) -> Integrations:
    if _override is not None:
        return _override
    s = settings or get_settings()
    return Integrations(
        llm=OllamaClient(s),
        web=DuckDuckGoSearch(s),
        extractor=TrafilaturaExtractor(s),
        arxiv=ArxivSearch(s),
        openalex=OpenAlexSearch(s),
        crossref=CrossrefSearch(s),
        github=GitHubSearch(s),
    )


def set_integrations_override(value: Integrations | None) -> None:
    """Test hook: replace all adapters with fakes."""
    global _override
    _override = value


def integration_status(settings: Settings | None = None, *, probe_llm: bool = True) -> list[dict]:
    s = settings or get_settings()
    has = lambda v: bool(s.secret(v))  # noqa: E731
    if probe_llm:
        llm_ready, llm_note = check_ollama(s)
    else:
        llm_ready, llm_note = bool(s.ollama_base_url.strip()), None
    return [
        {
            "id": "ollama",
            "name": f"Ollama ({s.model_name})",
            "env_var": "OLLAMA_MODEL",
            "required": True,
            "configured": llm_ready,
            "status": "ready" if llm_ready else "missing",
            "purpose": "Local LLM for planning, source analysis, verification and report writing",
            "note": llm_note,
        },
        {
            "id": "duckduckgo",
            "name": "DuckDuckGo Search",
            "env_var": None,
            "required": False,
            "configured": True,
            "status": "ready",
            "purpose": "General web and technical documentation search",
            "note": "Free, no key. May rate-limit automated searches; requests are spaced and retried.",
        },
        {
            "id": "trafilatura",
            "name": "Trafilatura",
            "env_var": None,
            "required": False,
            "configured": s.allow_direct_fetch,
            "status": "ready" if s.allow_direct_fetch else "missing",
            "purpose": "Full-page content extraction for web results",
            "note": "Local extraction, no JavaScript rendering." if s.allow_direct_fetch
            else "Page fetching is disabled (ALLOW_DIRECT_FETCH=false): only search snippets are analyzed.",
        },
        {
            "id": "arxiv",
            "name": "arXiv",
            "env_var": None,
            "required": False,
            "configured": True,
            "status": "ready",
            "purpose": "Academic preprints (metadata and abstracts)",
            "note": "Public API, no key required.",
        },
        {
            "id": "openalex",
            "name": "OpenAlex",
            "env_var": "OPENALEX_API_KEY",
            "required": False,
            "configured": True,
            "status": "ready" if has(s.openalex_api_key) else "limited",
            "purpose": "Academic paper metadata, abstracts and citation counts",
            "note": None if has(s.openalex_api_key) else "Works without a key on a small shared daily budget; a free key raises it.",
        },
        {
            "id": "crossref",
            "name": "Crossref",
            "env_var": None,
            "required": False,
            "configured": True,
            "status": "ready",
            "purpose": "DOI metadata and abstracts for published works",
            "note": "Public API, no key required.",
        },
        {
            "id": "github",
            "name": "GitHub",
            "env_var": "GITHUB_TOKEN",
            "required": False,
            "configured": True,
            "status": "ready" if has(s.github_token) else "limited",
            "purpose": "Repository search, metadata and READMEs",
            "note": None if has(s.github_token) else "Unauthenticated: about 10 searches per minute.",
        },
    ]
