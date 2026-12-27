#!/usr/bin/env python3
"""AN-07: 保存済み standing_questions の CI 分野葉を CI_VICTIM_SECTORS (8 分野) へ更新する。

既定は dry-run (差分表示のみ)。``--apply`` を付けたときだけ ``config_store.save_config`` で
新版を保存する。``frame_id`` と ``slots`` は触らないため ``situation_id`` は不変。
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.assessment.question_store import QUESTIONS_KEY
from src.cti.vocab_sets import CI_VICTIM_SECTORS
from src.storage.config_store import get_config, save_config

_SAVE_NOTE = "CI 分野に critical_infra を追加、transportation を削除"


def rewrite_ci_sector_leaves(
    node: Any,
    *,
    target_sectors: list[str] | None = None,
) -> tuple[Any, list[tuple[list[str], list[str]]]]:
    """evidence_condition 内の ``victim_sector`` × ``in`` の葉だけを再帰的に差し替える。"""
    target = list(CI_VICTIM_SECTORS) if target_sectors is None else list(target_sectors)
    changes: list[tuple[list[str], list[str]]] = []

    def _walk(obj: Any) -> Any:
        if isinstance(obj, dict):
            if obj.get("property") == "victim_sector" and obj.get("op") == "in":
                old = list(obj.get("value") or [])
                if old != target:
                    changes.append((old, target))
                    return {**obj, "value": list(target)}
                return dict(obj)
            return {k: _walk(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_walk(x) for x in obj]
        return obj

    return _walk(copy.deepcopy(node)), changes


def update_questions(
    questions: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """全問いの evidence_condition を更新し、(更新後一覧, 差分一覧) を返す。"""
    updated: list[dict[str, Any]] = []
    diffs: list[dict[str, Any]] = []
    for idx, q in enumerate(questions):
        cond = q.get("evidence_condition")
        if cond is None:
            updated.append(copy.deepcopy(q))
            continue
        new_cond, changes = rewrite_ci_sector_leaves(cond)
        new_q = copy.deepcopy(q)
        new_q["evidence_condition"] = new_cond
        updated.append(new_q)
        if changes:
            diffs.append(
                {
                    "index": idx,
                    "situation_id": q.get("situation_id"),
                    "changes": [{"old": old, "new": new} for old, new in changes],
                }
            )
    return updated, diffs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="DB config_store に新版を保存する")
    parser.add_argument("--db", type=Path, default=None, help="SQLite パス (未指定時は環境既定)")
    args = parser.parse_args(argv)

    raw = get_config(QUESTIONS_KEY, db_path=args.db)
    if not isinstance(raw, list):
        print(f"standing_questions が見つかりません (type={type(raw).__name__})")
        return 1

    updated, diffs = update_questions(raw)
    print(f"対象問い: {len(raw)} 件 / 変更あり: {len(diffs)} 件")
    for d in diffs:
        print(json.dumps(d, ensure_ascii=False))

    if not args.apply:
        print("dry-run のため保存していません (--apply で保存)。")
        return 0
    if not diffs:
        print("差分がないため保存をスキップしました。")
        return 0

    version = save_config(QUESTIONS_KEY, updated, note=_SAVE_NOTE, db_path=args.db)
    print(f"保存完了: {QUESTIONS_KEY} v{version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
