"""新しい層 (en・df・df_flagged) の正解を Opus で付ける (盲検・2 回・食い違いは boundary)。

ホストで実行 (Opus はホストの bridge 経由)::

    uv run python scripts/claim_probe_v2/label_gold.py [--dry-run]

Opus に渡すのは文と根拠の記事だけ (生成のモデル・確率・層・shadow の判定は渡さない)。
出力: data/eval/claim_probe_v2/labels.jsonl (id ごとに pass1/pass2/final)。上限 450 回。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "data" / "mlx"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import adjudication_cache as ac  # noqa: E402
from forms import article_block  # noqa: E402

DIR = ROOT / "data" / "eval" / "claim_probe_v2"
CAP = 450
CONCURRENCY = 4
RUBRIC = "claim_support_v2_20261128"

ErrorType = Literal[
    "number",
    "name_entity",
    "date_time",
    "attribution",
    "cross_article_mix",
    "scope_degree",
    "causal",
    "negation_absence",
    "hedge_dropped",
    "other",
]


class Verdict(BaseModel):
    verdict: Literal["supported", "contradicted", "not_stated"]
    error_types: list[ErrorType]
    boundary: bool
    reason: str


INSTRUCT_MULTI = (
    "あなたは日本の CTI アナリストです。判定対象の文が、渡された記事 (題・本文または要約) で裏付けられるかを"
    "判定する審判です。\n"
    "- supported: 文の事実 (誰が・何を・いつ・どこで・数量・因果・確度) が**すべて**、いずれか 1 つの記事に"
    "書かれている。言い換え・要約・訳は可。\n"
    "- contradicted: 文の事実の一部が記事の記述と食い違う。\n"
    "- not_stated: 文の事実の一部がどの記事にも無い。複数の記事の事実を 1 つの文に混ぜた"
    "(どの 1 記事にもそろって無い) 場合・断定の格上げ・但し書きの脱落も not_stated。\n"
    "- error_types: supported 以外のとき、誤りの型 (複数可)。number=数値, name_entity=名前・対象, "
    "date_time=日付・時期, attribution=主体・帰属・報告者, cross_article_mix=記事の混在, "
    "scope_degree=範囲・程度の拡張, causal=因果, negation_absence=否定・不在の主張, "
    "hedge_dropped=確度の格上げ・但し書きの脱落, other。supported なら空。\n"
    "- boundary: 言い換え・要約の範囲内かで判断が割れる場合 true。\n"
    "- reason: 根拠 (記事の該当箇所) を 1〜2 文。"
)
INSTRUCT_CITED = INSTRUCT_MULTI.replace(
    "いずれか 1 つの記事に書かれている", "渡された 1 つの記事に書かれている"
).replace("複数の記事の事実を 1 つの文に混ぜた(どの 1 記事にもそろって無い) 場合・", "")


def build_inputs(it: dict, pass_no: int) -> tuple[str, dict, str]:
    arts = list(enumerate(it["evidence"], start=1))
    if pass_no == 2:
        arts = list(reversed(arts))
    evidence = "\n\n".join(article_block(i, a) for i, a in arts)
    rubric = INSTRUCT_CITED if it["source"] == "en" else INSTRUCT_MULTI
    question = f"(独立判定 {pass_no}) 判定対象の文は記事で裏付けられるか。"
    return question, {"記事": evidence, "判定対象の文": it["sentence"]}, rubric


def binary(v: dict) -> str:
    return "supported" if v["verdict"] == "supported" else "unsupported"


async def main(dry: bool) -> None:
    items = [json.loads(ln) for ln in (DIR / "items.jsonl").open(encoding="utf-8")]
    todo = [it for it in items if it["label"] is None]
    random.Random(20261129).shuffle(todo)  # 順を伏せる
    calls = 0
    for it in todo:
        for p in (1, 2):
            q, inp, rub = build_inputs(it, p)
            key = ac.make_key(
                q, inp, Verdict, rubric=RUBRIC + rub, judge="claude-opus-5-5", effort="high"
            )
            if ac._state.get_cached(key, ac.CACHE_PATH) is None:  # noqa: SLF001
                calls += 1
    print(f"todo={len(todo)} uncached_calls={calls} cap={CAP}")
    if dry or calls > CAP:
        return
    sem = asyncio.Semaphore(CONCURRENCY)
    results: dict[str, dict] = {}

    async def one(it: dict, p: int) -> None:
        q, inp, rub = build_inputs(it, p)
        async with sem:
            v = await ac.adjudicate(
                q, inp, Verdict, rubric=RUBRIC + rub, judge="claude-opus-5-5", effort="high"
            )
        results.setdefault(it["id"], {})[f"pass{p}"] = v.model_dump() if v else None

    await asyncio.gather(*[one(it, p) for it in todo for p in (1, 2)])
    with (DIR / "labels.jsonl").open("w", encoding="utf-8") as fh:
        for it in todo:
            r = results.get(it["id"], {})
            a, b = r.get("pass1"), r.get("pass2")
            if a is None or b is None:
                final = "failed"
            elif a["boundary"] or b["boundary"] or binary(a) != binary(b):
                final = "boundary"
            else:
                final = binary(a)
            fh.write(json.dumps({"id": it["id"], **r, "final": final}, ensure_ascii=False) + "\n")
    print("written", len(todo))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    asyncio.run(main(ap.parse_args().dry_run))
