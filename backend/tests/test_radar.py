"""Tests for the cadence rules engine, CAG/PRS parsers, citations, and radar API."""

import json

import cadence
import fetch_cag
import fetch_parliament
import main


CAG_HTML_FIXTURE = """<html><body>
  <a href="/en/audit-report/report-no-6-of-2026-union-government">Report No. 6 of 2026 - Union Government Appropriation Accounts</a>
  <a href="/uploads/download_audit_report/2026/state-finances-kerala.pdf">Audit Report on State Finances of Government of Kerala for 2025-26</a>
  <a href="/en/audit-report">Read more</a>
</body></html>"""

PRS_HTML_FIXTURE = """<html><body>
  <a href="/billtrack/the-digital-public-infrastructure-bill-2026">The Digital Public Infrastructure Bill, 2026</a>
  <a href="/billtrack/category/finance">Finance</a>
  <a href="/billtrack">All Bills</a>
</body></html>"""


def test_parse_cag_html_extracts_reports_and_scope():
    items = fetch_cag.parse_cag_html(CAG_HTML_FIXTURE)
    assert len(items) == 2
    assert items[0]["report_no"] == "6 of 2026"
    assert items[0]["scope"] == "Union"
    assert items[0]["url"].startswith("https://cag.gov.in/")
    assert items[1]["scope"] == "State"


def test_parse_prs_bills_extracts_bills():
    items = fetch_parliament.parse_prs_bills(PRS_HTML_FIXTURE)
    assert len(items) == 1
    assert items[0]["title"] == "The Digital Public Infrastructure Bill, 2026"
    assert items[0]["url"] == "https://prsindia.org/billtrack/the-digital-public-infrastructure-bill-2026"


def test_cadence_rules_override_and_changelog(tmp_path, monkeypatch):
    monkeypatch.setattr(cadence, "DATA_DIR", tmp_path)
    monkeypatch.setattr(cadence, "RULES_PATH", tmp_path / "radar_rules.json")
    monkeypatch.setattr(cadence, "STATE_PATH", tmp_path / "radar_state.json")
    monkeypatch.setattr(cadence, "CHANGELOG_PATH", tmp_path / "radar_changelog.json")

    updated = cadence.save_rule_override("cag", cadence="daily", enabled=False)
    assert updated["cadence"] == "daily"
    assert updated["enabled"] is False
    assert updated["interval_seconds"] == 86400

    entry = cadence.record_crawler_result(
        "cag",
        ok=True,
        items_count=5,
        content_hash="abc123",
        summary="5 new CAG reports",
    )
    assert entry["change_detected"] is True
    logs = cadence.load_changelog()
    assert len(logs) == 1
    assert logs[0]["crawler_id"] == "cag"
    assert logs[0]["cadence"] == "daily"


def test_bootstrap_and_radar_endpoints(client, tmp_path, monkeypatch):
    monkeypatch.setattr(cadence, "DATA_DIR", tmp_path)
    monkeypatch.setattr(cadence, "RULES_PATH", tmp_path / "radar_rules.json")
    monkeypatch.setattr(cadence, "STATE_PATH", tmp_path / "radar_state.json")
    monkeypatch.setattr(cadence, "CHANGELOG_PATH", tmp_path / "radar_changelog.json")

    r_boot = client.get("/api/bootstrap")
    assert r_boot.status_code == 200
    boot = r_boot.json()
    assert "meta" in boot
    assert "radar" in boot
    assert boot["radar"]["summary"]["total"] == len(cadence.DEFAULT_RULES)

    r_rad = client.get("/api/radar")
    assert r_rad.status_code == 200
    assert "crawlers" in r_rad.json()

    r_rule = client.post("/api/radar/rules/cag", json={"cadence": "daily", "enabled": True})
    assert r_rule.status_code == 200
    assert r_rule.json()["rule"]["cadence"] == "daily"


def test_vigilance_items_have_citations(client):
    r = client.get("/api/vigilance")
    assert r.status_code == 200
    items = r.json()
    assert len(items) == 15
    assert all("citations" in it and len(it["citations"]) > 0 for it in items)
    assert all("url" in c and "label" in c for it in items for c in it["citations"])
