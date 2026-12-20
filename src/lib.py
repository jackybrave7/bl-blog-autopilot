"""Shared helpers for bl-blog-autopilot."""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from urllib.parse import urlencode

import requests
import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
PENDING_DIR = DATA_DIR / "pending"
PUBLISHED_FILE = DATA_DIR / "published.json"
SKIPPED_FILE = DATA_DIR / "skipped.json"


def load_env() -> None:
    load_dotenv(ROOT / ".env")


def wp_config() -> dict:
    load_env()
    return {
        "url": os.environ["WP_URL"].rstrip("/"),
        "user": os.environ["WP_USER"],
        "password": os.environ["WP_APP_PASSWORD"].replace(" ", ""),
        "status": os.environ.get("WP_POST_STATUS", "publish") or "publish",
        "cta_html": os.environ.get("CTA_HTML", ""),
    }


_RETRYABLE = (
    requests.exceptions.Timeout,
    requests.exceptions.ConnectionError,
    requests.exceptions.SSLError,
)


def wp_request(
    method: str,
    url: str,
    *,
    max_attempts: int = 12,
    backoff_sec: float = 2.5,
    **kwargs,
) -> requests.Response:
    """HTTP to WordPress with retries for intermittent TLS/handshake timeouts."""
    kwargs.setdefault("timeout", 25)
    headers = dict(kwargs.pop("headers", {}) or {})
    headers.setdefault("Connection", "close")
    last_exc: BaseException | None = None
    for attempt in range(max_attempts):
        try:
            return requests.request(method, url, headers=headers, **kwargs)
        except _RETRYABLE as exc:
            last_exc = exc
            if attempt + 1 >= max_attempts:
                raise
            time.sleep(backoff_sec * (attempt + 1))
    raise last_exc  # pragma: no cover


def wp_get_curl(
    url: str,
    *,
    params: dict | None = None,
    auth: tuple[str, str] | None = None,
    timeout: int = 60,
    max_attempts: int = 12,
) -> requests.Response:
    """GET via curl — more reliable than requests for bl-school.com from cloud agents."""
    query = urlencode(params or {})
    full_url = f"{url}?{query}" if query else url
    cmd = ["curl", "-sS", "--max-time", str(timeout), "-w", "\n%{http_code}"]
    if auth:
        cmd.extend(["-u", f"{auth[0]}:{auth[1]}"])
    cmd.append(full_url)
    last_err = ""
    for attempt in range(max_attempts):
        proc = subprocess.run(cmd, capture_output=True, text=True)
        raw = proc.stdout
        if proc.returncode == 0 and raw.strip():
            body, _, code_line = raw.rpartition("\n")
            code = int(code_line.strip() or "0")
            resp = requests.Response()
            resp.status_code = code
            resp._content = body.encode("utf-8")
            resp.url = full_url
            if 200 <= code < 300:
                return resp
            last_err = f"HTTP {code}"
        else:
            last_err = (proc.stderr or "").strip() or f"curl exit {proc.returncode}"
        if attempt + 1 < max_attempts:
            time.sleep(2.5 * (attempt + 1))
    raise requests.exceptions.RequestException(
        f"wp_get_curl failed after {max_attempts} attempts: {last_err}"
    )


def wp_post_curl(
    url: str,
    *,
    json_body: dict,
    auth: tuple[str, str],
    timeout: int = 120,
    max_attempts: int = 8,
) -> requests.Response:
    payload = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
    cmd = [
        "curl",
        "-sS",
        "--max-time",
        str(timeout),
        "-w",
        "\n%{http_code}",
        "-X",
        "POST",
        "-u",
        f"{auth[0]}:{auth[1]}",
        "-H",
        "Content-Type: application/json; charset=utf-8",
        "--data-binary",
        "@-",
        url,
    ]
    last_err = ""
    for attempt in range(max_attempts):
        proc = subprocess.run(cmd, input=payload, capture_output=True)
        raw = proc.stdout.decode("utf-8", errors="replace")
        if proc.returncode == 0 and raw.strip():
            body, _, code_line = raw.rpartition("\n")
            code = int(code_line.strip() or "0")
            resp = requests.Response()
            resp.status_code = code
            resp._content = body.encode("utf-8")
            resp.url = url
            if 200 <= code < 300:
                return resp
            last_err = f"HTTP {code}: {body[:200]}"
        else:
            last_err = proc.stderr.decode("utf-8", errors="replace") or f"curl exit {proc.returncode}"
        if attempt + 1 < max_attempts:
            time.sleep(2.5 * (attempt + 1))
    raise requests.exceptions.RequestException(
        f"wp_post_curl failed after {max_attempts} attempts: {last_err}"
    )


def load_sources() -> list[dict]:
    with open(CONFIG_DIR / "sources.yaml", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return data["sources"]


def load_published() -> list[dict]:
    if not PUBLISHED_FILE.exists():
        return []
    with open(PUBLISHED_FILE, encoding="utf-8") as f:
        return json.load(f)


def save_published(entries: list[dict]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(PUBLISHED_FILE, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)


def is_published(url: str) -> bool:
    return any(e.get("source_url") == url for e in load_published())


def load_skipped() -> list[dict]:
    if not SKIPPED_FILE.exists():
        return []
    with open(SKIPPED_FILE, encoding="utf-8") as f:
        return json.load(f)


def is_skipped(url: str) -> bool:
    return any(e.get("source_url") == url for e in load_skipped())


def mark_skipped(source_url: str, reason: str, category: str, title: str = "") -> None:
    entries = load_skipped()
    if any(e.get("source_url") == source_url for e in entries):
        return
    entries.append(
        {
            "source_url": source_url,
            "category": category,
            "reason": reason,
            "title": title,
        }
    )
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(SKIPPED_FILE, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)


def load_pending_meta(article_path: Path) -> dict:
    """Read meta.json next to article.json (title_ru, excerpt_ru, slug_ru)."""
    meta_path = article_path.parent / "meta.json"
    if not meta_path.exists():
        return {}
    with open(meta_path, encoding="utf-8") as f:
        return json.load(f)


def resolve_publish_fields(article_path: Path, title: str = "", excerpt: str = "") -> tuple[str, str]:
    """Merge CLI args with meta.json and article.json for title and excerpt."""
    meta = load_pending_meta(article_path)
    article: dict = {}
    if article_path.exists():
        with open(article_path, encoding="utf-8") as f:
            article = json.load(f)

    resolved_title = title or meta.get("title_ru") or article.get("title_ru") or ""
    resolved_excerpt = (
        excerpt or meta.get("excerpt_ru") or article.get("excerpt_ru") or ""
    )
    return resolved_title.strip(), resolved_excerpt.strip()


def mark_published(source_url: str, wp_post_id: int, title: str) -> None:
    entries = load_published()
    entries.append(
        {
            "source_url": source_url,
            "wp_post_id": wp_post_id,
            "title": title,
        }
    )
    save_published(entries)
