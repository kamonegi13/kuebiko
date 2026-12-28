"""discrepancy_check 再設計の段 1: conflict の提案役を、学習なしで作れるかを測る。

正解に conflict のあるクラスタと空のクラスタに、3 つの腕で「食い違いの候補」を挙げさせる:

- ``n_new``: N 枠に、提案だけを求める新しいプロンプト (JSON スキーマで出力を縛る)
- ``s_new``: S 枠に、同じプロンプト
- ``n_trained``: N 枠に、学習済みの discrepancy_check の形 +
  「conflict だけ」の指示 + 出力の頭を固定

出た提案は両側の逐語が本文に在るものだけを残し、対の検証役 (n21b_sft の問い 4 つの平均。
標準化としきい値は ``dc_verifier_probe`` の既存の測定から取り、ここでは動かさない) に通す。
提案の到達率・1 クラスタあたりの件数・検証役を通った対の内訳を出す。

    PYTHONPATH=. python scripts/dc_proposer_eval.py gen    --data DATA --out OUT --arm n_new
    PYTHONPATH=. python scripts/dc_proposer_eval.py score  --data DATA --out OUT --arm n_new
    PYTHONPATH=. python scripts/dc_proposer_eval.py report --data DATA --out OUT
"""

from __future__ import annotations

import argparse
import json
import math
import random
from collections import Counter
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from scripts.archive.research.dc_candidate_reach import Cluster, load_clusters
from scripts.archive.research.dc_verifier_probe import (
    ENSEMBLE_KEYS,
    ENSEMBLE_MODEL,
    FEW_SHOT,
    FS_QUESTION,
    QUESTIONS,
    _ask,
    _ask_branch,
    _branch_prompt,
    _context,
    _from_items,
    _logit,
    _post,
    _prompts_by_cluster,
    _swapped,
    _wait_if_busy,
)

CHAT_URL = "http://127.0.0.1:11434/api/chat"
GENERATE_URL = "http://127.0.0.1:11434/api/generate"
SEED = 1226
EMPTY_PER_SOURCE = 20
MAX_PROPOSALS = 3
NUM_PREDICT = 1536
VERIFIER_MODEL = "kuebiko-sft:n21b_sft"
ARMS: dict[str, tuple[str, str]] = {
    "n_new": ("kuebiko-sft:n21b_sft", "new"),
    "s_new": ("kuebiko-sft:s27det28c", "new"),
    "n_trained": ("kuebiko-sft:n21b_sft", "trained"),
}
TRAINED_PREFIX = '{"discrepancies": [{"text": "'
TRAINED_EXTRA = (
    "\n※ 今回は `conflict` (別媒体の記事どうしの食い違い) だけを、最大 3 件まで書いてください。"
    "`absence` は書きません。\n"
)
PROPOSE_INSTRUCTION = (
    "上の記事は、同じ事象を報じる別々の媒体の記事です。\n"
    "**別の媒体の記事どうしで、同じ事柄についての記述が食い違っている可能性のある箇所**を、"
    f"最大 {MAX_PROPOSALS} 組まで挙げてください。本当に食い違いかどうかは後の段で確かめるので、"
    "迷うものも挙げて構いません。\n"
    "- 挙げるのは、数・日付・時期・範囲・主体・帰属・事実の有無などが両方の記事に書かれていて、"
    "内容が合わないものです。\n"
    "- 片方の記事だけが書いている情報は挙げません。\n"
    "- `source_a` と `source_b` は別の媒体の記事番号にします。\n"
    "- `anchor_a` / `anchor_b` は、それぞれの記事の要旨か抜粋から 12〜160 字を**そのまま**写します "
    "(翻訳・要約しない)。\n"
    "- 1 つも無ければ `candidates` を空の配列にします。\n"
)
PROPOSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "candidates": {
            "type": "array",
            "maxItems": MAX_PROPOSALS,
            "items": {
                "type": "object",
                "properties": {
                    "what": {"type": "string"},
                    "source_a": {"type": "integer"},
                    "anchor_a": {"type": "string"},
                    "source_b": {"type": "integer"},
                    "anchor_b": {"type": "string"},
                },
                "required": ["what", "source_a", "anchor_a", "source_b", "anchor_b"],
            },
        }
    },
    "required": ["candidates"],
}


def select_clusters(data: Path) -> list[Cluster]:
    """正解に conflict のあるクラスタ全部と、空のクラスタの標本 (旧評価・較正から同数)。"""
    rng = random.Random(SEED)
    clusters = [c for c in load_clusters(data) if c.source in ("old67", "calib150")]
    chosen = [c for c in clusters if c.label == "conflict" and len(c.articles) >= 2]
    for source in ("old67", "calib150"):
        empty = [
            c
            for c in clusters
            if c.source == source and c.label == "empty" and len(c.articles) >= 2
        ]
        chosen += rng.sample(empty, min(EMPTY_PER_SOURCE, len(empty)))
    return chosen


def _article_block(user_prompt: str) -> str:
    start = user_prompt.index("## 対象記事")
    ends = [
        i for i in (user_prompt.find("## 参考", start), user_prompt.find("## 出力", start)) if i > 0
    ]
    return user_prompt[start : min(ends)].rstrip() + "\n\n"


def _generate(client: httpx.Client, model: str, style: str, user_prompt: str) -> str:
    if style == "new":
        resp = client.post(
            CHAT_URL,
            json={
                "model": model,
                "messages": [
                    {"role": "user", "content": _article_block(user_prompt) + PROPOSE_INSTRUCTION}
                ],
                "format": PROPOSE_SCHEMA,
                "think": False,
                "stream": False,
                "options": {"temperature": 0, "num_predict": NUM_PREDICT},
            },
        )
        resp.raise_for_status()
        return str(resp.json()["message"]["content"])
    body = f"[task: discrepancy_check]\n{user_prompt.rstrip()}\n{TRAINED_EXTRA}"
    data = _post(
        client,
        {
            "model": model,
            "prompt": f"<bos><|turn>user\n{body}<turn|>\n<|turn>model\n{TRAINED_PREFIX}",
            "raw": True,
            "stream": False,
            "options": {"temperature": 0, "num_predict": NUM_PREDICT},
        },
    )
    return TRAINED_PREFIX + str(data.get("response", ""))


def _parse(style: str, text: str) -> list[dict[str, Any]] | None:
    try:
        obj = json.loads(text.strip().removesuffix("<turn|>").strip())
    except json.JSONDecodeError:
        return None
    rows = obj.get("candidates" if style == "new" else "discrepancies", [])
    if style == "trained":
        rows = [r for r in rows if isinstance(r, dict) and r.get("kind") == "conflict"]
    return [r for r in rows if isinstance(r, dict)][:MAX_PROPOSALS]


def gen(data: Path, out: Path, arm: str) -> None:
    model, style = ARMS[arm]
    prompts = _prompts_by_cluster(data)
    path = out / f"proposals_{arm}.jsonl"
    done = {json.loads(line)["cluster"] for line in path.open()} if path.exists() else set()
    todo = [c for c in select_clusters(data) if c.item_id not in done]
    out.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=600) as client, path.open("a") as f:
        for n, c in enumerate(todo, 1):
            _wait_if_busy()
            text = _generate(client, model, style, prompts[(c.source, c.item_id)])
            rows = _parse(style, text)
            f.write(
                json.dumps(
                    {
                        "cluster": c.item_id,
                        "source": c.source,
                        "label": c.label,
                        "parse_ok": rows is not None,
                        "proposals": rows or [],
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            f.flush()
            if n % 10 == 0:
                print(json.dumps({"arm": arm, "done": n, "total": len(todo)}), flush=True)


def _located(data: Path, out: Path, arm: str) -> list[dict[str, Any]]:
    """両側の逐語が本文に在り、媒体が違う提案だけ (判定に使う 2 文つき)。正解との一致も付ける。"""
    prompts = _prompts_by_cluster(data)
    clusters = {c.item_id: c for c in select_clusters(data)}
    rows: list[dict[str, Any]] = []
    for line in (out / f"proposals_{arm}.jsonl").open():
        r = json.loads(line)
        c = clusters[r["cluster"]]
        prompt = prompts[(c.source, c.item_id)]
        gold = {_pair_key(g) for g in _from_items("pos", c, prompt, list(c.conflicts))}
        gold_any = {side for key in gold for side in key}
        for k, row in enumerate(_from_items("prop", c, prompt, r["proposals"])):
            key = _pair_key(row)
            match = "strict" if key in gold else ("one_side" if key & gold_any else "none")
            rows.append({**row, "arm": arm, "pid": f"{arm}:{c.item_id}:{k}", "match": match})
    return rows


def _pair_key(row: dict[str, Any]) -> frozenset[tuple[int, str]]:
    return frozenset({(row["a"]["idx"], row["a"]["sent"]), (row["b"]["idx"], row["b"]["sent"])})


def score(data: Path, out: Path, arm: str, prompts_dir: Path) -> None:
    path = out / f"scores_{arm}.jsonl"
    done = {json.loads(line)["pid"] for line in path.open()} if path.exists() else set()
    todo = [r for r in _located(data, out, arm) if r["pid"] not in done]
    with httpx.Client(timeout=120) as client, path.open("a") as f:
        for it in todo:
            _wait_if_busy()
            ctx = _context(it)
            feats = {
                "conflict": _ask(client, VERIFIER_MODEL, ctx + QUESTIONS["conflict"]),
                "fs": _ask(client, VERIFIER_MODEL, FEW_SHOT + ctx + FS_QUESTION),
                "fs_swap": _ask(
                    client, VERIFIER_MODEL, FEW_SHOT + _context(_swapped(it)) + FS_QUESTION
                ),
                "branch": _ask_branch(client, VERIFIER_MODEL, _branch_prompt(it, prompts_dir)),
            }
            f.write(json.dumps({"pid": it["pid"], **feats}) + "\n")
            f.flush()


def _reference(ref: Path) -> tuple[dict[str, float], dict[str, float], float]:
    """既存の測定 (dc_verifier_probe) から、標準化の平均・分散と、正例の再現率 30% のしきい値。"""
    items = {json.loads(line)["id"]: json.loads(line) for line in (ref / "items.jsonl").open()}
    tag = ENSEMBLE_MODEL
    feats: dict[int, dict[str, float]] = {}
    for stem in ("probe", "probefs", "branch"):
        for line in (ref / f"{stem}_{tag}.jsonl").open():
            s = json.loads(line)
            for key in ENSEMBLE_KEYS:
                if s.get(key) is not None:
                    feats.setdefault(s["id"], {})[key] = (
                        s[key] if key == "branch" else _logit(s[key])
                    )
    full = {i: f for i, f in feats.items() if len(f) == len(ENSEMBLE_KEYS)}
    train = [f for i, f in full.items() if items[i]["source"] == "sft"]
    mu = {k: float(np.mean([f[k] for f in train])) for k in ENSEMBLE_KEYS}
    sd = {k: float(np.std([f[k] for f in train])) or 1.0 for k in ENSEMBLE_KEYS}
    pos = sorted(
        (
            float(np.mean([(f[k] - mu[k]) / sd[k] for k in ENSEMBLE_KEYS]))
            for i, f in full.items()
            if items[i]["source"] != "sft" and items[i]["kind"] == "pos"
        ),
        reverse=True,
    )
    return mu, sd, pos[max(0, math.ceil(0.3 * len(pos)) - 1)]


def report(data: Path, out: Path, ref: Path) -> None:
    mu, sd, thr = _reference(ref)
    clusters = select_clusters(data)
    n_conf = sum(1 for c in clusters if c.label == "conflict")
    n_gold = sum(len(c.conflicts) for c in clusters)
    result: dict[str, Any] = {
        "clusters": dict(Counter(c.label for c in clusters)),
        "gold_conflict_items": n_gold,
        "threshold": round(thr, 4),
    }
    for arm in ARMS:
        if not (out / f"proposals_{arm}.jsonl").exists():
            continue
        raw = [json.loads(line) for line in (out / f"proposals_{arm}.jsonl").open()]
        located = _located(data, out, arm)
        scores = {}
        if (out / f"scores_{arm}.jsonl").exists():
            scores = {
                json.loads(line)["pid"]: json.loads(line)
                for line in (out / f"scores_{arm}.jsonl").open()
            }
        block: dict[str, Any] = {
            "generated": len(raw),
            "parse_failed": sum(1 for r in raw if not r["parse_ok"]),
        }
        for label in ("conflict", "empty"):
            sub_raw = [r for r in raw if r["label"] == label]
            sub = [r for r in located if r["label"] == label]
            passed = [r for r in sub if _passes(r, scores, mu, sd, thr)]
            block[label] = {
                "clusters": len(sub_raw),
                "raw_proposals": sum(len(r["proposals"]) for r in sub_raw),
                "located_proposals": len(sub),
                "clusters_with_located": len({r["cluster"] for r in sub}),
                "match": dict(Counter(r["match"] for r in sub)),
                "clusters_with_strict_match": len(
                    {r["cluster"] for r in sub if r["match"] == "strict"}
                ),
                "passed_verifier": len(passed),
                "passed_match": dict(Counter(r["match"] for r in passed)),
                "clusters_with_passed": len({r["cluster"] for r in passed}),
            }
        block["conflict"]["of_clusters"] = n_conf
        result[arm] = block
    (out / "proposer_report.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(json.dumps(result, ensure_ascii=False, indent=1))


def _passes(
    row: dict[str, Any],
    scores: dict[str, dict[str, Any]],
    mu: dict[str, float],
    sd: dict[str, float],
    thr: float,
) -> bool:
    s = scores.get(row["pid"])
    if s is None or any(s.get(k) is None for k in ENSEMBLE_KEYS):
        return False
    vals = [((s[k] if k == "branch" else _logit(s[k])) - mu[k]) / sd[k] for k in ENSEMBLE_KEYS]
    return float(np.mean(vals)) >= thr


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("gen", "score", "report"))
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--arm", choices=tuple(ARMS))
    ap.add_argument("--prompts", type=Path, default=Path("prompts"))
    ap.add_argument("--ref", type=Path, help="dc_verifier_probe の出力先 (既定は --out)")
    args = ap.parse_args()
    if args.cmd == "gen":
        gen(args.data, args.out, args.arm)
    elif args.cmd == "score":
        score(args.data, args.out, args.arm, args.prompts)
    else:
        report(args.data, args.out, args.ref or args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
