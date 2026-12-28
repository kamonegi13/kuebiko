"""src.ui.services.synthesis_by_nation の単体テスト (脅威状況 段 2)。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from src.storage.records import ArticleRecord
from src.ui.services.synthesis_by_nation import (
    _empty_buckets,
    _Maps,
    _place_events,
    build_synthesis_by_nation,
    structure_synthesis_by_nation,
)

_T0 = datetime(2026, 12, 12, tzinfo=UTC)
_T1 = datetime(2026, 12, 19, tzinfo=UTC)


@dataclass(frozen=True)
class _FakeSynthesis:
    headline: str
    chain_section: str
    spillover_section: str
    period_start: datetime
    period_end: datetime
    generated_at: datetime
    article_count: int
    llm_model: str
    axes_evidence: str
    tradecraft: str


class _FakeRepo:
    def __init__(
        self,
        latest: _FakeSynthesis | None = None,
        entities: dict[str, set[str]] | None = None,
        articles: dict[str, ArticleRecord] | None = None,
    ) -> None:
        self._latest = latest
        self._entities = entities or {}
        self._articles = articles or {}

    def get_latest_synthesis(self, *, period_type: str = "weekly") -> _FakeSynthesis | None:
        return self._latest

    def get_articles_by_ids(
        self, article_ids: list[str], *, prefer_delivered: bool = False
    ) -> dict[str, ArticleRecord]:
        return {aid: self._articles[aid] for aid in article_ids if aid in self._articles}

    def entity_keys_for_articles(
        self, article_ids: list[str], *, types: tuple[str, ...] | None = None
    ) -> dict[str, set[str]]:
        return {aid: self._entities.get(aid, set()) for aid in article_ids if aid in self._entities}


class _FakeRow:
    def __init__(self, anchors: tuple[str, ...]) -> None:
        self.anchors = anchors


class _FakeRev:
    def __init__(self, rev: int, hyp: str, conf: str) -> None:
        self.rev = rev
        self.leading_hypothesis = hyp
        self.confidence = conf
        self.created_at = "2026-12-19T00:00:00+00:00"


class _FakeStore:
    def __init__(
        self, rows: dict[str, _FakeRow] | None = None, revs: dict[str, _FakeRev] | None = None
    ) -> None:
        self._rows = rows or {}
        self._revs = revs or {}

    def get_situation(self, sid: str) -> _FakeRow | None:
        return self._rows.get(sid)

    def latest_revision(self, sid: str) -> _FakeRev | None:
        return self._revs.get(sid)


_MAPS = _Maps(
    actor_nation={"volt typhoon": "cn", "sandworm": "ru"},
    aliases={
        "cn": ("中国", "China"),
        "kp": ("北朝鮮", "DPRK"),
        "ru": ("ロシア", "Russia"),
        "ir": ("イラン", "Iran"),
    },
)


def test_returns_empty_buckets_when_no_synthesis() -> None:
    out = build_synthesis_by_nation(_FakeRepo(latest=None), period_type="weekly", store=None)
    assert out["has_data"] is False
    assert set(out["nations"]) == {"cn", "kp", "ru", "ir", "cross"}
    assert all(out["nations"][k]["judgments"] == [] for k in out["nations"])


def test_classifies_judgments_by_anchor_seed_evidence_and_cross() -> None:
    tradecraft = {
        "grounded_estimate": {
            "judgments": [
                {
                    "id": "s-custom-1",
                    "claim": "Anchor 経由の中国判定",
                    "domain": "cyber_incident",
                    "leading_hypothesis": "h1",
                    "confidence": "high",
                    "confidence_basis": "basis",
                    "evidence": [{"article_id": "a1"}],
                    "indicators": ["ind1"],
                    "missing_evidence": ["miss1"],
                },
                {
                    "id": "s-standing-prepos-ir",
                    "claim": "Standing seed のイラン判定",
                    "domain": "cyber_incident",
                    "leading_hypothesis": "h_old",
                    "confidence": "low",
                    "evidence": [],
                },
                {
                    "id": "s-custom-2",
                    "claim": "Evidence 経由の露判定",
                    "domain": "cyber_incident",
                    "leading_hypothesis": "h2",
                    "confidence": "moderate",
                    "evidence": [{"article_id": "a2"}],
                },
                {
                    "id": "s-custom-3",
                    "claim": "横断の判定",
                    "domain": "cyber_incident",
                    "leading_hypothesis": "h3",
                    "confidence": "low",
                    "evidence": [],
                },
            ]
        }
    }
    latest = _FakeSynthesis(
        headline="見出し",
        chain_section="連鎖",
        spillover_section="波及",
        period_start=_T0,
        period_end=_T1,
        generated_at=_T1,
        article_count=12,
        llm_model="m1",
        axes_evidence=json.dumps({}),
        tradecraft=json.dumps(tradecraft),
    )
    repo = _FakeRepo(latest=latest, entities={"a2": {"actor:Sandworm"}})
    store = _FakeStore(
        rows={"s-custom-1": _FakeRow(("nation:CN",))},
        revs={"s-standing-prepos-ir": _FakeRev(3, "h_new", "moderate")},
    )

    out = structure_synthesis_by_nation(
        latest, period_type="weekly", repo=repo, store=store, maps=_MAPS
    )

    assert [j["id"] for j in out["nations"]["cn"]["judgments"]] == ["s-custom-1"]
    assert out["nations"]["cn"]["judgments"][0]["matched_via"] == "anchor"
    ir_j = out["nations"]["ir"]["judgments"][0]
    assert ir_j["matched_via"] == "anchor"
    assert ir_j["ledger_now"]["differs"] is True
    assert out["nations"]["ru"]["judgments"][0]["matched_via"] == "evidence"
    assert [j["id"] for j in out["nations"]["cross"]["judgments"]] == ["s-custom-3"]


def test_classifies_events_by_entities_with_text_fallback_and_dedup() -> None:
    axes: dict[str, list[dict[str, Any]]] = {
        "weight": [
            {"label": "通信侵害", "summary": "詳細", "article_ids": ["a1"]},
            {"label": "通信侵害", "summary": "詳細", "article_ids": ["a1"]},
            {"label": "北朝鮮系の金融窃取", "summary": "暗号資産", "article_ids": []},
            {"label": "一般的な脆弱性", "summary": "修正版公開", "article_ids": []},
        ]
    }
    buckets = _empty_buckets()
    _place_events(
        buckets,
        axes,
        entity_map={"a1": {"involved_country:CN"}},
        maps=_MAPS,
    )

    assert len(buckets["cn"]["events"]) == 1
    assert buckets["cn"]["events"][0]["matched_via"] == "evidence"
    assert buckets["kp"]["events"][0]["matched_via"] == "text"
    assert buckets["cross"]["events"][0]["label"] == "一般的な脆弱性"


def test_events_come_from_estimate_when_axes_evidence_is_empty_object() -> None:
    """DA-01: status_synthesis.axes_evidence が '{}' でも判定根拠記事から events を導出する。"""
    tradecraft = {
        "grounded_estimate": {
            "judgments": [
                {
                    "id": "s-1",
                    "claim": "中国系アクターによる通信網標的の活動",
                    "evidence": [{"article_id": "a1"}],
                }
            ]
        }
    }
    latest = _FakeSynthesis(
        headline="h",
        chain_section="c",
        spillover_section="s",
        period_start=_T0,
        period_end=_T1,
        generated_at=_T1,
        article_count=5,
        llm_model="m",
        axes_evidence="{}",
        tradecraft=json.dumps(tradecraft),
    )
    art = ArticleRecord(
        run_id=1,
        article_id="a1",
        title="通信事業者への侵入報告",
        url="https://example.test/a1",
        status="posted",
        pmesii_i_cyber=True,
        created_at=_T1,
    )
    repo = _FakeRepo(
        latest=latest,
        entities={"a1": {"actor:Volt Typhoon"}},
        articles={"a1": art},
    )
    out = structure_synthesis_by_nation(
        latest, period_type="weekly", repo=repo, store=None, maps=_MAPS
    )
    cn_events = out["nations"]["cn"]["events"]
    assert len(cn_events) == 1
    assert cn_events[0]["axis"] == "I-cyber"
    assert cn_events[0]["label"] == "通信事業者への侵入報告"
    assert cn_events[0]["summary"] == "中国系アクターによる通信網標的の活動"
    assert cn_events[0]["article_ids"] == ["a1"]


def test_evidence_classification_prefers_actor_and_drops_stray_multi_mentions() -> None:
    tradecraft = {
        "grounded_estimate": {
            "judgments": [
                {
                    "id": "s-spread",
                    "claim": "4カ国に散らばった言及",
                    "evidence": [
                        {"article_id": "a1"},
                        {"article_id": "a2"},
                        {"article_id": "a3"},
                        {"article_id": "a4"},
                    ],
                },
                {
                    "id": "s-actor-win",
                    "claim": "APT41 帰属が主、他国言及は従",
                    "evidence": [
                        {"article_id": "b1"},
                        {"article_id": "b2"},
                    ],
                },
                {
                    "id": "s-two-way",
                    "claim": "露イランの2カ国事案",
                    "evidence": [
                        {"article_id": "c1"},
                        {"article_id": "c2"},
                    ],
                },
            ]
        }
    }
    latest = _FakeSynthesis(
        headline="h",
        chain_section="c",
        spillover_section="s",
        period_start=_T0,
        period_end=_T1,
        generated_at=_T1,
        article_count=8,
        llm_model="m",
        axes_evidence=json.dumps({}),
        tradecraft=json.dumps(tradecraft),
    )
    repo = _FakeRepo(
        latest=latest,
        entities={
            "a1": {"involved_country:CN"},
            "a2": {"involved_country:KP"},
            "a3": {"involved_country:RU"},
            "a4": {"involved_country:IR"},
            "b1": {"actor:Volt Typhoon", "involved_country:KP"},
            "b2": {"involved_country:KP"},
            "c1": {"involved_country:RU"},
            "c2": {"involved_country:IR"},
        },
    )

    out = structure_synthesis_by_nation(
        latest, period_type="weekly", repo=repo, store=None, maps=_MAPS
    )

    # 4カ国 25% ずつ均等 → cross へ
    assert [j["id"] for j in out["nations"]["cross"]["judgments"]] == ["s-spread"]
    # actor 帰属 (CN) が country 言及 (KP) より優先
    assert [j["id"] for j in out["nations"]["cn"]["judgments"]] == ["s-actor-win"]
    assert out["nations"]["kp"]["judgments"] == []
    # 50/50 の 2 カ国共起は両国に残る
    assert [j["id"] for j in out["nations"]["ru"]["judgments"]] == ["s-two-way"]
    assert [j["id"] for j in out["nations"]["ir"]["judgments"]] == ["s-two-way"]
    assert "overall" not in out["latest"]


def test_forwards_overall_assessment_when_present() -> None:
    ov = {"version": 1, "confidence": "low", "total": 19, "japan": 5}
    latest = _FakeSynthesis(
        headline="h",
        chain_section="",
        spillover_section="",
        period_start=_T0,
        period_end=_T1,
        generated_at=_T1,
        article_count=19,
        llm_model="m",
        axes_evidence="{}",
        tradecraft=json.dumps({"overall_assessment": ov}),
    )
    out = structure_synthesis_by_nation(
        latest, period_type="daily", repo=_FakeRepo(latest=latest), store=None, maps=_MAPS
    )
    assert out["latest"]["overall"] == ov
