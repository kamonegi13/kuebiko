"""discrepancy_check 再設計の比較の腕: 問いなしの安い特徴 (2 文の埋め込み) だけの分類器。

``dc_verifier_probe.py build`` が作った項目の 2 文を埋め込み、差・積・類似度を特徴にした
ロジスティック回帰を SFT 教師由来の項目で学習し、旧評価 67・較正 150 の項目で AUC を出す。
Jev 型の問いを足す価値があるかの基準線 (本文は保存しない)。

    PYTHONPATH=. python scripts/dc_pair_embed_lr.py --out OUT
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from scripts.archive.research.dc_embed_reach import embed
from scripts.archive.research.dc_verifier_probe import _auc, _fit_lr


def features(client: httpx.Client, items: list[dict[str, Any]]) -> np.ndarray:
    ea = embed(client, [it["a"]["sent"] for it in items])
    eb = embed(client, [it["b"]["sent"] for it in items])
    cos = np.sum(ea * eb, axis=1, keepdims=True)
    return np.hstack([np.ones_like(cos), np.abs(ea - eb), ea * eb, cos])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    items = [json.loads(line) for line in (args.out / "items.jsonl").open()]
    items = [it for it in items if it["kind"] in ("pos", "neg_cand", "neg_llm")]
    with httpx.Client(timeout=300) as client:
        x = features(client, items)
    y = np.array([it["kind"] == "pos" for it in items], float)
    train = np.array([it["source"] == "sft" for it in items])
    w = _fit_lr(x[train], y[train], l2=10.0, steps=2000)
    score = x @ w
    report: dict[str, Any] = {"train": int(train.sum()), "cos_only": {}, "lr": {}}
    for source in ("old67", "calib150"):
        pos = [i for i, it in enumerate(items) if it["source"] == source and it["kind"] == "pos"]
        for neg_kind in ("neg_cand", "neg_llm"):
            neg = [
                i for i, it in enumerate(items) if it["source"] == source and it["kind"] == neg_kind
            ]
            if not neg:
                continue
            key = f"{source}/{neg_kind}"
            report["lr"][key] = _auc([float(score[i]) for i in pos], [float(score[i]) for i in neg])
            report["cos_only"][key] = _auc(
                [float(x[i, -1]) for i in pos], [float(x[i, -1]) for i in neg]
            )
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
