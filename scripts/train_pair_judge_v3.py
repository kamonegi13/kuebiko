# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""群化の対の判定 v3 の学習 (docs/replay_prereg/pair_question_v3.md、2026-11-28)。

特徴 = v2 の学習の特徴の前半 (``pair_features`` + ``judge_v2.EXTRA_NAMES``、``data/eval/pair_judge_v2/features.jsonl`` の
最初の 31 列、11-27 に本番と同じ関数で作った値) + 問い v3 の 4 択 (Gemma 4、1 問だけ = 事前登録 §4 の R3)。
問いの確率は使い捨てコンテナで取り直したファイル (1 行 1 組: key, v3)。

τ = 交差検証 (事象で分けた 5 分割 × 10 回) の予測で、誤統合 2 : 取りこぼし 1 の期待損失 (2·FP + FN) が最小の点
(2026-11-28 利用者判断の代償の比)。sklearn のある環境で:

  uv run --no-project --with scikit-learn --with numpy python scripts/train_pair_judge_v3.py \\
      --base data/eval/pair_judge_v2/features.jsonl --probes <v3_probes.jsonl> --out config/models/pair_judge_v3.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SEED = 20261127
COST_FALSE_MERGE = 2.0
COST_MISS = 1.0
N_BASE = 31  # FEATURE_NAMES (23) + EXTRA_NAMES (8)
#: P2-03: features.jsonl の 0..30 のうち event_kind 4 列 (19..22) を除く 27 列
NON_KIND_BASE_INDICES = tuple(i for i in range(N_BASE) if i not in (19, 20, 21, 22))
CHOICES = ("同一", "系統", "包含", "別")


def _rows(base: Path, probes: Path) -> tuple[list[dict], dict[str, dict]]:
    pr = {}
    for line in probes.open(encoding="utf-8"):
        if line.strip():
            x = json.loads(line)
            pr[x["key"]] = x
    rows = [json.loads(x) for x in base.open(encoding="utf-8") if x.strip()]
    return [r for r in rows if r["key"] in pr], pr


def _x(r: dict, p: dict) -> list[float]:
    d = p.get("v3") or {}
    raw = r["x"]
    return [float(raw[i]) for i in NON_KIND_BASE_INDICES] + [float(d.get(c, 0.5)) for c in CHOICES]


def tau_by_cost(oof, y) -> tuple[float, float]:  # type: ignore[no-untyped-def]
    import numpy as np

    best_t, best_c = 0.5, float("inf")
    for t in np.unique(oof):
        pred = oof >= t
        cost = COST_FALSE_MERGE * float(((pred == 1) & (y == 0)).sum()) + COST_MISS * float(
            ((pred == 0) & (y == 1)).sum()
        )
        if cost < best_c:
            best_t, best_c = float(t), cost
    return best_t, best_c


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--probes", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--kinds-model", default=None)
    a = ap.parse_args()

    import numpy as np
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.model_selection import GroupKFold

    from scripts.train_pair_model import export_trees
    from src.eventnews.judge_v3 import FEATURE_NAMES_V3
    from src.eventnews.pair_probe_v3 import PROBE_FORMAT_V3, QUESTION_VERSION_V3

    rows, pr = _rows(a.base, a.probes)
    xs = np.array([_x(r, pr[r["key"]]) for r in rows], float)
    assert xs.shape[1] == len(FEATURE_NAMES_V3)
    y = np.array([r["label"] == "same" for r in rows], int)
    models = {pr[r["key"]].get("model", "") for r in rows}
    parent: dict[str, str] = {}

    def root(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for r in rows:
        parent[root(r["ia"])] = root(r["ib"])
    g = np.array([root(r["ia"]) for r in rows])

    def rf() -> RandomForestClassifier:
        return RandomForestClassifier(
            n_estimators=400, min_samples_leaf=3, class_weight="balanced", random_state=0
        )

    oof, n = np.zeros(len(y)), np.zeros(len(y))
    for rep in range(10):
        ug = np.unique(g)
        perm = dict(zip(ug, np.random.default_rng(SEED + rep).permutation(len(ug)), strict=True))
        g2 = np.array([perm[x] for x in g])
        for tr, te in GroupKFold(5).split(xs, y, g2):
            oof[te] += rf().fit(xs[tr], y[tr]).predict_proba(xs[te])[:, 1]
            n[te] += 1
    oof /= n
    tau, cost = tau_by_cost(oof, y)
    pred = oof >= tau
    model = rf().fit(xs, y)
    payload = {
        "version": 1,
        "feature_names": list(FEATURE_NAMES_V3),
        "tau": tau,
        "tau_rule": f"min {COST_FALSE_MERGE:g}*FP + {COST_MISS:g}*FN on out-of-fold",
        "cv_precision_at_tau": float(y[pred].mean()) if pred.any() else 0.0,
        "cv_recall_at_tau": float(pred[y == 1].mean()),
        "n_samples": len(y),
        "n_same": int(y.sum()),
        "question_version": QUESTION_VERSION_V3,
        "probe_format": PROBE_FORMAT_V3,
        "probe_model": sorted(models)[0] if len(models) == 1 else ",".join(sorted(models)),
        "trees": export_trees(model.estimators_),
    }
    if a.kinds_model:
        payload["kinds_model"] = a.kinds_model
    a.out.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    print(
        f"学習 {len(y)} 組 (same {int(y.sum())}) τ {tau:.4f} (代償 {cost:g}) 交差検証の適合 {payload['cv_precision_at_tau']:.3f}"
        f" 回収 {payload['cv_recall_at_tau']:.3f} → {a.out}"
    )


if __name__ == "__main__":
    main()
