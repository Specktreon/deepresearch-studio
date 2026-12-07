"""Application configuration loaded from environment variables.

Secrets (API keys) live only here and are never serialized to API responses.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# .env may live in the repo root (documented location) or in backend/.
_BACKEND_DIR = Path(__file__).resolve().parents[2]
_ENV_FILES = (str(_BACKEND_DIR.parent / ".env"), str(_BACKEND_DIR / ".env"))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_ENV_FILES, env_file_encoding="utf-8", extra="ignore")

    # --- AI (local Ollama server) ---------------------------------------
    ollama_base_url: str = "http://localhost:11434"
    # Model is configurable; this default is used only when OLLAMA_MODEL is unset.
    ollama_model: str = ""
    ollama_default_model: str = "qwen3:4b"
    # Context window passed to Ollama (num_ctx). Larger = more RAM/VRAM; prompts are sized to fit.
    ollama_num_ctx: int = Field(default=16_384, ge=2_048, le=262_144)
    # Qwen3 "thinking" mode: slower but sometimes more careful. Off by default for speed.
    ollama_think: bool = False
    ollama_keep_alive: str = "10m"
    ollama_timeout_seconds: float = 900.0

    # --- Research integrations (all free) -------------------------------
    # ddgs backend(s) for web search. "duckduckgo" by default; other free ddgs engines
    # (e.g. "duckduckgo,brave,mojeek,yahoo,google,yandex" or "auto") help when DuckDuckGo rate-limits.
    search_backend: str = "duckduckgo"
    search_min_interval_seconds: float = 2.0
    # Optional free OpenAlex key (https://openalex.org/settings/api) for a personal daily budget.
    openalex_api_key: SecretStr | None = None
    # Optional contact e-mail sent to OpenAlex/Crossref ("polite pool": faster, fewer throttles).
    contact_email: str = ""
    github_token: SecretStr | None = None

    # --- App ------------------------------------------------------------
    database_url: str = "sqlite:///./deepresearch.db"
    frontend_url: str = "http://localhost:3000"
    log_level: str = "INFO"

    # Network / safety limits
    http_timeout_seconds: float = 30.0
    max_document_chars: int = 60_000  # hard cap on stored extracted text per source
    max_download_bytes: int = 3_000_000
    allow_direct_fetch: bool = True  # fetch pages (requests + Trafilatura); false = analyze search snippets only

    # Global hard ceiling on concurrently running research jobs.
    max_concurrent_jobs: int = Field(default=2, ge=1, le=8)

    @property
    def model_name(self) -> str:
        return self.ollama_model.strip() or self.ollama_default_model

    @property
    def resolved_database_url(self) -> str:
        """Relative SQLite paths resolve against backend/, regardless of the working directory."""
        prefix = "sqlite:///./"
        if self.database_url.startswith(prefix):
            return f"sqlite:///{(_BACKEND_DIR / self.database_url[len(prefix):]).as_posix()}"
        return self.database_url

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.frontend_url.split(",") if o.strip()]

    @staticmethod
    def secret(value: SecretStr | None) -> str | None:
        if value is None:
            return None
        raw = value.get_secret_value().strip()
        return raw or None


@lru_cache
def get_settings() -> Settings:
    return Settings()
