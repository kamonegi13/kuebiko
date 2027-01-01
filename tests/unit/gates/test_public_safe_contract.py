"""Step R1 関門: Tier0 公開安全契約 (`public_safe=1` + `X-Public-Safe-Applied`) の横断検証。

1 つの境界データセット (非公開 / ransomware.live / Grok / claimed_only / 未確認共被害 /
非公開子事象) に対し、公開安全対象の全 HTTP エンドポイントを一斉実行し、
- `X-Public-Safe-Applied: 1` ヘッダが付与されること
- 禁止記事・禁止組織名がレスポンス JSON のどこにも露出しないこと
- 非公開記事・非公開事象の詳細エンドポイントが 404 を返すこと
を検証する。併せて `scripts/export_mirror.py` の公開対象取得が `require_public_safe=True` を
付け忘れていないことを静的検証する。
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.storage.run_history import RunHistoryRepository

_REPO_ROOT = Path(__file__).resolve().parents[3]

_FORBIDDEN_MARKERS: tuple[str, ...] = (
    "SuppressedSecretOrg",
    "RansomLeakOrg",
    "GrokPrivateNote",
    "ClaimedOnlyOrg",
    "UnconfirmedCoVictimOrg",
    "HiddenChildEventOrg",
)


def _seed_adversarial_db(db_path: Path) -> RunHistoryRepository:
    repo = RunHistoryRepository(db_path)
    now = datetime.now(UTC)
    ts = now.isoformat()
    earlier = (now - timedelta(minutes=10)).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO runs (id, pipeline, started_at, status) VALUES (1, 'test', ?, 'done')",
            (ts,),
        )
        # 1) 公開可だが未確認の共被害組織を含む記事 (マスク必須)
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, feed_title, category, "
            "published_at, created_at, status, importance, routing_jp, victim_country_iso, "
            "lanes_json, summary, public_suppressed) "
            "VALUES (1, 'a-pub', 'https://ex.test/pub', "
            "'ConfirmedPublicOrg と UnconfirmedCoVictimOrg への攻撃', 'CISA', 'incident', "
            "?, ?, 'posted', 8, 'affected', 'JP', '[\"A1\"]', "
            "'ConfirmedPublicOrg のほか UnconfirmedCoVictimOrg にも言及', 0)",
            (ts, ts),
        )
        conn.execute(
            "INSERT INTO article_victims (article_id, row_idx, name, role, impact, confirmation, "
            "count_scope, size, resolution_source, created_at) VALUES "
            "('a-pub', 0, 'ConfirmedPublicOrg', 'victim', 'breach', 'confirmed', 'single', "
            "'unknown', 'official', ?),"
            "('a-pub', 1, 'UnconfirmedCoVictimOrg', 'victim', 'breach', 'claimed', 'single', "
            "'unknown', 'leak_site', ?)",
            (ts, ts),
        )
        # 2) public_suppressed=1
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, feed_title, category, "
            "published_at, created_at, status, importance, routing_jp, victim_country_iso, "
            "lanes_json, summary, public_suppressed) "
            "VALUES (1, 'a-sup', 'https://ex.test/sup', 'SuppressedSecretOrg 被害', 'CISA', "
            "'incident', ?, ?, 'posted', 9, 'affected', 'JP', '[\"A1\"]', "
            "'SuppressedSecretOrg 詳細', 1)",
            (ts, ts),
        )
        # 3) ransomware.live
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, feed_title, category, "
            "published_at, created_at, status, importance, routing_jp, victim_country_iso, "
            "lanes_json, summary, public_suppressed) "
            "VALUES (1, 'a-rl', 'https://ex.test/rl', 'RansomLeakOrg 掲載', 'ransomware.live', "
            "'incident', ?, ?, 'posted', 9, 'affected', 'JP', '[\"A1\"]', "
            "'RansomLeakOrg リーク', 0)",
            (ts, ts),
        )
        # 4) Grok
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, feed_title, category, "
            "published_at, created_at, status, importance, routing_jp, victim_country_iso, "
            "lanes_json, summary, public_suppressed) "
            "VALUES (1, 'a-grok', 'https://ex.test/grok', 'GrokPrivateNote まとめ', 'Grok', "
            "'incident', ?, ?, 'posted', 8, 'affected', 'JP', '[\"A1\"]', "
            "'GrokPrivateNote 要約', 0)",
            (ts, ts),
        )
        # 5) claimed_only (article_severity_axes)
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, feed_title, category, "
            "published_at, created_at, status, importance, routing_jp, victim_country_iso, "
            "lanes_json, summary, public_suppressed) "
            "VALUES (1, 'a-claimed', 'https://ex.test/claimed', 'ClaimedOnlyOrg 主張', 'CISA', "
            "'incident', ?, ?, 'posted', 8, 'affected', 'JP', '[\"A1\"]', "
            "'ClaimedOnlyOrg 主張のみ', 0)",
            (ts, ts),
        )
        conn.execute(
            "INSERT INTO article_severity_axes (article_id, scope, impact, confirmation, "
            "magnitude, exploitation, actor, target, model, created_at) "
            "VALUES ('a-claimed', 'single', 'breach', 'claimed_only', 'unknown', 'none', "
            "'unknown', 'unknown', 'test', ?)",
            (ts,),
        )
        # 事象: 公開事象 (a-pub + a-grok 混在) と非公開子事象
        conn.execute(
            "INSERT INTO event_items (id, status, importance, first_reported_at, last_reported_at, "
            "origin, current_version, public_suppressed, created_at, updated_at) VALUES "
            "('ev-pub', 'open', 8, ?, ?, 'live', 0, 0, ?, ?),"
            "('ev-hidden', 'open', 8, ?, ?, 'live', 0, 1, ?, ?)",
            (earlier, ts, earlier, ts, earlier, ts, earlier, ts),
        )
        conn.execute("UPDATE event_items SET related_to = 'ev-pub' WHERE id = 'ev-hidden'")
        conn.execute(
            "INSERT INTO event_item_members (item_id, article_id, joined_at) VALUES "
            "('ev-pub', 'a-pub', ?), ('ev-pub', 'a-grok', ?), ('ev-hidden', 'a-sup', ?)",
            (ts, ts, ts),
        )
    return repo


def _assert_clean_http_response(path: str, resp: Any) -> dict[str, Any]:
    status = getattr(resp, "status_code", None)
    headers = getattr(resp, "headers", {})
    body_text = str(getattr(resp, "text", ""))
    assert status == 200, f"{path}: HTTP {status}: {body_text[:200]}"
    assert headers.get("X-Public-Safe-Applied") == "1", (
        f"{path}: X-Public-Safe-Applied: 1 が欠落しています"
    )
    for marker in _FORBIDDEN_MARKERS:
        assert marker not in body_text, f"{path}: 非公開/未確認マーカー {marker!r} が露出しました"
    return dict(resp.json())


def test_all_public_safe_endpoints_block_and_scrub_adversarial_data(tmp_path: Path) -> None:
    """全 public_safe 対応 HTTP API が非公開除外・未確認名マスク・ヘッダ付与を満たすこと。"""
    from src.ui.api import articles_feed, dashboard_layout, eventnews, geo, public_news

    db_path = tmp_path / "adv.db"
    repo = _seed_adversarial_db(db_path)
    app = FastAPI()
    app.state.repo = repo
    app.include_router(articles_feed.articles_feed_api)
    app.include_router(eventnews.eventnews_api)
    app.include_router(dashboard_layout.dashboard_layout_api)
    app.include_router(geo.geo_api)
    app.include_router(public_news.public_news_api)
    client = TestClient(app)

    orig_country_articles = __import__(
        "src.ui.services.geo_cyber_map", fromlist=["country_articles"]
    ).country_articles

    def _patched_country_articles(*args: Any, **kwargs: Any) -> dict[str, Any]:
        kwargs["db_path"] = db_path
        return dict(orig_country_articles(*args, **kwargs))

    with (
        patch.object(eventnews, "_repo", return_value=repo),
        patch.object(public_news, "_repo", return_value=repo),
        patch(
            "src.ui.services.geo_cyber_map.country_articles", side_effect=_patched_country_articles
        ),
    ):
        # 1. GET /api/v1/articles
        d_arts = _assert_clean_http_response(
            "/api/v1/articles",
            client.get("/api/v1/articles?public_safe=1&include_summary=true&limit=50"),
        )
        assert [a["article_id"] for a in d_arts["articles"]] == ["a-pub"]

        # 2. GET /api/v1/articles/{id} (公開可=200+マスク / 非公開=404)
        _assert_clean_http_response(
            "/api/v1/articles/a-pub",
            client.get("/api/v1/articles/a-pub?public_safe=1"),
        )
        for hidden_aid in ("a-sup", "a-rl", "a-grok", "a-claimed"):
            assert client.get(f"/api/v1/articles/{hidden_aid}?public_safe=1").status_code == 404

        # 3. GET /api/v1/eventnews
        d_evs = _assert_clean_http_response(
            "/api/v1/eventnews",
            client.get("/api/v1/eventnews?public_safe=1&limit=50"),
        )
        assert [it["id"] for it in d_evs["items"]] == ["ev-pub"]

        # 4. GET /api/v1/eventnews/{id} (公開可=200+非公開member/related除外 / 非公開=404)
        d_ev = _assert_clean_http_response(
            "/api/v1/eventnews/ev-pub",
            client.get("/api/v1/eventnews/ev-pub?public_safe=1"),
        )
        assert [m["article_id"] for m in d_ev["members"]] == ["a-pub"]
        assert d_ev["related"]["children"] == []
        assert client.get("/api/v1/eventnews/ev-hidden?public_safe=1").status_code == 404

        # 5. GET /api/v1/dashboard/morning-triage
        _assert_clean_http_response(
            "/api/v1/dashboard/morning-triage",
            client.get("/api/v1/dashboard/morning-triage?public_safe=1&hours=24"),
        )

        # 6. GET /api/v1/geo/country/{iso}
        d_geo = _assert_clean_http_response(
            "/api/v1/geo/country/JP",
            client.get("/api/v1/geo/country/JP?public_safe=1&days=30&domain=cyber"),
        )
        assert [a["article_id"] for a in d_geo["articles"]] == ["a-pub"]

        # 7. GET /api/v1/public/news
        _assert_clean_http_response(
            "/api/v1/public/news",
            client.get("/api/v1/public/news?limit=50"),
        )


def test_export_mirror_requires_public_safe_for_article_event_and_geo_endpoints() -> None:
    """export_mirror.py の記事・事象・国別記事取得が require_public_safe=True を渡すこと。"""
    src = (_REPO_ROOT / "scripts" / "export_mirror.py").read_text(encoding="utf-8")
    for marker in (
        "/api/v1/articles",
        "/api/v1/eventnews",
        "/api/v1/geo/country/",
    ):
        matches = list(re.finditer(re.escape(marker), src))
        assert matches, f"export_mirror.py に {marker} の参照が見つかりません"
        for m in matches:
            line_start = src.rfind("\n", 0, m.start()) + 1
            line_text = src[line_start : src.find("\n", m.start())]
            if line_text.lstrip().startswith("#"):
                continue
            window = src[m.start() : m.start() + 450]
            if "_get(" in src[max(0, m.start() - 120) : m.start() + 450]:
                assert "require_public_safe=True" in window, (
                    f"export_mirror.py の {marker} 取得に require_public_safe=True が欠落しています"
                )
