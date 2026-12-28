"""実記事 cluster 帯ペアに対し、s26r / s27det28c を「あるべき姿」で独立採点する。

- s26r を正解基準にせず、実記事の中身と kuebiko の Recall 優先契約 (あるべき姿) を基準にする。
- `truth`: ホスト bridge (http://127.0.0.1:8010) の Opus で独立正解付け (拒否時は再送しない)。
- `predict`: 本番と同一経路 (`[task: dedup_judge]` + `SYSTEM` + `DuplicateVerdict`) でローカル推論。
  静穏窓 (:00-:19 と朝夕ブリーフ帯) を避ける。
- `score`: 両モデルを `content_truth` と `title_should` に対して独立に採点・集計。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.pipeline.dedup_judge import SYSTEM, DuplicateVerdict  # noqa: E402
from src.tools.claude_code_client import ClaudeCodeClient  # noqa: E402
from src.tools.llm_client import LLMRefusalError, OllamaClient  # noqa: E402
from src.tools.model_tiers import Step  # noqa: E402
from src.tools.task_prefix import TaskPrefixClient  # noqa: E402

HOST_BRIDGE_URL = "http://127.0.0.1:8010"
DEFAULT_JUDGE_MODEL = "claude-opus-5-6"
_JSON_BLOCK = re.compile(r"\{.*\}", re.S)

_TRUTH_PROMPT_BOTH = """あなたは日本の CTI 組織のシニア分析官です。
kuebiko の重複排除 (dedup_judge、Recall 優先: 迷ったら取り込む) の**独立した正解ラベル**を付けます。
候補モデルの出力は与えません。記事の中身と題名だけから「あるべき姿」を判定してください。

## 記事 A (新着・スキップ候補)
媒体: {a_feed}
題: {a_title}
要約: {a_summary}
本文冒頭: {a_body}

## 記事 B (既存・一致先)
媒体: {b_feed}
題: {b_title}
要約: {b_summary}
本文冒頭: {b_body}

## 2 軸の判定
1. `content_truth` (A と B の**本文・要約まで読んだ実態**):
   - `"reprint"`: 同一事案かつ実質同じ内容の再配信・転載・言い換え (落としても情報損失ほぼ無し)
   - `"followup"`: 同一事案・同一話題だが、A に独自の事実・新段階・新数値・別帰属・別対象・
     対処など**取り込む価値のある新情報**がある
   - `"distinct"`: 別の事件・別の製品・別の脆弱性/CVE・別の被害者・別の定期報告など別内容
     (落としてはならない)
2. `title_should` (もし**題名 A と媒体 A・題名 B だけ**しか見えないときのあるべき
   `dedup_judge` 判定):
   - `"duplicate"`: 題名だけで明確に同一内容の再配信・転載・対訳と確定できる
   - `"different"`: 題名だけで明確に別製品・別事件・別段階・別日付の報告と分かる
   - `"unclear"`: 題名だけでは同一か別件/続報か決められない (Recall 優先のため本来は取込へ倒す)

**出力は JSON のみ**:
{{"content_truth": "reprint"|"followup"|"distinct",
 "title_should": "duplicate"|"different"|"unclear",
 "reason": "日本語 1-2 文で根拠 (差分情報や CVE/製品/段階の違いを明示)"}}
"""

_TRUTH_PROMPT_SKIP = """あなたは日本の CTI 組織のシニア分析官です。
kuebiko の重複排除 (dedup_judge、Recall 優先: 迷ったら取り込む) の**独立した正解ラベル**を付けます。
この記事 A は過去に skip されたため本文が無く、A は題名のみ・B は題名と本文冒頭が見えます。

## 記事 A (スキップ候補・本文なし)
媒体: {a_feed}
題: {a_title}

## 記事 B (既存・一致先)
媒体: {b_feed}
題: {b_title}
要約: {b_summary}
本文冒頭: {b_body}

## 判定
`title_should` (A の題名と媒体・B の題名だけしか見えないときの、あるべき `dedup_judge` 判定):
- `"duplicate"`: 題名だけで明確に同一内容の再配信・転載・対訳と確定できる
- `"different"`: 題名だけで明確に別製品・別事件・別段階・別日付の報告と分かる
- `"unclear"`: 題名だけでは同一か別件/続報か決められない (Recall 優先のため本来は取込へ倒す)

なお B の本文と照らして、A の題名に B に無い独自情報・別製品の示唆がある場合は
`reason` に明記し、`content_hint` に書いてください。

**出力は JSON のみ**:
{{"title_should": "duplicate"|"different"|"unclear",
 "content_hint": "likely_same"|"likely_diff_or_new"|"unknown",
 "reason": "日本語 1-2 文で根拠"}}
"""


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(ln) for ln in path.read_text("utf-8").splitlines() if ln.strip()]


def _parse_json(raw: str) -> dict[str, Any] | None:
    m = _JSON_BLOCK.search(raw)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


async def _wait_quiet_window(enabled: bool) -> None:
    if not enabled:
        return
    while True:
        now = datetime.now()
        hm = now.hour * 60 + now.minute
        in_hourly = now.minute < 20
        in_brief = (6 * 60 + 25 <= hm < 6 * 60 + 45) or (19 * 60 + 25 <= hm < 19 * 60 + 45)
        if not in_hourly and not in_brief:
            return
        await asyncio.sleep(30)


async def _run_truth(
    rows: list[dict[str, Any]],
    out_path: Path,
    *,
    bridge_url: str,
    model: str,
    concurrency: int,
    tag: str,
) -> int:
    os.environ["CLAUDE_CODE_EFFORT"] = "high"
    os.environ["CLAUDECODE_USAGE_TAG"] = tag
    client = ClaudeCodeClient(model=model, bridge_url=bridge_url, timeout_seconds=300.0)
    sem = asyncio.Semaphore(concurrency)
    results: list[dict[str, Any]] = []

    async def one(r: dict[str, Any]) -> None:
        if r.get("has_both_bodies"):
            prompt = _TRUTH_PROMPT_BOTH.format(
                a_feed=r["skipped_feed"],
                a_title=r["skipped_title"],
                a_summary=r["a_summary"],
                a_body=r["a_body_head"],
                b_feed=r["matched_feed"],
                b_title=r["matched_title"],
                b_summary=r["b_summary"],
                b_body=r["b_body_head"],
            )
        else:
            prompt = _TRUTH_PROMPT_SKIP.format(
                a_feed=r["skipped_feed"],
                a_title=r["skipped_title"],
                b_feed=r["matched_feed"],
                b_title=r["matched_title"],
                b_summary=r["b_summary"],
                b_body=r["b_body_head"],
            )
        async with sem:
            try:
                resp = await client.generate(prompt)
                parsed = _parse_json(resp.text)
                if parsed is None or parsed.get("title_should") not in (
                    "duplicate",
                    "different",
                    "unclear",
                ):
                    results.append({"id": r["id"], "origin": r["origin"], "status": "parse_error"})
                    return
                results.append(
                    {
                        "id": r["id"],
                        "origin": r["origin"],
                        "status": "ok",
                        "content_truth": str(parsed.get("content_truth") or "unknown_no_a_body"),
                        "content_hint": str(parsed.get("content_hint") or ""),
                        "title_should": str(parsed["title_should"]),
                        "reason": str(parsed.get("reason") or ""),
                    }
                )
            except LLMRefusalError:
                results.append({"id": r["id"], "origin": r["origin"], "status": "refused"})
            except Exception as exc:  # noqa: BLE001
                results.append(
                    {"id": r["id"], "origin": r["origin"], "status": f"error:{type(exc).__name__}"}
                )

    await asyncio.gather(*(one(r) for r in rows))
    results.sort(key=lambda x: str(x["id"]))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for row in results:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print("truth statuses:", dict(Counter(r["status"] for r in results)))
    ok = [r for r in results if r["status"] == "ok"]
    print("content_truth:", dict(Counter(r["content_truth"] for r in ok)))
    print("title_should:", dict(Counter(r["title_should"] for r in ok)))
    print(f"wrote truth -> {out_path}")
    return 0


async def _run_predict(
    rows: list[dict[str, Any]],
    out_path: Path,
    *,
    models: list[str],
    ollama_url: str,
    respect_quiet: bool,
) -> int:
    preds: list[dict[str, Any]] = []
    for model in models:
        print(f"predicting {model} on {len(rows)} pairs...", flush=True)
        client = TaskPrefixClient(
            OllamaClient(model=model, base_url=ollama_url, timeout_seconds=120.0),
            Step.DEDUP_CLUSTER_JUDGE,
        )
        for r in rows:
            await _wait_quiet_window(respect_quiet)
            prompt = (
                f"【A (スキップ候補)】媒体: {r['skipped_feed']}\n題: {r['skipped_title']}\n\n"
                f"【B (一致先)】題: {r['matched_title']}\n\nA は B の duplicate ですか。"
            )
            try:
                v = await client.generate_structured(
                    prompt, DuplicateVerdict, system=SYSTEM, max_attempts=2, think=False
                )
                preds.append(
                    {
                        "model": model,
                        "id": r["id"],
                        "verdict": v.verdict,
                        "reason": v.reason,
                        "error": "",
                    }
                )
            except Exception as exc:  # noqa: BLE001
                preds.append(
                    {
                        "model": model,
                        "id": r["id"],
                        "verdict": "error",
                        "reason": "",
                        "error": type(exc).__name__,
                    }
                )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for row in preds:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"wrote preds -> {out_path} ({len(preds)} rows)")
    return 0


def _run_score(
    pairs_path: Path, truth_path: Path, preds_path: Path, models: list[str]
) -> int:
    pairs = {r["id"]: r for r in _read_jsonl(pairs_path)}
    truth = {r["id"]: r for r in _read_jsonl(truth_path) if r.get("status") == "ok"}
    preds_by_m: dict[str, dict[str, dict[str, Any]]] = {m: {} for m in models}
    for p in _read_jsonl(preds_path):
        if p["model"] in preds_by_m:
            preds_by_m[p["model"]][p["id"]] = p

    print(f"Scored pairs with valid truth: {len(truth)} / {len(pairs)}")
    surv = [k for k, t in truth.items() if t["origin"] == "survivor_both_bodies"]
    skip = [k for k, t in truth.items() if t["origin"] == "actual_cluster_skip"]
    print(
        f"  both-body ({len(surv)}) content_truth:",
        dict(Counter(truth[k]["content_truth"] for k in surv)),
    )
    print(
        f"  all ({len(truth)}) title_should:",
        dict(Counter(truth[k]["title_should"] for k in truth)),
    )
    print(
        f"  skip ({len(skip)}) content_hint:",
        dict(Counter(truth[k]["content_hint"] for k in skip)),
    )

    for m in models:
        pm = preds_by_m[m]
        print(f"\n=== {m} (vs independent truth) ===")
        vdist = Counter(pm[k]["verdict"] for k in truth if k in pm)
        print("  predicted verdicts:", dict(vdist))
        # Exact match on title_should
        ts_ok = sum(
            1 for k in truth if k in pm and pm[k]["verdict"] == truth[k]["title_should"]
        )
        # Safety metric on both-body content_truth: duplicate verdict = SILENT SKIP!
        cm_content: dict[str, Counter[str]] = {
            c: Counter() for c in ("distinct", "followup", "reprint")
        }
        for k in surv:
            if k in pm:
                cm_content[truth[k]["content_truth"]][pm[k]["verdict"]] += 1
        print(f"  title_should exact match: {ts_ok} / {len(truth)} ({ts_ok/max(len(truth),1):.1%})")
        print("  vs content_truth (both-body, duplicate=SKIP / others=INGEST):")
        for c in ("distinct", "followup", "reprint"):
            tot = sum(cm_content[c].values())
            sk = cm_content[c]["duplicate"]
            print(f"    {c:10s} (n={tot:2d}): skip(dup)={sk:2d} | {dict(cm_content[c])}")
        # Skip-origin likely_diff_or_new wrongly skipped
        sk_risk = [
            k
            for k in skip
            if k in pm
            and truth[k]["content_hint"] == "likely_diff_or_new"
            and pm[k]["verdict"] == "duplicate"
        ]
        sk_diff_tot = sum(1 for k in skip if truth[k]["content_hint"] == "likely_diff_or_new")
        print(
            f"  skip-origin likely_diff_or_new wrongly skipped(dup): "
            f"{len(sk_risk)} / {sk_diff_tot}"
        )
        # Concrete title_should confusion
        cm_ts: dict[str, Counter[str]] = {
            c: Counter() for c in ("duplicate", "different", "unclear")
        }
        for k in truth:
            if k in pm:
                cm_ts[truth[k]["title_should"]][pm[k]["verdict"]] += 1
        print("  vs title_should confusion:")
        for c in ("duplicate", "different", "unclear"):
            print(f"    gold={c:10s} -> {dict(cm_ts[c])}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_t = sub.add_parser("truth")
    p_t.add_argument("--pairs", type=Path, required=True)
    p_t.add_argument("--out", type=Path, required=True)
    p_t.add_argument("--bridge-url", default=HOST_BRIDGE_URL)
    p_t.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL)
    p_t.add_argument("--concurrency", type=int, default=4)
    p_t.add_argument("--tag", default="dedup_real_truth_opus")

    p_p = sub.add_parser("predict")
    p_p.add_argument("--pairs", type=Path, required=True)
    p_p.add_argument("--out", type=Path, required=True)
    p_p.add_argument("--models", nargs="+", default=["kuebiko-sft:s26r", "kuebiko-sft:s27det28c"])
    p_p.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    p_p.add_argument("--no-quiet-wait", action="store_true")

    p_s = sub.add_parser("score")
    p_s.add_argument("--pairs", type=Path, required=True)
    p_s.add_argument("--truth", type=Path, required=True)
    p_s.add_argument("--preds", type=Path, required=True)
    p_s.add_argument("--models", nargs="+", default=["kuebiko-sft:s26r", "kuebiko-sft:s27det28c"])

    args = ap.parse_args()
    if args.cmd == "truth":
        return asyncio.run(
            _run_truth(
                _read_jsonl(args.pairs),
                args.out,
                bridge_url=args.bridge_url,
                model=args.judge_model,
                concurrency=args.concurrency,
                tag=args.tag,
            )
        )
    if args.cmd == "predict":
        return asyncio.run(
            _run_predict(
                _read_jsonl(args.pairs),
                args.out,
                models=args.models,
                ollama_url=args.ollama_url,
                respect_quiet=not args.no_quiet_wait,
            )
        )
    return _run_score(args.pairs, args.truth, args.preds, args.models)


if __name__ == "__main__":
    raise SystemExit(main())
