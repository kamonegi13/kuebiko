"""event_date 年欠落決定論解決 + 修復スクリプトの単体テスト (Phase 2 Commit 1)。"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime
from pathlib import Path

import pytest

from scripts.repair_event_date_year_off_by_1 import (
    RepairSpec,
    apply_repairs,
    restore_from_csv,
    run_dry_run,
)
from src.pipeline.event_date_year import JST, resolve_missing_year_event_date
from src.pipeline.summary import _normalize_temporal


def _jst(y: int, m: int, d: int, hh: int = 10, mm: int = 0) -> datetime:
    return datetime(y, m, d, hh, mm, tzinfo=JST)


class TestResolveMissingYearBasic:
    """基本の年欠落解決・境界ケース。"""

    def test_ja_year_end_missing_year(self) -> None:
        ev, ok = resolve_missing_year_event_date(
            "2025-12-28",
            "day",
            body="12月28日に不正アクセスを確認した。",
            published_at=_jst(2026, 12, 29),
            published_source="feed",
        )
        assert (ev, ok) == ("2026-12-28", True)

    def test_ja_spaced_md_with_unrelated_historical_year(self) -> None:
        body = (
            "12 月 23 日傍晚，一部サイトで障害が発生した。\n\n"
            "2025 年 7 月にも別のシステム障害があった。"
        )
        ev, ok = resolve_missing_year_event_date(
            "2025-12-23",
            "day",
            body=body,
            published_at=_jst(2026, 12, 25),
            published_source="post",
        )
        assert (ev, ok) == ("2026-12-23", True)

    def test_en_year_end_missing_year(self) -> None:
        ev, ok = resolve_missing_year_event_date(
            "2025-12-27",
            "day",
            body="On December 27, attackers deployed a custom loader.",
            published_at=_jst(2026, 12, 30),
            published_source="feed",
        )
        assert (ev, ok) == ("2026-12-27", True)

    def test_christmas_eve_holiday_resolution(self) -> None:
        ev, ok = resolve_missing_year_event_date(
            "2025-12-24",
            "day",
            body="An intrusion was detected on Christmas Eve affecting internal hosts.",
            published_at=_jst(2026, 12, 29),
            published_source="feed",
        )
        assert (ev, ok) == ("2026-12-24", True)

    def test_year_rollover_january_article_december_event(self) -> None:
        ev, ok = resolve_missing_year_event_date(
            "2025-12-30",
            "day",
            body="12月30日に発生した障害について続報を公表した。",
            published_at=_jst(2027, 1, 1, 9, 0),
            published_source="feed",
        )
        assert (ev, ok) == ("2026-12-30", True)

    def test_s1_future_year_hallucination_on_jan_1(self) -> None:
        """S1: 2027-01-01 公開記事に LLM が 2027-12-28 を返しても 2026-12-28 に救済する。"""
        ev, ok = resolve_missing_year_event_date(
            "2027-12-28",
            "day",
            body="On December 28, an outage disrupted the portal.",
            published_at=_jst(2027, 1, 1, 9, 0),
            published_source="feed",
        )
        assert (ev, ok) == ("2026-12-28", True)

    def test_s1_normalize_temporal_rescues_future_year_before_clamp(self) -> None:
        ev, basis, _ = _normalize_temporal(
            "2027-12-28",
            "occurred",
            None,
            reference=date(2027, 1, 2),
            body="On December 28, an outage disrupted the portal.",
            published_at=_jst(2027, 1, 1, 9, 0),
            published_source="feed",
        )
        assert ev == "2026-12-28"
        assert basis == "occurred"

    def test_utc_jst_plus_1d_boundary(self) -> None:
        ev, ok = resolve_missing_year_event_date(
            "2025-12-30",
            "day",
            body="12月30日に公表された。",
            published_at=_jst(2026, 12, 29, 23, 0),
            published_source="feed",
        )
        assert (ev, ok) == ("2026-12-30", True)

    def test_same_year_unchanged(self) -> None:
        ev, ok = resolve_missing_year_event_date(
            "2026-12-28",
            "day",
            body="12月28日に発生した。",
            published_at=_jst(2026, 12, 29),
            published_source="feed",
        )
        assert (ev, ok) == ("2026-12-28", False)

    def test_leap_day_safe_no_crash(self) -> None:
        ev, ok = resolve_missing_year_event_date(
            "2024-02-29",
            "day",
            body="2月29日に発生した。",
            published_at=_jst(2026, 3, 1),
            published_source="feed",
        )
        assert (ev, ok) == ("2024-02-29", False)


class TestGuardsAndNonInterference:
    """M3 / M4 / M5 / R1 / S2 の多層ガード検証。"""

    def test_cve_url_copyright_years_masked(self) -> None:
        body = (
            "CVE-2025-99999 を悪用した攻撃を12月28日に観測。"
            " Ref: https://example.test/2025/report © 2025 Example Corp"
        )
        ev, ok = resolve_missing_year_event_date(
            "2025-12-28",
            "day",
            body=body,
            published_at=_jst(2026, 12, 29),
            published_source="feed",
        )
        assert (ev, ok) == ("2026-12-28", True)

    def test_m3_candidate_year_header_and_product_year_do_not_block(self) -> None:
        body = "2026年12月29日配信: Server 2019 向けに 2000件超の攻撃が12月28日に確認された。"
        ev, ok = resolve_missing_year_event_date(
            "2025-12-28",
            "day",
            body=body,
            published_at=_jst(2026, 12, 29),
            published_source="feed",
        )
        assert (ev, ok) == ("2026-12-28", True)

    @pytest.mark.parametrize(
        "source,placeholder,pub_at",
        [
            ("ingest", False, _jst(2026, 12, 29)),
            ("", False, _jst(2026, 12, 29)),
            ("feed", True, _jst(2026, 12, 29)),
            ("feed", False, datetime(2026, 12, 29, 10, 0)),  # naive datetime (M4)
            ("feed", False, None),
        ],
    )
    def test_m4_untrusted_source_or_naive_datetime_rejected(
        self, source: str, placeholder: bool, pub_at: datetime | None
    ) -> None:
        ev, ok = resolve_missing_year_event_date(
            "2025-12-28",
            "day",
            body="12月28日に発生した。",
            published_at=pub_at,
            published_source=source,
            published_is_placeholder=placeholder,
        )
        assert (ev, ok) == ("2025-12-28", False)

    def test_month_precision_and_ungrounded_body_rejected(self) -> None:
        assert resolve_missing_year_event_date(
            "2025-12-01",
            "month",
            body="12月に発生した。",
            published_at=_jst(2026, 12, 29),
            published_source="feed",
        ) == ("2025-12-01", False)
        assert resolve_missing_year_event_date(
            "2025-12-28",
            "day",
            body="先日、不正アクセスを確認した。",
            published_at=_jst(2026, 12, 29),
            published_source="feed",
        ) == ("2025-12-28", False)

    def test_m5_fullwidth_year_and_digit_boundaries(self) -> None:
        # 全角 ２０２５年 は NFKC で歴史年として保護
        assert resolve_missing_year_event_date(
            "2025-12-28",
            "day",
            body="２０２５年１２月２８日に確認されたバックドア。",
            published_at=_jst(2026, 12, 29),
            published_source="feed",
        ) == ("2025-12-28", False)
        # 2月28日 が 12月28日 に部分一致しない
        assert resolve_missing_year_event_date(
            "2025-02-28",
            "day",
            body="12月28日に確認された。",
            published_at=_jst(2026, 12, 29),
            published_source="feed",
        ) == ("2025-02-28", False)
        # December 2 が December 28 や December 2026 に部分一致しない
        assert resolve_missing_year_event_date(
            "2025-12-02",
            "day",
            body="Reported on December 28 and reviewed in December 2026.",
            published_at=_jst(2026, 12, 29),
            published_source="feed",
        ) == ("2025-12-02", False)

    @pytest.mark.parametrize(
        "historical_prefix",
        [
            "Timeline entry: 2025-12-24 initial access.",
            "Timeline entry: 2025/12/24 initial access.",
            "経緯: 2025年12月24日に初回侵入。",
            "Report log: 12/24/2025 initial access.",
            "Report log: 24/12/2025 initial access.",
            "Committed on December 24 2025 without comma.",
            "Committed on December 24th, 2025 by maintainer.",
            "Committed on 24 December 2025 by maintainer.",
            "Incident began on Christmas Eve 2025.",
            "経緯: '25年12月24日に初回侵入。",
            "経緯: 令和七年12月24日に初回侵入。",
        ],
    )
    def test_r1_explicit_full_date_anywhere_protects_distant_bare_md(
        self, historical_prefix: str
    ) -> None:
        """R1 必須テスト: 完全日付と離れた位置の年なし December 24 の併記をすべて無変更保護。"""
        spacer = " Additional forensic context and technical analysis details. " * 6
        body = f"{historical_prefix}{spacer}Later summary mentions December 24 activity."
        ev, ok = resolve_missing_year_event_date(
            "2025-12-24",
            "day",
            body=body,
            published_at=_jst(2026, 12, 29),
            published_source="feed",
        )
        assert (ev, ok) == ("2025-12-24", False)

    def test_retrospective_words_and_january_last_year_exception(self) -> None:
        # 12月記事の「昨年12月28日」は 2025 年なので無変更
        assert resolve_missing_year_event_date(
            "2025-12-28",
            "day",
            body="昨年12月28日の事案と類似している。",
            published_at=_jst(2026, 12, 29),
            published_source="feed",
        ) == ("2025-12-28", False)
        # 1月記事の「昨年12月28日」は 2026-12-28 が一意確定するので補正
        assert resolve_missing_year_event_date(
            "2025-12-28",
            "day",
            body="昨年12月28日に発生した事案の続報。",
            published_at=_jst(2027, 1, 2),
            published_source="feed",
        ) == ("2026-12-28", True)

    def test_s2_weekday_conflict_blocks_correction(self) -> None:
        # 2026-12-28 は月曜。本文が Sunday なら 2025-12-28(日曜) が正しいので無変更
        assert resolve_missing_year_event_date(
            "2025-12-28",
            "day",
            body="On Sunday, December 28, the service went offline.",
            published_at=_jst(2026, 12, 29),
            published_source="feed",
        ) == ("2025-12-28", False)
        # 本文が Wednesday (どちらとも不一致) でも安全側に無変更 (S2)
        assert resolve_missing_year_event_date(
            "2025-12-28",
            "day",
            body="On Wednesday, December 28, the service went offline.",
            published_at=_jst(2026, 12, 29),
            published_source="feed",
        ) == ("2025-12-28", False)
        # 本文が Monday (2026-12-28 と一致) なら補正
        assert resolve_missing_year_event_date(
            "2025-12-28",
            "day",
            body="On Monday, December 28, the service went offline.",
            published_at=_jst(2026, 12, 29),
            published_source="feed",
        ) == ("2026-12-28", True)


class TestRepairScriptSafety:
    """修復スクリプトの allowlist 検証・単一トランザクション・--restore 往復テスト (M1/M2)。"""

    def _make_db(self) -> sqlite3.Connection:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            CREATE TABLE articles (
                id INTEGER PRIMARY KEY,
                article_id TEXT,
                published_at TEXT,
                published_at_source TEXT,
                event_date TEXT,
                event_date_precision TEXT,
                body TEXT,
                created_at TEXT
            )
            """
        )
        conn.executemany(
            "INSERT INTO articles VALUES (?,?,?,?,?,?,?,?)",
            [
                (
                    1,
                    "a-1",
                    "2026-12-29T00:00:00+00:00",
                    "feed",
                    "2025-12-24",
                    "day",
                    "Incident on Christmas Eve.",
                    "2026-12-29T00:00:00Z",
                ),
                (
                    2,
                    "a-2",
                    "2026-12-25T00:00:00+00:00",
                    "feed",
                    "2025-12-16",
                    "day",
                    "Planted on December 16, 2025.",
                    "2026-12-25T00:00:00Z",
                ),
            ],
        )
        conn.commit()
        return conn

    def test_apply_and_restore_roundtrip(self, tmp_path: Path) -> None:
        conn = self._make_db()
        allow = (RepairSpec(1, "2025-12-24", "2026-12-24"),)
        prot = {2: "2025-12-16"}
        backup = tmp_path / "backup.csv"

        matched, extras = run_dry_run(conn, allowlist=allow, protected=prot)
        assert (matched, extras) == (1, 0)

        n_applied = apply_repairs(conn, backup_path=backup, allowlist=allow, protected=prot)
        assert n_applied == 1
        assert backup.exists()
        assert (
            conn.execute("SELECT event_date FROM articles WHERE id=1").fetchone()[0] == "2026-12-24"
        )
        assert (
            conn.execute("SELECT event_date FROM articles WHERE id=2").fetchone()[0] == "2025-12-16"
        )

        # M1: --restore は対象行のみ厳密条件付きで元へ戻す
        n_restored = restore_from_csv(conn, backup)
        assert n_restored == 1
        assert (
            conn.execute("SELECT event_date FROM articles WHERE id=1").fetchone()[0] == "2025-12-24"
        )
        assert (
            conn.execute("SELECT event_date FROM articles WHERE id=2").fetchone()[0] == "2025-12-16"
        )

    def test_apply_aborts_on_precondition_mismatch(self, tmp_path: Path) -> None:
        conn = self._make_db()
        bad_allow = (RepairSpec(1, "2025-12-29", "2026-12-29"),)
        with pytest.raises(RuntimeError, match="Pre-apply mismatch"):
            apply_repairs(
                conn,
                backup_path=tmp_path / "b.csv",
                allowlist=bad_allow,
                protected={2: "2025-12-16"},
            )
        assert (
            conn.execute("SELECT event_date FROM articles WHERE id=1").fetchone()[0] == "2025-12-24"
        )
