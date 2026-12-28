"""被害組織ごとの記録の教師の組み立て (採用・除外・重なりの確認・行の形)。"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from src.cti.victim_record import (
    VictimRecord,
)

_PATH = (
    Path(__file__).resolve().parents[2]
    / "scripts"
    / "training"
    / "build_sft_teacher_victim_record_v5.py"
)
_spec = importlib.util.spec_from_file_location("build_sft_teacher_victim_record_v5", _PATH)
assert _spec and _spec.loader
b = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = b
_spec.loader.exec_module(b)

MARKER = "[task: victim_record]\n"
_INSTRUCTION_V5 = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "eval"
    / "per_org_gold_1212"
    / "instruction_v5.txt"
)
_SKIP_LOCAL_DATA = pytest.mark.skipif(not _INSTRUCTION_V5.exists(), reason="needs local data/eval")


def _v(name: str, role: str = "subject", **kw: Any) -> dict[str, Any]:
    base = {
        "name": name,
        "role": role,
        "impact": "data_exposure",
        "confirmation": "confirmed",
        "count_expr": None,
        "count_scope": "none",
        "country": "JP",
        "sector": None,
        "size": "unknown",
        "access_confirmed": False,
    }
    base.update(kw)
    return base


def _out(*victims: dict[str, Any]) -> dict[str, Any]:
    return {"victims": list(victims), "other_victim_count": 0, "reason": "理由"}


ARTICLE = {
    "article_id": "a1",
    "title": "Acme が不正アクセスを公表",
    "feed_title": "媒体",
    "created_at": "2026-11-14T09:00:00+00:00",
    "body": "Acme は約 1 万件の漏えいを公表した。委託先の Beta も侵害された。",
    "set_layer": "A",
}


def test_resolve_two_of_three_agree_takes_majority_for_rows() -> None:
    outs = [
        _out(_v("Acme")),
        _out(_v("Acme", impact="disruption")),
        _out(_v("Acme", impact="disruption")),
    ]
    status, rec = b.resolve(outs)
    assert status == "ok"
    assert rec["victims"][0]["impact"] == "disruption"


def test_resolve_split_row_value_is_unresolved() -> None:
    outs = [
        _out(_v("Acme", impact="none")),
        _out(_v("Acme", impact="disruption")),
        _out(_v("Other", impact="disruption")),
    ]
    status, rec = b.resolve(outs)
    assert status == "unresolved"
    assert rec is not None and rec["victims"][0]["impact"] is None


def test_resolve_all_different_is_unclear() -> None:
    outs = [_out(_v("Acme")), _out(_v("Beta")), _out(_v("Gamma"))]
    assert b.resolve(outs) == ("unclear", None)


@_SKIP_LOCAL_DATA
def test_adopt_builds_row_with_marker_and_exact_prompt() -> None:
    outs = [_out(_v("Acme", count_expr="約 1 万件", count_scope="own"))] * 3
    built = b.build_row(ARTICLE, outs)
    assert built.excluded is None and built.row is not None
    # 第 5 版の教師は第 5 版の指示 (instruction_v5.txt) で作る。src の指示は第 5.1 版
    expected = MARKER + b.build_prompt_v5(
        ARTICLE["title"], ARTICLE["feed_title"], ARTICLE["created_at"], ARTICLE["body"]
    )
    assert built.row["prompt"] == expected
    assert built.row["key"] == "victim_record:a1"
    VictimRecord.model_validate_json(built.row["completion"])  # スキーマに通る


@_SKIP_LOCAL_DATA
def test_completion_is_deterministic_json() -> None:
    outs = [_out(_v("Acme"))] * 3
    row = b.build_row(ARTICLE, outs).row
    assert row is not None
    again = b.build_row(ARTICLE, outs).row
    assert again is not None and row["completion"] == again["completion"]
    assert list(json.loads(row["completion"])) == ["victims", "other_victim_count", "reason"]
    assert "あ" in b.render_completion(VictimRecord(victims=[], reason="あ"))  # ensure_ascii=False


def test_subject_name_missing_excludes_article() -> None:
    outs = [_out(_v("Ghost"))] * 3
    built = b.build_row(ARTICLE, outs)
    assert built.row is None and built.excluded == "name_check_failed"


@_SKIP_LOCAL_DATA
def test_non_subject_name_missing_drops_row_only() -> None:
    outs = [_out(_v("Acme"), _v("Ghost", role="other"))] * 3
    built = b.build_row(ARTICLE, outs)
    assert built.row is not None
    names = [v["name"] for v in json.loads(built.row["completion"])["victims"]]
    assert names == ["Acme"]


@_SKIP_LOCAL_DATA
def test_unverbatim_count_is_nulled_not_excluded() -> None:
    outs = [_out(_v("Acme", count_expr="9 万件", count_scope="own"))] * 3
    built = b.build_row(ARTICLE, outs)
    assert built.row is not None
    assert json.loads(built.row["completion"])["victims"][0]["count_expr"] is None


@_SKIP_LOCAL_DATA
def test_empty_subject_record_is_adopted() -> None:
    built = b.build_row(ARTICLE, [_out()] * 3)
    assert built.row is not None


def test_build_all_skips_incomplete_articles() -> None:
    passes = [{"a1": _out()}, {"a1": _out()}, {}]
    built, skipped = b.build_all([ARTICLE], passes)
    assert built == [] and skipped == 1


def test_check_eval_disjoint_detects_overlap(tmp_path: Path) -> None:
    ev = tmp_path / "eval"
    (ev / "alert_d1_gold").mkdir(parents=True)
    (ev / "per_org_gold_1212").mkdir()
    (ev / "q1_count").mkdir()
    (ev / "subject_def_1211").mkdir()
    (ev / "alert_d1_gold" / "sample.jsonl").write_text('{"article_id": "x"}\n')
    (ev / "per_org_gold_1212" / "sample_E.jsonl").write_text('{"article_id": "y"}\n')
    (ev / "q1_count" / "dev_sample.jsonl").write_text('{"article_id": "z"}\n')
    (ev / "subject_def_1211" / "sample.jsonl").write_text('{"article_id": "w"}\n')
    assert b.check_eval_disjoint(["a1"], ev) == {}
    hit = b.check_eval_disjoint(["a1", "y", "z"], ev)
    assert hit == {"sample_E.jsonl": ["y"], "dev_sample.jsonl": ["z"]}


_TEACHER = (
    Path(__file__).resolve().parents[2] / "data" / "mlx" / "teacher" / "victim_record_v5.jsonl"
)


@pytest.mark.skipif(not _TEACHER.exists(), reason="教師データ (gitignore) が無い")
def test_teacher_jsonl_roundtrips_byte_identical_through_src_schema() -> None:
    """教師の全行の completion を src のスキーマで読み直して書き出すと、バイト一致する。"""
    rows = [json.loads(x) for x in _TEACHER.read_text("utf-8").split("\n") if x.strip()]
    assert rows
    for r in rows:
        record = VictimRecord.model_validate_json(r["completion"])
        assert b.render_completion(record) == r["completion"]
        assert r["prompt"].startswith(MARKER + b.instruction_v5())
