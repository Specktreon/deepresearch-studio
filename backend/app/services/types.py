"""Adapter-neutral data types shared by all source adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class SearchHit:
    url: str
    title: str
    category: str  # web | academic | github | docs
    provider: str  # duckduckgo | arxiv | openalex | crossref | github
    snippet: str = ""
    published_date: str | None = None
    authors: list[str] = field(default_factory=list)
    # Some providers return substantive content directly (arXiv/S2 abstracts, GitHub README).
    content: str | None = None
    content_basis: str | None = None  # abstract | readme | snippet
    score: float | None = None
    extra: dict = field(default_factory=dict)


@dataclass
class ExtractedDocument:
    url: str
    title: str
    text: str
    provider: str
    published_date: str | None = None
    extra: dict = field(default_factory=dict)


class SearchAdapter(Protocol):
    name: str
    category: str

    def is_configured(self) -> bool: ...

    async def search(self, query: str, max_results: int) -> list[SearchHit]: ...


class ExtractionAdapter(Protocol):
    name: str

    def is_configured(self) -> bool: ...

    async def extract(self, url: str) -> ExtractedDocument: ...
