"""SFT 品質関門の n21 向けの修正 (12-04) の単体テスト。

1. 多段 Spotlight (meta.stage) は段ごとの検査へ回る
2. 直しの後に user が変わった行は、教師の入力 (input_sha_before_fix / orig_input_sha) を許す
3. guard の完全一致 (article_id・候補の見出し行)。部分一致は誤検出する
4. 多段 Spotlight の候補の summary は複数段落でも 2 段落目以降まで読み戻す (anchor の照合範囲)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "training"))
import sft_gate_guard as guard_mod  # noqa: E402
import sft_quality_gate as gate  # noqa: E402

from src.spotlight import staged  # noqa: E402


def _rows(tmp_path: Path, rows: list[dict[str, Any]]) -> list[gate.Row]:
    (tmp_path / "train.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    )
    return list(gate.load_rows(tmp_path))


def _row(user: str, out: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "messages": [{"role": "user", "content": user}, {"role": "assistant", "content": out}],
        "meta": meta or {},
    }


def test_staged_spotlight_rows_use_the_stage_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        gate,
        "INPUT_AWARE_CHECKS",
        {"spotlight": lambda j, u: ["whole"], "spotlight_notes": lambda j, u: ["notes"]},
    )
    rows = _rows(
        tmp_path,
        [
            _row("[task: spotlight]\nx", "{}", {"stage": "notes"}),
            _row("[task: spotlight]\ny", "{}", {}),
        ],
    )
    assert gate._structured_errors(rows[0], {}) == ["notes"]
    assert gate._structured_errors(rows[1], {}) == ["whole"]


def test_input_sha_accepts_teacher_input_before_fix_but_not_a_stranger(tmp_path: Path) -> None:
    ok = {"input_sha": "new", "teacher_input_sha": "old", "input_sha_before_fix": "old"}
    ok2 = {"input_sha": "new", "teacher_input_sha": "old", "orig_input_sha": "old"}
    bad = {"input_sha": "new", "teacher_input_sha": "old", "input_sha_before_fix": "other"}
    rows = _rows(tmp_path, [_row("[task: kind]\na", "{}", m) for m in (ok, ok2, bad)])
    res = gate.check_input_sha(rows)
    assert res.violations == 1


def test_guard_exact_ignores_a_title_that_only_appears_inside_text(tmp_path: Path) -> None:
    title = "CISA、実悪用が確認された脆弱性を KEV カタログに追加"
    in_summary = (
        "[task: spotlight]\n[1] **別の見出し** (S, importance=high)\n"
        f"  summary: 前週は「{title}」が出た。\n"
    )
    as_head = f"[task: spotlight]\n[1] **{title}** (S, importance=high)\n  summary: x\n"
    rows = _rows(tmp_path, [_row(in_summary, "{}"), _row(as_head, "{}")])
    loose = gate.check_guard(rows, "2026-09-10", guard=(set(), {title}))
    exact = gate.check_guard(rows, "2026-09-10", guard=(set(), {title}), guard_exact=True)
    assert loose.violations == 2
    assert exact.violations == 1


def test_guard_exact_matches_article_ids_from_meta_and_user() -> None:
    assert guard_mod.guard_hit("x", ["a1"], {"a1"}, set()) == "id:a1"
    assert guard_mod.guard_hit("  article_id: z9\n", [], {"z9"}, set()) == "id:z9"
    assert guard_mod.guard_hit("x", ["a2"], {"a1"}, set()) is None


def test_prompt_candidates_reads_later_paragraphs_of_summary() -> None:
    prompt = (
        "[1] **見出し** (S, importance=high, 信頼度=news, 2026-07-20 15:07 JST)\n"
        "  article_id: a\n  url: u\n"
        "  summary: 第一段落です。\n\n第二段落に anchor の文があります。\n"
        "  観測技術 (MITRE ATT&CK, この記事から抽出済): T1078\n\n"
        "## 選ばれた主要事象 (段 1 の結果)\n\n- [1] x\n"
    )
    cands = staged.prompt_candidates(prompt)
    assert len(cands) == 1
    assert "第二段落に anchor の文があります" in cands[0]["summary"]
