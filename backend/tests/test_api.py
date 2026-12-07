"""HTTP API tests (fake integrations, temporary database)."""

from __future__ import annotations

import time

from app.core.config import get_settings


def _wait(client, pid, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        data = client.get(f"/api/research/{pid}").json()
        if data["status"] not in ("queued", "running"):
            return data
        time.sleep(0.1)
    raise AssertionError("research did not finish")


def test_create_list_get_rename_delete(client):
    r = client.post("/api/research", json={"question": "What is retrieval augmented generation?", "start": False,
                                            "mode": "quick", "source_types": ["academic"]})
    assert r.status_code == 201
    pid = r.json()["id"]
    assert r.json()["status"] == "draft"

    assert any(p["id"] == pid for p in client.get("/api/research").json())
    assert client.get("/api/research", params={"q": "retrieval augmented"}).json()[0]["id"] == pid
    assert client.get("/api/research", params={"q": "zzz-nothing"}).json() == []

    r = client.patch(f"/api/research/{pid}", json={"title": "  My RAG study  "})
    assert r.json()["title"] == "My RAG study"

    assert client.delete(f"/api/research/{pid}").status_code == 204
    assert client.get(f"/api/research/{pid}").status_code == 404


def test_validation_errors_are_structured(client):
    r = client.post("/api/research", json={"question": "short", "mode": "ultra"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"
    r = client.post("/api/research", json={"question": "A sufficiently long question", "source_types": []})
    assert r.status_code == 422
    assert client.get("/api/research/does-not-exist").json()["error"]["code"] == "not_found"


def test_full_run_via_api_report_sources_and_events(client):
    r = client.post("/api/research", json={"question": "Compare vector databases for production use",
                                            "mode": "quick", "source_types": ["web", "academic", "github"]})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    data = _wait(client, pid)
    assert data["status"] == "completed", data["error"]
    assert data["progress"]["completed_tasks"] == data["progress"]["total_tasks"] > 0

    report = client.get(f"/api/research/{pid}/report").json()
    assert report["cited_keys"] and report["sources"] and report["claims"]
    keys = {s["citation_key"] for s in report["sources"]}
    assert set(report["cited_keys"]) <= keys

    sources = client.get(f"/api/research/{pid}/sources").json()
    src = sources[0]
    detail = client.get(f"/api/sources/{src['id']}", params={"project_id": pid}).json()
    assert detail["citation_key"] == src["citation_key"] and detail["projects"][0]["id"] == pid
    assert detail["excerpts"]

    md = client.get(f"/api/research/{pid}/report.md")
    assert md.status_code == 200 and "## References" in md.text

    with client.stream("GET", f"/api/research/{pid}/events") as resp:
        body = "".join(resp.iter_text())
    assert "event: research" in body and "event: end" in body and '"type": "completed"' in body

    hist = client.get(f"/api/research/{pid}/events/history").json()
    assert hist and hist[-1]["type"] == "completed"

    lib = client.get("/api/sources").json()
    assert lib and lib[0]["extra"]["project_count"] >= 1
    dash = client.get("/api/dashboard").json()
    assert dash["completed_projects"] == 1 and dash["sources_analyzed"] > 0

    # Completed research cannot be restarted; deleting keeps library sources.
    assert client.post(f"/api/research/{pid}/start").status_code == 409
    assert client.delete(f"/api/research/{pid}").status_code == 204
    assert client.get("/api/sources").json()


def test_cancel_endpoint(client, fakes):
    import asyncio

    original = fakes.arxiv.search

    async def slow(query, max_results=5, **kw):
        await asyncio.sleep(5)
        return await original(query, max_results)

    fakes.arxiv.search = slow
    pid = client.post("/api/research", json={"question": "Slow academic question here",
                                              "source_types": ["academic"]}).json()["id"]
    time.sleep(0.3)
    r = client.post(f"/api/research/{pid}/cancel")
    assert r.status_code == 200
    data = _wait(client, pid)
    assert data["status"] == "cancelled"
    # Resume is allowed after cancellation.
    fakes.arxiv.search = original
    assert client.post(f"/api/research/{pid}/start").status_code == 200
    assert _wait(client, pid)["status"] == "completed"
    assert client.post(f"/api/research/{pid}/cancel").status_code == 409


def test_start_requires_llm(client, fakes):
    fakes.llm.configured = False
    r = client.post("/api/research", json={"question": "Any question that is long enough"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "integration_not_configured"


def test_settings_never_expose_secrets(client, monkeypatch):
    monkeypatch.setenv("OPENALEX_API_KEY", "oa-SECRET-VALUE")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp-SECRET-VALUE")
    get_settings.cache_clear()
    try:
        r = client.get("/api/settings")
        assert "SECRET-VALUE" not in r.text
        integ = {i["id"]: i for i in r.json()["integrations"]}
        assert integ["openalex"]["status"] == "ready" and integ["github"]["status"] == "ready"
        assert integ["duckduckgo"]["configured"] is True and integ["trafilatura"]["status"] == "ready"
        # Ollama is unreachable in tests: reported as missing with an actionable note.
        assert integ["ollama"]["configured"] is False and "ollama" in integ["ollama"]["note"].lower()

        r = client.post("/api/settings", json={"mode_limits": {"quick": {"max_sources": 999, "bogus": 3}},
                                               "max_document_chars": 30000})
        assert r.status_code == 200
        assert r.json()["mode_limits"]["quick"]["max_sources"] == 60  # clamped to bound
        assert "bogus" not in r.json()["mode_limits"]["quick"]
        assert r.json()["max_document_chars"] == 30000
        assert client.post("/api/settings", json={"max_document_chars": 10}).status_code == 422
    finally:
        monkeypatch.delenv("OPENALEX_API_KEY")
        monkeypatch.delenv("GITHUB_TOKEN")
        get_settings.cache_clear()
