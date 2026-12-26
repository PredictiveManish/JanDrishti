#!/usr/bin/env python3
"""
JanDrishti Pipeline #4 — Monthly / Quarterly / Yearly Portal Watchers
====================================================================
Deterministic crawlers for:
  - CGA Monthly Accounts (cga.nic.in) — Monthly
  - Open Government Data (data.gov.in) — Monthly
  - PMO Council of Ministers Watch (pmindia.gov.in) — Quarterly
  - Union Budget Portal Watch (indiabudget.gov.in) — Yearly

Each watcher fetches the official portal, extracts verifiable links,
page fingerprints, and metadata, and writes cited JSON snapshots.
"""
from __future__ import annotations

import hashlib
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

_LINK_RE = re.compile(r'<a\s+[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")


def _extract_relevant_links(html: str, base_url: str, keywords: tuple[str, ...], limit: int = 15) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for href, raw_text in _LINK_RE.findall(html):
        text = " ".join(_TAG_RE.sub(" ", html_lib.unescape(raw_text)).split())
        if len(text) < 6:
            continue
        combined = f"{text} {href}".lower()
        if not any(kw in combined for kw in keywords):
            continue
        if href.startswith("http"):
            url = href
        elif href.startswith("/"):
            url = base_url.rstrip("/") + href
        else:
            url = base_url.rstrip("/") + "/" + href
        if url in seen:
            continue
        seen.add(url)
        found.append({"title": text[:180], "url": url})
        if len(found) >= limit:
            break
    return found


def _watch_portal(
    *,
    out_filename: str,
    url: str,
    source_name: str,
    cadence: str,
    keywords: tuple[str, ...],
    attempts: int = 3,
    backoff: float = 2.0,
) -> dict[str, Any]:
    out_path = DATA_DIR / out_filename
    session = make_session(referer=url)
    try:
        resp = fetch_url_with_retries(session, url, attempts=attempts, backoff=backoff)
        fetched_at = utc_stamp()
        links = _extract_relevant_links(resp.text, url, keywords)
        page_hash = hashlib.sha256(resp.text.encode("utf-8", errors="ignore")).hexdigest()[:16]
        payload = {
            "source_name": source_name,
            "source_url": url,
            "cadence": cadence,
            "fetched_at": fetched_at,
            "page_hash": page_hash,
            "links": links,
            "citation": make_citation(
                source_name=source_name,
                source_url=url,
                cadence=cadence,
                fetched_at=fetched_at,
            ),
        }
        write_json_atomic(out_path, payload)
        return {
            "ok": True,
            "count": len(links) or 1,
            "fetched_at": fetched_at,
            "source_url": url,
            "payload": payload,
        }
    except Exception as exc:  # noqa: BLE001
        existing = read_json_safe(out_path, {})
        return {
            "ok": False,
            "error": f"{exc.__class__.__name__}: {exc}",
            "count": len(existing.get("links", [])) if isinstance(existing, dict) else 0,
            "source_url": url,
            "payload": existing,
        }


def fetch_cga_monthly(attempts: int = 3, backoff: float = 2.0) -> dict[str, Any]:
    return _watch_portal(
        out_filename="cga_live.json",
        url="https://cga.nic.in/",
        source_name="Controller General of Accounts (cga.nic.in)",
        cadence="monthly",
        keywords=("monthly", "account", "fiscal", "receipt", "expenditure", "union", "pdf"),
        attempts=attempts,
        backoff=backoff,
    )


def fetch_datagov_catalog(attempts: int = 3, backoff: float = 2.0) -> dict[str, Any]:
    return _watch_portal(
        out_filename="datagov_catalog.json",
        url="https://data.gov.in/",
        source_name="OGD Platform India (data.gov.in)",
        cadence="monthly",
        keywords=("budget", "ministry", "expenditure", "finance", "dataset", "api", "catalog"),
        attempts=attempts,
        backoff=backoff,
    )


def fetch_ministers_watch(attempts: int = 3, backoff: float = 2.0) -> dict[str, Any]:
    return _watch_portal(
        out_filename="ministers_check.json",
        url="https://www.pmindia.gov.in/en/council-of-ministers/",
        source_name="PMO Council of Ministers (pmindia.gov.in)",
        cadence="quarterly",
        keywords=("minister", "cabinet", "portfolio", "prime minister", "council"),
        attempts=attempts,
        backoff=backoff,
    )


def fetch_budget_watch(attempts: int = 3, backoff: float = 2.0) -> dict[str, Any]:
    return _watch_portal(
        out_filename="budget_watch.json",
        url="https://www.indiabudget.gov.in/",
        source_name="Union Budget Portal (indiabudget.gov.in)",
        cadence="yearly",
        keywords=("budget", "finance bill", "demand", "expenditure", "receipt", "speech", "pdf"),
        attempts=attempts,
        backoff=backoff,
    )
