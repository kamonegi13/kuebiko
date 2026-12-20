"""注目すべき脆弱性の専用ページ API の unit test (件数の要約・全件返却・写しの書き出し対象)。"""

from __future__ import annotations

import sqlite3
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.ui.services import vuln_notable_page
from src.ui.services.vuln_notable_page import summarize

NOW = datetime.now(UTC)

_SCHEMA = """
CREATE TABLE articles (id INTEGER PRIMARY KEY AUTOINCREMENT, article_id TEXT, title TEXT,
  url TEXT, category TEXT, status TEXT, analysis_only TEXT, created_at TEXT, published_at TEXT,
  subject_actor_ids TEXT, article_type TEXT);
CREATE TABLE article_entities (article_id TEXT, entity_type TEXT, value TEXT);
CREATE TABLE article_importance_v2 (article_id TEXT, severity TEXT, severity_basis TEXT, jp TEXT);
CREATE TABLE article_kinds (article_id TEXT, kind TEXT);
CREATE TABLE event_items (id TEXT, merged_into TEXT, current_version INTEGER);
CREATE TABLE event_item_members (item_id TEXT, article_id TEXT);
CREATE TABLE event_item_versions (item_id TEXT, version INTEGER, headline TEXT);
"""


def _card(tier: str, jp: str = "none", reasons: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"tier": tier, "jp": jp, "reasons": list(reasons)}


def test_summarize_counts_tier_japan_and_new() -> None:
    # Arrange
    cards = [
        _card("T0", "targeted", ("新規",)),
        _card("T2", "affected"),
        _card("T2"),
        _card("T3", "mentioned"),
    ]

    # Act
    s = summarize(cards)

    # Assert
    assert s["total"] == 4
    assert s["by_tier"] == {"T0": 1, "T1": 0, "T2": 2, "T3": 1}
    assert s["japan"] == 2
    assert s["new"] == 1


def test_summarize_empty() -> None:
    s = summarize([])
    assert s["total"] == 0
    assert s["by_tier"] == {"T0": 0, "T1": 0, "T2": 0, "T3": 0}


def test_build_returns_all_cards_beyond_widget_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange: 15 件の KEV 悪用 CVE (ウィジェットの上限 12 を超える)
    db = tmp_path / "t.db"
    con = sqlite3.connect(db)
    con.executescript(_SCHEMA)
    ts = (NOW - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
    dates: dict[str, date | None] = {}
    for i in range(15):
        cve, aid = f"CVE-2026-{1000 + i}", f"a{i}"
        dates[cve] = NOW.date() - timedelta(days=2)
        con.execute(
            "INSERT INTO articles (article_id, title, url, category, status, created_at,"
            " published_at) VALUES (?,?,?,?, 'posted', ?, ?)",
            (aid, f"{cve} is exploited", f"https://example.invalid/{aid}", "vulnerability", ts, ts),
        )
        con.execute("INSERT INTO article_entities VALUES (?, 'cve', ?)", (aid, cve))
        con.execute(
            "INSERT INTO article_importance_v2 VALUES (?, 'S2', 'exploited', 'none')", (aid,)
        )
    con.commit()
    con.close()
    monkeypatch.setattr("src.tools.kev_client.get_kev_added_dates", lambda: dates)
    monkeypatch.setattr("src.tools.kev_client.get_kev_cve_set", lambda: frozenset(dates))

    # Act
    data = vuln_notable_page.build_notable_vulnerabilities(db_path=db)

    # Assert
    assert len(data["cards"]) == 15
    assert data["summary"]["total"] == 15
    assert {"as_of", "summary", "cards"} <= set(data)


def test_endpoint_is_exported_to_mirror() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    from export_mirror import SCREEN_ENDPOINTS

    assert "/api/v1/vulnerabilities/notable" in SCREEN_ENDPOINTS
