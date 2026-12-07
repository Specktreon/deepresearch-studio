"""Research mode limits (maximum targets, not promises) and the persisted, user-editable settings."""

from __future__ import annotations

import copy

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import AppSettings

DEFAULT_MODE_LIMITS: dict[str, dict[str, int]] = {
    "quick": {
        "max_subquestions": 3,
        "queries_per_subquestion": 1,
        "results_per_query": 4,
        "max_search_calls": 8,
        "max_sources": 10,
        "max_iterations": 1,
        "token_budget": 300_000,
        "max_runtime_seconds": 900,
        "report_max_tokens": 16_000,
    },
    "standard": {
        "max_subquestions": 5,
        "queries_per_subquestion": 2,
        "results_per_query": 5,
        "max_search_calls": 20,
        "max_sources": 20,
        "max_iterations": 2,
        "token_budget": 700_000,
        "max_runtime_seconds": 1800,
        "report_max_tokens": 32_000,
    },
    "deep": {
        "max_subquestions": 7,
        "queries_per_subquestion": 3,
        "results_per_query": 6,
        "max_search_calls": 40,
        "max_sources": 40,
        "max_iterations": 3,
        "token_budget": 1_600_000,
        "max_runtime_seconds": 3600,
        "report_max_tokens": 48_000,
    },
}

# Bounds for user edits so the agent can never be configured into an unbounded loop.
LIMIT_BOUNDS: dict[str, tuple[int, int]] = {
    "max_subquestions": (1, 10),
    "queries_per_subquestion": (1, 5),
    "results_per_query": (1, 10),
    "max_search_calls": (1, 80),
    "max_sources": (1, 60),
    "max_iterations": (1, 4),
    "token_budget": (50_000, 5_000_000),
    "max_runtime_seconds": (120, 7200),
    "report_max_tokens": (4_000, 64_000),
}

LENGTH_HINTS = {
    "quick": "concise, roughly 600-1,000 words",
    "standard": "detailed, roughly 1,500-2,500 words",
    "deep": "comprehensive, roughly 3,000-5,000 words",
}

MIN_SOURCES_FOR_COVERAGE = {"quick": 1, "standard": 2, "deep": 3}


def _get(db: Session, key: str):
    row = db.get(AppSettings, key)
    return row.value if row else None


def _set(db: Session, key: str, value) -> None:
    row = db.get(AppSettings, key)
    if row:
        row.value = value
    else:
        db.add(AppSettings(key=key, value=value))


def get_mode_limits(db: Session) -> dict[str, dict[str, int]]:
    limits = copy.deepcopy(DEFAULT_MODE_LIMITS)
    stored = _get(db, "mode_limits") or {}
    for mode, values in stored.items():
        if mode in limits and isinstance(values, dict):
            for k, v in values.items():
                if k in LIMIT_BOUNDS and isinstance(v, int):
                    lo, hi = LIMIT_BOUNDS[k]
                    limits[mode][k] = max(lo, min(hi, v))
    mult = _get(db, "token_budget_multiplier")
    if isinstance(mult, (int, float)) and mult > 0:
        for mode in limits:
            limits[mode]["token_budget"] = int(limits[mode]["token_budget"] * mult)
    return limits


def get_runtime_settings(db: Session) -> dict:
    s = get_settings()
    max_doc = _get(db, "max_document_chars")
    return {
        "mode_limits": get_mode_limits(db),
        "max_document_chars": int(max_doc) if isinstance(max_doc, int) else s.max_document_chars,
        "token_budget_multiplier": _get(db, "token_budget_multiplier") or 1.0,
    }


def update_settings(db: Session, *, mode_limits=None, max_document_chars=None, token_budget_multiplier=None) -> None:
    if mode_limits is not None:
        current = _get(db, "mode_limits") or {}
        for mode, values in mode_limits.items():
            if mode not in DEFAULT_MODE_LIMITS:
                continue
            clean = {}
            for k, v in values.items():
                if k in LIMIT_BOUNDS:
                    lo, hi = LIMIT_BOUNDS[k]
                    clean[k] = max(lo, min(hi, int(v)))
            current[mode] = {**current.get(mode, {}), **clean}
        _set(db, "mode_limits", current)
    if max_document_chars is not None:
        _set(db, "max_document_chars", int(max_document_chars))
    if token_budget_multiplier is not None:
        _set(db, "token_budget_multiplier", float(token_budget_multiplier))
    db.commit()
