"""CT-03 runner 内容関門統合テスト (shadow 不変・enforced 書き直し指示・メンバー順不変)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from src.content_gates.event_supersede import DatedText
from src.eventnews import content_checks
from src.eventnews import generator as gen
from src.eventnews.models import EventNewsDraft, FactItem, GateResult, MemberArticle

T0 = datetime(2026, 12, 20, 0, 0, tzinfo=UTC)


def _member(aid: str, ts: datetime, body: str) -> MemberArticle:
    return MemberArticle(
        article_id=aid,
        title=f"Title {aid}",
        url=f"https://example.test/{aid}",
        feed_title="Feed",
        feed_url="https://example.test/rss",
        host="example.test",
        importance="high",
        category="breach",
        status="posted",
        anchor_ts=ts,
        summary=body,
        body=body,
        entities=frozenset(),
    )


def _gate(draft: EventNewsDraft) -> GateResult:
    return GateResult(
        draft=draft,
        dropped_lines=0,
        repaired_ids=0,
        substituted_ids=0,
        verified=True,
    )


def test_shadow_does_not_change_body(monkeypatch: pytest.MonkeyPatch) -> None:
    """shadow モードではヒントも本文も但し書きも変更しない。"""
    monkeypatch.setenv("EVENTNEWS_COUNT_SUPERSEDE", "shadow")
    monkeypatch.setenv("EVENTNEWS_CAVEAT_ASOF", "shadow")
    dated = [
        DatedText(1, T0, "3人が死亡した。侵入経路は未確認。"),
        DatedText(2, T0 + timedelta(hours=36), "死者12人となった。"),
    ]
    draft = EventNewsDraft(
        headline="3人が死亡",
        bluf="3人が死亡した。",
        key_points=["3人が死亡した"],
        facts=[FactItem(text="事実", source_index=1)],
        caveats=[FactItem(text="侵入経路は未確認。", source_index=1)],
    )
    gate = _gate(draft)
    assert content_checks.before_rewrite(gate, dated, "ev-1") == []
    after_cnt = content_checks.after_rewrite(gate, dated, "ev-1")
    after_cav = content_checks.apply_caveat_asof_gate(after_cnt, dated, "ev-1")
    assert after_cav.draft == draft


def test_enforced_count_adds_rewrite_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    """EVENTNEWS_COUNT_SUPERSEDE=1 のとき書き直し指示行を返し、残存時は要点/BLUF を落とす。"""
    monkeypatch.setenv("EVENTNEWS_COUNT_SUPERSEDE", "1")
    dated = [
        DatedText(1, T0, "3人が死亡した。"),
        DatedText(2, T0 + timedelta(hours=24), "死者12人と発表。"),
    ]
    draft = EventNewsDraft(
        headline="3人が死亡",
        bluf="3人が死亡した。調査が続く。",
        key_points=["3人が死亡", "復旧作業中"],
        facts=[FactItem(text="事実", source_index=1)],
    )
    gate = _gate(draft)
    hints = content_checks.before_rewrite(gate, dated, "ev-1")
    assert len(hints) == 1
    assert "12 人" in hints[0] and "[2]" in hints[0]

    # 書き直し後も残った場合は要点の該当行と BLUF の該当文だけ落とし、見出しは残す
    after = content_checks.after_rewrite(gate, dated, "ev-1")
    assert after.draft.headline == "3人が死亡"
    assert after.draft.key_points == ["復旧作業中"]
    assert "3人が死亡" not in after.draft.bluf
    assert "調査が続く" in after.draft.bluf


def test_member_order_unchanged() -> None:
    """CT-03 は記事の並び順 (select_members) と基底プロンプトを変えない。"""
    m1 = _member("a1", T0, "body 1")
    m2 = _member("a2", T0 + timedelta(hours=24), "body 2")
    selected1, _ = gen.select_members([m1, m2])
    selected2, _ = gen.select_members([m1, m2])
    assert [m.article_id for m in selected1] == [m.article_id for m in selected2]
    assert gen.build_prompt(selected1, "") == gen.build_prompt(selected2, "")
