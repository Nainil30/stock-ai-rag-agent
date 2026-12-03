"""Shared HTTP helpers: retries with exponential backoff and a simple rate limiter."""

from __future__ import annotations

import threading
import time

import requests
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

DEFAULT_UA = "stock-agent/0.1 (+https://github.com/Nainil30/stock-ai-rag-agent)"


class TransientHTTPError(Exception):
    """5xx / 429 responses worth retrying."""


class RateLimiter:
    def __init__(self, per_second: float) -> None:
        self._interval = 1.0 / per_second
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            if now < self._next:
                time.sleep(self._next - now)
            self._next = max(now, self._next) + self._interval


@retry(
    retry=retry_if_exception_type((TransientHTTPError, requests.ConnectionError, requests.Timeout)),
    wait=wait_exponential(multiplier=1, min=1, max=30),
    stop=stop_after_attempt(5),
    reraise=True,
)
def get(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    limiter: RateLimiter | None = None,
    timeout: float = 60,
) -> requests.Response:
    if limiter is not None:
        limiter.wait()
    resp = requests.get(url, headers={"User-Agent": DEFAULT_UA, **(headers or {})}, timeout=timeout)
    if resp.status_code == 429 or resp.status_code >= 500:
        raise TransientHTTPError(f"{resp.status_code} for {url}")
    resp.raise_for_status()
    return resp
