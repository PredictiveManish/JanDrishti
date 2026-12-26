#!/usr/bin/env python3
"""
JanDrishti Radar Orchestrator
=============================
Runs automated government crawlers according to their configured cadence
rules (hourly, daily, weekly, monthly, quarterly, yearly), computes
content hashes to detect real updates, records a cited changelog, and
never fails on individual upstream errors.
"""
from __future__ import annotations

import logging
from typing import Any

import cadence
import fetch_cag
import fetch_cga
import fetch_parliament
import fetch_pib

log = logging.getLogger("jandrishti.radar")


def _run_pib() -> dict[str, Any]:
    res = fetch_pib.fetch_with_retries(limit=40)
    if res.get("ok"):
        items = fetch_pib._read_last_good()[0]
        h = cadence.compute_hash(items)
        entry = cadence.record_crawler_result(
            "pib",
            ok=True,
            items_count=res["count"],
            content_hash=h,
            source_url="https://pib.gov.in/AllRelease.aspx",
            summary=f"Synced {res['count']} PIB press releases via {res.get('source', 'rss')}",
        )
        return {"ok": True, "crawler_id": "pib", "state": entry, "result": res}
    entry = cadence.record_crawler_result(
        "pib",
        ok=False,
        error=res.get("error", "PIB fetch failed"),
    )
    return {"ok": False, "crawler_id": "pib", "state": entry, "result": res}


def _run_generic(crawler_id: str, fn) -> dict[str, Any]:
    res = fn()
    if res.get("ok"):
        payload = res.get("items") if "items" in res else res.get("payload")
        h = cadence.compute_hash(payload)
        rule = cadence.load_rules()[crawler_id]
        entry = cadence.record_crawler_result(
            crawler_id,
            ok=True,
            items_count=res.get("count", 0),
            content_hash=h,
            source_url=res.get("source_url", rule["source_url"]),
            summary=f"Updated {rule['name']} ({res.get('count', 0)} records)",
        )
        return {"ok": True, "crawler_id": crawler_id, "state": entry}
    entry = cadence.record_crawler_result(
        crawler_id,
        ok=False,
        error=res.get("error", "Crawler failed"),
    )
    return {"ok": False, "crawler_id": crawler_id, "state": entry}


CRAWLER_DISPATCH = {
    "pib": _run_pib,
    "parliament": lambda: _run_generic("parliament", fetch_parliament.fetch_parliament_bills),
    "cag": lambda: _run_generic("cag", fetch_cag.fetch_cag_reports),
    "cga": lambda: _run_generic("cga", fetch_cga.fetch_cga_monthly),
    "datagov": lambda: _run_generic("datagov", fetch_cga.fetch_datagov_catalog),
    "ministers_quarterly": lambda: _run_generic("ministers_quarterly", fetch_cga.fetch_ministers_watch),
    "union_budget_yearly": lambda: _run_generic("union_budget_yearly", fetch_cga.fetch_budget_watch),
}


def run_single_crawler(crawler_id: str) -> dict[str, Any]:
    if crawler_id not in CRAWLER_DISPATCH:
        raise KeyError(f"Unknown crawler '{crawler_id}'")
    log.info("[radar] Running crawler: %s", crawler_id)
    try:
        return CRAWLER_DISPATCH[crawler_id]()
    except Exception as exc:  # noqa: BLE001
        log.exception("[radar] Crawler %s crashed", crawler_id)
        entry = cadence.record_crawler_result(crawler_id, ok=False, error=str(exc))
        return {"ok": False, "crawler_id": crawler_id, "state": entry}


def run_due_crawlers(force: bool = False) -> dict[str, Any]:
    rules = cadence.load_rules()
    state = cadence.load_state()
    ran: list[dict[str, Any]] = []
    skipped: list[str] = []

    for cid, rule in rules.items():
        if not rule.get("enabled", True):
            skipped.append(cid)
            continue
        if force or cadence.is_due(cid, rule, state.get(cid)):
            ran.append(run_single_crawler(cid))
        else:
            skipped.append(cid)

    return {
        "ran_count": len(ran),
        "skipped_count": len(skipped),
        "results": ran,
        "skipped": skipped,
        "checked_at": cadence.fmt_utc(),
    }


def get_radar_snapshot() -> dict[str, Any]:
    rules = cadence.load_rules()
    state = cadence.load_state()
    changelog = cadence.load_changelog()

    crawlers = []
    for cid, rule in rules.items():
        st = state.get(cid, {})
        crawlers.append({
            **rule,
            "last_attempt": st.get("last_attempt"),
            "last_success": st.get("last_success"),
            "last_error": st.get("last_error"),
            "next_due": st.get("next_due"),
            "content_hash": st.get("content_hash"),
            "items_count": st.get("items_count", 0),
            "change_detected": st.get("change_detected", False),
            "due": cadence.is_due(cid, rule, st),
        })

    healthy = sum(1 for c in crawlers if c["enabled"] and not c["last_error"])
    return {
        "crawlers": crawlers,
        "changelog": changelog[:50],
        "summary": {
            "total": len(crawlers),
            "enabled": sum(1 for c in crawlers if c["enabled"]),
            "healthy": healthy,
            "changes_recorded": len(changelog),
        },
        "cadence_options": list(cadence.CADENCE_INTERVALS.keys()),
    }
