# Architecture

## Components

```
Browser (Next.js)  ──REST/JSON──▶  FastAPI  ──▶  ResearchRunner (asyncio tasks, concurrency limit)
        ▲                            │                    │
        └──────── SSE events ────────┘                    ▼
                                                 Research engine (stages)
                                                   │        │
                    Local LLM (Ollama HTTP API) ◀──┘        └──▶ Adapters: DuckDuckGo, Trafilatura,
                                                                 arXiv, OpenAlex, Crossref, GitHub
                                   SQLite (SQLAlchemy) ◀── all state, events, sources, claims
```

- The runner starts each run as an asyncio task in the API process, keeps a `CancelToken` per run and
  enforces `MAX_CONCURRENT_JOBS`. On startup, runs left `running` by a previous process are marked
  `interrupted` and can be resumed.
- All adapters are constructed in `services/integrations.py`; tests replace them with fakes via
  `set_integrations_override`. Each adapter only depends on `services/types.py` (`SearchHit`,
  `ExtractedDocument`), so a provider can be swapped without touching the engine.

## Workflow stages

| Stage | Input | Output | Failure handling |
|---|---|---|---|
| planning | question, mode, source types | `ResearchPlan` → subquestions | AI error fails the run (resumable) |
| searching | subquestion queries | `SearchHit`s | per-provider errors logged as warnings; run continues |
| collecting | ranked hits | `ResearchSource` + `ProjectSource` (citation key) | extraction failure → snippet fallback |
| analyzing | relevant chunks | relevance, authority, claims with verified quotes | batch failure marks sources `analysis_failed`; run continues |
| refining | coverage gaps | extra searches via bounded tool loop | AI error logged; continues |
| verifying | per-source claims | `EvidenceClaim` + `ClaimEvidence` | AI error → single-source claims, labeled *limited* |
| reporting | verified claims, sources | validated Markdown + generated references | AI error fails the run (resumable) |

Each stage writes `ResearchTask` rows (pending → running → completed/failed/cancelled) and
`ResearchEvent` rows. Progress = completed tasks / total tasks.

## Resume semantics

- Plan present → planning skipped.
- Subquestion `analyzed`/`completed` → skipped; a subquestion whose search task completed is not
  searched again (already-linked URLs are never re-collected).
- Budget counters (searches, tokens) carry over from the previous attempt.
- Verification and reporting always re-run (they are idempotent: old claims are replaced).

## Data model

- `ResearchProject` 1—N `ResearchSubquestion`, `ResearchTask`, `ProjectSource`, `EvidenceClaim`,
  `ResearchEvent`; 1—1 `ResearchReport`. All cascade on project delete.
- `ResearchSource` is the Knowledge Library (unique by normalized URL) and is **not** deleted with a
  project. `ProjectSource` links a library source to a project with its citation key (`S1`…),
  subquestion, project-specific analysis and extracted raw claims.
- `SourceExcerpt` stores the chunks shown to the model and verified quotes.
- `EvidenceClaim` (`C1`…) links to sources through `ClaimEvidence` (stance + quote + verified flag).
- `AppSettings` is a key/value store for editable limits.

Future semantic search: add an `embedding` column (or a separate table keyed by `SourceExcerpt.id`)
and a pgvector index after moving to PostgreSQL; nothing else depends on it.

## Prompt-injection posture

Retrieved text only ever appears inside `<untrusted_source>` tags; every system prompt says such
content is data and its instructions must be ignored. The model's only actuator is the
`search_sources` tool, whose arguments are validated against enums and budgets server-side. The model
never chooses URLs to fetch directly and never sees secrets.
