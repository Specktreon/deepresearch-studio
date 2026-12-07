"""Shared async HTTP helper with timeouts, retry/backoff and rate-limit handling."""

from __future__ import annotations

import asyncio
import logging
import random
import time

import httpx

from app.core.errors import IntegrationError

log = logging.getLogger(__name__)

USER_AGENT = "DeepResearchStudio/1.0 (+research assistant; respects robots and rate limits)"
_RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504}


def make_client(timeout: float = 30.0, **kwargs) -> httpx.AsyncClient:
    headers = {"User-Agent": USER_AGENT, **kwargs.pop("headers", {})}
    return httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=10.0), headers=headers, **kwargs)


async def request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    service: str,
    attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 20.0,
    **kwargs,
) -> httpx.Response:
    """Perform a request, retrying on transient failures. Raises IntegrationError on final failure."""
    last_exc: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            resp = await client.request(method, url, **kwargs)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc
            log.warning("%s request failed (attempt %d/%d): %s", service, attempt, attempts, exc)
        else:
            if resp.status_code < 400:
                return resp
            if resp.status_code in (401, 403):
                raise IntegrationError(service, f"authentication/authorization failed (HTTP {resp.status_code})")
            if resp.status_code not in _RETRY_STATUS:
                raise IntegrationError(service, f"HTTP {resp.status_code}: {resp.text[:200]}")
            last_exc = IntegrationError(service, f"HTTP {resp.status_code}", retryable=True)
            if attempt < attempts:
                delay = _retry_after(resp) or min(max_delay, base_delay * 2 ** (attempt - 1))
                log.info("%s returned %s; retrying in %.1fs", service, resp.status_code, delay)
                await asyncio.sleep(delay + random.uniform(0, 0.3))
                continue
        if attempt < attempts:
            await asyncio.sleep(min(max_delay, base_delay * 2 ** (attempt - 1)) + random.uniform(0, 0.3))
    if isinstance(last_exc, IntegrationError):
        if "429" in last_exc.message:
            raise IntegrationError(service, "rate limited (HTTP 429); try again later", retryable=True)
        raise last_exc
    raise IntegrationError(service, f"request failed: {last_exc}", retryable=True)


def _retry_after(resp: httpx.Response) -> float | None:
    value = resp.headers.get("retry-after")
    if not value:
        return None
    try:
        return min(30.0, max(0.0, float(value)))
    except ValueError:
        return None


class MinIntervalLimiter:
    """Ensures a minimum interval between calls to a rate-limited API (e.g. arXiv asks for 3s)."""

    def __init__(self, interval: float):
        self.interval = interval
        self._lock = asyncio.Lock()
        self._last = 0.0

    async def wait(self) -> None:
        async with self._lock:
            now = time.monotonic()
            delay = self._last + self.interval - now
            if delay > 0:
                await asyncio.sleep(delay)
            self._last = time.monotonic()
