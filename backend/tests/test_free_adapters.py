"""Adapter tests for the free integrations (Ollama, DuckDuckGo, Trafilatura). No network access."""

from __future__ import annotations

import json

import httpx
import pytest
import requests
from ddgs.exceptions import DDGSException, RatelimitException
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.errors import IntegrationError
from app.services.ai.ollama import AIError, OllamaClient
from app.services.extraction.extractors import TrafilaturaExtractor
from app.services.search import duckduckgo
from app.services.search.duckduckgo import DuckDuckGoSearch


class Answer(BaseModel):
    answer: str
    count: int


def _ollama(handler) -> OllamaClient:
    return OllamaClient(get_settings(), transport=httpx.MockTransport(handler))


# ------------------------------------------------------------------ Ollama
async def test_ollama_structured_validates_and_reports_usage():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.update(body)
        return httpx.Response(200, json={"message": {"role": "assistant", "content": '{"answer": "x", "count": 2}'},
                                         "done_reason": "stop", "prompt_eval_count": 50, "eval_count": 7})

    usage = []
    out = await _ollama(handler).structured(system="s", prompt="p", schema=Answer, max_tokens=500,
                                            on_usage=lambda i, o: usage.append((i, o)))
    assert out == Answer(answer="x", count=2)
    assert usage == [(50, 7)]
    assert seen["model"] == get_settings().model_name and seen["stream"] is False
    assert seen["format"]["properties"]["count"]["type"] == "integer"
    assert seen["options"]["num_predict"] <= 500


async def test_ollama_structured_retries_once_then_fails():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"message": {"content": "<think>hmm</think>not json"}, "done_reason": "stop"})

    with pytest.raises(AIError, match="valid structured output"):
        await _ollama(handler).structured(system="s", prompt="p", schema=Answer)
    assert len(calls) == 2


async def test_ollama_errors_are_actionable():
    def missing_model(request):
        return httpx.Response(404, json={"error": "model 'qwen3:4b' not found, try pulling it first"})

    with pytest.raises(AIError, match="ollama pull"):
        await _ollama(missing_model).write(system="s", prompt="p")

    def down(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(AIError, match="Could not reach Ollama"):
        await _ollama(down).write(system="s", prompt="p")


async def test_ollama_tool_turn_parses_calls():
    def handler(request):
        body = json.loads(request.content)
        assert body["tools"][0]["function"]["name"] == "search_sources"
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "search_sources", "arguments": {"subquestion_id": "SQ1", "query": "q"}}}]}})

    turn = await _ollama(handler).tool_turn(system="s", messages=[{"role": "user", "content": "u"}],
                                            tools=[{"type": "function", "function": {"name": "search_sources"}}])
    assert turn.tool_calls[0].name == "search_sources" and turn.tool_calls[0].input["query"] == "q"
    assert turn.message["tool_calls"]


async def test_ollama_write_strips_inline_reasoning():
    def handler(request):
        return httpx.Response(200, json={"message": {"content": "We need to plan the report...\n</think>\n\n# Title\n\nBody"},
                                         "done_reason": "stop"})

    assert await _ollama(handler).write(system="s", prompt="p") == "# Title\n\nBody"


# ------------------------------------------------------------------ DuckDuckGo
@pytest.fixture()
def fast_ddg(monkeypatch):
    monkeypatch.setattr(duckduckgo, "_limiter", duckduckgo.MinIntervalLimiter(0))

    async def no_sleep(_):
        return None

    monkeypatch.setattr(duckduckgo.asyncio, "sleep", no_sleep)


async def test_duckduckgo_maps_results_and_retries_rate_limits(monkeypatch, fast_ddg):
    attempts = []

    def fake(self, query, n):
        attempts.append(query)
        if len(attempts) == 1:
            raise RatelimitException("202 Ratelimit")
        return [{"title": "Docs", "href": "https://docs.example.com/guide", "body": "b"},
                {"title": "bad", "href": "javascript:alert(1)", "body": ""},
                {"title": "ad", "href": "https://www.bing.com/aclick?ld=x", "body": ""}]

    monkeypatch.setattr(DuckDuckGoSearch, "_search_sync", fake)
    hits = await DuckDuckGoSearch(get_settings()).search("vector db", 5)
    assert len(attempts) == 2
    assert [h.url for h in hits] == ["https://docs.example.com/guide"]
    assert hits[0].provider == "duckduckgo" and hits[0].category == "docs" and hits[0].snippet == "b"


async def test_duckduckgo_retries_empty_results_then_gives_up(monkeypatch, fast_ddg):
    calls = []

    def fake(self, query, n):
        calls.append(query)
        raise DDGSException("No results found.")

    monkeypatch.setattr(DuckDuckGoSearch, "_search_sync", fake)
    assert await DuckDuckGoSearch(get_settings()).search("q") == []
    assert len(calls) == DuckDuckGoSearch.attempts


async def test_duckduckgo_retries_when_every_link_is_unusable(monkeypatch, fast_ddg):
    batches = [[{"title": "opaque", "href": "/go/v1/abc", "body": ""}],
               [{"title": "ok", "href": "https://example.com/a", "body": "b"}]]
    monkeypatch.setattr(DuckDuckGoSearch, "_search_sync", lambda self, query, n: batches.pop(0))
    hits = await DuckDuckGoSearch(get_settings()).search("q")
    assert [h.url for h in hits] == ["https://example.com/a"]


async def test_duckduckgo_persistent_rate_limit_raises(monkeypatch, fast_ddg):
    def fake(self, query, n):
        raise RatelimitException("202 Ratelimit")

    monkeypatch.setattr(DuckDuckGoSearch, "_search_sync", fake)
    with pytest.raises(IntegrationError, match="rate limited"):
        await DuckDuckGoSearch(get_settings()).search("q")


# ------------------------------------------------------------------ Trafilatura extraction
class _FakeResp:
    def __init__(self, status, body=b"", headers=None):
        self.status_code = status
        self.headers = headers or {}
        self._body = body
        self.encoding = "utf-8"
        self.apparent_encoding = "utf-8"

    def iter_content(self, chunk_size=1):
        yield self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


ARTICLE = ("<html><head><title>Bench</title><meta property='article:published_time' content='2024-02-03'></head>"
           "<body><nav>menu</nav><article><h1>Bench</h1>"
           + "".join(f"<p>Paragraph {i}: the index served queries at low latency in this measured test run.</p>"
                     for i in range(8))
           + "</article><footer>footer</footer></body></html>").encode()


def test_trafilatura_extracts_main_content_and_revalidates_redirects(monkeypatch):
    monkeypatch.setattr("app.services.extraction.extractors.validate_public_url", lambda u: u)
    responses = {
        "https://example.com/a": _FakeResp(302, headers={"location": "/b"}),
        "https://example.com/b": _FakeResp(200, ARTICLE, {"content-type": "text/html; charset=utf-8"}),
    }
    monkeypatch.setattr(requests.Session, "get", lambda self, url, **kw: responses[url])
    doc = TrafilaturaExtractor(get_settings())._extract_sync("https://example.com/a")
    assert doc.url == "https://example.com/b" and doc.provider == "trafilatura"
    assert "Paragraph 3" in doc.text and "menu" not in doc.text and "footer" not in doc.text
    assert doc.title == "Bench" and doc.published_date == "2024-02-03"


def test_trafilatura_blocks_private_redirect(monkeypatch):
    monkeypatch.setattr(requests.Session, "get",
                        lambda self, url, **kw: _FakeResp(302, headers={"location": "http://169.254.169.254/x"}))
    with pytest.raises(IntegrationError, match="blocked unsafe URL"):
        TrafilaturaExtractor(get_settings())._extract_sync("https://example.com/a")


def _serve(monkeypatch, body: str, status: int = 200):
    monkeypatch.setattr("app.services.extraction.extractors.validate_public_url", lambda u: u)
    monkeypatch.setattr(requests.Session, "get", lambda self, url, **kw: _FakeResp(
        status, body.encode(), {"content-type": "text/html; charset=utf-8"}))


def test_javascript_page_uses_embedded_article(monkeypatch):
    data = {"menu": [{"title": "Home", "text": "Menu text"}],
            "node": {"introduction": "<p>Officers raided a factory.</p>",
                     "body": "<p>" + "The raid found counterfeit goods in three zones. " * 12 + "</p>"}}
    _serve(monkeypatch, "<html><head><title>Raid</title></head><body><div id='app'>Loading</div><script>"
           f"window.SERVER_DATA={json.dumps(data)};run()</script></body></html>")
    doc = TrafilaturaExtractor(get_settings())._extract_sync("https://example.com/a")
    assert doc.text.startswith("Officers raided a factory.")
    assert "three zones" in doc.text and "<p>" not in doc.text and "Menu text" not in doc.text


def test_javascript_page_without_article_still_fails(monkeypatch):
    _serve(monkeypatch, '<html><body>Loading<script>window.D={"a":{"text":"short"}}</script>'
           "<script>window.E={broken</script></body></html>")
    with pytest.raises(IntegrationError, match="needs JavaScript"):
        TrafilaturaExtractor(get_settings())._extract_sync("https://example.com/a")


def test_blocked_page_explains_why(monkeypatch):
    _serve(monkeypatch, "denied", status=403)
    with pytest.raises(IntegrationError, match="does not allow automated reading"):
        TrafilaturaExtractor(get_settings())._extract_sync("https://example.com/a")


def test_enable_javascript_notice_is_not_an_article(monkeypatch):
    notice = "JavaScript is disabled in your browser. Please enable JavaScript to proceed. " + "Check your network. " * 12
    _serve(monkeypatch, f"<html><body><main><p>{notice}</p></main></body></html>")
    with pytest.raises(IntegrationError, match="needs JavaScript"):
        TrafilaturaExtractor(get_settings())._extract_sync("https://example.com/a")
