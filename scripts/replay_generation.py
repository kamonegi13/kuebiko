#!/usr/bin/env python3
"""M14: 2 つの設定 (A / B) でプロンプトを再構成し、再現確認・比較再生を行う CLI。

使い方 (プロンプト再現確認・LLM 呼び出しなし):
    uv run python scripts/replay_generation.py --step event_news --input items.jsonl \\
        --a "" --b "" --dry-run --out data/eval/replay/dryrun_check
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from src.replay.variants import REPLAY_STEPS


def parse_env_spec(spec: str) -> dict[str, str]:
    """``KEY1=VAL1,KEY2=VAL2`` または空白区切り ``KEY=VAL`` 文字列を辞書へ変換する。"""
    out: dict[str, str] = {}
    cleaned = spec.strip()
    if not cleaned:
        return out
    tokens = [t.strip() for chunk in cleaned.split(",") for t in chunk.split() if t.strip()]
    for tok in tokens:
        if "=" not in tok:
            raise ValueError(f"expected KEY=VAL in env spec, got {tok!r}")
        k, v = tok.split("=", 1)
        out[k.strip()] = v.strip()
    return out


@contextmanager
def scoped_env(overrides: Mapping[str, str]) -> Iterator[None]:
    """指定キーのみ一時的に ``os.environ`` へ適用し、終了時に厳密に復元する。"""
    previous: dict[str, str | None] = {k: os.environ.get(k) for k in overrides}
    try:
        for k, v in overrides.items():
            os.environ[k] = v
        yield
    finally:
        for k, prev in previous.items():
            if prev is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = prev


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_arm_prompts(
    step_name: str,
    items: Sequence[Mapping[str, Any]],
    *,
    env_a: Mapping[str, str],
    env_b: Mapping[str, str],
) -> list[dict[str, Any]]:
    """全品目について設定 A と B のプロンプトを組み立て、SHA-256 と一致結果を返す。"""
    if step_name not in REPLAY_STEPS:
        raise KeyError(f"unknown replay step: {step_name!r}")
    spec = REPLAY_STEPS[step_name]
    results: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        item_key = str(item.get("item_key") or item.get("item_id") or f"item-{idx}")
        inp = item.get("input_json") if isinstance(item.get("input_json"), Mapping) else item
        with scoped_env(env_a):
            prompt_a = spec.rebuild(inp)
        with scoped_env(env_b):
            prompt_b = spec.rebuild(inp)
        saved_prompt = item.get("saved_prompt")
        saved_match: bool | None = None
        if isinstance(saved_prompt, str):
            saved_match = prompt_a == saved_prompt
        results.append(
            {
                "item_key": item_key,
                "sha_a": sha256_text(prompt_a),
                "sha_b": sha256_text(prompt_b),
                "a_equals_b": prompt_a == prompt_b,
                "saved_exact_match": saved_match,
                "prompt_a_chars": len(prompt_a),
                "prompt_b_chars": len(prompt_b),
                "prompt_a": prompt_a,
                "prompt_b": prompt_b,
            }
        )
    return results


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="M14 A/B prompt rebuild and replay runner.")
    p.add_argument("--step", required=True, choices=sorted(REPLAY_STEPS))
    p.add_argument("--input", required=True, help="JSONL file of replay items")
    p.add_argument("--a", default="", help="Env overrides for arm A (KEY=VAL,...)")
    p.add_argument("--b", default="", help="Env overrides for arm B (KEY=VAL,...)")
    p.add_argument("--n", type=int, default=0, help="Limit number of items (0 = all)")
    p.add_argument("--out", required=True, help="Output directory")
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Rebuild prompts only (no LLM calls); verify reproduction & A-vs-B diff",
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    items = _load_jsonl(Path(args.input))
    if args.n > 0:
        items = items[: args.n]
    env_a = parse_env_spec(args.a)
    env_b = parse_env_spec(args.b)
    rebuilt = build_arm_prompts(args.step, items, env_a=env_a, env_b=env_b)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    saved_checked = [r for r in rebuilt if r["saved_exact_match"] is not None]
    saved_matched = sum(1 for r in saved_checked if r["saved_exact_match"])
    identical_ab = sum(1 for r in rebuilt if r["a_equals_b"])

    summary: dict[str, Any] = {
        "step": args.step,
        "count": len(rebuilt),
        "env_a": env_a,
        "env_b": env_b,
        "a_equals_b_count": identical_ab,
        "saved_checked": len(saved_checked),
        "saved_exact_match_count": saved_matched,
        "saved_exact_match_rate": (saved_matched / len(saved_checked)) if saved_checked else None,
        "dry_run": bool(args.dry_run),
    }
    (out_dir / "report.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    with (out_dir / "pairs.jsonl").open("w", encoding="utf-8") as fh:
        for row in rebuilt:
            rec = {k: v for k, v in row.items() if k not in ("prompt_a", "prompt_b")}
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    print(json.dumps(summary, ensure_ascii=False))
    if saved_checked and (saved_matched / len(saved_checked)) < 0.80:
        print("ERROR: reproduction rate below 0.80", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
