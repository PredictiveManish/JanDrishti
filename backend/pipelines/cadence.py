#!/usr/bin/env python3
"""
JanDrishti Cadence Rules & Radar State Manager
==============================================
Defines deterministic crawl schedules (hourly, daily, weekly, monthly,
quarterly, yearly) for every official government data source, persists
user-configurable rule overrides, tracks per-crawler health & content
hashes, and records a cited changelog whenever new government data is
detected.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

RULES_PATH = DATA_DIR / "radar_rules.json"
STATE_PATH = DATA_DIR / "radar_state.json"
CHANGELOG_PATH = DATA_DIR / "radar_changelog.json"

MAX_CHANGELOG_ENTRIES = 200

CADENCE_INTERVALS: dict[str, int] = {
    "hourly": 3600,
    "daily": 86400,
    "weekly": 7 * 86400,
    "monthly": 30 * 86400,
    "quarterly": 90 * 86400,
    "yearly": 365 * 86400,
}

# Canonical registry of automated government crawlers and their default rules.
DEFAULT_RULES: dict[str, dict[str, Any]] = {
    "pib": {
        "id": "pib",
        "name": "PIB Press Releases",
        "cadence": "hourly",
        "enabled": True,
        "source_name": "Press Information Bureau (pib.gov.in)",
        "source_url": "https://pib.gov.in/AllRelease.aspx",
        "target_dataset": "pib_updates.json",
        "scope": "Official government press releases across all Union ministries",
        "implemented": True,
    },
    "parliament": {
        "id": "parliament",
        "name": "Parliament & Bills Tracker",
        "cadence": "daily",
        "enabled": True,
        "source_name": "PRS Legislative Research (prsindia.org)",
        "source_url": "https://prsindia.org/billtrack",
        "target_dataset": "parliament_bills.json",
        "scope": "Active Union Bills, legislative status, and ministry attribution",
        "implemented": True,
    },
    "cag": {
        "id": "cag",
        "name": "CAG Audit Reports",
        "cadence": "weekly",
        "enabled": True,
        "source_name": "Comptroller & Auditor General (cag.gov.in)",
        "source_url": "https://cag.gov.in/en/audit-report",
        "target_dataset": "cag_reports.json",
        "scope": "Newly tabled Union & State audit reports and compliance findings",
        "implemented": True,
    },
    "cga": {
        "id": "cga",
        "name": "CGA Monthly Accounts",
        "cadence": "monthly",
        "enabled": True,
        "source_name": "Controller General of Accounts (cga.nic.in)",
        "source_url": "https://cga.nic.in/",
        "target_dataset": "cga_live.json",
        "scope": "Monthly Union receipts, expenditure, capex, and fiscal deficit",
        "implemented": True,
    },
    "datagov": {
        "id": "datagov",
        "name": "Open Government Data (data.gov.in)",
        "cadence": "monthly",
        "enabled": True,
        "source_name": "OGD Platform India (data.gov.in)",
        "source_url": "https://data.gov.in/",
        "target_dataset": "datagov_catalog.json",
        "scope": "Public fiscal & scheme datasets from OGD catalog",
        "implemented": True,
    },
    "ministers_quarterly": {
        "id": "ministers_quarterly",
        "name": "Cabinet & Secretary Roster Check",
        "cadence": "quarterly",
        "enabled": True,
        "source_name": "PMO & DoPT (pmindia.gov.in)",
        "source_url": "https://www.pmindia.gov.in/en/council-of-ministers/",
        "target_dataset": "ministers_check.json",
        "scope": "Quarterly verification of Union Council of Ministers & Secretaries",
        "implemented": True,
    },
    "union_budget_yearly": {
        "id": "union_budget_yearly",
        "name": "Union Budget Portal Watch",
        "cadence": "yearly",
        "enabled": True,
        "source_name": "Union Budget Portal (indiabudget.gov.in)",
        "source_url": "https://www.indiabudget.gov.in/",
        "target_dataset": "budget_watch.json",
        "scope": "Annual Union Budget documents, Finance Bill, and Demand for Grants",
        "implemented": True,
    },
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def fmt_utc(dt: datetime | None = None) -> str:
    dt = dt or utc_now()
    return dt.strftime("%Y-%m-%d %H:%M UTC")


def parse_utc(ts: str | None) -> datetime | None:
    if not ts:
        return None
    for fmt in ("%Y-%m-%d %H:%M UTC", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            dt = datetime.strptime(ts, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            continue
    return None


def compute_hash(payload: Any) -> str:
    """Stable SHA-256 hash of a JSON-serializable payload (ignoring volatile timestamps)."""
    def _strip_volatile(obj: Any) -> Any:
        if isinstance(obj, dict):
            return {
                k: _strip_volatile(v)
                for k, v in sorted(obj.items())
                if k not in ("fetched_at", "last_attempt", "last_checked")
            }
        if isinstance(obj, list):
            return [_strip_volatile(x) for x in obj]
        return obj

    canonical = json.dumps(_strip_volatile(payload), ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def load_rules() -> dict[str, dict[str, Any]]:
    """Merge DEFAULT_RULES with any persisted overrides in radar_rules.json."""
    rules = {k: dict(v) for k, v in DEFAULT_RULES.items()}
    if RULES_PATH.exists():
        try:
            with open(RULES_PATH, encoding="utf-8") as f:
                overrides = json.load(f)
            if isinstance(overrides, dict):
                for cid, ov in overrides.items():
                    if cid in rules and isinstance(ov, dict):
                        if ov.get("cadence") in CADENCE_INTERVALS:
                            rules[cid]["cadence"] = ov["cadence"]
                        if isinstance(ov.get("enabled"), bool):
                            rules[cid]["enabled"] = ov["enabled"]
        except (json.JSONDecodeError, OSError):
            pass
    for rule in rules.values():
        rule["interval_seconds"] = CADENCE_INTERVALS[rule["cadence"]]
    return rules


def save_rule_override(crawler_id: str, cadence: str | None = None, enabled: bool | None = None) -> dict[str, Any]:
    if crawler_id not in DEFAULT_RULES:
        raise KeyError(f"Unknown crawler '{crawler_id}'")
    if cadence is not None and cadence not in CADENCE_INTERVALS:
        raise ValueError(f"Invalid cadence '{cadence}'. Must be one of {list(CADENCE_INTERVALS)}")

    overrides: dict[str, dict[str, Any]] = {}
    if RULES_PATH.exists():
        try:
            with open(RULES_PATH, encoding="utf-8") as f:
                loaded = json.load(f)
                if isinstance(loaded, dict):
                    overrides = loaded
        except (json.JSONDecodeError, OSError):
            pass

    entry = overrides.get(crawler_id, {})
    if cadence is not None:
        entry["cadence"] = cadence
    if enabled is not None:
        entry["enabled"] = enabled
    overrides[crawler_id] = entry

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(RULES_PATH, "w", encoding="utf-8") as f:
        json.dump(overrides, f, ensure_ascii=False, indent=2)

    return load_rules()[crawler_id]


def load_state() -> dict[str, dict[str, Any]]:
    if STATE_PATH.exists():
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def save_state(state: dict[str, dict[str, Any]]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def record_crawler_result(
    crawler_id: str,
    *,
    ok: bool,
    items_count: int = 0,
    content_hash: str | None = None,
    error: str | None = None,
    source_url: str | None = None,
    summary: str | None = None,
) -> dict[str, Any]:
    """Update radar_state.json and append to radar_changelog.json if content changed."""
    rules = load_rules()
    rule = rules[crawler_id]
    state = load_state()
    prev = state.get(crawler_id, {})

    now = utc_now()
    now_str = fmt_utc(now)
    interval = rule["interval_seconds"]
    next_due_str = fmt_utc(now + timedelta(seconds=interval))

    prev_hash = prev.get("content_hash")
    changed = bool(ok and content_hash and content_hash != prev_hash)

    entry = {
        "id": crawler_id,
        "last_attempt": now_str,
        "last_success": now_str if ok else prev.get("last_success"),
        "last_error": None if ok else error,
        "next_due": next_due_str if ok else fmt_utc(now + timedelta(minutes=15)),
        "content_hash": content_hash if ok else prev_hash,
        "items_count": items_count if ok else prev.get("items_count", 0),
        "change_detected": changed,
        "source_url": source_url or rule["source_url"],
    }
    state[crawler_id] = entry
    save_state(state)

    if changed:
        append_changelog(
            crawler_id=crawler_id,
            crawler_name=rule["name"],
            cadence=rule["cadence"],
            summary=summary or f"Updated {rule['name']} ({items_count} records)",
            source_name=rule["source_name"],
            source_url=source_url or rule["source_url"],
            content_hash=content_hash or "",
            timestamp=now_str,
        )

    return entry


def load_changelog() -> list[dict[str, Any]]:
    if CHANGELOG_PATH.exists():
        try:
            with open(CHANGELOG_PATH, encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return data
        except (json.JSONDecodeError, OSError):
            pass
    return []


def append_changelog(
    *,
    crawler_id: str,
    crawler_name: str,
    cadence: str,
    summary: str,
    source_name: str,
    source_url: str,
    content_hash: str,
    timestamp: str | None = None,
) -> None:
    log_entries = load_changelog()
    log_entries.insert(0, {
        "crawler_id": crawler_id,
        "crawler_name": crawler_name,
        "cadence": cadence,
        "summary": summary,
        "source_name": source_name,
        "source_url": source_url,
        "content_hash": content_hash,
        "timestamp": timestamp or fmt_utc(),
    })
    log_entries = log_entries[:MAX_CHANGELOG_ENTRIES]
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(CHANGELOG_PATH, "w", encoding="utf-8") as f:
        json.dump(log_entries, f, ensure_ascii=False, indent=2)


def is_due(crawler_id: str, rule: dict[str, Any], state_entry: dict[str, Any] | None) -> bool:
    if not rule.get("enabled", True):
        return False
    if not state_entry or not state_entry.get("last_success"):
        return True
    next_due = parse_utc(state_entry.get("next_due"))
    if next_due is None:
        return True
    return utc_now() >= next_due
