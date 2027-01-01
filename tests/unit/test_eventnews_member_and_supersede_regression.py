"""EventNews 同一事象の多角度記事保持・暫定値更新の合成回帰テスト (Commit 3b / A7・A9-1)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from src.content_gates.event_supersede import DatedText, count_supersede_hits
from src.eventnews import content_checks
from src.eventnews.coverage_select import select_for_runner
from src.eventnews.models import EventNewsDraft, FactItem, GateResult, MemberArticle

T0 = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)


def _member(aid: str, title: str, body: str, offset_h: int) -> MemberArticle:
    return MemberArticle(
        article_id=aid,
        title=title,
        url=f"https://example.test/{aid}",
        feed_title=f"Feed-{aid}",
        feed_url=f"https://example.test/{aid}/rss",
        host="example.test",
        importance="high",
        category="breach",
        status="posted",
        anchor_ts=T0 + timedelta(hours=offset_h),
        summary=body,
        body=body,
        entities=frozenset({("cve", "CVE-2099-1234")}),
    )


def test_same_event_multi_angle_members_all_retained() -> None:
    """初報・技術解説・公的注意喚起の 3 記事が孤立除外されず全件保持される (A7 撤去後契約)。"""
    members = (
        _member(
            "a1",
            "初報: 合成機器で脆弱性悪用",
            "合成機器のゼロデイ脆弱性 CVE-2099-1234 の悪用を観測。" * 3,
            0,
        ),
        _member(
            "a2",
            "技術解析: CVE-2099-1234 の攻撃手法",
            "ベンダー解析により横展開ペイロードと通信先を特定。" * 3,
            6,
        ),
        _member(
            "a3",
            "公的注意喚起: パッチ適用を推奨",
            "公的機関が CVE-2099-1234 の緊急パッチ適用を呼びかけ。" * 3,
            12,
        ),
    )
    selected, omitted, _ = select_for_runner(None, None, list(members))
    assert {m.article_id for m in selected} == {"a1", "a2", "a3"}
    assert omitted == 0


def test_supersede_detects_count_update_without_caveat_rewriting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """暫定人数更新は EVENTNEWS_COUNT_SUPERSEDE が検知し、但し書きの後付け書換えは行わない。"""
    monkeypatch.setenv("EVENTNEWS_COUNT_SUPERSEDE", "1")
    dated = [
        DatedText(1, T0, "初報では負傷者10人、侵入経路は未確認。"),
        DatedText(2, T0 + timedelta(hours=30), "続報で負傷者50人と発表された。"),
    ]
    caveat_orig = "侵入経路は未確認である。"
    draft = EventNewsDraft(
        headline="攻撃で負傷者10人",
        bluf="負傷者10人と報じられた。調査継続中。",
        key_points=["負傷者10人", "復旧作業継続"],
        facts=[FactItem(text="事案発生", source_index=1)],
        caveats=[FactItem(text=caveat_orig, source_index=1)],
    )
    assert len(count_supersede_hits(draft, dated)) >= 1
    gate = GateResult(
        draft=draft, dropped_lines=0, repaired_ids=0, substituted_ids=0, verified=True
    )
    after = content_checks.after_rewrite(gate, dated, "ev-reg-2")
    # 但し書き文字列は後付け前置きで改変されない (A9-1 撤去後契約)
    assert after.draft.caveats[0].text == caveat_orig
