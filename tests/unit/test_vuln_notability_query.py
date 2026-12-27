"""注目すべき脆弱性の読み込み層 (SQLite の最小スキーマ) の unit test。"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest

from src.ui.services.vuln_notability_query import notable_vulnerabilities

NOW = datetime(2026, 12, 13, 3, 0, tzinfo=UTC)

_SCHEMA = """
CREATE TABLE articles (id INTEGER PRIMARY KEY AUTOINCREMENT, article_id TEXT, title TEXT,
  url TEXT, category TEXT, status TEXT, analysis_only TEXT, created_at TEXT, published_at TEXT);
CREATE TABLE article_entities (article_id TEXT, entity_type TEXT, value TEXT);
CREATE TABLE article_importance_v2 (article_id TEXT, severity TEXT, severity_basis TEXT, jp TEXT);
CREATE TABLE article_kinds (article_id TEXT, kind TEXT);
CREATE TABLE event_items (id TEXT, merged_into TEXT, current_version INTEGER);
CREATE TABLE event_item_members (item_id TEXT, article_id TEXT);
CREATE TABLE event_item_versions (item_id TEXT, version INTEGER, headline TEXT);
"""


def _ts(days_ago: float) -> str:
    return (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M:%S")


@pytest.fixture
def con() -> Iterator[sqlite3.Connection]:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(_SCHEMA)
    yield c
    c.close()


def _article(
    con: sqlite3.Connection,
    aid: str,
    title: str,
    cves: list[str],
    *,
    days_ago: float,
    basis: str = "no_axes",
    severity: str | None = None,
    jp: str = "none",
    category: str = "vulnerability",
) -> None:
    con.execute(
        "INSERT INTO articles (article_id, title, url, category, status, created_at, published_at)"
        " VALUES (?,?,?,?, 'posted', ?, ?)",
        (aid, title, f"https://example.invalid/{aid}", category, _ts(days_ago), _ts(days_ago)),
    )
    for cve in cves:
        con.execute("INSERT INTO article_entities VALUES (?, 'cve', ?)", (aid, cve))
    con.execute("INSERT INTO article_importance_v2 VALUES (?,?,?,?)", (aid, severity, basis, jp))


@pytest.fixture(autouse=True)
def _kev(monkeypatch: pytest.MonkeyPatch) -> None:
    dates: dict[str, date | None] = {
        "CVE-2026-1": NOW.date() - timedelta(days=4),
        "CVE-2026-2": NOW.date() - timedelta(days=3),
        "CVE-2024-9": date(2024, 11, 7),
    }
    monkeypatch.setattr("src.tools.kev_client.get_kev_added_dates", lambda: dates)
    monkeypatch.setattr("src.tools.kev_client.get_kev_cve_set", lambda: frozenset(dates))
    monkeypatch.setattr(
        "src.tools.nvd_client.get_cvss",
        lambda cve: {"CVE-2026-1": (9.8, "CRITICAL"), "CVE-2024-9": (10.0, "CRITICAL")}.get(cve),
    )


def test_fresh_kev_event_leads_and_old_kev_roundup_is_excluded(con: sqlite3.Connection) -> None:
    _article(
        con,
        "a1",
        "IIS の CVE-2026-1 が悪用",
        ["CVE-2026-1"],
        days_ago=1,
        basis="exploited",
        severity="S3",
        jp="affected",
    )
    _article(con, "a2", "CVE-2026-2 の PoC 公開", ["CVE-2026-2"], days_ago=2, basis="poc")
    # 古い KEV の CVE は、まとめ記事の中の 1 件としてしか出ない → 主題ではない。
    _article(
        con,
        "r1",
        "2026年11月 CVE 動向",
        ["CVE-2024-9", "CVE-2026-1"],
        days_ago=1,
        basis="derivative",
        category="recap",
    )
    con.executemany(
        "INSERT INTO event_items VALUES (?,?,?)", [("ev-root", None, 1), ("ev-sub", "ev-root", 1)]
    )
    con.executemany(
        "INSERT INTO event_item_members VALUES (?,?)", [("ev-root", "a1"), ("ev-sub", "a2")]
    )
    con.execute("INSERT INTO event_item_versions VALUES ('ev-root', 1, 'NemesIIS の悪用')")

    out = notable_vulnerabilities(con, NOW, limit=6)

    assert len(out) == 1
    card = out[0]
    assert card["cves"] == ["CVE-2026-1", "CVE-2026-2"]
    assert card["headline"] == "NemesIIS の悪用"
    assert card["tier"] == "T0"
    assert card["kev"] is True and card["cvss"] == 9.8
    assert "CVE-2024-9" not in card["cves"]


def test_stale_and_analysis_only_articles_are_not_shown(con: sqlite3.Connection) -> None:
    _article(con, "old", "CVE-2026-1 の悪用", ["CVE-2026-1"], days_ago=20, basis="exploited")
    _article(con, "ao", "CVE-2026-2 の悪用", ["CVE-2026-2"], days_ago=1, basis="exploited")
    con.execute("UPDATE articles SET analysis_only='geo_rescue' WHERE article_id='ao'")
    assert notable_vulnerabilities(con, NOW) == []


def test_limit_cuts_after_bundling(con: sqlite3.Connection) -> None:
    for i in range(4):
        _article(
            con,
            f"x{i}",
            f"CVE-2026-{100 + i} の悪用",
            [f"CVE-2026-{100 + i}"],
            days_ago=1,
            basis="exploited",
        )
    assert len(notable_vulnerabilities(con, NOW, limit=3)) == 3


def test_japan_report_in_same_event_without_cve_in_title_lifts_to_t0(
    con: sqlite3.Connection,
) -> None:
    _article(con, "a1", "IIS の CVE-2026-1 が悪用", ["CVE-2026-1"], days_ago=1, basis="exploited")
    # 見出しに CVE が無く複数 CVE を持つ被害報告は主題記事ではないが、同じ事象の日本関連を示す。
    _article(
        con,
        "j1",
        "国内組織で IIS 悪用の被害",
        ["CVE-2026-1", "CVE-2026-2"],
        days_ago=1,
        basis="exploited",
        jp="affected",
    )
    con.execute("INSERT INTO event_items VALUES ('ev-root', NULL, 1)")
    con.executemany(
        "INSERT INTO event_item_members VALUES (?,?)", [("ev-root", "a1"), ("ev-root", "j1")]
    )

    out = notable_vulnerabilities(con, NOW)

    assert out[0]["tier"] == "T0"
    assert "日本で被害報告 (同一事象)" in out[0]["reasons"]


def test_kev_listed_after_the_reference_time_is_not_counted(con: sqlite3.Connection) -> None:
    # 前期の状態を求めるとき、その時点より後の KEV 掲載は見えてはいけない。
    _article(
        con, "a1", "CVE-2026-1 の重大脆弱性", ["CVE-2026-1"], days_ago=8, basis="cvss_critical"
    )
    earlier = NOW - timedelta(days=7)
    assert notable_vulnerabilities(con, earlier)[0]["tier"] == "T3"  # KEV 掲載 (4 日前) は未来
    assert notable_vulnerabilities(con, NOW)[0]["tier"] == "T1"


def test_multi_time_matches_per_time_queries(con: sqlite3.Connection) -> None:
    """時点をまたいで問い合わせをまとめても、時点ごとに求めた結果と同じ。"""
    from src.ui.services.vuln_notability_query import notable_cards_at

    _article(con, "b1", "Old exploit", ["CVE-2026-1"], days_ago=40, jp="targeted")
    _article(con, "b2", "Fresh exploit", ["CVE-2026-2"], days_ago=2, jp="affected")
    _article(con, "b3", "Other", ["CVE-2026-3"], days_ago=9, jp="none")
    for item, aid in (("e1", "b1"), ("e2", "b2"), ("e3", "b3")):
        con.execute("INSERT INTO event_items VALUES (?, NULL, 1)", (item,))
        con.execute("INSERT INTO event_item_members VALUES (?, ?)", (item, aid))
        con.execute("INSERT INTO event_item_versions VALUES (?, 1, ?)", (item, f"H {item}"))
    times = [NOW, NOW - timedelta(days=7), NOW - timedelta(days=30)]
    together = notable_cards_at(con, times)
    separate = [notable_cards_at(con, [t])[0] for t in times]
    assert together == separate
    assert any(together)


def test_primary_cve_prefers_headline_cve() -> None:
    from src.ui.services.vuln_notability_query import _order_cves_by_headline

    ordered = _order_cves_by_headline(
        ("CVE-2026-105519", "CVE-2026-142748"),
        "NemesIIS（CVE-2026-142748）を悪用した侵害",
        "title",
    )
    assert ordered == ["CVE-2026-142748", "CVE-2026-105519"]


def test_infer_jp_signal_marks_official_jp_advisory_as_mentioned() -> None:
    from src.ui.services.vuln_notability_query import _infer_jp_signal

    assert _infer_jp_signal("none", "https://jvn.jp/jp/JVN123456/") == "mentioned"
    assert _infer_jp_signal("none", "https://www.jpcert.or.jp/at/2026/at260001.html") == "mentioned"
    assert _infer_jp_signal("affected", "https://example.invalid/1") == "affected"
    assert _infer_jp_signal("none", "https://example.invalid/2") == "none"


def test_two_hop_merged_event_counts_once(con: sqlite3.Connection) -> None:
    """2 段以上統合された事象 (leaf→mid→root) の CVE が 1 件に束ねられ JP 伝搬も届く (DA-10)。"""
    _article(con, "a1", "CVE-2026-1 悪用", ["CVE-2026-1"], days_ago=1, basis="exploited")
    _article(con, "a2", "CVE-2026-2 悪用", ["CVE-2026-2"], days_ago=1, basis="exploited")
    _article(
        con,
        "j1",
        "国内で被害",
        ["CVE-2026-1", "CVE-2026-2"],
        days_ago=1,
        basis="exploited",
        jp="affected",
    )
    con.execute("INSERT INTO event_items VALUES ('ev-root', NULL, 1)")
    con.execute("INSERT INTO event_items VALUES ('ev-mid', 'ev-root', 1)")
    con.execute("INSERT INTO event_items VALUES ('ev-leaf', 'ev-mid', 1)")
    con.execute("INSERT INTO event_item_versions VALUES ('ev-root', 1, '統合後の見出し')")
    # leaf に a1、mid に a2、root に全記事 (統合で写された状態)
    con.executemany(
        "INSERT INTO event_item_members VALUES (?, ?)",
        [
            ("ev-leaf", "a1"),
            ("ev-mid", "a2"),
            ("ev-root", "a1"),
            ("ev-root", "a2"),
            ("ev-root", "j1"),
        ],
    )

    out = notable_vulnerabilities(con, NOW)

    assert len(out) == 1
    assert set(out[0]["cves"]) == {"CVE-2026-1", "CVE-2026-2"}
    assert out[0]["headline"] == "統合後の見出し"
    assert out[0]["tier"] == "T0"
