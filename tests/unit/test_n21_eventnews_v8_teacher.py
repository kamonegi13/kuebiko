"""scripts/n21_build/eventnews_v8_teacher.py (n21 の事象ニュース教師の v8 化) の単体テスト。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from scripts.n21_build import eventnews_v8_teacher as conv
from src.eventnews import fact_anchor
from src.eventnews.entity_grounding import EntityGate
from src.eventnews.generator import _PROMPT_TEMPLATE_V7, build_prompt
from tests.unit.n20_t5_fixtures import ALLOWED, members

ANCHOR_1 = "The vendor confirmed that versions up to 9.1 are affected"


def _v7_user(n: int = 2, rewrite_hint: str = "") -> str:
    prompt = build_prompt(
        members()[:n], ALLOWED, template=_PROMPT_TEMPLATE_V7, rewrite_hint=rewrite_hint
    )
    return conv.TASK_PREFIX + prompt


@pytest.mark.parametrize(("n", "hint"), [(2, ""), (1, ""), (2, "前回は anchor が無かった")])
def test_v7_prompt_roundtrips_and_v8_adds_subject(n: int, hint: str) -> None:
    user = _v7_user(n, hint)
    inputs = conv.parse_v7_prompt(user)
    assert len(inputs.members) == n
    assert inputs.allowed_identifiers_text == ALLOWED
    assert inputs.rewrite_hint == hint
    v8 = conv.v8_prompt(user)
    assert v8.startswith(conv.TASK_PREFIX)
    assert '"subject":' in v8 and '"subject":' not in user
    assert inputs.attribution == "\n".join(["Example Feed"] * n)


def test_roundtrip_mismatch_is_rejected() -> None:
    user = _v7_user().replace("## 出力\n", "## 出力 \n", 1)
    with pytest.raises(ValueError, match="roundtrip"):
        conv.v8_prompt(user)


def _completion() -> str:
    draft = fact_anchor.AnchoredEventNewsDraft(
        headline="h",
        bluf="b",
        facts=[
            fact_anchor.AnchoredFactItem(
                text="ベンダーは 9.1 までの版が影響を受けると確認した。",
                source_index=1,
                paragraph=1,
                section="what",
                anchor=ANCHOR_1,
            ),
            fact_anchor.AnchoredFactItem(
                text="Initech は 9.1 までの版の影響を確認した。",
                source_index=1,
                paragraph=2,
                section="scope",
                anchor=ANCHOR_1,
            ),
        ],
    )
    return fact_anchor.completion_json(draft)


def test_attach_subjects_and_missing_lines() -> None:
    subjects = {("abc", "facts", 0): "The vendor", ("abc", "facts", 1): "Initech"}
    draft, missing = conv.attach_subjects(_completion(), "abc", subjects)
    assert missing == [] and draft is not None
    row = json.loads(fact_anchor.completion_json(draft))["facts"][1]
    assert row["subject"] == "Initech" and list(row)[-2:] == ["anchor", "subject"]
    draft, missing = conv.attach_subjects(_completion(), "abc", {("abc", "facts", 0): "x"})
    assert draft is None and missing == ["facts[1]"]


def test_convert_row_reports_gate_without_dropping() -> None:
    sha = "abc" + "0" * 61
    subjects = {(sha[:10], "facts", 0): "The vendor", (sha[:10], "facts", 1): "Initech"}
    row = {"sha": sha, "completion": _completion()}
    out = conv.convert_row(row, _v7_user(), subjects, EntityGate())
    assert isinstance(out, conv.Converted)
    assert [(i.position, i.kind) for i in out.issues] == [(1, "subject_unsupported")]
    assert len(json.loads(out.completion)["facts"]) == 2  # 違反の行も落とさない


def test_convert_row_lists_unresolved() -> None:
    row = {"sha": "f" * 64, "completion": _completion(), "n_src": 2}
    out = conv.convert_row(row, _v7_user(), {}, EntityGate())
    assert isinstance(out, dict)
    assert out["reason"] == "subject_missing" and out["missing_lines"] == 2


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def test_run_applies_fixed_rows_to_every_position(tmp_path: Path) -> None:
    b3, teacher = tmp_path / "b3", tmp_path / "teacher"
    b3.mkdir()
    teacher.mkdir()
    old = _completion().replace("Initech は", "Initech 社は")
    new = _completion()
    user = _v7_user()
    sample = {
        "messages": [{"role": "user", "content": user}, {"role": "assistant", "content": old}]
    }
    other = {"messages": [{"role": "user", "content": "x"}, {"role": "assistant", "content": "y"}]}
    meta = {"meta": {"input_sha": "s" * 64, "rubric": "v7"}}
    _write_jsonl(
        b3 / "train.jsonl", [{**sample, **meta}, {**other, "meta": {}}, {**sample, **meta}]
    )
    _write_jsonl(b3 / "valid.jsonl", [{**sample, **meta}])
    sha = "s" * 64
    positions = [["train", 0], ["train", 2], ["valid", 0]]
    _write_jsonl(
        teacher / "rows_final.jsonl", [{"sha": sha, "completion": new, "b3_positions": positions}]
    )
    _write_jsonl(teacher / "fixed_rows.jsonl", [{"sha": sha, "old_hash": conv._sha(old)}])
    _write_jsonl(
        teacher / "subjects.jsonl",
        [
            {"row_id": sha[:10], "section": "facts", "pos": 0, "subject": "The vendor"},
            {"row_id": sha[:10], "section": "facts", "pos": 1, "subject": "Initech"},
        ],
    )
    summary = conv.run(b3, teacher, tmp_path / "out")
    assert summary["fixed_positions_written"] == 3
    assert summary["positions_written"] == {"train": 2, "valid": 1}
    written = [json.loads(x) for x in (tmp_path / "out/train.jsonl").read_text().splitlines()]
    assert all("subject" in x["messages"][1]["content"] for x in written)
    assert written[0]["meta"]["rubric"] == conv.RUBRIC_V8
    assert written[0]["meta"]["attribution_fixed"] is True


def test_sft_gate_checks_subject_on_v8_prompts() -> None:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "training"))
    import sft_gate_n20_schemas as n20

    v8 = conv.v8_prompt(_v7_user())
    obj = json.loads(_completion())
    # n21 の v8 のプロンプト (date_role の欄がある) は date / date_role・subject を全行に求める
    assert n20.schema_errors_event_news(obj, v8) == ["v8_row_fields"]
    for item in obj["facts"]:
        item.update(date="", date_role="")
    obj["facts"][0]["subject"] = "The vendor"
    obj["facts"][1]["subject"] = "Initech"
    errs = n20.schema_errors_event_news(obj, v8)
    assert errs == ["subject_unsupported:facts[1]"]
    # v7 のプロンプトでは subject を求めない (従来と同一)
    assert n20.schema_errors_event_news(json.loads(_completion()), _v7_user()) == []
