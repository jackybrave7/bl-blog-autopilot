"""Sync data/published.json from existing WordPress posts (source links)."""

from __future__ import annotations

import argparse
import json
import re
import time

import requests
from requests.exceptions import RequestException

from src.lib import PUBLISHED_FILE, load_published, save_published, wp_config

SESSION = requests.Session()


def _wp_get_with_retry(url: str, *, auth: tuple[str, str], params: dict, attempts: int = 5) -> requests.Response:
    last_exc: RequestException | None = None
    for i in range(attempts):
        try:
            return SESSION.get(url, params=params, auth=auth, timeout=60)
        except RequestException as exc:
            last_exc = exc
            if i + 1 < attempts:
                time.sleep(min(2**i, 16))
    assert last_exc is not None
    raise last_exc
SOURCE_LINK_RE = re.compile(
    r'Источник:\s*<a\s+href="([^"]+)"',
    re.IGNORECASE,
)


def extract_source_url(content: str) -> str | None:
    match = SOURCE_LINK_RE.search(content)
    return match.group(1).strip() if match else None


def sync_published_from_wp(*, dry_run: bool = False) -> dict:
    """Merge WP posts with «Источник» links into published.json."""
    wp = wp_config()
    auth = (wp["user"], wp["password"])
    base = wp["url"]

    by_url: dict[str, dict] = {
        e["source_url"]: dict(e) for e in load_published() if e.get("source_url")
    }
    added: list[dict] = []
    refreshed: list[dict] = []

    page = 1
    sync_failed = False
    while True:
        try:
            resp = _wp_get_with_retry(
                f"{base}/wp-json/wp/v2/posts",
                auth=auth,
                params={
                    "per_page": 100,
                    "page": page,
                    "status": "any",
                    "context": "edit",
                },
            )
        except RequestException:
            sync_failed = True
            print(
                json.dumps(
                    {
                        "warning": "wp_sync_aborted",
                        "message": f"Не удалось синхронизировать WP (страница {page}); используем published.json как есть",
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
            break
        if resp.status_code == 400:
            break
        resp.raise_for_status()
        posts = resp.json()
        if not posts:
            break

        for post in posts:
            source_url = extract_source_url(post["content"]["raw"])
            if not source_url:
                continue
            entry = {
                "source_url": source_url,
                "wp_post_id": post["id"],
                "title": post["title"]["raw"],
                "status": post["status"],
            }
            prev = by_url.get(source_url)
            if not prev:
                by_url[source_url] = entry
                added.append(entry)
                continue
            if prev.get("wp_post_id") != post["id"] or prev.get("title") != entry["title"]:
                # Prefer published post if the same source appears twice.
                if prev.get("status") == "publish" and entry["status"] != "publish":
                    continue
                if entry["status"] == "publish" and prev.get("status") != "publish":
                    by_url[source_url] = entry
                    refreshed.append(entry)
                elif prev.get("wp_post_id") != post["id"]:
                    by_url[source_url] = entry
                    refreshed.append(entry)

        page += 1

    entries = list(by_url.values())
    if not dry_run and not sync_failed:
        save_published(entries)

    return {
        "total": len(entries),
        "added": len(added),
        "refreshed": len(refreshed),
        "added_posts": added,
        "refreshed_posts": refreshed,
        "file": str(PUBLISHED_FILE),
        "dry_run": dry_run,
        "sync_failed": sync_failed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync published.json from WordPress")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    result = sync_published_from_wp(dry_run=args.dry_run)
    print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
