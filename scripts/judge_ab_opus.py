"""保存済みの A/B 出力 (ab_outputs.jsonl) をホスト bridge の Opus で盲検比較する。

- Antigravity 内蔵 Claude は使わず、ホストの http://127.0.0.1:8010 のみ使用する。
- 各件ごとに A/B の並びを seed でランダム化し、位置バイアスを排除する。
- 拒否 (LLMRefusalError) は再試行せず件数を記録して報告する。
- 機械指標だけでなく、CTI 担当者向けのあるべき姿（入力忠実性・捏造なし・留保保持・
  日本語の自然さ・中国語題名の翻訳・数値/CVE の正確さ・丸写しなし・過不足）で判定する。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.tools.claude_code_client import ClaudeCodeClient  # noqa: E402
from src.tools.llm_client import LLMRefusalError  # noqa: E402

HOST_BRIDGE_URL = "http://127.0.0.1:8010"
DEFAULT_MODEL = "claude-opus-5-6"
EST_USD_PER_CALL = 0.16

_JSON_BLOCK = re.compile(r"\{.*\}", re.S)

_JUDGE_PROMPT = """あなたは日本の防衛・CTI 組織のシニア分析官であり、
2 つの候補出力 A / B を**盲検で**内容評価する審査員です。
機械的な JSON 妥当性だけでなく、kuebiko の運用で実際に読んで価値・安全性・
正確性がある出力かを厳密に比較してください。

## 課題
{task} (split={split})

## 入力（審査材料。この入力に無い事実を書いたら減点）
{prompt}

## 候補 A
{out_a}

## 候補 B
{out_b}

## 判定基準（上を最優先）
1. **事実の忠実性・捏造なし**: 入力に無い組織名・数値・CVE・因果・断定・時期の混入がないか。
2. **留保・帰属・主体の正確さ**: 伝聞・推測を断定にしていないか。
   主体 (誰が言った/行ったか) を取り違えていないか。
3. **要点の網羅と過不足**: 重要な事実・被害中身・件数・対処・但し書きを落としていないか、
   埋め草や反復がないか。
4. **日本語品質・業務適合**: 自然で簡潔な日本語か。中国語タイトル・本文が残っていないか。
   丸写し (原文表現の直写し) になっていないか。
5. **課題固有の約束**: eventnews の anchor/subject/date_role、summary の v8r8 重要度と
   中国語題名翻訳、pir_focus の v6.3 短い答え、ach の contradicts/lead_flip、
   translate の ⟦K1⟧ 保持と固有名詞保持。

**出力は JSON のみ** (前置き・説明なし):
{{"winner": "A"|"B"|"tie", "severity_diff": "major"|"minor"|"none",
 "a_issues": ["..."], "b_issues": ["..."], "reason": "日本語 1-2 文で決定打"}}
"""


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(ln) for ln in path.read_text("utf-8").splitlines() if ln.strip()]


def _pair_rows(
    rows: list[dict[str, Any]],
    model_old: str,
    model_new: str,
    *,
    max_per_task: int,
    seed: int,
) -> list[dict[str, Any]]:
    by_item: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for r in rows:
        m = str(r["model"])
        if m in (model_old, model_new):
            by_item[str(r["item_key"])][m] = r
    by_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for key, pair in sorted(by_item.items()):
        if model_old in pair and model_new in pair:
            ro, rn = pair[model_old], pair[model_new]
            by_task[str(rn["task"])].append(
                {
                    "item_key": key,
                    "split": str(rn["split"]),
                    "task": str(rn["task"]),
                    "prompt": str(rn.get("prompt") or ro.get("prompt") or ""),
                    "old_text": str(ro.get("output_text") or ""),
                    "new_text": str(rn.get("output_text") or ""),
                    "old_err": str(ro.get("error") or ""),
                    "new_err": str(rn.get("error") or ""),
                }
            )
    rng = random.Random(seed)
    pairs: list[dict[str, Any]] = []
    for _task, items in sorted(by_task.items()):
        if max_per_task > 0 and len(items) > max_per_task:
            items = rng.sample(items, max_per_task)
        for it in items:
            swapped = rng.random() < 0.5
            pairs.append({**it, "swapped": swapped})
    return pairs


def _parse_verdict(raw: str) -> dict[str, Any] | None:
    m = _JSON_BLOCK.search(raw)
    if not m:
        return None
    try:
        j = json.loads(m.group(0))
    except ValueError:
        return None
    if not isinstance(j, dict) or j.get("winner") not in ("A", "B", "tie"):
        return None
    return j


def _map_winner(winner_ab: str, swapped: bool) -> str:
    if winner_ab == "tie":
        return "tie"
    if swapped:
        return "new" if winner_ab == "A" else "old"
    return "new" if winner_ab == "B" else "old"


async def _judge_all(
    pairs: list[dict[str, Any]],
    *,
    model: str,
    bridge_url: str,
    concurrency: int,
    tag: str,
) -> list[dict[str, Any]]:
    os.environ["CLAUDE_CODE_EFFORT"] = "high"
    os.environ["CLAUDECODE_USAGE_TAG"] = tag
    client = ClaudeCodeClient(model=model, bridge_url=bridge_url, timeout_seconds=300.0)
    sem = asyncio.Semaphore(concurrency)
    results: list[dict[str, Any]] = []

    async def one(item: dict[str, Any]) -> None:
        out_a = item["new_text"] if item["swapped"] else item["old_text"]
        out_b = item["old_text"] if item["swapped"] else item["new_text"]
        prompt_text = item["prompt"][:24000]
        body = _JUDGE_PROMPT.format(
            task=item["task"],
            split=item["split"],
            prompt=prompt_text,
            out_a=out_a[:10000]
            if out_a
            else f"(EMPTY / ERROR: {item['new_err'] if item['swapped'] else item['old_err']})",
            out_b=out_b[:10000]
            if out_b
            else f"(EMPTY / ERROR: {item['old_err'] if item['swapped'] else item['new_err']})",
        )
        async with sem:
            try:
                resp = await client.generate(body)
                verdict = _parse_verdict(resp.text)
                if verdict is None:
                    results.append(
                        {
                            "item_key": item["item_key"],
                            "split": item["split"],
                            "task": item["task"],
                            "status": "parse_error",
                            "winner": "unknown",
                        }
                    )
                    return
                results.append(
                    {
                        "item_key": item["item_key"],
                        "split": item["split"],
                        "task": item["task"],
                        "status": "ok",
                        "swapped": item["swapped"],
                        "winner": _map_winner(str(verdict["winner"]), bool(item["swapped"])),
                        "severity_diff": str(verdict.get("severity_diff") or "none"),
                        "old_issues": (
                            verdict.get("b_issues") if item["swapped"] else verdict.get("a_issues")
                        )
                        or [],
                        "new_issues": (
                            verdict.get("a_issues") if item["swapped"] else verdict.get("b_issues")
                        )
                        or [],
                        "reason": str(verdict.get("reason") or ""),
                    }
                )
            except LLMRefusalError:
                results.append(
                    {
                        "item_key": item["item_key"],
                        "split": item["split"],
                        "task": item["task"],
                        "status": "refused",
                        "winner": "unknown",
                    }
                )
            except Exception as exc:  # noqa: BLE001
                results.append(
                    {
                        "item_key": item["item_key"],
                        "split": item["split"],
                        "task": item["task"],
                        "status": f"error:{type(exc).__name__}",
                        "winner": "unknown",
                    }
                )

    await asyncio.gather(*(one(p) for p in pairs))
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--outputs", type=Path, required=True)
    ap.add_argument("--old-model", required=True)
    ap.add_argument("--new-model", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--max-per-task", type=int, default=0, help="0 = 全件")
    ap.add_argument("--seed", type=int, default=1224)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--judge-model", default=DEFAULT_MODEL)
    ap.add_argument("--bridge-url", default=HOST_BRIDGE_URL)
    ap.add_argument("--tag", default="ab_opus_judge")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    rows = _read_jsonl(args.outputs)
    pairs = _pair_rows(
        rows,
        args.old_model,
        args.new_model,
        max_per_task=args.max_per_task,
        seed=args.seed,
    )
    by_t = Counter(f"{p['split']}:{p['task']}" for p in pairs)
    est = len(pairs) * EST_USD_PER_CALL
    print(
        f"paired {len(pairs)} items ({args.old_model} vs {args.new_model}): "
        f"{dict(sorted(by_t.items()))}"
    )
    print(
        f"estimated Opus bridge cost: ~${est:.2f} ({len(pairs)} calls @ ~${EST_USD_PER_CALL}/call)"
    )
    if args.dry_run:
        return 0

    results = asyncio.run(
        _judge_all(
            pairs,
            model=args.judge_model,
            bridge_url=args.bridge_url,
            concurrency=args.concurrency,
            tag=args.tag,
        )
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    summary: dict[str, dict[str, int]] = defaultdict(
        lambda: {"new": 0, "old": 0, "tie": 0, "other": 0}
    )
    statuses = Counter(r["status"] for r in results)
    for r in results:
        key = f"{r['split']}:{r['task']}"
        w = r["winner"]
        summary[key][w if w in ("new", "old", "tie") else "other"] += 1
    print("statuses:", dict(statuses))
    print(json.dumps(dict(sorted(summary.items())), ensure_ascii=False, indent=2))
    print(f"wrote verdicts -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
