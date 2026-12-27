"""写しの匿名公開化 (2026-10-04) に伴う関門のテスト。

書き出す対象が常時匿名公開になったことで、本文・個人メモ・レビューキュー等を
**無条件**に除くことが要件になった。ここでは:
    - 本文 (body/body_ja) の再帰的な除去 (事象ニュースの入れ子な構成記事も含む)
    - 除外エンドポイントが書き出されていないことを `_final_gate` が検出する
    - channels / runtime-flags のスタブが期待する形であること
を確認する。credential 判定自体 (_assert_no_credentials) は
test_mirror_credential_gate.py が別に持つ。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from export_mirror import (  # noqa: E402
    _CHANNELS_STUB,
    _EXCLUDED_ENDPOINTS,
    _FORBIDDEN_BODY_KEYS,
    _RUNTIME_FLAGS_STUB,
    _assert_no_forbidden_keys,
    _eventnews_filter_tags,
    _final_gate,
    _public_article_detail,
    _safe_name,
    _strip_forbidden,
    _write,
)


class TestStripForbidden:
    """本文等の再帰的な除去 (_strip_forbidden) の振る舞い。"""

    def test_removes_body_from_flat_article(self) -> None:
        # Arrange
        article = {"article_id": "a1", "title": "見出し", "body": "本文テキスト", "body_ja": "和訳"}

        # Act
        stripped = _strip_forbidden(article)

        # Assert
        assert "body" not in stripped
        assert "body_ja" not in stripped
        assert stripped["title"] == "見出し"

    def test_removes_body_from_nested_eventnews_members(self) -> None:
        # Arrange — eventnews detail は構成記事を members に入れ子で持つ
        detail = {
            "id": "ev-1",
            "members": [
                {"article_id": "a1", "title": "T1", "body": "本文1", "summary": "要約1"},
                {"article_id": "a2", "title": "T2", "body_ja": "本文2日本語", "summary": "要約2"},
            ],
        }

        # Act
        stripped = _strip_forbidden(detail)

        # Assert
        for member in stripped["members"]:
            assert "body" not in member
            assert "body_ja" not in member
        assert stripped["members"][0]["summary"] == "要約1"

    def test_removes_body_arbitrarily_deep(self) -> None:
        # Arrange — 入れ子の深さに関わらず落ちることを確認する
        deeply_nested = {"a": {"b": {"c": [{"d": {"body": "deep"}}]}}}

        # Act
        stripped = _strip_forbidden(deeply_nested)

        # Assert
        assert "body" not in stripped["a"]["b"]["c"][0]["d"]

    def test_leaves_non_forbidden_keys_untouched(self) -> None:
        # Arrange
        payload = {"title": "記事", "summary": "要約", "importance": "high"}

        # Act
        stripped = _strip_forbidden(payload)

        # Assert — 新しいオブジェクトだが内容は不変 (immutable な変換であることの確認)
        assert stripped == payload
        assert stripped is not payload


class TestAssertNoForbiddenKeys:
    """`_assert_no_forbidden_keys` は取り残しを検出して書き出しを止める。"""

    @pytest.mark.parametrize("key", list(_FORBIDDEN_BODY_KEYS))
    def test_raises_when_forbidden_key_present(self, key: str) -> None:
        with pytest.raises(SystemExit):
            _assert_no_forbidden_keys({key: "漏れた値"}, "t")

    def test_raises_when_forbidden_key_nested_in_list(self) -> None:
        with pytest.raises(SystemExit):
            _assert_no_forbidden_keys([{"ok": 1}, {"body": "漏れた本文"}], "t")

    def test_allows_payload_without_forbidden_keys(self) -> None:
        # 例外が出なければ成功
        _assert_no_forbidden_keys({"title": "T", "summary": "S"}, "t")


class TestWriteStripsBeforeGating:
    """`_write` は書き込み前に本文を落とすので、本文を含む払い出しでも失敗しない。"""

    def test_write_strips_body_and_succeeds(self, tmp_path: Path) -> None:
        # Arrange
        payload = {
            "article": {
                "article_id": "a1",
                "title": "T",
                "body": "本文",
                "body_ja": "和訳",
            },
            "entities": [],
        }

        # Act
        _write(tmp_path / "articles" / "a1.json", payload, "shard:article-detail")

        # Assert
        written = json.loads((tmp_path / "articles" / "a1.json").read_bytes())
        assert "body" not in written["article"]
        assert "body_ja" not in written["article"]
        assert written["article"]["title"] == "T"


class TestFinalGate:
    """`_final_gate` — 全ファイルを最後に見直す fail-closed な関門。"""

    def test_passes_on_clean_output_directory(self, tmp_path: Path) -> None:
        # Arrange
        _write(tmp_path / "articles.json", {"articles": [{"title": "T"}]}, "articles.json")

        # Act / Assert — 例外が出なければ成功
        _final_gate(tmp_path)

    def test_fails_when_excluded_endpoint_file_exists(self, tmp_path: Path) -> None:
        # Arrange — _write を迂回して、除外対象のファイルを直接置く
        # (本来 main() はこのファイルを書かないが、関門自体の検出力を確かめる)
        excluded_ep = _EXCLUDED_ENDPOINTS[0]
        path = tmp_path / "api" / f"{_safe_name(excluded_ep)}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'{"leaked": true}')

        # Act / Assert
        with pytest.raises(SystemExit):
            _final_gate(tmp_path)

    def test_fails_when_body_key_slips_through(self, tmp_path: Path) -> None:
        # Arrange — _write を迂回して本文つきファイルを直接置く (取り残しの模擬)
        path = tmp_path / "articles" / "leaked.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(json.dumps({"body": "漏れた本文"}).encode())

        # Act / Assert
        with pytest.raises(SystemExit):
            _final_gate(tmp_path)

    def test_fails_when_credential_shaped_value_slips_through(self, tmp_path: Path) -> None:
        # Arrange
        path = tmp_path / "api" / "leaked.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(json.dumps({"note": "sk-ant-api03-AbCdEfGhIjKlMnOp"}).encode())

        # Act / Assert
        with pytest.raises(SystemExit):
            _final_gate(tmp_path)


class TestExcludedEndpointsNeverWritten:
    """個人メモ・購読ソース・Grok・レビューキューは SCREEN_ENDPOINTS に無いこと。"""

    def test_excluded_endpoints_not_in_screen_or_reference_list(self) -> None:
        # Arrange
        from export_mirror import REFERENCE_ENDPOINTS, SCREEN_ENDPOINTS

        # Act
        all_endpoints = set(SCREEN_ENDPOINTS) | set(REFERENCE_ENDPOINTS)

        # Assert
        for excluded in _EXCLUDED_ENDPOINTS:
            assert excluded not in all_endpoints


class TestStubs:
    """channels / runtime-flags は稼働中の値を取らず、同形の空スタブで書く。"""

    def test_runtime_flags_stub_is_all_anonymous(self) -> None:
        assert _RUNTIME_FLAGS_STUB == {
            "static": True,
            "read_only": True,
            "authenticated": False,
            "auth_available": False,
            "remote_write": False,
            "public_site_origin": "",
        }

    def test_channels_stub_has_expected_shape_and_no_webhook_data(self) -> None:
        # Arrange / Act
        stub: dict[str, Any] = _CHANNELS_STUB

        # Assert — ChannelsResponse (frontend/src/api/channels.ts) と同形のキーを持つが、
        # webhook_env_key のような運用情報は一切含まれない
        assert set(stub.keys()) == {
            "channels",
            "builtin_ids",
            "rule_refs",
            "webhook_set",
            "webhook_masked",
        }
        assert stub["channels"] == []
        _assert_no_forbidden_keys(stub, "channels-stub")


class TestFrontendQueryStringParity:
    """SCREEN_ENDPOINTS の query 文字列は frontend が実際に送る形と**一字一句**一致して
    いなければならない。mirrorFetch (frontend/src/api/mirrorFetch.ts) は path+search の
    SHA-256 ハッシュでファイルを引くため、1 文字ずれただけで 501 になる
    (2026-10-04 に news_feed widget と SIR Spotlight 一覧がこの不一致で壊れていた)。
    """

    def test_news_feed_widget_default_query_is_served_from_articles_json(self) -> None:
        # SF-34: /api/v1/articles?... は SCREEN_ENDPOINTS に置かず、絞り込み済みの
        # articles.json から mirrorFetch (fallbackArticles) が組み立てる。
        from export_mirror import SCREEN_ENDPOINTS

        assert "/api/v1/articles?status=posted&limit=5&include_summary=1" not in SCREEN_ENDPOINTS

    def test_spotlight_list_default_query_is_exported(self) -> None:
        # Arrange — frontend/src/api/spotlight.ts の spotlightApi.list() 既定は
        # period_type=rolling7 を明示的にクエリへ付けるため、bare "/api/v1/spotlight"
        # では一致しない。
        from export_mirror import SCREEN_ENDPOINTS

        # Act / Assert
        assert "/api/v1/spotlight?period_type=rolling7" in SCREEN_ENDPOINTS
        assert "/api/v1/spotlight" not in SCREEN_ENDPOINTS


class TestEventNewsFilterTagsExtraction:
    """`_eventnews_filter_tags` — 事象一覧の絞り込みに要る値を詳細から複製する。

    frontend の写しは 1 事象ごとに表示順の分だけを取るので、一覧 (eventnews.json)
    自体が絞り込み済みでないと low importance の事象が high/medium に混ざって出る
    (2026-10-04 発見)。この関数は詳細 API のレスポンス形から値を拾うだけで、
    新しい API を増やさない。
    """

    def test_extracts_category_channel_intent_from_judgement_facets(self) -> None:
        # Arrange — src/ui/api/eventnews.py:_metadata_payload の judgement 形
        detail = {
            "metadata": {
                "judgement": {
                    "category": {"values": [{"value": "vulnerability", "articles": 2}]},
                    "channel": {"values": [{"value": "alert", "articles": 1}]},
                    "intent": {"values": [{"value": "espionage", "articles": 1}]},
                },
                "entities": [],
            },
            "members": [],
        }

        # Act
        tags = _eventnews_filter_tags(detail)

        # Assert
        assert tags["categories"] == ["vulnerability"]
        assert tags["channels"] == ["alert"]
        assert tags["intents"] == ["espionage"]

    def test_extracts_entities_by_type(self) -> None:
        # Arrange — _metadata_payload の entities 形 (type ごとの values)
        detail = {
            "metadata": {
                "judgement": {},
                "entities": [
                    {"type": "actor", "values": [{"value": "apt29", "articles": 1}]},
                    {"type": "cve", "values": [{"value": "CVE-2026-1", "articles": 1}]},
                    {"type": "pir", "values": [{"value": "pir_jp_targeted", "articles": 1}]},
                ],
            },
            "members": [],
        }

        # Act
        tags = _eventnews_filter_tags(detail)

        # Assert
        assert tags["entities"]["actor"] == ["apt29"]
        assert tags["entities"]["cve"] == ["CVE-2026-1"]
        assert tags["entities"]["pir"] == ["pir_jp_targeted"]

    def test_flattens_cve_affected_vendors_and_products(self) -> None:
        # Arrange — cve entity group は affected: {cve: {vendors, products}} を持つ
        detail = {
            "metadata": {
                "judgement": {},
                "entities": [
                    {
                        "type": "cve",
                        "values": [{"value": "CVE-2026-1", "articles": 1}],
                        "affected": {
                            "CVE-2026-1": {"vendors": ["Fortinet"], "products": ["FortiOS"]}
                        },
                    }
                ],
            },
            "members": [],
        }

        # Act
        tags = _eventnews_filter_tags(detail)

        # Assert
        assert sorted(tags["vendors"]) == ["FortiOS", "Fortinet"]

    def test_collects_unique_member_feed_titles(self) -> None:
        # Arrange
        detail = {
            "metadata": {"judgement": {}, "entities": []},
            "members": [
                {"feed_title": "JPCERT/CC"},
                {"feed_title": "ITmedia"},
                {"feed_title": "JPCERT/CC"},
                {"feed_title": ""},
            ],
        }

        # Act
        tags = _eventnews_filter_tags(detail)

        # Assert
        assert tags["feeds"] == ["ITmedia", "JPCERT/CC"]

    def test_empty_metadata_yields_empty_tags_not_an_error(self) -> None:
        # Arrange — 構成記事から何も抽出できない事象 (単独報で entity 未抽出 等)
        detail = {"metadata": {"judgement": {}, "entities": []}, "members": []}

        # Act
        tags = _eventnews_filter_tags(detail)

        # Assert
        assert tags == {
            "categories": [],
            "channels": [],
            "intents": [],
            "feeds": [],
            "entities": {},
            "vendors": [],
        }

    def test_does_not_mutate_input_detail(self) -> None:
        # Arrange — immutable であること (呼び手の detail を書き換えない)
        detail = {
            "metadata": {
                "judgement": {"category": {"values": [{"value": "breach", "articles": 1}]}},
                "entities": [],
            },
            "members": [{"feed_title": "ITmedia"}],
        }
        import copy

        original = copy.deepcopy(detail)

        # Act
        _eventnews_filter_tags(detail)

        # Assert
        assert detail == original


class TestSafeNameMatchesFrontendHashInputs:
    """_safe_name の入力文字列が frontend の fileName() へ渡る path+search と
    同じ組み立てになっていることを、SIR 詳細画面の実パターンで確認する。"""

    def test_pir_detail_and_kpi_paths_hash_deterministically(self) -> None:
        # Arrange — PirDetailPage (frontend/src/pages/PirDetailPage.tsx) が叩く
        # pirApi.get(id) / pirApi.kpi(id) のパス。
        pir_id = "pir_china_apt"

        # Act
        detail_hash = _safe_name(f"/api/v1/pir/{pir_id}")
        kpi_hash = _safe_name(f"/api/v1/pir/{pir_id}/kpi")

        # Assert — 32 文字 hex、かつ互いに異なる (別エンドポイントが同じファイルに
        # 衝突しない)
        assert len(detail_hash) == 32
        assert len(kpi_hash) == 32
        assert detail_hash != kpi_hash

    def test_spotlight_detail_path_includes_default_period_type(self) -> None:
        # Arrange — spotlightApi.get(id) の既定呼び出し (frontend/src/api/spotlight.ts)
        # は period_type=rolling7 を常に送る。
        pir_id = "pir_china_apt"

        # Act
        with_period = _safe_name(f"/api/v1/spotlight/{pir_id}?period_type=rolling7")
        bare = _safe_name(f"/api/v1/spotlight/{pir_id}")

        # Assert — クエリの有無でハッシュが変わる (= bare を書いても詳細画面には
        # 届かない) ことを明示する
        assert with_period != bare


class TestPublicChannels:
    def test_keeps_only_label_fields_and_drops_webhook_info(self) -> None:
        # Arrange
        from scripts.export_mirror import _public_channels

        payload = {
            "channels": [
                {
                    "id": "japan_watch",
                    "label": "日本関連",
                    "webhook_env_key": "X",
                    "enabled": True,
                    "order": 2,
                }
            ],
            "builtin_ids": ["alert"],
            "webhook_set": {"japan_watch": True},
            "webhook_masked": {"japan_watch": "http***"},
            "rule_refs": {"japan_watch": ["r1"]},
        }

        # Act
        out = _public_channels(payload)

        # Assert
        assert out["channels"] == [
            {"id": "japan_watch", "label": "日本関連", "enabled": True, "order": 2}
        ]
        assert out["webhook_set"] == {} and out["webhook_masked"] == {} and out["rule_refs"] == {}
        assert out["builtin_ids"] == ["alert"]


class TestEventsCoverage:
    """事象が上限で切れたことを meta に残す (11-28 監査 P1-1)。"""

    def test_truncated_reports_oldest_reported_at(self) -> None:
        from export_mirror import events_coverage

        events = [
            {"id": "a", "last_reported_at": "2026-11-27T01:00:00+00:00"},
            {"id": "b", "last_reported_at": "2026-11-12T01:00:00+00:00"},
            {"id": "c"},
        ]

        cov = events_coverage(events, truncated=True)

        assert cov == {
            "events_truncated": True,
            "events_oldest_reported_at": "2026-11-12T01:00:00+00:00",
        }

    def test_empty_has_no_oldest(self) -> None:
        from export_mirror import events_coverage

        assert events_coverage([], truncated=False) == {
            "events_truncated": False,
            "events_oldest_reported_at": None,
        }


def test_article_detail_drops_note_and_discord_ids() -> None:
    """SF-01/SF-02: 匿名の記事詳細から個人メモ note と Discord 投稿先 id 2 欄を落とす。"""
    raw = {
        "article": {
            "article_id": "a1",
            "title": "見出し",
            "discord_message_id": "1234567890",
            "discord_channel_id": "9876543210",
        },
        "entities": [],
        "note": {"article_id": "a1", "note": "個人のメモ", "bookmarked": True},
    }

    out = _public_article_detail(raw)

    assert "note" not in out
    assert "discord_message_id" not in out["article"]
    assert "discord_channel_id" not in out["article"]
    assert out["article"]["article_id"] == "a1"
    # 入力 dict は変更しない (immutable)
    assert "note" in raw
    assert "discord_message_id" in raw["article"]


def test_every_listed_article_has_a_detail_and_is_not_analysis_only() -> None:
    """SF-34: SCREEN_ENDPOINTS drops /api/v1/articles?... and members carry has_detail."""
    import export_mirror as em

    assert not any(ep.startswith("/api/v1/articles") for ep in em.SCREEN_ENDPOINTS)
    assert not hasattr(em, "_ARTICLE_CATEGORIES")
    assert not hasattr(em, "_ARTICLE_SEVERITY_QUERIES")

    detail = {
        "id": "ev-1",
        "members": [
            {"article_id": "a-in-window", "title": "In"},
            {"article_id": "a-old-or-analysis", "title": "Out"},
        ],
    }
    annotated = em._annotate_event_member_details(detail, {"a-in-window"})
    assert [m["has_detail"] for m in annotated["members"]] == [True, False]
    # 入力 dict は変更しない
    assert "has_detail" not in detail["members"][0]


def test_endpoints_load_from_shared_definition() -> None:
    """SF-13: SCREEN_ENDPOINTS / REFERENCE_ENDPOINTS は staticEndpoints.json から展開される。"""
    import export_mirror as em

    screen, ref = em._load_endpoints()
    assert screen == em.SCREEN_ENDPOINTS
    assert ref == em.REFERENCE_ENDPOINTS
    assert (
        "/api/v1/geo/cyber-map?days=30&threat_class=all&source_status=all"
        "&min_importance=all&pmesii=all&time_basis=report"
    ) in screen
    assert not any(ep.startswith("/api/v1/articles") for ep in screen)
    assert "/api/v1/vocabularies" in ref


def test_eventnews_search_text_uses_published_fields_only() -> None:
    """SF-30: 検索用テキストは公開済みの欄と構成記事の題・要約のみを含み本文は含めない。"""
    import export_mirror as em

    event = {"id": "ev-1", "headline": "見出し", "preview": "要点"}
    detail = {
        "news": {
            "headline": "統合見出し",
            "bluf": "重要結論",
            "facts": [{"text": "事実テキスト"}],
        },
        "members": [
            {
                "article_id": "a1",
                "title": "Fortinet 構成記事タイトル",
                "summary": "構成記事要約",
                "body": "秘密の本文テキスト",
                "body_ja": "秘密の和訳本文",
            }
        ],
        "metadata": {
            "entities": [{"type": "cve", "values": [{"value": "CVE-2025-9999"}]}],
            "subject_actors": [{"id": "apt29", "label": "APT29"}],
        },
    }
    text = em._eventnews_search_text(event, detail)
    assert "Fortinet 構成記事タイトル" in text
    assert "構成記事要約" in text
    assert "CVE-2025-9999" in text
    assert "APT29" in text
    assert "秘密の本文テキスト" not in text
    assert "秘密の和訳本文" not in text
    assert em.SHARD_COUNTS["eventnews-search"] == 64
    gated = em._gate(text, "eventnews-search/ev-1", "shard:eventnews-search")
    assert gated == text


def test_filter_feed_and_actor_options_keeps_only_present_values() -> None:
    """SF-07: feed-options と actor-options は写しの記事・事象に存在する値だけを残す。"""
    import export_mirror as em

    feeds_raw = {
        "feeds": [
            {"title": "FeedA", "count": 10},
            {"title": "FeedB", "count": 5},
            {"title": "UnusedFeed", "count": 1},
        ],
        "window_days": 90,
    }
    actors_raw = {
        "actors": [
            {"id": "apt29", "name": "APT29"},
            {"id": "lazarus", "name": "Lazarus"},
            {"id": "unused_actor", "name": "Unused"},
        ]
    }
    articles = [{"article_id": "a1", "feed_title": "FeedA"}]
    enriched = [
        {
            "id": "e1",
            "feeds": ["FeedB"],
            "entities": {"actor": ["apt29"]},
        }
    ]
    event_details = {
        "e1": {"metadata": {"subject_actors": [{"id": "lazarus", "label": "Lazarus"}]}}
    }

    out_feeds = em._filter_feed_options(feeds_raw, articles, enriched)
    assert [f["title"] for f in out_feeds["feeds"]] == ["FeedA", "FeedB"]

    out_actors = em._filter_actor_options(actors_raw, enriched, event_details)
    assert [a["id"] for a in out_actors["actors"]] == ["apt29", "lazarus"]
