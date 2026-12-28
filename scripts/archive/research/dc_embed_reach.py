"""discrepancy_check 再設計の試作 3 本目: 埋め込みで対応づけた文の対の到達率を測る。

候補の作り方を「値の型」ではなく「異なる媒体の、意味の近い文の対」に変えた場合の到達率。
クラスタごとに異媒体の文の対を埋め込みの類似度で並べ、
正解の conflict の対が上位 K に入る割合を出す。

読み取りだけ・LLM は使わない (埋め込みだけ)。出力は標準出力の JSON (本文は出さない)。

    PYTHONPATH=. python scripts/dc_embed_reach.py --data DATA
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from scripts.archive.research.dc_candidate_reach import Cluster, _span, load_clusters

EMBED_URL = "http://127.0.0.1:11434/api/embed"
EMBED_MODEL = "snowflake-arctic-embed2"
BATCH = 64
MIN_CHARS = 12
MAX_CHARS = 240
TOP_KS = (5, 10, 20, 50, 100)
_BOUNDARY = re.compile(r"[。!?！？\n]|\.\s")


def sentence_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    left = 0
    for m in _BOUNDARY.finditer(text):
        if len(text[left : m.end()].strip()) >= MIN_CHARS:
            spans.append((left, m.end()))
        left = m.end()
    if len(text[left:].strip()) >= MIN_CHARS:
        spans.append((left, len(text)))
    return spans


def embed(client: httpx.Client, texts: list[str]) -> np.ndarray:
    vectors: list[list[float]] = []
    for i in range(0, len(texts), BATCH):
        resp = client.post(EMBED_URL, json={"model": EMBED_MODEL, "input": texts[i : i + BATCH]})
        resp.raise_for_status()
        vectors.extend(resp.json()["embeddings"])
    arr = np.asarray(vectors, dtype=np.float32)
    return arr / np.maximum(np.linalg.norm(arr, axis=1, keepdims=True), 1e-9)


def ranked_pairs(
    client: httpx.Client, cluster: Cluster
) -> tuple[list[tuple[int, int, int, int, float]], dict[int, list[tuple[int, int]]]]:
    """(記事 a, 文 i, 記事 b, 文 j, 類似度) を類似度の高い順に。同じ媒体どうしは対にしない。"""
    spans = {a.index: sentence_spans(a.text) for a in cluster.articles}
    vecs = {
        a.index: embed(client, [a.text[s:e].strip()[:MAX_CHARS] for s, e in spans[a.index]])
        for a in cluster.articles
        if spans[a.index]
    }
    pairs: list[tuple[int, int, int, int, float]] = []
    arts = [a for a in cluster.articles if a.index in vecs]
    for n, a in enumerate(arts):
        for b in arts[n + 1 :]:
            if a.outlet == b.outlet:
                continue
            sims = vecs[a.index] @ vecs[b.index].T
            for i, j in np.argwhere(sims > 0):
                pairs.append((a.index, int(i), b.index, int(j), float(sims[i, j])))
    pairs.sort(key=lambda p: -p[4])
    return pairs, spans


def _hits(spans: list[tuple[int, int]], target: tuple[int, int]) -> set[int]:
    return {i for i, (s, e) in enumerate(spans) if s < target[1] and target[0] < e}


def gold_rank(
    cluster: Cluster,
    item: dict[str, Any],
    pairs: list[tuple[int, int, int, int, float]],
    spans: dict[int, list[tuple[int, int]]],
) -> int | None:
    by_idx = {a.index: a for a in cluster.articles}
    ia, ib = int(item.get("source_a") or 0), int(item.get("source_b") or 0)
    sa, sb = (
        _span(by_idx.get(ia), item.get("anchor_a", "")),
        _span(by_idx.get(ib), item.get("anchor_b", "")),
    )
    if sa is None or sb is None or ia not in spans or ib not in spans:
        return None
    ha, hb = _hits(spans[ia], sa), _hits(spans[ib], sb)
    for rank, (a, i, b, j, _) in enumerate(pairs, start=1):
        if (a == ia and i in ha and b == ib and j in hb) or (
            a == ib and i in hb and b == ia and j in ha
        ):
            return rank
    return None


def measure(clusters: list[Cluster]) -> dict[str, Any]:
    report: dict[str, Any] = {}
    with httpx.Client(timeout=300) as client:
        for source in ("old67", "calib150"):
            subset = [c for c in clusters if c.source == source and c.label == "conflict"]
            ranks: list[int | None] = []
            n_pairs: list[int] = []
            for c in subset:
                pairs, spans = ranked_pairs(client, c)
                n_pairs.append(len(pairs))
                ranks += [gold_rank(c, d, pairs, spans) for d in c.conflicts]
            located = [r for r in ranks if r is not None]
            report[source] = {
                "clusters": len(subset),
                "conflict_items": len(ranks),
                "pair_not_located": len(ranks) - len(located),
                "median_pairs_per_cluster": int(np.median(n_pairs)) if n_pairs else 0,
                "reach_at_k": {str(k): sum(1 for r in located if r <= k) for k in TOP_KS},
                "median_rank": int(np.median(located)) if located else None,
            }
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    args = ap.parse_args()
    print(json.dumps(measure(load_clusters(args.data)), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
