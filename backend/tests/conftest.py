"""Test fixtures. No test makes a real network or paid API call: every adapter is replaced by a fake."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Isolate tests from any real .env keys and database.
for var in ("OLLAMA_MODEL", "OPENALEX_API_KEY", "CONTACT_EMAIL", "GITHUB_TOKEN"):
    os.environ[var] = ""
os.environ["OLLAMA_BASE_URL"] = "http://127.0.0.1:9"  # never a real server in tests
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.database import session as db_session  # noqa: E402
from app.services import integrations as integ  # noqa: E402
from tests.fakes import build_fake_integrations  # noqa: E402


@pytest.fixture()
def db(tmp_path):
    db_session.configure_engine(f"sqlite:///{tmp_path / 'test.db'}")
    db_session.init_db()
    s = db_session.SessionLocal()
    yield s
    s.close()
    db_session.engine.dispose()


@pytest.fixture()
def fakes():
    f = build_fake_integrations()
    integ.set_integrations_override(f)
    yield f
    integ.set_integrations_override(None)


@pytest.fixture()
def client(db, fakes):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c
