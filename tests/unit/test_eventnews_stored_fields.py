"""DA-06: 事象ニュースの保存時拡張欄 (date / date_role / kind / source_b) の単体テスト。"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from src.eventnews.identifier_gate import verify_draft
from src.eventnews.models import EventNewsDraft, MemberArticle, StoredFactItem
from src.eventnews.v8_rows import DiscrepancyV8, EventNewsDraftV8, FactRowV8, to_plain_draft


def _member(aid: str, title: str) -> MemberArticle:
    now = datetime(2026, 12, 27, tzinfo=UTC)
    return MemberArticle(
        article_id=aid,
        title=title,
        url=f"https://example.test/{aid}",
        feed_title="Feed",
        feed_url="https://example.test/feed",
        host="example.test",
        importance="high",
        category="incident",
        status="posted",
        anchor_ts=now,
        summary="2026-12-20 に侵入が確認された。",
        body="2026-12-20 に侵入が確認された。",
        entities=frozenset(),
    )


def test_to_plain_keeps_date_kind_source_b() -> None:
    fact = FactRowV8(
        text="2026-12-20 に侵入が確認された。",
        source_index=1,
        paragraph=2,
        section="what",
        anchor="2026-12-20 に侵入が確認された",
        subject="被害企業",
        date="2026-12-20",
        date_role="event",
    )
    conflict = DiscrepancyV8(
        text="被害件数は [1] が 100 件、[2] が 200 件とする。",
        kind="conflict",
        source_a=1,
        anchor_a="100 件",
        source_b=2,
        anchor_b="200 件",
        subject="被害件数",
        paragraph=1,
        section="what",
    )
    absence = DiscrepancyV8(
        text="初期侵入経路はいずれの記事も特定していない。",
        kind="absence",
        source_a=0,
        anchor_a="初期侵入経路は不明",
        source_b=0,
        anchor_b="",
        subject="初期侵入経路",
        paragraph=1,
        section="what",
    )

    pf = fact.to_plain()
    assert isinstance(pf, StoredFactItem)
    assert pf.date == "2026-12-20"
    assert pf.date_role == "event"
    assert pf.paragraph == 2
    assert pf.section == "what"

    pc = conflict.to_plain()
    assert isinstance(pc, StoredFactItem)
    assert pc.source_index == 1
    assert pc.kind == "conflict"
    assert pc.source_b == 2

    pa = absence.to_plain()
    assert isinstance(pa, StoredFactItem)
    assert pa.source_index == 0
    assert pa.kind == "absence"
    assert pa.source_b == 0


def test_identifier_gate_keeps_extra_fields() -> None:
    draft = EventNewsDraft(
        headline="見出し",
        bluf="要約",
        key_points=["要点"],
        facts=[
            StoredFactItem(
                text="2026-12-20 に侵入が確認された。[1]",
                source_index=1,
                paragraph=2,
                section="how",
                date="2026-12-20",
                date_role="event",
            )
        ],
        discrepancies=[
            StoredFactItem(
                text="被害規模の見解が分かれる。",
                source_index=1,
                paragraph=1,
                section="what",
                kind="conflict",
                source_b=2,
            )
        ],
        caveats=[
            StoredFactItem(
                text="暫定値である。",
                source_index=1,
                paragraph=1,
                section="context",
                date="2026-12-21",
                date_role="report",
            )
        ],
        unknowns=[],
    )
    members = [_member("a1", "記事1"), _member("a2", "記事2")]
    res = verify_draft(draft, members)

    f0 = res.draft.facts[0]
    assert isinstance(f0, StoredFactItem)
    assert f0.date == "2026-12-20"
    assert f0.date_role == "event"
    assert f0.paragraph == 2
    assert f0.section == "how"

    d0 = res.draft.discrepancies[0]
    assert isinstance(d0, StoredFactItem)
    assert d0.kind == "conflict"
    assert d0.source_b == 2

    c0 = res.draft.caveats[0]
    assert isinstance(c0, StoredFactItem)
    assert c0.date == "2026-12-21"
    assert c0.date_role == "report"


def test_body_json_contains_extra_fields() -> None:
    v8 = EventNewsDraftV8(
        headline="見出し",
        bluf="要約",
        key_points=["要点"],
        facts=[
            FactRowV8(
                text="2026-12-20 に公表された。",
                source_index=1,
                paragraph=1,
                section="what",
                anchor="公表された",
                subject="ベンダー",
                date="2026-12-20",
                date_role="report",
            )
        ],
        discrepancies=[
            DiscrepancyV8(
                text="件数が食い違う。",
                kind="conflict",
                source_a=1,
                anchor_a="10 件",
                source_b=2,
                anchor_b="20 件",
                subject="件数",
                paragraph=1,
                section="what",
            )
        ],
        caveats=[],
        unknowns=[],
    )
    plain = to_plain_draft(v8)
    dumped = json.loads(plain.model_dump_json())
    assert dumped["facts"][0]["date"] == "2026-12-20"
    assert dumped["facts"][0]["date_role"] == "report"
    assert "anchor" not in dumped["facts"][0]
    assert "subject" not in dumped["facts"][0]
    assert dumped["discrepancies"][0]["kind"] == "conflict"
    assert dumped["discrepancies"][0]["source_b"] == 2


def test_llm_schema_of_event_news_draft_is_unchanged() -> None:
    """SerializeAsAny[FactItem] にしても LLM JSON schema の FactItem 定義に拡張欄は漏れない。"""
    schema = EventNewsDraft.model_json_schema()
    fact_props = schema["$defs"]["FactItem"]["properties"]
    assert set(fact_props) == {"text", "source_index", "paragraph", "section"}
    assert "StoredFactItem" not in schema.get("$defs", {})


def test_plain_row_and_plain_body_json_project_to_four_fields() -> None:
    from src.eventnews.models import plain_body_json, plain_row

    row = {
        "text": "事実",
        "source_index": 1,
        "paragraph": 2,
        "section": "how",
        "date": "2026-12-20",
        "date_role": "event",
        "kind": "conflict",
        "source_b": 2,
    }
    assert plain_row(row) == {
        "text": "事実",
        "source_index": 1,
        "paragraph": 2,
        "section": "how",
    }
    projected = json.loads(
        plain_body_json(json.dumps({"headline": "h", "facts": [row], "discrepancies": [row]}))
    )
    assert projected["facts"] == [plain_row(row)]
    assert projected["discrepancies"] == [plain_row(row)]
