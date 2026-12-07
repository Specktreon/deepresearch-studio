from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.session import get_db
from app.schemas.api import SettingsUpdate
from app.services.integrations import integration_status
from app.services.research.modes import LIMIT_BOUNDS, get_runtime_settings, update_settings
from app.services.verification.verifier import CONFIDENCE_RULES, STRENGTH_RULES

router = APIRouter(prefix="/api", tags=["settings"])


def _settings_payload(db: Session) -> dict:
    s = get_settings()
    rt = get_runtime_settings(db)
    # Never include secrets: only booleans describing whether each key is set.
    return {
        "model": s.model_name,
        "model_source": "OLLAMA_MODEL" if s.ollama_model.strip() else "default",
        "ollama_base_url": s.ollama_base_url,
        "num_ctx": s.ollama_num_ctx,
        "integrations": integration_status(s),
        "mode_limits": rt["mode_limits"],
        "limit_bounds": {k: list(v) for k, v in LIMIT_BOUNDS.items()},
        "max_document_chars": rt["max_document_chars"],
        "token_budget_multiplier": rt["token_budget_multiplier"],
        "evidence_rules": {"strength": STRENGTH_RULES, "confidence": CONFIDENCE_RULES},
    }


@router.get("/settings")
def get_app_settings(db: Session = Depends(get_db)):
    return _settings_payload(db)


@router.post("/settings")
def update_app_settings(body: SettingsUpdate, db: Session = Depends(get_db)):
    update_settings(db, mode_limits=body.mode_limits, max_document_chars=body.max_document_chars,
                    token_budget_multiplier=body.token_budget_multiplier)
    return _settings_payload(db)


@router.get("/health")
def health():
    s = get_settings()
    statuses = integration_status(s)
    return {"status": "ok", "llm_ready": statuses[0]["configured"]}
