# ruff: noqa: E501
"""意味の関門 v1 の表を出す (ホスト、GPU なし)。事前登録 docs/replay_prereg/semantic_gates_v1.md の §1.3〜1.5・§2.1。

uv run --with scikit-learn python scripts/semantic_gates_v1/analyze.py --data <auto-post>/data
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.semantic_gates.article_scope import MULTI, NONE, SINGLE, regex_scope  # noqa: E402
from src.semantic_gates.claim_direction import (  # noqa: E402
    AGREE,
    CONFLICT,
    UNSTATED,
    word_table_baseline,
)

KINDS = ("advisory", "exploitation", "breach", "stats", "roundup", "other", "")
_ENUM = re.compile(r"(?m)[①-⑩]|[0-9]\ufe0f?\u20e3|・|^\s*\d+[.)]")
_CVE = re.compile(r"CVE-\d{4}-\d{4,}", re.I)
SEED = 1128


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (c - h, c + h)


def _load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text().splitlines()]


def _regex(r: dict[str, Any]) -> Any:
    return regex_scope(
        article_id=r["article_id"],
        title=r["title"],
        original_title=r["original_title"],
        url=r["url"],
        body=r["body_head"],
        kind=r["kind"] or None,
        category=r["category"] or None,
    )


def _features(r: dict[str, Any]) -> list[float]:
    rx = _regex(r)
    s = r["summary"]
    f = [
        float(rx.periodical_title),
        float(rx.digest),
        float(rx.leak_form),
        float(rx.recap_type),
        float(rx.roundup_article),
    ]
    f += [float((r["kind"] or "") == k) for k in KINDS]
    f += [
        float(r["category"] == "recap"),
        float(len(s)),
        float(s.count("。")),
        float(len(_ENUM.findall(s))),
        float(len(set(_CVE.findall(s)))),
        float(len(r["title"])),
    ]
    return f


def _metrics(pred: list[bool], gold: list[bool]) -> dict[str, Any]:
    tp = sum(p and g for p, g in zip(pred, gold, strict=True))
    fp = sum(p and not g for p, g in zip(pred, gold, strict=True))
    fn = sum(g and not p for p, g in zip(pred, gold, strict=True))
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "prec": tp / (tp + fp) if tp + fp else 0.0,
        "prec_lo": wilson(tp, tp + fp)[0],
        "rec": tp / (tp + fn) if tp + fn else 0.0,
        "rec_lo": wilson(tp, tp + fn)[0],
    }


def _cv(x: np.ndarray, y: np.ndarray) -> list[bool]:
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.model_selection import StratifiedKFold

    votes = np.zeros(len(y))
    for rep in range(5):
        for tr, te in StratifiedKFold(5, shuffle=True, random_state=SEED + rep).split(x, y):
            m = RandomForestClassifier(300, class_weight="balanced", random_state=SEED + rep).fit(
                x[tr], y[tr]
            )
            votes[te] += m.predict_proba(x[te])[:, 1]
    return [bool(v / 5 >= 0.5) for v in votes]


def _cv_threshold(p: np.ndarray, y: np.ndarray) -> list[bool]:
    from sklearn.model_selection import StratifiedKFold

    out = np.zeros(len(y), dtype=bool)
    grid = np.unique(p)
    for tr, te in StratifiedKFold(5, shuffle=True, random_state=SEED).split(p.reshape(-1, 1), y):

        def f1(t: float, tr: np.ndarray = tr) -> float:
            pr = p[tr] >= t
            tp = int((pr & (y[tr] == 1)).sum())
            return 2 * tp / (pr.sum() + (y[tr] == 1).sum() or 1)

        best = max(grid, key=f1)
        out[te] = p[te] >= best
    return [bool(v) for v in out]


def passes(x: dict[str, Any], r: dict[str, Any]) -> bool:
    a = x["prec"] >= r["prec"] and x["rec_lo"] >= r["rec"]
    b = x["rec"] >= r["rec"] and x["prec_lo"] >= r["prec"]
    return a or b


def scope(data: Path) -> list[str]:
    d = data / "eval" / "semantic_gates_v1"
    rows = _load(d / "scope_gold.jsonl")
    sc = {s["id"]: s["probs"] for s in _load(d / "scores_scope_gold.jsonl")}
    n_none = sum(1 for r in rows if sc.get(r["article_id"]) is None)
    out = [f"## 記事の範囲 (正解 {len(rows)} 件、確率なし {n_none})", ""]
    for subset in ("all", "u2", "acc1128"):
        rs = [r for r in rows if subset == "all" or r["set"] == subset]
        gold = [bool(r["gold_multi"]) for r in rs]
        y = np.array(gold, dtype=int)
        rx = [_regex(r) for r in rs]
        probs = [sc.get(r["article_id"]) or {} for r in rs]
        pm = np.array([p.get(MULTI, 0.0) for p in probs])
        q = [
            bool(p) and max((SINGLE, MULTI, NONE), key=lambda c: p.get(c, 0.0)) == MULTI
            for p in probs
        ]
        q = [qq if p else x.multi for qq, p, x in zip(q, probs, rx, strict=True)]  # fail_open
        arms: dict[str, list[bool]] = {
            "R 今の判定": [x.multi for x in rx],
            "R' 辞書だけ": [
                x.periodical_title or x.digest or x.leak_form or x.recap_type for x in rx
            ],
            "Q 問いだけ (argmax)": q,
            "Q 問い (分割外のしきい値)": _cv_threshold(pm, y),
        }
        feats = np.array([_features(r) for r in rs])
        qfeat = np.array([[p.get(SINGLE, 0.0), p.get(MULTI, 0.0), p.get(NONE, 0.0)] for p in probs])
        arms["L0 問いなしの学習器"] = _cv(feats, y)
        arms["QL 問い + 特徴"] = _cv(np.hstack([feats, qfeat]), y)
        base = _metrics(arms["R 今の判定"], gold)
        out += [
            f"### {subset} (n={len(rs)}, 正 {sum(gold)})",
            "",
            "| 腕 | 適合 (Wilson 下限) | 回収 (Wilson 下限) | tp/fp/fn | R に対する線 |",
            "|---|---|---|---|---|",
        ]
        for name, pred in arms.items():
            m = _metrics(pred, gold)
            ok = "—" if name.startswith("R ") else ("○" if passes(m, base) else "×")
            out.append(
                f"| {name} | {m['prec']:.3f} ({m['prec_lo']:.3f}) | {m['rec']:.3f} ({m['rec_lo']:.3f}) |"
                f" {m['tp']}/{m['fp']}/{m['fn']} | {ok} |"
            )
        out.append("")
    return out


def scope_pop(data: Path) -> list[str]:
    d = data / "eval" / "semantic_gates_v1"
    path = d / "scores_scope_pop.jsonl"
    if not path.exists():
        return ["## 母集団の食い違い: 未計算", ""]
    sc = {s["id"]: s["probs"] for s in _load(path)}
    rows = [r for r in _load(d / "scope_pop.jsonl") if r["article_id"] in sc]
    cells: Counter[tuple[bool, str]] = Counter()
    for r in rows:
        p = sc[r["article_id"]] or {}
        lab = max((SINGLE, MULTI, NONE), key=lambda c: p.get(c, 0.0)) if p else "なし(確率なし)"
        cells[(_regex(r).multi, lab)] += 1
    out = [
        f"## 母集団 (直近 3 日、{len(rows)} 記事) R × Q",
        "",
        "| R | Q | 件数 |",
        "|---|---|---|",
    ]
    out += [f"| {'複数' if k[0] else '-'} | {k[1]} | {v} |" for k, v in sorted(cells.items())]
    return [*out, ""]


def direction(data: Path) -> list[str]:
    d = data / "eval" / "semantic_gates_v1"
    path = d / "scores_direction_pop.jsonl"
    if not path.exists():
        return ["## 向き: 未計算", ""]
    sc = {s["id"]: s["probs"] for s in _load(path)}
    rows = [r for r in _load(d / "direction_pop.jsonl") if r["id"] in sc]
    cells: Counter[tuple[str, str, str]] = Counter()
    for r in rows:
        p = sc[r["id"]] or {}
        lab = max((AGREE, CONFLICT, UNSTATED), key=lambda c: p.get(c, 0.0)) if p else "確率なし"
        cells[(r["hypothesis"], word_table_baseline(r["hypothesis"], r["claim"]), lab)] += 1
    out = [
        f"## 向き (10-01〜11-28、{len(rows)} 改訂) 語表 × 問い (argmax)",
        "",
        "| 見立て | 語表 | 問い | 件数 |",
        "|---|---|---|---|",
    ]
    out += [f"| {k[0]} | {k[1]} | {k[2]} | {v} |" for k, v in sorted(cells.items())]
    tot: Counter[tuple[str, str]] = Counter()
    for k, v in cells.items():
        tot[(k[1], k[2])] += v
    out += ["", "| 語表 | 問い | 件数 (全見立て) |", "|---|---|---|"]
    out += [f"| {k[0]} | {k[1]} | {v} |" for k, v in sorted(tot.items())]
    return [*out, ""]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    a = ap.parse_args()
    text = "\n".join(scope(a.data) + scope_pop(a.data) + direction(a.data))
    (a.data / "eval" / "semantic_gates_v1" / "report.md").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
