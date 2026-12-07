# DeepResearch Studio

An autonomous, evidence-grounded AI research workspace. You ask a question; the agent plans the
research, searches the web, academic databases and GitHub, reads and analyzes sources, cross-checks
claims across sources, and writes a structured report where every citation links to a source that
was actually retrieved.

- **Frontend:** Next.js 16, React 19, TypeScript, Tailwind CSS v4, shadcn/ui, Lucide, Recharts
- **Backend:** Python, FastAPI, Pydantic, SQLAlchemy, SQLite (PostgreSQL-ready)
- **AI:** a local LLM via the Ollama HTTP API (default `qwen3:4b`; structured JSON outputs + tool calling)
- **Sources (all free):** DuckDuckGo (web/docs, via `ddgs`), Trafilatura + requests (page extraction), arXiv,
  OpenAlex, Crossref, GitHub REST API

No paid API is used anywhere.

---

## Quick start

Requirements: **Python 3.11+**, **Node.js 20+** and **[Ollama](https://ollama.com)**.

### 1. Local model

Install Ollama, then pull the default model (about 2.5 GB):

```powershell
ollama pull qwen3:4b
```

Ollama runs in the background after installation. If it does not, start it with `ollama serve`.

### 2. Configure

```powershell
Copy-Item .env.example .env
```

The defaults work as-is. Optionally set `OLLAMA_MODEL`, `GITHUB_TOKEN`, `OPENALEX_API_KEY` or `CONTACT_EMAIL`.

### 3. Backend (terminal 1)

```powershell
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m uvicorn app.main:app --reload --port 8000
```

macOS/Linux: use `.venv/bin/python` instead of `.venv\Scripts\python`.

The API runs at http://localhost:8000 (interactive docs at http://localhost:8000/docs).
The startup log lists which integrations are ready, limited or missing (including whether Ollama is
reachable and the model is pulled).

### 4. Frontend (terminal 2)

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:3000.

If the backend runs elsewhere, create `frontend/.env.local` with `NEXT_PUBLIC_API_URL=http://host:port`
and add the frontend origin to `FRONTEND_URL` in `.env` (comma-separated for several).

---

## Configuration

No API key is required. All variables are optional.

| Variable | Default | Purpose |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server. Research cannot start if it is unreachable or the model is not pulled (the UI shows a notice). |
| `OLLAMA_MODEL` | `qwen3:4b` | Any Ollama chat model with tool-calling support (e.g. `qwen3:8b`, `qwen3:14b` for better quality). |
| `OLLAMA_NUM_CTX` | `16384` | Context window. Larger fits more source text per call but needs more memory. |
| `GITHUB_TOKEN` | – | Free token (no scopes). Without it: about 10 GitHub searches/minute. |
| `OPENALEX_API_KEY` | – | Free key. Without it OpenAlex shares a small daily budget per IP address. |
| `CONTACT_EMAIL` | – | Sent to OpenAlex/Crossref for their "polite pool" (fewer throttles). |
| `SEARCH_BACKEND` | `duckduckgo` | `ddgs` backend(s). DuckDuckGo throttles automated searches; `duckduckgo,brave,mojeek,yahoo,google,yandex` or `auto` adds other free engines (an engine that fails is skipped and the search is retried). |

Tokens live only on the backend. The API never returns them; `/api/settings` only reports whether each one is set.

### Limitations of the free stack

- A 4B local model is much weaker than large hosted models: plans, claim extraction and reports are
  simpler, and structured output occasionally fails validation (retried once, then the stage degrades or
  fails with a clear message). Larger Qwen3 models improve quality if your hardware allows.
- Local inference is slow on CPU; a Standard run can take tens of minutes. Use Quick mode first.
- DuckDuckGo rate-limits or blocks automated searches from some networks (it may return no results).
  Searches are spaced and retried; set `SEARCH_BACKEND` to add other free engines if it persists.
- Trafilatura does not render JavaScript; such pages fall back to their search snippet ("snippet only").
- Academic sources provide metadata and abstracts only; some Crossref records have no abstract.

---

## How it works

The engine (`backend/app/services/research/engine.py`) is a fixed, resumable workflow — not an
open-ended agent loop:

1. **Plan** — the LLM turns the question into an objective, strategy and 2–N independent subquestions,
   each with search queries and the evidence required (structured output, validated with Pydantic,
   then normalized: limits, allowed source types, renumbered IDs).
2. **Execute** — per subquestion: search the selected integrations, deduplicate by normalized URL and
   title, rank by authority/relevance, retrieve content (requests + Trafilatura → snippet), store in
   the Knowledge Library. URLs already in the library are reused, not re-fetched (30-day freshness).
3. **Analyze** — documents are chunked and only the most relevant chunks (≈7k chars per source) are
   sent to the LLM. It returns relevance, authority, summary, limitations and claims with verbatim
   quotes. Quotes are checked against the stored text; claims whose quotes cannot be found are discarded.
4. **Refine** (Standard/Deep) — subquestions with too little evidence trigger a bounded tool-use loop:
   the LLM may call a single `search_sources` tool (max 3 rounds, 6 searches per iteration, global
   search budget). New sources are retrieved and analyzed.
5. **Verify** — the LLM consolidates per-source claims into findings, listing supporting and
   contradicting claim IDs (unknown IDs are dropped). Evidence labels are then assigned by
   transparent rules in code — *strong* (3+ independent domains), *moderate* (2), *limited* (1),
   *contested* (contradicted) — plus a qualitative confidence label. No numeric scores.
6. **Report** — the LLM writes the report from verified claims only, citing source keys like `[S3]`.
   Citations are validated: unknown keys are removed and recorded, and the **References section is
   generated from the database**, so every reference links to the retrieved URL. When no claims
   survive, a clear "insufficient evidence" report is produced without calling the model.

**Controls:** per-mode limits for subquestions, searches, sources, iterations, token budget (20 %
reserved for the report), runtime (soft limit moves on to verification; hard timeout stops), max
document size, retries with backoff on 429/5xx, duplicate detection, cancellation at every checkpoint,
and resume from the last completed step after failure, cancellation or server restart.

**Live progress** streams from FastAPI over Server-Sent Events (`/api/research/{id}/events`, with
`Last-Event-ID` resume). Progress is the ratio of completed workflow tasks stored in the database.

More detail: [docs/architecture.md](docs/architecture.md).

---

## Security

- API keys only in backend env vars; never sent to the browser.
- SSRF protection: only http/https, no credentials in URLs, standard ports only, hostnames resolved and
  rejected if any address is private, loopback, link-local, reserved or CGNAT; every redirect hop is
  re-validated; download size and stored text are capped.
- Retrieved content is untrusted: wrapped in `<untrusted_source>` tags with an explicit instruction never
  to follow embedded instructions; the only tool the model can call is the bounded search tool; no
  retrieved code is ever executed.
- Markdown is rendered without raw HTML; external links use `rel="noopener noreferrer nofollow"`.
- Input validation via Pydantic; structured JSON errors (`{"error": {"code", "message"}}`).

---

## Tests and checks

```powershell
cd backend
.venv\Scripts\python -m pytest -q
```

All external services are faked — no network or paid calls. Coverage includes planner validation,
deduplication, SSRF rules, quote verification (evidence extraction), citation validation, evidence
rules, the full workflow end to end, budgets, cancellation (token and task cancel), resume, missing
keys, library reuse, the refinement tool loop, and the HTTP API including SSE.

```powershell
cd frontend
npx tsc --noEmit
npm run lint
npm run build
```

---

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/research` | Create a project (`start: true` starts it immediately) |
| GET | `/api/research?q=&status=` | List/search projects (title, question, report text) |
| GET | `/api/research/{id}` | Project detail with plan, subquestions, tasks, progress |
| PATCH | `/api/research/{id}` | Rename |
| POST | `/api/research/{id}/start` | Start a draft, or resume a failed/cancelled/interrupted run |
| POST | `/api/research/{id}/cancel` | Cancel an active run |
| DELETE | `/api/research/{id}` | Delete a project (library sources are kept) |
| GET | `/api/research/{id}/events` | SSE stream of research events |
| GET | `/api/research/{id}/events/history` | Past events |
| GET | `/api/research/{id}/report` | Report with sources and claims |
| GET | `/api/research/{id}/report.md` | Report as a Markdown download |
| GET | `/api/research/{id}/sources` | Project sources |
| GET | `/api/research/{id}/claims` | Verified claims with evidence |
| GET | `/api/sources` | Knowledge Library |
| GET | `/api/sources/{id}?project_id=` | Source detail (+ project analysis, excerpts, claims) |
| GET / POST | `/api/settings` | Non-secret settings / update limits |
| GET | `/api/dashboard` | Dashboard counters |

---

## Project layout

```
backend/
  app/
    api/            FastAPI routers + serializers
    core/           config, logging, errors, security (SSRF, sanitization)
    database/       engine/session
    models/         SQLAlchemy models
    schemas/        API schemas and LLM structured-output schemas
    services/
      ai/           Ollama client + prompts
      search/       DuckDuckGo adapter
      extraction/   requests + Trafilatura (SSRF-guarded), chunking
      academic/     arXiv, OpenAlex and Crossref adapters
      github/       GitHub adapter
      research/     engine, planner, collector, analyzer, refiner, runner, modes
      verification/ evidence consolidation + strength rules
      reporting/    report generation + citation validation
  tests/
frontend/
  app/              routes: dashboard, research/new, research/[id], history, library, settings
  components/       app shell, research views (progress, report, sources, evidence), shadcn/ui
  hooks/ lib/ types/
docs/architecture.md
```

## Moving to PostgreSQL

Models use portable types (string UUIDs, JSON, Text). Install a driver (e.g. `psycopg[binary]`) and set
`DATABASE_URL=postgresql+psycopg://user:pass@host/db`. Tables are created on startup; add Alembic
for managed migrations when the schema starts evolving.
