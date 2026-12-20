"""Sync data/published.json from existing WordPress posts (source links)."""

from __future__ import annotations

import argparse
import json
import re

from src.lib import PUBLISHED_FILE, load_published, save_published, wp_config, wp_get_curl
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
    base = wp["url"]

    by_url: dict[str, dict] = {
        e["source_url"]: dict(e) for e in load_published() if e.get("source_url")
    }
    added: list[dict] = []
    refreshed: list[dict] = []

    page = 1
    while True:
        resp = wp_get_curl(
            f"{base}/wp-json/wp/v2/posts",
            params={
                "per_page": 100,
                "page": page,
                "status": "publish",
                "context": "view",
            },
            timeout=90,
        )
        if resp.status_code == 400:
            break
        resp.raise_for_status()
        posts = resp.json()
        if not posts:
            break

        for post in posts:
            content = post.get("content", {})
            html = content.get("rendered") or content.get("raw") or ""
            source_url = extract_source_url(html)
            if not source_url:
                continue
            title = post.get("title", {})
            entry = {
                "source_url": source_url,
                "wp_post_id": post["id"],
                "title": title.get("rendered") or title.get("raw") or "",
                "status": post.get("status", "publish"),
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

        if not dry_run:
            save_published(list(by_url.values()))
        page += 1

    entries = list(by_url.values())

    return {
        "total": len(entries),
        "added": len(added),
        "refreshed": len(refreshed),
        "added_posts": added,
        "refreshed_posts": refreshed,
        "file": str(PUBLISHED_FILE),
        "dry_run": dry_run,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync published.json from WordPress")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    result = sync_published_from_wp(dry_run=args.dry_run)
    print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
