#!/usr/bin/env python3
"""
JanDrishti Pipeline #3 — Parliament & Bills Tracker (Daily)
===========================================================
Fetches active Union Bills and legislative status from PRS Legislative
Research (prsindia.org/billtrack) and writes backend/data/parliament_bills.json
with full citations.
"""
from __future__ import annotations

import html as html_lib
import re
from pathlib import Path
from typing import Any

from common import (
    fetch_url_with_retries,
    make_citation,
    make_session,
    read_json_safe,
    utc_stamp,
    write_json_atomic,
)

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
OUT_PATH = DATA_DIR / "parliament_bills.json"

PRS_URL = "https://prsindia.org/billtrack"

_BILL_LINK_RE = re.compile(
    r'<a\s+[^>]*href=["\'](/billtrack/[^"\']+)["\'][^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_TAG_RE = re.compile(r"<[^>]+>")


def parse_prs_bills(html: str, limit: int = 30) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for href, raw_title in _BILL_LINK_RE.findall(html):
        if href.rstrip("/") == "/billtrack" or "/category/" in href:
            continue
        title = " ".join(_TAG_RE.sub(" ", html_lib.unescape(raw_title)).split())
        if len(title) < 8:
            continue
        url = f"https://prsindia.org{href}"
        if url in seen:
            continue
        seen.add(url)
        items.append({
            "title": title,
            "url": url,
            "status": "Active / Tracked",
            "source": "PRS Legislative Research",
        })
        if len(items) >= limit:
            break
    return items


def fetch_parliament_bills(limit: int = 30, attempts: int = 3, backoff: float = 2.0) -> dict[str, Any]:
    session = make_session(referer="https://prsindia.org/")
    try:
        resp = fetch_url_with_retries(session, PRS_URL, attempts=attempts, backoff=backoff)
        items = parse_prs_bills(resp.text, limit=limit)
        if not items:
            raise RuntimeError("PRS billtrack returned 0 parseable bills")
        fetched_at = utc_stamp()
        for it in items:
            it["fetched_at"] = fetched_at
            it["citation"] = make_citation(
                source_name="PRS Legislative Research (prsindia.org)",
                source_url=it["url"],
                cadence="daily",
                fetched_at=fetched_at,
            )
        write_json_atomic(OUT_PATH, items)
        return {
            "ok": True,
            "count": len(items),
            "fetched_at": fetched_at,
            "source_url": PRS_URL,
            "items": items,
        }
    except Exception as exc:  # noqa: BLE001
        existing = read_json_safe(OUT_PATH, [])
        return {
            "ok": False,
            "error": f"{exc.__class__.__name__}: {exc}",
            "count": len(existing),
            "source_url": PRS_URL,
            "items": existing,
        }


if __name__ == "__main__":
    print(fetch_parliament_bills())
