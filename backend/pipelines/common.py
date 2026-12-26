#!/usr/bin/env python3
"""
Shared Crawler Utilities & Citation Builder
===========================================
Provides hardened browser-like HTTP fetching with retries/backoff,
safe JSON persistence (keeping last-known-good on failure), and
standardized citation objects attached to every crawled record.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

log = logging.getLogger("jandrishti.crawler")

REQUEST_TIMEOUT = (10, 25)
DEFAULT_ATTEMPTS = 3
DEFAULT_BACKOFF = 2.0

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
    "Accept-Language": "en-IN,en-GB;q=0.9,en;q=0.8,hi;q=0.7",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def make_session(referer: str | None = None) -> requests.Session:
    s = requests.Session()
    s.headers.update(BROWSER_HEADERS)
    if referer:
        s.headers["Referer"] = referer
    return s


def fetch_url_with_retries(
    session: requests.Session,
    url: str,
    *,
    attempts: int = DEFAULT_ATTEMPTS,
    backoff: float = DEFAULT_BACKOFF,
    timeout: tuple[int, int] = REQUEST_TIMEOUT,
) -> requests.Response:
    """GET a URL with exponential backoff. Raises the last exception on total failure."""
    last_err: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            resp = session.get(url, timeout=timeout, verify=False)
            resp.raise_for_status()
            return resp
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            log.warning("Fetch %s attempt %d/%d failed: %s", url, attempt, attempts, exc)
            if attempt < attempts:
                time.sleep(backoff * attempt)
    assert last_err is not None
    raise last_err


def make_citation(
    *,
    source_name: str,
    source_url: str,
    cadence: str,
    fetched_at: str | None = None,
    published_date: str | None = None,
) -> dict[str, Any]:
    return {
        "source_name": source_name,
        "source_url": source_url,
        "cadence": cadence,
        "fetched_at": fetched_at or utc_stamp(),
        "published_date": published_date,
    }


def read_json_safe(path: Path, default: Any) -> Any:
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return default


def write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(path)
