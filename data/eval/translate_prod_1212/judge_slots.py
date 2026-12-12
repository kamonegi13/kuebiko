"""枠で再翻訳した訳 (items_slots_<arm>.jsonl の ``slots_ja``) の Opus 審判と、保存済みの訳との対比較。

    uv run python data/eval/translate_prod_1212/judge_slots.py selfcheck <arm>
    uv run python data/eval/translate_prod_1212/judge_slots.py run <arm> [LIMIT]   # Opus (腕ごとに上限 450)
    uv run python data/eval/translate_prod_1212/judge_slots.py summarize <arm>     # Opus なし

裁定の定義 (c2c-v1・問い 2 つ・最終の重い = 2 回とも重い) は judge_prod.py をそのまま使う (変えない)。
対比較は同じチャンクで「保存済みの訳 (verdicts_prod.json)」対「この腕の訳」。境界はどちらかが
境界のチャンクを除く (judge_prod.summarize と同じ流儀)。McNemar は正確確率 (両側)。
機械の検査: ``verify_restored`` の違反件数 (保存済みの訳 / この腕の訳)。
"""

from __future__ import annotations

import asyncio
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import judge_prod as jp  # noqa: E402  (HERE を先に path へ入れる)

ARMS = ("base", "ident", "ident_qty")
CAP = 450  # 腕ごと


def _paths(arm: str) -> tuple[Path, Path, Path]:
    return (
        HERE / f"items_slots_{arm}.jsonl",
        HERE / f"verdicts_slots_{arm}.json",
        HERE / f"result_slots_{arm}.json",
    )


def _load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").split("\n") if x.strip()]


def _judgeable(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r.get("slots_ja")]


def selfcheck(arm: str) -> int:
    items_p, _, _ = _paths(arm)
    rows = _judgeable(_load(items_p))
    n = len(rows) * len(jp.QUESTIONS)
    print(f"arm={arm}: 訳あり {len(rows)} 件 × 2 回 = Opus {n} 回 (上限 {CAP})")
    return 0 if n <= CAP else 1


def run(arm: str, limit: int) -> int:
    from scripts.s26_imp.opus import OpusBudget, OpusStopError, append_ledger, make_opus_judge

    items_p, verdicts_p, _ = _paths(arm)
    rows = _judgeable(_load(items_p))
    item = f"{jp.ITEM}-SLOTS-{arm.upper()}"
    budget = OpusBudget(item, min(limit, CAP), factor=1.0)
    judge = make_opus_judge(jp.Verdict, jp.rubric(), effort=jp.EFFORT, budget=budget)
    out: dict[str, dict] = json.loads(verdicts_p.read_text()) if verdicts_p.exists() else {}
    failed: list[str] = []

    async def go() -> None:
        sem = asyncio.Semaphore(jp.CONC)

        async def one(it: dict, p: int) -> None:
            key = f"pass{p + 1}"
            if key in out.get(it["uid"], {}):
                return
            inputs = {"source": it["source"], "translation": it["slots_ja"]}
            for _ in range(2):
                async with sem:
                    v = await judge(jp.QUESTIONS[p], inputs, key)
                if v is not None:
                    out.setdefault(it["uid"], {})[key] = v.model_dump()
                    return
            failed.append(f"{it['uid'][:12]}:{key}")

        await asyncio.gather(*[one(it, p) for it in rows for p in range(len(jp.QUESTIONS))])

    stopped = None
    try:
        asyncio.run(go())
    except OpusStopError as exc:
        stopped = str(exc)
    finally:
        verdicts_p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        append_ledger(item, "c2c-v1-slots", budget, n_items=len(rows), n_fail=len(failed), stopped=stopped)
    print(f"charged {budget.used}/{budget.limit} fails {len(failed)} stopped={stopped}")
    return 2 if (stopped or failed) else 0


def mcnemar_exact(b: int, c: int) -> float:
    """不一致の対 b (保存済みだけ重い)・c (この腕だけ重い) の両側の正確確率。"""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return min(1.0, 2 * tail)


def _violations(src: str, ja: str) -> int:
    from src.cti.translate_slot_verify import verify_restored

    return len(verify_restored(src, ja))


def summarize(arm: str) -> int:
    items_p, verdicts_p, result_p = _paths(arm)
    rows = _judgeable(_load(items_p))
    prod = json.loads(jp.VERDICTS.read_text()) if jp.VERDICTS.exists() else {}
    new = json.loads(verdicts_p.read_text()) if verdicts_p.exists() else {}
    pairs = []
    for it in rows:
        a, b = prod.get(it["uid"], {}), new.get(it["uid"], {})
        if "pass1" not in a or "pass1" not in b:
            continue
        pairs.append(
            {
                "uid": it["uid"],
                "prod": jp.final_state(a["pass1"], a.get("pass2")),
                "slots": jp.final_state(b["pass1"], b.get("pass2")),
                "viol_prod": _violations(it["source"], it["ja"]),
                "viol_slots": _violations(it["source"], it["slots_ja"]),
            }
        )
    clean = [p for p in pairs if "boundary" not in (p["prod"], p["slots"])]
    only_prod = sum(p["prod"] == "heavy" and p["slots"] != "heavy" for p in clean)
    only_slots = sum(p["slots"] == "heavy" and p["prod"] != "heavy" for p in clean)
    res = {
        "arm": arm,
        "n_items": len(_load(items_p)),
        "n_with_translation": len(rows),
        "n_failed_translation": len(_load(items_p)) - len(rows),
        "n_paired": len(pairs),
        "n_paired_excl_boundary": len(clean),
        "heavy_prod": sum(p["prod"] == "heavy" for p in clean),
        "heavy_slots": sum(p["slots"] == "heavy" for p in clean),
        "only_prod_heavy": only_prod,
        "only_slots_heavy": only_slots,
        "mcnemar_p": mcnemar_exact(only_prod, only_slots),
        "boundary_prod": sum(p["prod"] == "boundary" for p in pairs),
        "boundary_slots": sum(p["slots"] == "boundary" for p in pairs),
        "verify_violations_prod": sum(p["viol_prod"] for p in pairs),
        "verify_violations_slots": sum(p["viol_slots"] for p in pairs),
        "chunks_with_violation_prod": sum(p["viol_prod"] > 0 for p in pairs),
        "chunks_with_violation_slots": sum(p["viol_slots"] > 0 for p in pairs),
    }
    result_p.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


def main(argv: list[str]) -> int:
    if len(argv) < 3 or argv[2] not in ARMS:
        print(__doc__)
        return 1
    cmd, arm = argv[1], argv[2]
    if cmd == "selfcheck":
        return selfcheck(arm)
    if cmd == "run":
        return run(arm, int(argv[3]) if len(argv) > 3 else CAP)
    if cmd == "summarize":
        return summarize(arm)
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
