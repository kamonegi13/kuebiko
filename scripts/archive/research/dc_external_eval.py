"""discrepancy_check 再設計: 外部モデル (ホストの bridge 経由) を検証役・提案役に使った場合を測る。

- ``verify``: ``dc_verifier_probe`` の評価側の項目 (正例・負例・n20rd の提案) を、外部モデルに
  「食い違いか」と 1 件ずつ判定させる。入力は原文の 2 文だけ (ローカルの問いと同じ文面)。
- ``propose``: ``dc_proposer_eval`` と同じクラスタ・同じ文面で、外部モデルに提案を挙げさせる。
  出力は ``proposals_<arm>.jsonl`` に同じ形で書くので、
  採点と集計は ``dc_proposer_eval`` をそのまま使う。
- ``verify-proposals``: 提案 (どの腕のものでも) を外部モデルに判定させる。

外部への送信は利用者の承認済み (2026-12-26)。作業名 (``CLAUDECODE_USAGE_TAG``) を付け、
費用の累計が上限を超えたら止まる。途中再開可。

    PYTHONPATH=. python scripts/dc_external_eval.py verify  --data DATA --out OUT --model haiku
    PYTHONPATH=. python scripts/dc_external_eval.py propose --data DATA --out OUT --model haiku
    PYTHONPATH=. python scripts/dc_external_eval.py verify-proposals --data DATA --out OUT \\
        --model haiku --arm x_haiku
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
from collections import Counter
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from scripts.archive.research.dc_proposer_eval import (
    MAX_PROPOSALS,
    PROPOSE_INSTRUCTION,
    _article_block,
    _located,
    select_clusters,
)
from scripts.archive.research.dc_verifier_probe import FEW_SHOT, FS_QUESTION, _context, _prompts_by_cluster
from src.tools.claude_code_client import ClaudeCodeClient
from src.tools.llm_client import LLMError, LLMRefusalError

BRIDGE_URL = "http://127.0.0.1:8010"
USAGE_TAG = "dc_redesign:external"
CONCURRENCY = 4
TIMEOUT_SECONDS = 300.0
EVAL_KINDS = ("pos", "neg_cand", "neg_llm", "llm_pos", "llm_unk")
VERIFY_TAIL = '\n\nJSON だけで答えてください: {"answer": "はい"} または {"answer": "いいえ"}'
PROPOSE_TAIL = (
    "\n出力は次の形の JSON だけにしてください (前後に説明を付けない):\n"
    '{"candidates": [{"what": "何が食い違うか", "source_a": 1, "anchor_a": "…", '
    '"source_b": 2, "anchor_b": "…"}]}'
)
_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)


class Budget:
    """費用の累計。上限を超えたら呼び出し側のループが止める (記録の中では例外にしない)。"""

    def __init__(self, cap_usd: float) -> None:
        self.cap_usd = cap_usd
        self.spent_usd = 0.0
        self.calls = 0

    def record(self, _in: int, _out: int, _ms: int, _cache: int = 0, cost_usd: float = 0.0) -> None:
        self.spent_usd += cost_usd
        self.calls += 1

    @property
    def exhausted(self) -> bool:
        return self.spent_usd >= self.cap_usd


def _json(text: str) -> dict[str, Any] | None:
    m = _JSON_RE.search(text)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


async def _run(
    todo: list[dict[str, Any]],
    path: Path,
    budget: Budget,
    one: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]],
) -> Counter[str]:
    """上限と拒否を見ながら、同時 CONCURRENCY 件で流して 1 行ずつ追記する。"""
    stats: Counter[str] = Counter()
    sem = asyncio.Semaphore(CONCURRENCY)
    lock = asyncio.Lock()

    async def worker(item: dict[str, Any]) -> None:
        async with sem:
            if budget.exhausted:
                stats["skipped_budget"] += 1
                return
            try:
                row = await one(item)
            except LLMRefusalError:
                stats["refused"] += 1
                return
            except LLMError:
                stats["failed"] += 1
                return
            async with lock:
                with path.open("a") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                stats["done"] += 1

    await asyncio.gather(*(worker(it) for it in todo))
    return stats


def _client(model: str, budget: Budget) -> ClaudeCodeClient:
    os.environ["CLAUDECODE_USAGE_TAG"] = USAGE_TAG
    return ClaudeCodeClient(
        model, bridge_url=BRIDGE_URL, timeout_seconds=TIMEOUT_SECONDS, usage_recorder=budget.record
    )


async def _judge(client: ClaudeCodeClient, item: dict[str, Any]) -> bool | None:
    resp = await client.generate(FEW_SHOT + _context(item) + FS_QUESTION + VERIFY_TAIL)
    obj = _json(resp.text)
    answer = str((obj or {}).get("answer", ""))
    return None if answer not in ("はい", "いいえ") else answer == "はい"


async def verify(out: Path, model: str, cap: float, limit: int, teacher: bool = False) -> None:
    items = [json.loads(line) for line in (out / "items.jsonl").open()]
    if teacher:  # SFT 教師の conflict の対 (教師の絞り直し用)
        items = [it for it in items if it["source"] == "sft" and it["kind"] == "pos"]
    else:
        items = [it for it in items if it["source"] != "sft" and it["kind"] in EVAL_KINDS]
    path = out / f"xverify_{'teacher_' if teacher else ''}{model}.jsonl"
    done = {json.loads(line)["id"] for line in path.open()} if path.exists() else set()
    todo = [it for it in items if it["id"] not in done][: limit or None]
    budget = Budget(cap)
    client = _client(model, budget)

    async def one(it: dict[str, Any]) -> dict[str, Any]:
        return {"id": it["id"], "yes": await _judge(client, it)}

    stats = await _run(todo, path, budget, one)
    print(json.dumps({"stats": dict(stats), "spent_usd": round(budget.spent_usd, 3)}))


async def propose(data: Path, out: Path, model: str, cap: float, limit: int) -> None:
    arm = f"x_{model}"
    prompts = _prompts_by_cluster(data)
    path = out / f"proposals_{arm}.jsonl"
    done = {json.loads(line)["cluster"] for line in path.open()} if path.exists() else set()
    todo = [
        {"cluster": c.item_id, "source": c.source, "label": c.label}
        for c in select_clusters(data)
        if c.item_id not in done
    ][: limit or None]
    budget = Budget(cap)
    client = _client(model, budget)

    async def one(it: dict[str, Any]) -> dict[str, Any]:
        block = _article_block(prompts[(it["source"], it["cluster"])])
        resp = await client.generate(block + PROPOSE_INSTRUCTION + PROPOSE_TAIL)
        obj = _json(resp.text)
        rows = (obj or {}).get("candidates", [])
        rows = [r for r in rows if isinstance(r, dict)][:MAX_PROPOSALS]
        return {**it, "parse_ok": obj is not None, "proposals": rows}

    stats = await _run(todo, path, budget, one)
    print(json.dumps({"stats": dict(stats), "spent_usd": round(budget.spent_usd, 3)}))


async def verify_proposals(data: Path, out: Path, model: str, arm: str, cap: float) -> None:
    path = out / f"xscores_{arm}_{model}.jsonl"
    done = {json.loads(line)["pid"] for line in path.open()} if path.exists() else set()
    todo = [r for r in _located(data, out, arm) if r["pid"] not in done]
    budget = Budget(cap)
    client = _client(model, budget)

    async def one(it: dict[str, Any]) -> dict[str, Any]:
        return {
            "pid": it["pid"],
            "match": it["match"],
            "label": it["label"],
            "yes": await _judge(client, it),
        }

    stats = await _run(todo, path, budget, one)
    print(json.dumps({"stats": dict(stats), "spent_usd": round(budget.spent_usd, 3)}))


def report(out: Path, model: str) -> None:
    items = {json.loads(line)["id"]: json.loads(line) for line in (out / "items.jsonl").open()}
    result: dict[str, Any] = {"model": model}
    path = out / f"xverify_{model}.jsonl"
    if path.exists():
        rows = [json.loads(line) for line in path.open()]
        table: dict[str, Counter[str]] = {}
        for r in rows:
            it = items[r["id"]]
            key = f"{it['source']}/{it['kind']}"
            for name in (key, f"all/{it['kind']}"):
                table.setdefault(name, Counter())[str(r["yes"])] += 1
        result["verify"] = {k: dict(v) for k, v in sorted(table.items())}
    for path in sorted(out.glob(f"xscores_*_{model}.jsonl")):
        rows = [json.loads(line) for line in path.open()]
        table2: dict[str, Counter[str]] = {}
        for r in rows:
            table2.setdefault(f"{r['label']}/{r['match']}", Counter())[str(r["yes"])] += 1
        result[path.stem] = {k: dict(v) for k, v in sorted(table2.items())}
    (out / f"xreport_{model}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(json.dumps(result, ensure_ascii=False, indent=1))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("verify", "propose", "verify-proposals", "report"))
    ap.add_argument("--data", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model", default="haiku")
    ap.add_argument("--arm", default="")
    ap.add_argument("--cap-usd", type=float, default=5.0)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--teacher", action="store_true", help="SFT 教師の conflict の対を判定する")
    args = ap.parse_args()
    if args.cmd == "verify":
        asyncio.run(verify(args.out, args.model, args.cap_usd, args.limit, args.teacher))
    elif args.cmd == "propose":
        asyncio.run(propose(args.data, args.out, args.model, args.cap_usd, args.limit))
    elif args.cmd == "verify-proposals":
        asyncio.run(verify_proposals(args.data, args.out, args.model, args.arm, args.cap_usd))
    else:
        report(args.out, args.model)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
