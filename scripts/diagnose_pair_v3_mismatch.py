#!/usr/bin/env python3
"""P1-01: pair_judge_v3.json の s26r vs s27det28c event_kind 不一致診断スクリプト。

`features.jsonl` (s26r) と `features_s27.jsonl` (s27det28c) の種別対 4 列差分と、
10x5 GroupKFold CV 上でのクロス評価 (s26r 学習 → s27 推論の本番不一致) および
s27 再学習時の ROC-AUC / F1 / 期待損失 (2*FP + FN) を計測する。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.restamp_pair_features import KIND_COLUMN_INDICES, KIND_COLUMN_NAMES  # noqa: E402
from scripts.train_pair_judge_v3 import (  # noqa: E402
    CHOICES,
    COST_FALSE_MERGE,
    COST_MISS,
    N_BASE,
    SEED,
    tau_by_cost,
)


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]


def _build_matrix(rows: list[dict[str, Any]], probes: dict[str, dict[str, Any]]) -> Any:
    import numpy as np

    mat = []
    for r in rows:
        d = probes[r["key"]].get("v3") or {}
        mat.append(list(r["x"][:N_BASE]) + [float(d.get(c, 0.5)) for c in CHOICES])
    return np.array(mat, dtype=float)


def _group_ids(rows: list[dict[str, Any]]) -> Any:
    import numpy as np

    parent: dict[str, str] = {}

    def root(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for r in rows:
        parent[root(r["ia"])] = root(r["ib"])
    return np.array([root(r["ia"]) for r in rows])


def _metrics(y: Any, probs: Any, tau: float) -> dict[str, float]:
    from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score

    pred = (probs >= tau).astype(int)
    fp = int(((pred == 1) & (y == 0)).sum())
    fn = int(((pred == 0) & (y == 1)).sum())
    cost = COST_FALSE_MERGE * fp + COST_MISS * fn
    return {
        "auc": float(roc_auc_score(y, probs)),
        "f1": float(f1_score(y, pred)),
        "precision": float(precision_score(y, pred, zero_division=0)),
        "recall": float(recall_score(y, pred, zero_division=0)),
        "fp": float(fp),
        "fn": float(fn),
        "cost": float(cost),
        "tau": float(tau),
    }


def diagnose(
    base_s26: Path,
    base_s27: Path,
    probes_path: Path,
    model_path: Path,
) -> dict[str, Any]:
    import numpy as np
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.model_selection import GroupKFold

    probes = {r["key"]: r for r in _load_jsonl(probes_path)}
    rows_s26 = [r for r in _load_jsonl(base_s26) if r["key"] in probes]
    rows_s27_map = {r["key"]: r for r in _load_jsonl(base_s27)}
    rows_s27 = [rows_s27_map[r["key"]] for r in rows_s26 if r["key"] in rows_s27_map]
    assert len(rows_s26) == len(rows_s27), "s26/s27 row count mismatch"

    # 1. Kind column diff stats
    per_col_diffs: dict[str, int] = dict.fromkeys(KIND_COLUMN_NAMES, 0)
    any_kind_diff = 0
    for r26, r27 in zip(rows_s26, rows_s27, strict=True):
        row_diff = False
        for name, idx in zip(KIND_COLUMN_NAMES, KIND_COLUMN_INDICES, strict=True):
            if r26["x"][idx] != r27["x"][idx]:
                per_col_diffs[name] += 1
                row_diff = True
        if row_diff:
            any_kind_diff += 1

    x26 = _build_matrix(rows_s26, probes)
    x27 = _build_matrix(rows_s27, probes)
    y = np.array([r["label"] == "same" for r in rows_s26], dtype=int)
    groups = _group_ids(rows_s26)

    # 2. 10x5 GroupKFold CV:
    #    - oof_26_on_26: train s26 -> eval s26 (baseline)
    #    - oof_26_on_27: train s26 -> eval s27 (current production mismatch!)
    #    - oof_27_on_27: train s27 -> eval s27 (retrained on s27!)
    #    - oof_nokind:   train/eval without kind_* 4 columns (ablation)
    keep_cols = [i for i in range(x27.shape[1]) if i not in KIND_COLUMN_INDICES]
    x_nokind = x27[:, keep_cols]

    oof_26_26 = np.zeros(len(y))
    oof_26_27 = np.zeros(len(y))
    oof_27_27 = np.zeros(len(y))
    oof_nokind = np.zeros(len(y))
    counts = np.zeros(len(y))

    def make_rf() -> RandomForestClassifier:
        return RandomForestClassifier(
            n_estimators=400, min_samples_leaf=3, class_weight="balanced", random_state=0
        )

    for rep in range(10):
        ug = np.unique(groups)
        perm = dict(zip(ug, np.random.default_rng(SEED + rep).permutation(len(ug)), strict=True))
        g2 = np.array([perm[g] for g in groups])
        for tr, te in GroupKFold(5).split(x26, y, g2):
            m26 = make_rf().fit(x26[tr], y[tr])
            oof_26_26[te] += m26.predict_proba(x26[te])[:, 1]
            oof_26_27[te] += m26.predict_proba(x27[te])[:, 1]

            m27 = make_rf().fit(x27[tr], y[tr])
            oof_27_27[te] += m27.predict_proba(x27[te])[:, 1]

            mnk = make_rf().fit(x_nokind[tr], y[tr])
            oof_nokind[te] += mnk.predict_proba(x_nokind[te])[:, 1]
            counts[te] += 1

    oof_26_26 /= counts
    oof_26_27 /= counts
    oof_27_27 /= counts
    oof_nokind /= counts

    tau_26, _ = tau_by_cost(oof_26_26, y)
    tau_27, _ = tau_by_cost(oof_27_27, y)
    tau_nk, _ = tau_by_cost(oof_nokind, y)

    pred_26_26 = oof_26_26 >= tau_26
    pred_26_27 = oof_26_27 >= tau_26
    pred_27_27 = oof_27_27 >= tau_27
    flip_prod_mismatch = int((pred_26_26 != pred_26_27).sum())
    flip_retrain = int((pred_26_27 != pred_27_27).sum())

    model_meta = json.loads(model_path.read_text(encoding="utf-8"))
    m_26_26 = _metrics(y, oof_26_26, tau_26)
    m_26_27 = _metrics(y, oof_26_27, tau_26)
    m_27_27 = _metrics(y, oof_27_27, tau_27)
    m_nokind = _metrics(y, oof_nokind, tau_nk)

    auc_drop = m_26_26["auc"] - m_26_27["auc"]
    mismatch_rate = flip_prod_mismatch / len(y)
    retrain_improves = (m_27_27["cost"] < m_26_27["cost"]) or (
        m_27_27["auc"] - m_26_27["auc"] > 0.005
    )
    exceeds_threshold = (auc_drop > 0.005) or (mismatch_rate > 0.02)
    if exceeds_threshold and retrain_improves:
        recommendation = "retrain_s27"
    elif not retrain_improves and m_nokind["cost"] <= m_26_27["cost"]:
        recommendation = "keep_current_and_decouple_kind_features_in_p2"
    else:
        recommendation = "keep_current"

    return {
        "n_pairs": len(y),
        "n_same": int(y.sum()),
        "current_model_meta": {
            "probe_model": model_meta.get("probe_model"),
            "kinds_model": model_meta.get("kinds_model"),
            "tau": model_meta.get("tau"),
        },
        "kind_column_diffs": {
            "any_diff_pairs": any_kind_diff,
            "any_diff_pct": round(100.0 * any_kind_diff / len(y), 2),
            "per_column": per_col_diffs,
        },
        "cv_arms": {
            "s26_train_s26_eval": m_26_26,
            "s26_train_s27_eval_prod_mismatch": m_26_27,
            "s27_train_s27_eval_retrained": m_27_27,
            "no_kind_features_ablation": m_nokind,
        },
        "deltas": {
            "auc_drop_s26_to_s27_mismatch": round(auc_drop, 6),
            "auc_gain_retrain_vs_mismatch": round(m_27_27["auc"] - m_26_27["auc"], 6),
            "cost_delta_retrain_vs_mismatch": m_27_27["cost"] - m_26_27["cost"],
            "flip_count_s26_vs_mismatch": flip_prod_mismatch,
            "flip_rate_s26_vs_mismatch_pct": round(100.0 * mismatch_rate, 2),
            "flip_count_mismatch_vs_retrain": flip_retrain,
        },
        "recommendation": recommendation,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Diagnose pair_judge_v3 s26r vs s27det28c mismatch")
    ap.add_argument("--base-s26", type=Path, default=Path("data/eval/pair_judge_v2/features.jsonl"))
    ap.add_argument(
        "--base-s27", type=Path, default=Path("data/eval/pair_judge_v2/features_s27.jsonl")
    )
    ap.add_argument(
        "--probes", type=Path, default=Path("data/eval/s27_probes_1225/pair_v3_857_s27.jsonl")
    )
    ap.add_argument("--model", type=Path, default=Path("config/models/pair_judge_v3.json"))
    ap.add_argument("--out", type=Path, default=Path("data/eval/pair_judge_v2/p1_01_diag.json"))
    args = ap.parse_args()

    result = diagnose(args.base_s26, args.base_s27, args.probes, args.model)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
