"""FastAPI application entry point.

Run: uvicorn app.main:app --reload --port 8000   (from the backend/ directory)
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import library, research, settings as settings_api
from app.core.config import get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging
from app.database.session import init_db
from app.services.integrations import integration_status
from app.services.research.runner import recover_interrupted, runner

log = logging.getLogger("deepresearch")


@asynccontextmanager
async def lifespan(_: FastAPI):
    s = get_settings()
    configure_logging(s.log_level)
    init_db()
    n = recover_interrupted()
    if n:
        log.warning("Marked %d interrupted research run(s) as resumable", n)
    for item in integration_status(s):
        log.info("Integration %-24s %s %s", item["name"], item["status"], item["note"] or "")
    log.info("Using model %s", s.model_name)
    yield
    await runner.shutdown()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="DeepResearch Studio API", version="1.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Last-Event-ID"],
    )
    install_error_handlers(app)
    app.include_router(research.router)
    app.include_router(library.router)
    app.include_router(settings_api.router)
    return app


app = create_app()
