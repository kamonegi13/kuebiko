"""eventnews-v8 (n21) の行の形と関門 (v8_rows / date_gate / discrepancy_gate / v8_gate)。"""

from __future__ import annotations

from typing import Any

import pytest

from src.eventnews.date_gate import date_findings, month_days, months
from src.eventnews.discrepancy_gate import discrepancy_findings, normalize_outlet
from src.eventnews.v8_gate import is_hard, prompt_members, v8_issues
from src.eventnews.v8_rows import DiscrepancyV8, EventNewsDraftV8, FactRowV8, to_plain_draft

BODY_A = (
    "The company detected the intrusion on May 2 and disclosed it on May 9. "
    "About 1,200 customers were affected according to the company statement issued later."
)
BODY_B = (
    "Researchers said roughly 3,400 customers were affected by the breach at the firm, "
    "a figure the company has not confirmed so far in any public statement."
)
TEXTS = {1: BODY_A, 2: BODY_B}
OUTLETS = {1: "Example News", 2: "Other Wire"}
TS = {1: "2026-05-10T01:00:00+00:00", 2: "2026-05-11T01:00:00+00:00"}


def _disc(**kw: Any) -> DiscrepancyV8:
    base: dict[str, Any] = {
        "text": "被害者数は 1,200 件とする記事と 3,400 件とする記事がある。",
        "kind": "conflict",
        "source_a": 1,
        "anchor_a": "About 1,200 customers were affected",
        "source_b": 2,
        "anchor_b": "roughly 3,400 customers were affected",
        "subject": "",
        "paragraph": 1,
        "section": "what",
    }
    base.update(kw)
    return DiscrepancyV8(**base)


def test_month_day_extraction_covers_languages() -> None:
    assert month_days("on May 2 and 9月15日、2026-10-03") == {(5, 2), (9, 15), (10, 3)}
    assert month_days("15 September 2026") == {(9, 15)}
    assert months("in March, 3月の報告") == {3}
    assert (10, 18) in month_days("Reported On: 18/10/2026")


def test_date_supported_and_event_role_passes() -> None:
    found = date_findings("同社は 5 月 2 日に侵入を検知した。", "2026-05-02", "event", 1, TEXTS, TS)
    assert [k for k, _ in found if not k.startswith("soft:")] == []


def test_date_unsupported_when_body_lacks_day() -> None:
    found = date_findings("同社は 5 月 3 日に侵入を検知した。", "2026-05-03", "event", 1, TEXTS, TS)
    assert ("date_unsupported", "") in found


def test_date_format_and_role_pairing() -> None:
    assert date_findings("x", "", "event", 1, TEXTS, TS) == [("date_format", "")]
    assert date_findings("x", "2026/05/02", "event", 1, TEXTS, TS) == [("date_format", "")]
    assert date_findings("x", "2026-05-02", "", 1, TEXTS, TS) == [("date_format", "")]


def test_date_missing_when_text_states_one_date() -> None:
    assert date_findings("5 月 9 日に公表した。", "", "", 1, TEXTS, TS) == [("date_missing", "")]


def test_text_date_mismatch() -> None:
    found = date_findings("5 月 9 日に公表した。", "2026-05-02", "report", 1, TEXTS, TS)
    assert ("text_date_mismatch", "") in found


def test_month_only_date_matches_month_in_text_with_other_days() -> None:
    texts = {1: "Recovery on July 24 environment; service planned from mid-September."}
    found = date_findings(
        "7 月 24 日の環境を 9 月中旬から提供する目標。", "2026-09", "plan", 1, texts, TS
    )
    assert ("text_date_mismatch", "") not in found


def test_relative_date_within_week_is_supported() -> None:
    texts = {1: "The attack happened yesterday, the agency said in a statement."}
    ts = {1: "2026-05-10T03:00:00+00:00"}
    found = date_findings("攻撃は 5 月 9 日に起きた。", "2026-05-09", "event", 1, texts, ts)
    assert not [k for k, _ in found if k == "date_unsupported"]


def test_adjacent_day_from_explicit_date() -> None:
    texts = {1: "Patched on June 17, the bug was flagged as exploited the next day by the vendor."}
    found = date_findings("翌日 (6 月 18 日) に公表した。", "2026-06-18", "report", 1, texts, TS)
    assert ("date_unsupported", "") not in found


def test_historical_year_in_body_is_plausible() -> None:
    texts = {1: "missiles in experimental silos by December 1980, a month after the test."}
    found = date_findings("1980 年 12 月までに配備した。", "1980-12", "event", 1, texts, TS)
    assert ("date_year_implausible", "") not in found


def test_year_implausible() -> None:
    found = date_findings("5 月 2 日に検知した。", "2024-05-02", "event", 1, TEXTS, TS)
    assert ("date_year_implausible", "") in found


def test_soft_text_role_conflict_for_event_date_with_report_predicate() -> None:
    found = date_findings("同社は 5 月 2 日に発表した。", "2026-05-02", "event", 1, TEXTS, TS)
    assert ("soft:text_role_conflict", "event_date_with_report_predicate") in found


def test_conflict_passes_with_two_outlets() -> None:
    assert discrepancy_findings(_disc(), TEXTS, OUTLETS) == []


@pytest.mark.parametrize(
    ("kw", "kind"),
    [
        ({"source_b": 1, "anchor_b": "About 1,200 customers were affected"}, "same_index"),
        ({"source_b": 0}, "same_index"),
        ({"source_b": 9}, "same_index"),
        ({"anchor_b": "this sentence is not in the body"}, "anchor_b_not_found"),
        ({"anchor_a": "short"}, "anchor_length"),
        ({"text": "被害者数は 9,999 件とする記事がある。"}, "number_unsupported"),
    ],
)
def test_conflict_violations(kw: dict[str, Any], kind: str) -> None:
    assert kind in [k for k, _ in discrepancy_findings(_disc(**kw), TEXTS, OUTLETS)]


def test_same_outlet_is_follow_up_not_discrepancy() -> None:
    found = discrepancy_findings(_disc(), TEXTS, {1: "Example News", 2: "example-news"})
    assert ("same_outlet", "") in found
    assert normalize_outlet(" Example  News ") == normalize_outlet("example-news")


def test_absence_rules() -> None:
    ok = _disc(kind="absence", source_a=0, source_b=0, anchor_b="")
    assert discrepancy_findings(ok, TEXTS, OUTLETS) == []
    bad = _disc(kind="absence", source_a=1, source_b=0)
    kinds = [k for k, _ in discrepancy_findings(bad, TEXTS, OUTLETS)]
    assert "absence_sources" in kinds and "absence_anchor_b" in kinds


def test_anchor_b_in_a_is_note_only() -> None:
    texts = {1: BODY_A + " " + BODY_B, 2: BODY_B}
    found = discrepancy_findings(_disc(), texts, OUTLETS)
    assert ("note:anchor_b_in_a", "") in found


def _fact(**kw: Any) -> FactRowV8:
    base: dict[str, Any] = {
        "text": "同社は 5 月 2 日に侵入を検知した。",
        "source_index": 1,
        "paragraph": 1,
        "section": "what",
        "anchor": "The company detected the intrusion on May 2",
        "subject": "",
        "date": "2026-05-02",
        "date_role": "event",
    }
    base.update(kw)
    return FactRowV8(**base)


PROMPT = (
    "## 対象記事 (2 件を提示)\n\n"
    f"[1] **見出し A** (Example News, {TS[1]})\n  {BODY_A}\n\n"
    f"[2] **見出し B** (Other Wire, {TS[2]})\n  {BODY_B}\n\n"
    "\n## 識別子カタログ (本文では **番号で参照** すること)\n\n(なし)\n"
)


def test_prompt_members_reads_outlets_and_times() -> None:
    m = prompt_members(PROMPT)
    assert m.outlets == OUTLETS
    assert m.report_ts == TS
    assert m.texts[2] == BODY_B


def test_v8_issues_combines_sections() -> None:
    draft = EventNewsDraftV8(
        headline="h",
        bluf="b",
        facts=[_fact(), _fact(source_index=5)],
        discrepancies=[_disc(source_b=1)],
    )
    issues = v8_issues(draft, prompt_members(PROMPT), None)
    hard = {(i.section, i.position, i.kind) for i in issues if is_hard(i)}
    assert ("facts", 1, "anchor_not_found") in hard
    assert ("facts", 1, "source_index_out_of_range") in hard
    assert ("discrepancies", 0, "same_index") in hard
    assert not [i for i in issues if i.section == "facts" and i.position == 0 and is_hard(i)]


def test_to_plain_drops_v8_fields() -> None:
    """DA-06: anchor/subject は保存に落とさず、date/date_role/kind/source_b は保持する。"""
    draft = EventNewsDraftV8(
        headline="h", bluf="b", facts=[_fact()], discrepancies=[_disc(), _disc(kind="absence")]
    )
    plain = to_plain_draft(draft)
    assert plain.facts[0].source_index == 1
    assert [d.source_index for d in plain.discrepancies] == [1, 0]
    dumped_fact = plain.facts[0].model_dump()
    assert "anchor" not in dumped_fact
    assert "subject" not in dumped_fact
    assert dumped_fact["date"] == "2026-05-02"
    assert dumped_fact["date_role"] == "event"
    dumped_disc = plain.discrepancies[0].model_dump()
    assert dumped_disc["kind"] == "conflict"
    assert dumped_disc["source_b"] == 2


def test_schema_requires_all_fields() -> None:
    schema = EventNewsDraftV8.model_json_schema()
    disc = schema["$defs"]["DiscrepancyV8"]
    assert set(disc["required"]) == set(DiscrepancyV8.model_fields)
    assert disc["properties"]["kind"]["enum"] == ["conflict", "absence"]


def _sft_gate() -> object:
    import importlib.util
    import sys
    from pathlib import Path

    scripts = Path(__file__).resolve().parents[2] / "scripts"
    sys.path.insert(0, str(scripts))
    spec = importlib.util.spec_from_file_location(
        "sft_gate_n20_schemas", scripts / "training" / "sft_gate_n20_schemas.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_sft_gate_v8_format_errors() -> None:
    gate: Any = _sft_gate()
    user = (
        "## 識別子カタログ (本文では **番号で参照** すること)\n\n"
        "I1 = CVE-2026-12345  (cve, 記事 [1])\nI2 = 3.0  (cvss, 記事 [1])\n"
    )
    draft = EventNewsDraftV8(
        headline="CVE-2026-12345 の悪用",
        bluf="一。二。三。四。五。",
        facts=[_fact(text="CVSS 3.0 の評価で、これは 1 媒体のみの報道である。")],
    )
    errs = gate._v8_format_errors(draft, user)
    assert "identifier_written_directly:headline" in errs
    assert "outlet_count_sentence:facts[0]" in errs
    assert "bluf_too_long" in errs
    assert not [e for e in errs if e.startswith("identifier_written_directly:facts")]


def test_soft_date_missing_relative_and_month_only() -> None:
    assert date_findings("同社は先月、侵害を公表した。", "", "", 1, TEXTS, TS) == [
        ("soft:date_missing_relative", "")
    ]
    assert date_findings("木曜日に声明を発表した。", "", "", 1, TEXTS, TS) == [
        ("soft:date_missing_relative", "")
    ]
    # 習慣表現 (第 2・第 4 水曜日) は解決対象の日付ではない
    assert date_findings("第 2・第 4 水曜日に定例更新を出す。", "", "", 1, TEXTS, TS) == []
    assert date_findings("8 月に逮捕された。", "", "", 1, TEXTS, TS) == [
        ("soft:date_missing_month", "")
    ]
    # 会計年度 (2027年3月期) は月の日付として拾わない
    assert date_findings("2027年3月期の業績予想は変更していない。", "", "", 1, TEXTS, TS) == []


def test_v8_gate_flags_foreign_script_leak_as_soft() -> None:
    draft = EventNewsDraftV8(
        headline="侵害の概要",
        bluf="概要。",
        facts=[_fact(text="課徴金 128억ウォンを科した。")],
    )
    prompt = "[1] **t** (Example News, 2026-05-10T01:00:00+00:00)\n  " + BODY_A
    issues = v8_issues(draft, prompt_members(prompt), None)
    assert any(i.kind == "soft:foreign_script_leak" and not is_hard(i) for i in issues)
