"""Step C (4B: 軽量 FIRST EPSS・資産ウォッチリスト、4A: 公的 4 機関 seed/信頼度) の単体テスト。"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import yaml

from src.cti.asset_watchlist import (
    WatchlistAsset,
    load_asset_watchlist,
    match_watchlist_assets,
    save_asset_watchlist,
)
from src.cti.lane_persistence import recompute_and_save_article_lanes
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord
from src.tools.epss_client import (
    CveEpssRecord,
    epss_a2_reason,
    load_cve_epss_map,
    parse_epss_csv_stream,
    sync_epss_for_repo,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


class TestEpssLightweightClient:
    def test_parse_epss_csv_stream_filters_to_target_cves_only(self) -> None:
        lines = [
            "#model_version:v2025.03.14,score_date:2026-12-31T00:00:00+0000",
            "cve,epss,percentile",
            "CVE-2026-10001,0.72000,0.98500",
            "CVE-2026-99999,0.91000,0.99900",
            "CVE-2021-44228,0.97000,0.99990",
        ]
        mv, scores = parse_epss_csv_stream(lines, frozenset({"CVE-2026-10001", "CVE-2021-44228"}))
        assert mv == "v2025.03.14"
        assert set(scores) == {"CVE-2026-10001", "CVE-2021-44228"}
        assert scores["CVE-2026-10001"] == (0.72, 0.985)

    def test_sync_disables_delta_when_model_version_changes(self, tmp_path: Path) -> None:
        repo = RunHistoryRepository(tmp_path / "epss.db")
        now = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
        rid = repo.start_run(
            RunRecord(started_at=now, pipeline="test", dry_run=False, triggered_by="manual")
        )
        repo.add_article(
            ArticleRecord(
                run_id=rid,
                article_id="a1",
                title="Critical VPN bug CVE-2026-11111",
                url="https://ex/1",
                feed_title="Feed",
                importance="high",
                category="vuln",
                status="posted",
                published_at=now - timedelta(days=5),
                created_at=now,
            )
        )
        repo.add_article_entities("a1", [("cve", "CVE-2026-11111")])

        today = date(2026, 12, 31)

        def fake_fetch_same_model(
            d: date, targets: frozenset[str]
        ) -> tuple[str, dict[str, tuple[float, float]]]:
            assert targets == frozenset({"CVE-2026-11111"})
            if d == today:
                return "v2025.03.14", {"CVE-2026-11111": (0.45, 0.92)}
            return "v2025.03.14", {"CVE-2026-11111": (0.10, 0.50)}

        s1 = sync_epss_for_repo(repo, today=today, fetch_fn=fake_fetch_same_model)
        assert s1.delta_enabled is True
        assert s1.updated == 1
        with repo._connect() as conn:  # noqa: SLF001
            m1 = load_cve_epss_map(conn, ["CVE-2026-11111"])
        assert m1["CVE-2026-11111"].epss_7d_ago == 0.10

        # モデル版変更時は epss_7d_ago を NULL にして delta_7d 誤昇格を自動無効化
        def fake_fetch_model_bump(
            d: date, targets: frozenset[str]
        ) -> tuple[str, dict[str, tuple[float, float]]]:
            _ = targets
            if d == today:
                return "v2026.12.31", {"CVE-2026-11111": (0.45, 0.92)}
            return "v2025.03.14", {"CVE-2026-11111": (0.05, 0.30)}

        s2 = sync_epss_for_repo(repo, today=today, fetch_fn=fake_fetch_model_bump)
        assert s2.delta_enabled is False
        with repo._connect() as conn:  # noqa: SLF001
            m2 = load_cve_epss_map(conn, ["CVE-2026-11111"])
        assert m2["CVE-2026-11111"].epss_7d_ago is None

    def test_epss_a2_reason_gates_old_cves_and_promotes_recent_high_or_spike(self) -> None:
        now = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
        # 古い有名 CVE (2021 年) は epss=0.97 でも 180 日超のため昇格しない
        old_rec = CveEpssRecord("CVE-2021-44228", 0.97, 0.999, 0.96, "v1", now.isoformat())
        assert epss_a2_reason(old_rec, cve_published_at=now - timedelta(days=3), now=now) is None

        # 新規 CVE (30 日以内) かつ epss >= 0.50 -> A2:epss_high
        new_high = CveEpssRecord("CVE-2026-22222", 0.62, 0.96, 0.60, "v1", now.isoformat())
        assert (
            epss_a2_reason(new_high, cve_published_at=now - timedelta(days=30), now=now)
            == "A2:epss_high"
        )

        # 急騰 (delta_7d >= 0.25) -> A2:epss_spike (epss < 0.50 でも昇格)
        spike = CveEpssRecord("CVE-2026-33333", 0.38, 0.91, 0.10, "v1", now.isoformat())
        assert (
            epss_a2_reason(spike, cve_published_at=now - timedelta(days=200), now=now)
            == "A2:epss_spike"
        )

    def test_sync_falls_back_to_yesterday_when_today_returns_403(self, tmp_path: Path) -> None:
        import httpx

        repo = RunHistoryRepository(tmp_path / "epss_fb.db")
        now = datetime(2027, 1, 1, 0, 40, tzinfo=UTC)
        rid = repo.start_run(
            RunRecord(started_at=now, pipeline="test", dry_run=False, triggered_by="manual")
        )
        repo.add_article(
            ArticleRecord(
                run_id=rid,
                article_id="a1",
                title="CVE-2026-55555",
                url="https://ex/55",
                feed_title="Feed",
                importance="high",
                category="vuln",
                status="posted",
                published_at=now,
                created_at=now,
            )
        )
        repo.add_article_entities("a1", [("cve", "CVE-2026-55555")])

        seen_dates: list[date] = []

        def fake_fetch(
            d: date, targets: frozenset[str]
        ) -> tuple[str, dict[str, tuple[float, float]]]:
            _ = targets
            seen_dates.append(d)
            if d == date(2027, 1, 1):
                req = httpx.Request("GET", "https://epss.empiricalsecurity.com/x.csv.gz")
                resp = httpx.Response(403, request=req)
                raise httpx.HTTPStatusError("403", request=req, response=resp)
            if d == date(2026, 12, 31):
                return "v2026.06.15", {"CVE-2026-55555": (0.65, 0.98)}
            return "v2026.06.15", {"CVE-2026-55555": (0.12, 0.40)}

        summary = sync_epss_for_repo(repo, today=date(2027, 1, 1), fetch_fn=fake_fetch)
        assert summary.updated == 1
        assert summary.delta_enabled is True
        assert seen_dates == [date(2027, 1, 1), date(2026, 12, 31), date(2026, 12, 24)]


class TestAssetWatchlistAndLaneIntegration:
    def test_watchlist_roundtrip_matching_and_lane_a2_promotion(self, tmp_path: Path) -> None:
        db = tmp_path / "wl.db"
        repo = RunHistoryRepository(db)
        assets = [
            WatchlistAsset(vendor="Fortinet", product="FortiGate", criticality="critical"),
            WatchlistAsset(vendor="Cisco", product="IOS", criticality="high"),
        ]
        v = save_asset_watchlist(assets, note="init", db_path=db)
        assert v == 1
        loaded = load_asset_watchlist(db_path=db)
        assert [a.label for a in loaded] == ["Fortinet/FortiGate", "Cisco/IOS"]

        # 3 文字以下の製品 "IOS" は vendor (Cisco) 共起なしでは誤爆しない
        assert match_watchlist_assets("Apple iOS 19 update released", "", assets=loaded) == ()
        assert len(match_watchlist_assets("Cisco IOS XE vulnerability", "", assets=loaded)) == 1
        # CNA/product 経由でも一致
        assert (
            len(
                match_watchlist_assets(
                    "Security advisory", "", assets=loaded, cna_products=["FortiGate"]
                )
            )
            == 1
        )

        # DB 再計算 (recompute_and_save_article_lanes) で A2:watchlist が付与される
        now = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
        rid = repo.start_run(
            RunRecord(started_at=now, pipeline="test", dry_run=False, triggered_by="manual")
        )
        repo.add_article(
            ArticleRecord(
                run_id=rid,
                article_id="wl-art",
                title="FortiGate SSL-VPN authentication bypass",
                url="https://ex/wl",
                feed_title="Vendor Advisory",
                importance="high",
                category="vuln",
                status="posted",
                published_at=now,
                created_at=now,
            )
        )
        n = recompute_and_save_article_lanes(repo, ["wl-art"])
        assert n == 1
        with repo._connect() as conn:  # noqa: SLF001
            row = conn.execute(
                "SELECT lanes_json FROM articles WHERE article_id = 'wl-art'"
            ).fetchone()
        data = json.loads(str(row["lanes_json"]))
        assert "A2" in data["lanes"]
        assert "A2:watchlist" in data["tags"]


class TestJpOfficial4AgenciesSeeds:
    def test_four_jp_official_agencies_present_in_seeds_and_reliability(self) -> None:
        feeds = yaml.safe_load(
            (REPO_ROOT / "config/sources/feeds.yaml").read_text(encoding="utf-8")
        )
        feed_urls = {f["url"] for f in feeds["feeds"]}
        assert "https://www.ipa.go.jp/security/rss/alert.rdf" in feed_urls

        scrapers = yaml.safe_load(
            (REPO_ROOT / "config/sources/scrapers.yaml").read_text(encoding="utf-8")
        )
        scraper_urls = {s["listing_url"] for s in scrapers["scrapers"]}
        assert "https://www.cyber.go.jp/" in scraper_urls
        assert "https://www.npa.go.jp/bureau/cyber/index.html" in scraper_urls
        assert "https://www.ppc.go.jp/news/careful_information/" in scraper_urls
        assert "https://www.ppc.go.jp/news/press/" in scraper_urls

        rel = yaml.safe_load(
            (REPO_ROOT / "config/sources/source_reliability.yaml").read_text(encoding="utf-8")
        )
        official_hosts = set(rel["official"]["hosts"])
        assert {"ipa.go.jp", "cyber.go.jp", "npa.go.jp", "ppc.go.jp"} <= official_hosts
