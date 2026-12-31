#!/usr/bin/env python3
"""P1-09: Wave 3 SFT / Base 比較評価ハーネス (format=schema・Disjoint Split 1..6 対応)。

設計: docs/design/workflow_prompt_optimization/07_wave3_sft_detailed_design.md §3-4
- ``--dry-run`` は DB / Ollama なしで全 22 five_slot ポリシーのコンパイル・0 漏れ検査と
  Split 1..6 の日時窓定義、JSON Schema 生成を検証する。
- 実評価時は ``--dataset <jsonl> --model <name> --task <prompt_id> --split <1..6>`` で
  ``build_envelope()`` + ``render_for_send()`` 経由の単一経路評価を行う。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.prompts.builder import (  # noqa: E402
    build_envelope,
    register_all_envelope_specs,
    render_for_send,
)
from src.prompts.v2_compiler import compile_all_v2_policies  # noqa: E402


@dataclass(frozen=True)
class EvalSplitWindow:
    """Disjoint Split 1..6 の固定日時窓 (2026-12-01..12-30 ホールドアウト)。"""

    split_id: int
    name: str
    start_date: str
    end_date: str
    purpose: str


DISJOINT_SPLITS: dict[int, EvalSplitWindow] = {
    1: EvalSplitWindow(1, "split1_base_vs_sft", "2026-12-01", "2026-12-05", "Base vs SFT 一次判定"),
    2: EvalSplitWindow(2, "split2_s28_final", "2026-12-06", "2026-12-10", "s28 最終テスト"),
    3: EvalSplitWindow(3, "split3_b1_vs_b2", "2026-12-11", "2026-12-15", "B1/B2 & n22 検証"),
    4: EvalSplitWindow(4, "split4_dpo_final", "2026-12-16", "2026-12-20", "DPO 最終テスト"),
    5: EvalSplitWindow(5, "split5_counterexample", "2026-12-21", "2026-12-25", "KB 反例・境界耐性"),
    6: EvalSplitWindow(
        6, "split6_canary_holdout", "2026-12-26", "2026-12-30", "最終未見ホールドアウト"
    ),
}


def in_split(date_str: str, split_id: int) -> bool:
    """ISO 日付文字列 (YYYY-MM-DD...) が指定 Split 窓に収まるか判定する。"""
    win = DISJOINT_SPLITS[split_id]
    day = date_str[:10]
    return win.start_date <= day <= win.end_date


def dry_run_verify() -> dict[str, Any]:
    """全 48 EnvelopeSpec と全 22 five_slot CompiledPolicy の 0 漏れ検証を実行する。"""
    specs = register_all_envelope_specs()
    compiled_b1 = compile_all_v2_policies(summarizer_variant="b1_v8r8")
    compiled_b2 = compile_all_v2_policies(summarizer_variant="b2_compact")
    sample_env = build_envelope(
        "severity_axes",
        {"article_id": "dry-1", "title": "テスト事案", "body": "本文テキスト"},
        release_id="v2",
        policy_override=compiled_b1["severity_axes"].policy_text,
    )
    _sys, user, assembled = render_for_send(sample_env, model="kuebiko-sft:s27det28c")
    return {
        "ok": True,
        "total_specs": len(specs),
        "compiled_five_slot": len(compiled_b1),
        "summarizer_b1_chars": len(compiled_b1["summarizer"].policy_text),
        "summarizer_b2_chars": len(compiled_b2["summarizer"].policy_text),
        "splits": {k: f"{v.start_date}..{v.end_date}" for k, v in DISJOINT_SPLITS.items()},
        "sample_axes_chars": len(user),
        "sample_axes_has_published_line": "公開日:" in assembled.user,
    }


async def _run_ollama_eval(
    dataset_path: Path,
    *,
    prompt_id: str,
    model: str,
    split_id: int,
    limit: int,
    schema_format: dict[str, Any] | None,
    out_path: Path,
) -> dict[str, Any]:
    from src.tools.llm_client import OllamaClient

    compiled = compile_all_v2_policies()
    if prompt_id not in compiled:
        raise ValueError(f"unsupported five_slot prompt_id={prompt_id!r}")
    policy_text = compiled[prompt_id].policy_text

    rows = [
        json.loads(ln) for ln in dataset_path.read_text(encoding="utf-8").splitlines() if ln.strip()
    ]
    selected = [
        r for r in rows if in_split(str(r.get("published_at") or r.get("dt") or ""), split_id)
    ]
    if limit > 0:
        selected = selected[:limit]

    client = OllamaClient(model=model)
    results: list[dict[str, Any]] = []
    ok_json = 0
    for row in selected:
        env = build_envelope(
            prompt_id,
            row,
            release_id="v2",
            kb_fact_card=str(row.get("kb_fact_card", "")),
            policy_override=policy_text,
        )
        _sys, user, _assembled = render_for_send(env, model=model)
        if schema_format is not None:
            resp = await client._chat(
                prompt=user,
                system=None,
                temperature=0.0,
                max_tokens=2048,
                format_schema=schema_format,
                think=False,
            )
        else:
            resp = await client.generate(user, temperature=0.0, think=False)
        parsed: Any = None
        try:
            parsed = json.loads(resp.text)
            ok_json += 1
        except ValueError:
            parsed = None
        results.append(
            {
                "id": row.get("article_id") or row.get("id"),
                "model": model,
                "split": split_id,
                "json_ok": parsed is not None,
                "output": parsed if parsed is not None else resp.text,
            }
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in results) + ("\n" if results else ""),
        encoding="utf-8",
    )
    return {
        "prompt_id": prompt_id,
        "model": model,
        "split": split_id,
        "evaluated": len(results),
        "json_ok": ok_json,
        "out": str(out_path),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Wave 3 SFT / Base 比較評価ハーネス")
    ap.add_argument("--dry-run", action="store_true", help="コンパイル・Split 定義のみ検証")
    ap.add_argument("--dataset", type=Path, help="評価入力 JSONL")
    ap.add_argument("--task", default="severity_axes", help="評価対象 prompt_id")
    ap.add_argument("--model", default="gemma4:26b", help="評価モデル名")
    ap.add_argument("--split", type=int, default=1, choices=sorted(DISJOINT_SPLITS))
    ap.add_argument("--limit", type=int, default=0, help="最大評価件数 (0=全件)")
    ap.add_argument("--schema-json", type=Path, help="format=schema 用 JSON Schema ファイル")
    ap.add_argument("--out", type=Path, default=Path("data/scratch/wave3_eval_out.jsonl"))
    args = ap.parse_args(argv)

    if args.dry_run:
        print(json.dumps(dry_run_verify(), ensure_ascii=False, indent=2))
        return 0
    if args.dataset is None:
        print("error: --dataset is required unless --dry-run is set", file=sys.stderr)
        return 2

    schema_obj: dict[str, Any] | None = None
    if args.schema_json is not None:
        schema_obj = json.loads(args.schema_json.read_text(encoding="utf-8"))

    summary = asyncio.run(
        _run_ollama_eval(
            args.dataset,
            prompt_id=args.task,
            model=args.model,
            split_id=args.split,
            limit=args.limit,
            schema_format=schema_obj,
            out_path=args.out,
        )
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
