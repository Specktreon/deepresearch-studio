"""Citation validation and reference-list generation.

The model may only cite keys that exist for the project. Anything else is removed and recorded.
The References section is generated from the database, never written by the model, so every
reference links to the URL that was actually retrieved.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# [S1], [S1, S2], [S1; S2], [S1-S3] are all recognized.
_CITE_GROUP = re.compile(r"\[(\s*S\d+(?:\s*[,;–-]\s*S?\d+)*\s*)\]")
_REFERENCES_HEADING = re.compile(r"^#{1,3}\s*(references|sources|bibliography|works cited)\s*$", re.I | re.M)


@dataclass
class CitationCheck:
    cited_keys: list[str] = field(default_factory=list)  # in order of first appearance
    invalid_keys: list[str] = field(default_factory=list)
    total_citations: int = 0
    removed_model_references: bool = False

    def as_dict(self) -> dict:
        return {
            "cited_keys": self.cited_keys,
            "invalid_keys": self.invalid_keys,
            "total_citations": self.total_citations,
            "valid": not self.invalid_keys,
            "removed_model_references": self.removed_model_references,
        }


def _expand(group: str) -> list[str]:
    keys: list[str] = []
    for part in re.split(r"\s*[,;]\s*", group.strip()):
        m = re.match(r"S(\d+)\s*[–-]\s*S?(\d+)$", part.strip())
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if 0 < b - a <= 10:
                keys.extend(f"S{i}" for i in range(a, b + 1))
                continue
        m = re.match(r"S(\d+)$", part.strip())
        if m:
            keys.append(f"S{int(m.group(1))}")
    return keys


def strip_model_references(markdown: str) -> tuple[str, bool]:
    m = _REFERENCES_HEADING.search(markdown)
    if not m:
        return markdown, False
    # Remove from the heading up to the next heading of the same or higher level (or end).
    level = len(re.match(r"^#+", m.group(0)).group(0))
    rest = markdown[m.end():]
    nxt = re.search(rf"^#{{1,{level}}}\s", rest, re.M)
    tail = rest[nxt.start():] if nxt else ""
    return (markdown[: m.start()].rstrip() + "\n\n" + tail).strip() + "\n", True


def validate_citations(markdown: str, valid_keys: set[str]) -> tuple[str, CitationCheck]:
    """Normalize citation groups to [S1][S2] form, drop unknown keys, and report what was cited."""
    check = CitationCheck()
    markdown, check.removed_model_references = strip_model_references(markdown)
    seen: dict[str, None] = {}
    invalid: dict[str, None] = {}

    def repl(m: re.Match) -> str:
        keys = _expand(m.group(1))
        good = []
        for k in keys:
            check.total_citations += 1
            if k in valid_keys:
                good.append(k)
                seen.setdefault(k, None)
            else:
                invalid.setdefault(k, None)
        return "".join(f"[{k}]" for k in dict.fromkeys(good))

    out = _CITE_GROUP.sub(repl, markdown)
    out = re.sub(r"[ \t]+([.,;:])", r"\1", out)  # tidy spaces left by removed citations
    check.cited_keys = list(seen)
    check.invalid_keys = list(invalid)
    return out, check


_BASIS_TEXT = {
    "full_text": "full text retrieved",
    "abstract": "abstract only",
    "summary": "summary only",
    "readme": "README and repository metadata",
    "snippet": "search snippet only",
    "metadata": "metadata only",
}


def _md_escape(text: str) -> str:
    return re.sub(r"([\[\]])", r"\\\1", text)


def build_references(cited: list[str], sources: dict[str, dict]) -> str:
    """sources: citation_key -> {title,url,domain,authors,published_date,retrieved_at,content_basis,category}."""
    lines = ["## References", ""]
    ordered = sorted(cited, key=lambda k: int(k[1:]))
    if not ordered:
        lines.append("_No sources were cited in this report._")
    for k in ordered:
        s = sources[k]
        parts = [f"**[{k}]** [{_md_escape(s['title'] or s['url'])}]({s['url']})"]
        meta = [s.get("domain") or ""]
        if s.get("authors"):
            a = s["authors"]
            meta.append(", ".join(a[:3]) + (" et al." if len(a) > 3 else ""))
        if s.get("published_date"):
            meta.append(f"published {s['published_date']}")
        meta.append(f"retrieved {s['retrieved_at']}")
        meta.append(_BASIS_TEXT.get(s.get("content_basis"), s.get("content_basis") or ""))
        parts.append(" — " + " · ".join(x for x in meta if x))
        lines.append("- " + "".join(parts))
    return "\n".join(lines) + "\n"


def extract_section(markdown: str, heading: str) -> str | None:
    m = re.search(rf"^##\s*{re.escape(heading)}\s*$", markdown, re.I | re.M)
    if not m:
        return None
    rest = markdown[m.end():]
    nxt = re.search(r"^##\s", rest, re.M)
    return (rest[: nxt.start()] if nxt else rest).strip() or None


def extract_title(markdown: str) -> str | None:
    m = re.search(r"^#\s+(.+)$", markdown, re.M)
    return m.group(1).strip() if m else None
