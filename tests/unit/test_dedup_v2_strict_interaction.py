"""重複判定の一本化 (2026-12-25: org_match_key + primary + delivered_only 常時 ON) の統合テスト。"""

from __future__ import annotations

from pathlib import Path

from src.cti.dedup_strict import DedupStrictOptions
from tests.unit.dedup_interaction_fixtures import run_sequence, seed

UNIFIED = [
    ["m1", "victim_org dedup: prior post 24h (org=example商事, article=p1)", "p1"],
    ["m2", None, None],
    ["m3", None, None],
    ["m4", None, None],
    ["m5", None, None],
    ["m6", None, None],
    ["m7", None, None],
    ["m8", None, None],
    ["m9", None, None],
    ["m10", None, None],
    ["m11", "victim_org dedup: same org in this run (org=theta)", "m10"],
    ["m12", None, None],
    ["m13", "victim_org dedup: same org in this run (org=委託先システムズ)", "m2"],
    ["m14", None, None],
    ["m15", None, None],
    ["m16", "victim_org dedup: same org in this run (org=委託先システムズ)", "m2"],
    ["m17", None, None],
]


def test_default_gate_uses_unified_primary_delivered_and_org_match_key(tmp_path: Path) -> None:
    got_default = run_sequence(seed(tmp_path / "a.db"), None)
    got_explicit = run_sequence(
        seed(tmp_path / "b.db"), DedupStrictOptions(root_delivered=True, victim_primary=True)
    )
    assert got_default == UNIFIED
    assert got_explicit == UNIFIED
