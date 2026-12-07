"""Client for a local Ollama server (https://ollama.com), used for every LLM stage.

* Model name comes from configuration only (OLLAMA_MODEL, default qwen3:4b), never hardcoded at call sites.
* Structured outputs use Ollama's `format` parameter with the Pydantic JSON schema, then validate with Pydantic.
* Tool calling uses Ollama's native `tools` support (one bounded turn at a time, see refiner.py).
* Token usage of every call (prompt_eval_count / eval_count) is reported to the caller's budget tracker.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import Settings, get_settings

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

_THINK_RE = re.compile(r"<think>.*?</think>", re.S)
_CHARS_PER_TOKEN = 3.5  # rough estimate used only to keep prompt + output inside num_ctx


class AIError(Exception):
    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.message = message
        self.retryable = retryable


class AINotConfigured(AIError):
    def __init__(self) -> None:
        super().__init__("Ollama is not configured (set OLLAMA_BASE_URL)")


UsageCallback = Callable[[int, int], None]


@dataclass
class ToolCall:
    name: str
    input: dict


@dataclass
class ToolTurn:
    """One assistant turn of the bounded tool loop."""

    message: dict  # the assistant message, ready to append to the conversation
    tool_calls: list[ToolCall] = field(default_factory=list)
    done_reason: str | None = None


class OllamaClient:
    def __init__(self, settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings or get_settings()
        self._transport = transport  # test hook

    # ------------------------------------------------------------------ setup
    def is_configured(self) -> bool:
        return bool(self.settings.ollama_base_url.strip())

    @property
    def model(self) -> str:
        return self.settings.model_name

    @property
    def base_url(self) -> str:
        return self.settings.ollama_base_url.strip().rstrip("/")

    def _num_predict(self, messages: list[dict], max_tokens: int) -> int:
        """Cap output so prompt + output fit in the context window (Ollama silently truncates otherwise)."""
        ctx = self.settings.ollama_num_ctx
        prompt_tokens = int(sum(len(str(m.get("content", ""))) for m in messages) / _CHARS_PER_TOKEN)
        if prompt_tokens > ctx * 0.9:
            log.warning("Prompt (~%d tokens) is close to or above OLLAMA_NUM_CTX=%d; input may be truncated",
                        prompt_tokens, ctx)
        return min(max_tokens, max(1024, ctx - prompt_tokens))

    async def _chat(self, messages: list[dict], max_tokens: int, on_usage: UsageCallback | None, **extra) -> dict:
        if not self.is_configured():
            raise AINotConfigured()
        body = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "think": self.settings.ollama_think,
            "keep_alive": self.settings.ollama_keep_alive,
            "options": {"num_ctx": self.settings.ollama_num_ctx, "num_predict": self._num_predict(messages, max_tokens)},
            **extra,
        }
        timeout = httpx.Timeout(self.settings.ollama_timeout_seconds, connect=10.0)
        try:
            async with httpx.AsyncClient(timeout=timeout, transport=self._transport) as client:
                resp = await client.post(f"{self.base_url}/api/chat", json=body)
        except httpx.ConnectError as exc:
            raise AIError(f"Could not reach Ollama at {self.base_url}. Is Ollama running (`ollama serve`)?",
                          retryable=True) from exc
        except httpx.TimeoutException as exc:
            raise AIError(f"Ollama did not answer within {self.settings.ollama_timeout_seconds:.0f}s "
                          "(raise OLLAMA_TIMEOUT_SECONDS or use a smaller model).", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise AIError(f"Ollama request failed: {exc}", retryable=True) from exc
        if resp.status_code >= 400:
            try:
                err = str(resp.json().get("error") or "")
            except ValueError:
                err = resp.text[:200]
            if resp.status_code == 404 and "not found" in err.lower():
                raise AIError(f"Model '{self.model}' is not available in Ollama. Run: ollama pull {self.model}")
            raise AIError(f"Ollama error (HTTP {resp.status_code}): {err[:200]}", retryable=resp.status_code >= 500)
        try:
            data = resp.json()
        except ValueError as exc:
            raise AIError("Ollama returned invalid JSON.", retryable=True) from exc
        if on_usage:
            on_usage(int(data.get("prompt_eval_count") or 0), int(data.get("eval_count") or 0))
        return data

    # ------------------------------------------------------------------ calls
    async def structured(
        self,
        *,
        system: str,
        prompt: str,
        schema: type[T],
        max_tokens: int = 16_000,
        on_usage: UsageCallback | None = None,
    ) -> T:
        json_schema = schema.model_json_schema()
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": f"{prompt}\n\nRespond only with JSON that matches this JSON schema:\n"
                                        f"{json.dumps(json_schema)}"},
        ]
        last_error = "no output"
        for _attempt in range(2):  # small local models occasionally emit invalid JSON: retry once
            data = await self._chat(messages, max_tokens, on_usage, format=json_schema)
            if data.get("done_reason") == "length":
                raise AIError("Model output was truncated (context or output limit reached; "
                              "try a larger OLLAMA_NUM_CTX).", retryable=True)
            text = _clean(data.get("message", {}).get("content", ""))
            try:
                return schema.model_validate_json(text)
            except ValidationError as exc:
                last_error = str(exc).splitlines()[0]
                log.info("Structured output failed validation (%s); retrying", last_error)
        raise AIError(f"Model did not return valid structured output ({last_error}).", retryable=True)

    async def write(
        self,
        *,
        system: str,
        prompt: str,
        max_tokens: int = 32_000,
        on_usage: UsageCallback | None = None,
    ) -> str:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        data = await self._chat(messages, max_tokens, on_usage)
        text = _clean(data.get("message", {}).get("content", ""))
        if not text.strip():
            raise AIError("Model returned an empty report.", retryable=True)
        if data.get("done_reason") == "length":
            log.warning("Report generation hit the output limit; output may be truncated")
            text += "\n\n> **Note:** this report was truncated because it reached the maximum output length."
        return text

    async def tool_turn(
        self,
        *,
        system: str,
        messages: list[dict],
        tools: list[dict],
        max_tokens: int = 8_000,
        on_usage: UsageCallback | None = None,
    ) -> ToolTurn:
        """One request in a manual, bounded tool-use loop."""
        data = await self._chat([{"role": "system", "content": system}, *messages], max_tokens, on_usage, tools=tools)
        msg = data.get("message") or {}
        calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            args = fn.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            calls.append(ToolCall(name=str(fn.get("name") or ""), input=args if isinstance(args, dict) else {}))
        assistant = {"role": "assistant", "content": _clean(msg.get("content", ""))}
        if msg.get("tool_calls"):
            assistant["tool_calls"] = msg["tool_calls"]
        return ToolTurn(message=assistant, tool_calls=calls, done_reason=data.get("done_reason"))


def _clean(text: str) -> str:
    """Drop reasoning that some models put inline even with thinking disabled.

    Handles a full <think>...</think> block and the thinking-only Qwen3 2507 builds, which ignore
    `think: false` and emit their reasoning followed by a lone closing </think> tag.
    """
    text = _THINK_RE.sub("", text or "")
    if "</think>" in text:
        text = text.rsplit("</think>", 1)[1]
    return text.strip()


_probe_cache: dict[tuple[str, str], tuple[float, tuple[bool, str | None]]] = {}
_PROBE_TTL = 10.0


def check_ollama(settings: Settings, timeout: float = 1.0) -> tuple[bool, str | None]:
    """Quick reachability + model check for the settings page (cached briefly). Returns (ready, note)."""
    base = settings.ollama_base_url.strip().rstrip("/")
    if not base:
        return False, "Set OLLAMA_BASE_URL."
    key = (base, settings.model_name)
    cached = _probe_cache.get(key)
    if cached and time.monotonic() - cached[0] < _PROBE_TTL:
        return cached[1]
    result = _probe_ollama(base, settings.model_name, timeout)
    _probe_cache[key] = (time.monotonic(), result)
    return result


def _probe_ollama(base: str, model: str, timeout: float) -> tuple[bool, str | None]:
    try:
        resp = httpx.get(f"{base}/api/tags", timeout=timeout)
        resp.raise_for_status()
        names = {m.get("name", "") for m in resp.json().get("models", [])}
    except (httpx.HTTPError, ValueError):
        return False, f"Ollama is not reachable at {base}. Install Ollama and run `ollama serve`."
    if model not in names and f"{model}:latest" not in names:
        return False, f"Model '{model}' is not pulled. Run: ollama pull {model}"
    return True, None
