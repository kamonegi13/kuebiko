#!/usr/bin/env python3
"""pair_judge_v3 の学習特徴から種別対 4 列だけを新しい S モデルの種別で差し替える (LM-09)。

使い方:
  uv run python scripts/restamp_pair_features.py ids \\
      --base data/eval/pair_judge_v2/features.jsonl --out data/eval/pair_judge_v2/ids.json
  uv run python scripts/restamp_pair_features.py kinds \\
      --ids data/eval/pair_judge_v2/ids.json --model kuebiko-sft:s27det28c \\
      --out data/eval/pair_judge_v2/kinds_s27det28c.jsonl
  uv run python scripts/restamp_pair_features.py apply \\
      --base data/eval/pair_judge_v2/features.jsonl \\
      --kinds data/eval/pair_judge_v2/kinds_s27det28c.jsonl \\
      --kinds-model kuebiko-sft:s27det28c \\
      --out data/eval/pair_judge_v2/features_s27.jsonl
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.eventnews.event_kind import kind_pair_features  # noqa: E402
from src.eventnews.pair_features import FEATURE_NAMES  # noqa: E402

KIND_COLUMN_NAMES: tuple[str, ...] = (
    "kind_same",
    "kind_advisory_vs_incident",
    "kind_roundup_one",
    "kind_stats_one",
)
KIND_COLUMN_INDICES: tuple[int, ...] = tuple(FEATURE_NAMES.index(n) for n in KIND_COLUMN_NAMES)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]


def extract_ids(base: Path, out: Path) -> list[str]:
    """``features.jsonl`` の全行の ``key`` から重複無しの記事 ID を昇順で書き出す。"""
    ids: set[str] = set()
    for row in _read_jsonl(base):
        key = str(row["key"])
        a, b = key.split("|", 1)
        ids.add(a)
        ids.add(b)
    ordered = sorted(ids)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(ordered, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return ordered


def load_kinds(path: Path, *, expected_model: str) -> dict[str, str]:
    """種別 jsonl を読み込み、全行の ``model`` が ``expected_model`` と一致することを検証する。"""
    kinds: dict[str, str] = {}
    bad_models: set[str] = set()
    for row in _read_jsonl(path):
        got_model = str(row.get("model", ""))
        if got_model != expected_model:
            bad_models.add(got_model)
        kinds[str(row["article_id"])] = str(row["kind"])
    if bad_models:
        raise ValueError(
            f"kinds ファイルに期待と違う model が混在しています: expected={expected_model!r}, "
            f"got={sorted(bad_models)}"
        )
    return kinds


def apply_kinds(base: Path, kinds_path: Path, *, kinds_model: str, out: Path) -> int:
    """``features.jsonl`` の種別対 4 列だけを差し替えて ``out`` に書き出す。"""
    kinds = load_kinds(kinds_path, expected_model=kinds_model)
    rows = _read_jsonl(base)
    missing: set[str] = set()
    for row in rows:
        a, b = str(row["key"]).split("|", 1)
        if a not in kinds:
            missing.add(a)
        if b not in kinds:
            missing.add(b)
    if missing:
        raise ValueError(
            f"種別が欠けている記事が {len(missing)} 件あります (先頭 5 件: {sorted(missing)[:5]})"
        )

    out_lines: list[str] = []
    for row in rows:
        a, b = str(row["key"]).split("|", 1)
        x = list(row["x"])
        vals = kind_pair_features(kinds[a], kinds[b])
        for idx, val in zip(KIND_COLUMN_INDICES, vals, strict=True):
            x[idx] = val
        updated = {**row, "x": x}
        out_lines.append(json.dumps(updated, ensure_ascii=False))

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(out_lines) + ("\n" if out_lines else ""), encoding="utf-8")
    return len(out_lines)


def relabel_kinds_from_ids(ids_path: Path, *, model: str, out: Path) -> int:
    """``s_switch_retrain._relabel_kinds`` で記事 ID 一覧の種別を付け直す (再開可)。"""
    from scripts.s_switch_retrain import _relabel_kinds

    raw_ids = json.loads(ids_path.read_text(encoding="utf-8"))
    ids = [str(i) for i in raw_ids]
    return asyncio.run(_relabel_kinds(model, ids, out))


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="pair_judge_v3 の種別対 4 列だけを差し替える")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ids = sub.add_parser("ids")
    p_ids.add_argument("--base", type=Path, required=True)
    p_ids.add_argument("--out", type=Path, required=True)

    p_kinds = sub.add_parser("kinds")
    p_kinds.add_argument("--ids", type=Path, required=True)
    p_kinds.add_argument("--model", required=True)
    p_kinds.add_argument("--out", type=Path, required=True)

    p_apply = sub.add_parser("apply")
    p_apply.add_argument("--base", type=Path, required=True)
    p_apply.add_argument("--kinds", type=Path, required=True)
    p_apply.add_argument("--kinds-model", required=True)
    p_apply.add_argument("--out", type=Path, required=True)

    args = ap.parse_args(argv)
    if args.cmd == "ids":
        ordered = extract_ids(args.base, args.out)
        print(f"extracted {len(ordered)} unique article ids -> {args.out}")
        return 0
    if args.cmd == "kinds":
        n = relabel_kinds_from_ids(args.ids, model=args.model, out=args.out)
        print(f"relabeled {n} articles with {args.model} -> {args.out}")
        return 0
    try:
        n = apply_kinds(args.base, args.kinds, kinds_model=args.kinds_model, out=args.out)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"restamped {n} feature rows ({args.kinds_model}) -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
