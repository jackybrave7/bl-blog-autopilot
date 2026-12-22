"""WordPress HTTP helpers: URL normalization and resilient requests."""

from __future__ import annotations

import time
from urllib.parse import urlparse, urlunparse

import requests
from requests.exceptions import ConnectionError, SSLError

_RETRYABLE = (SSLError, ConnectionError)


def normalize_wp_url(url: str) -> str:
    """Use canonical host (no www) — bl-school.com SSL is more stable than www."""
    url = url.rstrip("/")
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if not host:
        return url
    port = parsed.port
    netloc = f"{host}:{port}" if port else host
    return urlunparse(
        (parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment)
    ).rstrip("/")


def wp_request(
    session: requests.Session,
    method: str,
    url: str,
    *,
    max_attempts: int = 8,
    backoff_sec: float = 2.0,
    **kwargs,
) -> requests.Response:
    last_exc: Exception | None = None
    for attempt in range(max_attempts):
        try:
            return session.request(method, url, **kwargs)
        except _RETRYABLE as exc:
            last_exc = exc
            if attempt + 1 >= max_attempts:
                raise
            time.sleep(backoff_sec * (attempt + 1))
    assert last_exc is not None
    raise last_exc