#!/usr/bin/env python3
"""
JanDrishti Pipeline #2 — CAG Audit Reports Crawler (Weekly)
===========================================================
Fetches newly tabled audit reports from cag.gov.in, extracts report
titles, numbers, dates, and direct PDF/report URLs, and writes
backend/data/cag_reports.json with full citations.

Never crashes on upstream 403/timeout: preserves last-known-good data.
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
OUT_PATH = DATA_DIR / "cag_reports.json"

CAG_URL = "https://cag.gov.in/en/audit-report"

# Matches common CAG report links on cag.gov.in/en/audit-report
_REPORT_LINK_RE = re.compile(
    r'<a\s+[^>]*href=["\']([^"\']*(?:audit-report|uploads/download_audit_report)[^"\']*)["\'][^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_TAG_RE = re.compile(r"<[^>]+>")
_REPORT_NO_RE = re.compile(r"Report\s+No\.?\s*(\d+\s+of\s+\d{4})", re.IGNORECASE)


def parse_cag_html(html: str, limit: int = 30) -> list[dict[str, Any]]:
    """Extract audit report entries from CAG listing HTML."""
    items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for href, raw_text in _REPORT_LINK_RE.findall(html):
        title = " ".join(_TAG_RE.sub(" ", html_lib.unescape(raw_text)).split())
        if len(title) < 12:
            continue
        if title.lower() in ("read more", "view all", "download", "audit reports", "view report"):
            continue
        url = href if href.startswith("http") else f"https://cag.gov.in{href if href.startswith('/') else '/' + href}"
        if url in seen_urls:
            continue
        seen_urls.add(url)
        m = _REPORT_NO_RE.search(title)
        report_no = m.group(1) if m else None
        scope = "State" if "state" in title.lower() or "government of " in title.lower() else "Union"
        items.append({
            "title": title,
            "report_no": report_no,
            "scope": scope,
            "url": url,
        })
        if len(items) >= limit:
            break
    return items


def fetch_cag_reports(limit: int = 30, attempts: int = 3, backoff: float = 2.0) -> dict[str, Any]:
    session = make_session(referer="https://cag.gov.in/")
    try:
        resp = fetch_url_with_retries(session, CAG_URL, attempts=attempts, backoff=backoff)
        items = parse_cag_html(resp.text, limit=limit)
        if not items:
            raise RuntimeError("CAG listing returned 0 parseable audit reports")
        fetched_at = utc_stamp()
        for it in items:
            it["fetched_at"] = fetched_at
            it["citation"] = make_citation(
                source_name="Comptroller & Auditor General (cag.gov.in)",
                source_url=it["url"],
                cadence="weekly",
                fetched_at=fetched_at,
            )
        write_json_atomic(OUT_PATH, items)
        return {
            "ok": True,
            "count": len(items),
            "fetched_at": fetched_at,
            "source_url": CAG_URL,
            "items": items,
        }
    except Exception as exc:  # noqa: BLE001
        existing = read_json_safe(OUT_PATH, [])
        return {
            "ok": False,
            "error": f"{exc.__class__.__name__}: {exc}",
            "count": len(existing),
            "source_url": CAG_URL,
            "items": existing,
        }


if __name__ == "__main__":
    print(fetch_cag_reports())
