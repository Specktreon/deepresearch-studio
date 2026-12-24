"""Dependency-free HTML to text conversion and content chunking."""

from __future__ import annotations

import json
import re
from html import unescape
from html.parser import HTMLParser

_SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "iframe", "aside", "template"}
_BLOCK_TAGS = {"p", "div", "br", "li", "ul", "ol", "section", "article", "h1", "h2", "h3", "h4", "h5", "h6",
               "tr", "table", "pre", "blockquote", "main", "dd", "dt"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip_depth = 0
        self._in_title = False
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
        elif tag == "title":
            self._in_title = True
        elif tag == "meta":
            a = {k.lower(): (v or "") for k, v in attrs}
            name = (a.get("name") or a.get("property") or "").lower()
            if name in {"description", "og:title", "article:published_time", "date", "citation_publication_date"}:
                self.meta[name] = a.get("content", "")[:500]
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")
            if tag.startswith("h") and len(tag) == 2:
                self.parts.append("#" * int(tag[1]) + " ")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in _SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
        elif tag == "title":
            self._in_title = False
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip_depth:
            self.parts.append(data)


def html_to_text(html: str) -> tuple[str, str, dict]:
    parser = _TextExtractor()
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # malformed HTML: fall back to regex strip
        text = re.sub(r"<[^>]+>", " ", html)
        return unescape(text), "", {}
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip(), parser.title.strip(), parser.meta


_SCRIPT = re.compile(r"<script[^>]*>(.*?)</script>", re.S | re.I)
_JSON_START = re.compile(r"^\s*(?:(?:window|self|globalThis)\.[\w$.]+\s*=\s*)?(?=[{\[])")
_PROSE_KEYS = ("introduction", "intro", "articlebody", "body", "content", "text", "html")
_MIN_EMBEDDED_CHARS = 400


def embedded_article_text(html: str) -> str:
    """Article text that a JavaScript-rendered page ships as JSON inside its <script> tags.

    The JSON is only parsed, never executed. Text is taken from the single object holding the most prose, so
    menus, footers and teasers elsewhere in the data are not mixed in. Returns "" when nothing substantial exists.
    """
    best = ""
    for script in _SCRIPT.findall(html):
        start = _JSON_START.match(script)
        if not start:
            continue
        try:
            data, _ = json.JSONDecoder().raw_decode(script, start.end())
        except (ValueError, RecursionError):
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                stack.extend(node.values())
                fields = {str(k).lower(): v for k, v in node.items() if isinstance(v, str)}
                text = "\n\n".join(html_to_text(fields[k])[0] for k in _PROSE_KEYS if fields.get(k))
                if len(text) > len(best):
                    best = text
    return best if len(best) >= _MIN_EMBEDDED_CHARS else ""


_WORD = re.compile(r"[a-z0-9]{3,}")
_STOP = {"the", "and", "for", "with", "that", "this", "from", "are", "was", "what", "how", "why", "which", "does",
         "between", "their", "about", "into", "than", "have", "has", "can", "its", "use", "using"}


def chunk_text(text: str, size: int = 1800, overlap: int = 200) -> list[str]:
    """Split text into roughly `size`-char chunks, preferring paragraph boundaries."""
    text = text.strip()
    if not text:
        return []
    if len(text) <= size:
        return [text]
    chunks: list[str] = []
    paragraphs = re.split(r"\n{2,}", text)
    buf = ""
    for para in paragraphs:
        while len(para) > size:  # very long paragraph: hard split
            head, para = para[:size], para[size - overlap:]
            if buf:
                chunks.append(buf)
                buf = ""
            chunks.append(head)
        if len(buf) + len(para) + 2 <= size:
            buf = f"{buf}\n\n{para}" if buf else para
        else:
            if buf:
                chunks.append(buf)
            buf = para
    if buf:
        chunks.append(buf)
    return chunks


def terms(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP}


def select_relevant_chunks(text: str, query: str, budget_chars: int, chunk_size: int = 1800) -> list[tuple[int, str]]:
    """Pick the most query-relevant chunks within a character budget, returned in document order.

    The first chunk is always kept (it usually carries the title/abstract/intro context).
    """
    chunks = chunk_text(text, chunk_size)
    if not chunks:
        return []
    q = terms(query)
    scored = []
    for i, ch in enumerate(chunks):
        ct = terms(ch)
        overlap = len(q & ct)
        density = overlap / (1 + len(ct) ** 0.5)
        scored.append((overlap + density + (2.0 if i == 0 else 0.0), i))
    scored.sort(reverse=True)
    chosen: list[int] = []
    used = 0
    for _, i in scored:
        if used + len(chunks[i]) > budget_chars and chosen:
            continue
        chosen.append(i)
        used += len(chunks[i])
        if used >= budget_chars:
            break
    return [(i, chunks[i]) for i in sorted(chosen)]
