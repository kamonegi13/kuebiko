"""統合計画 SSoT (04_master_worklist_by_phase.md) と他計画文書・runtime_flags.yaml の整合関門。

1. `config/runtime_flags.yaml` の全非 final 旗の `decide_by` 日付が、唯一の現役ロードマップ
   `docs/design/north_star_master/04_master_worklist_by_phase.md` に漏れなく登録されていること。
2. 完了・統合済の過去トラック文書がクローズバナーを持ち、`04_master_worklist_by_phase.md` への
   移管リンクを含んでいること (二重管理の再発防止)。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[3]
_FLAGS_YAML = _REPO_ROOT / "config" / "runtime_flags.yaml"
_MASTER_ROADMAP = (
    _REPO_ROOT / "docs" / "design" / "north_star_master" / "04_master_worklist_by_phase.md"
)

#: 統合・クローズ済トラック文書 (先頭 20 行にクローズバナーとマスター移管リンクが必須)
_CLOSED_TRACK_DOCS: tuple[str, ...] = (
    "docs/design/north_star_master/01_detail_phase0_baseline_and_hygiene.md",
    "docs/design/north_star_master/02_detail_phase1_safety_and_core.md",
    "docs/design/post_north_star_hardening/00_necessity_and_design.md",
    "docs/design/public_surface_and_flag_convergence_0101/00_plan.md",
    "docs/design/public_surface_and_flag_convergence_0101/04_phase2_detailed_design.md",
)


def _load_flags() -> list[dict[str, Any]]:
    raw = yaml.safe_load(_FLAGS_YAML.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        return list(raw.get("flags") or [])
    return list(raw or [])


def test_master_roadmap_covers_all_non_final_flag_deadlines() -> None:
    """runtime_flags.yaml の全非 final 旗の decide_by 日付がマスター計画に載ること。"""
    roadmap_text = _MASTER_ROADMAP.read_text(encoding="utf-8")
    deadlines = sorted(
        {
            str(f["decide_by"]).strip()
            for f in _load_flags()
            if f.get("state") != "final" and f.get("decide_by")
        }
    )
    missing = [d for d in deadlines if d not in roadmap_text]
    assert not missing, (
        "runtime_flags.yaml の未決旗 decide_by が統合ロードマップ "
        f"(04_master_worklist_by_phase.md) から漏れています: {missing}"
    )


def test_closed_track_docs_have_banner_and_redirect_to_master() -> None:
    """完了・統合済トラック文書の先頭 20 行にクローズ宣言とマスター移管リンクがあること。"""
    errors: list[str] = []
    for rel in _CLOSED_TRACK_DOCS:
        path = _REPO_ROOT / rel
        assert path.exists(), f"クローズ対象文書が存在しません: {rel}"
        head = "\n".join(path.read_text(encoding="utf-8").splitlines()[:20])
        if "04_master_worklist_by_phase.md" not in head:
            errors.append(
                f"{rel}: 先頭 20 行に 04_master_worklist_by_phase.md への移管リンクがありません"
            )
        if "クローズ" not in head and "完了" not in head:
            errors.append(f"{rel}: 先頭 20 行にクローズ/完了バナーがありません")
    assert not errors, "統合済トラック文書のクローズバナー不備:\n" + "\n".join(errors)
