"""s24b 補助課題の教師づくり (data/mlx/s24b_aux) の機械検査の固定 (DB・Opus は使わない)。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "data" / "mlx" / "s24b_aux"))

ioc = pytest.importorskip("ioc")
dedup = pytest.importorskip("dedup")
ach_aux = pytest.importorskip("ach_aux")


def test_ioc_check_requires_every_id_once_and_rfc_ip_drop() -> None:
    row = {
        "targets": [
            {"type": "ipv4", "value": "198.51.100.7"},
            {"type": "domain", "value": "a.example"},
        ]
    }
    ok = {
        "decisions": [
            {"id": 0, "action": "drop", "reason": "文書用の IP"},
            {"id": 1, "action": "keep", "reason": "配布元"},
        ]
    }
    assert ioc.check(row, ok) == []
    assert ioc.check(row, {"decisions": ok["decisions"][:1]})
    bad = {"decisions": [{**ok["decisions"][0], "action": "keep"}, ok["decisions"][1]]}
    assert any("RFC" in p for p in ioc.check(row, bad))


def test_dedup_check_forces_duplicate_for_identical_titles() -> None:
    row = {"skipped_title": "A  B", "matched_title": "a b"}
    assert dedup.check(row, {"verdict": "different", "reason": "別件です"})
    assert dedup.check(row, {"verdict": "duplicate", "reason": "同じ題です"}) == []


def test_ach_rewrite_check_blocks_internal_words_and_same_claim() -> None:
    row = {"prev_claim": "前回の文。", "question": ""}
    assert ach_aux.check_rewrite(row, {"claim": "前回の文。"})
    internal = ach_aux.check_rewrite(row, {"claim": "新着の記事では攻撃が増えたとされる。"})
    assert any("内部" in p for p in internal)
    assert ach_aux.check_rewrite(row, {"claim": "攻撃は増加傾向にあるとみられる。"}) == []
