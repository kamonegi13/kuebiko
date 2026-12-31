#!/usr/bin/env python3
"""P2-02: 中核 ML モデルの S 由来特徴量アブレーション (Arm 0 / Arm 1 / Arm 2)。

対象 5 ML (pure CPU / $0):
1. pair_judge_v3.json (884 pairs, 10x5 GroupKFold)
2. relation_model.json (event_relations_goldset_v3, 5-fold StratifiedKFold)
3. deep_dive_model.json (deep_dive_labels, Ridge CV Spearman/Pearson/top-20)
4. detect_model.json (detect_goldset, 5-fold StratifiedKFold LR)
5. severity_s3_model.json (data/eval/sevcmp/items.jsonl, 5x5 StratifiedKFold RF + gemma4:26b 固定腕)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _ensure_host_pg_env() -> None:
    if os.environ.get("DATABASE_URL"):
        return
    env_file = REPO_ROOT / ".env"
    if not env_file.exists():
        return
    vals: dict[str, str] = {}
    for ln in env_file.read_text(encoding="utf-8").splitlines():
        if "=" in ln and not ln.strip().startswith("#"):
            k, v = ln.split("=", 1)
            vals[k.strip()] = v.strip().strip('"').strip("'")
    if vals.get("DATABASE_URL"):
        os.environ["DATABASE_URL"] = vals["DATABASE_URL"].replace(
            "@postgres:5432/", "@127.0.0.1:5433/"
        )
    elif vals.get("POSTGRES_PASSWORD"):
        user = vals.get("POSTGRES_USER", "kuebiko")
        db = vals.get("POSTGRES_DB", "kuebiko")
        os.environ["DATABASE_URL"] = (
            f"postgresql://{user}:{vals['POSTGRES_PASSWORD']}@127.0.0.1:5433/{db}"
        )


def ablate_pair_judge_v3() -> dict[str, Any]:
    import numpy as np
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import f1_score, roc_auc_score
    from sklearn.model_selection import GroupKFold

    from scripts.restamp_pair_features import KIND_COLUMN_INDICES
    from scripts.train_pair_judge_v3 import CHOICES, N_BASE, SEED, tau_by_cost

    base_path = REPO_ROOT / "data/eval/pair_judge_v2/features_s27.jsonl"
    probes_path = REPO_ROOT / "data/eval/s27_probes_1225/pair_v3_857_s27.jsonl"
    probes = {
        json.loads(ln)["key"]: json.loads(ln)
        for ln in probes_path.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    }
    rows = [
        json.loads(ln)
        for ln in base_path.read_text(encoding="utf-8").splitlines()
        if ln.strip() and json.loads(ln)["key"] in probes
    ]
    xs = np.array(
        [
            list(r["x"][:N_BASE])
            + [float((probes[r["key"]].get("v3") or {}).get(c, 0.5)) for c in CHOICES]
            for r in rows
        ],
        dtype=float,
    )
    y = np.array([r["label"] == "same" for r in rows], dtype=int)
    parent: dict[str, str] = {}

    def root(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for r in rows:
        parent[root(r["ia"])] = root(r["ib"])
    groups = np.array([root(r["ia"]) for r in rows])

    probe_indices = set(range(N_BASE, xs.shape[1]))
    kind_indices = set(KIND_COLUMN_INDICES)
    arms = {
        "arm0_full": list(range(xs.shape[1])),
        "arm1_drop_event_kind": [i for i in range(xs.shape[1]) if i not in kind_indices],
        "arm2_drop_all_strong_s": [
            i for i in range(xs.shape[1]) if i not in (kind_indices | probe_indices)
        ],
    }
    out: dict[str, Any] = {"n_samples": int(len(y)), "arms": {}}
    for name, cols in arms.items():
        x_sub = xs[:, cols]
        oof = np.zeros(len(y))
        cnt = np.zeros(len(y))
        for rep in range(5):
            ug = np.unique(groups)
            perm = dict(
                zip(ug, np.random.default_rng(SEED + rep).permutation(len(ug)), strict=True)
            )
            g2 = np.array([perm[g] for g in groups])
            for tr, te in GroupKFold(5).split(x_sub, y, g2):
                m = RandomForestClassifier(
                    n_estimators=200, min_samples_leaf=3, class_weight="balanced", random_state=0
                ).fit(x_sub[tr], y[tr])
                oof[te] += m.predict_proba(x_sub[te])[:, 1]
                cnt[te] += 1
        oof /= cnt
        tau, cost = tau_by_cost(oof, y)
        pred = (oof >= tau).astype(int)
        out["arms"][name] = {
            "n_features": len(cols),
            "auc": round(float(roc_auc_score(y, oof)), 4),
            "f1": round(float(f1_score(y, pred)), 4),
            "cost": float(cost),
        }
    return out


def ablate_relation_model() -> dict[str, Any]:
    from sklearn.metrics import f1_score, roc_auc_score

    from scripts.train_relation_model import GOLD, build_xy, choose_threshold, cv_probabilities
    from src.eventnews.relation_pair_features import FEATURE_NAMES
    from src.storage.run_history import RunHistoryRepository

    os.environ["RELATION_TRAIN_WINDOW_DAYS"] = "365"
    repo = RunHistoryRepository()
    x, y = build_xy(repo, REPO_ROOT / GOLD)
    if len(y) < 20:
        return {"skipped": True, "n_samples": int(len(y))}
    kind_drop = {i for i, n in enumerate(FEATURE_NAMES) if n in ("kinds_disjoint", "kinds_known")}
    arms = {
        "arm0_full": list(range(len(FEATURE_NAMES))),
        "arm1_drop_event_kind": [i for i in range(len(FEATURE_NAMES)) if i not in kind_drop],
    }
    out: dict[str, Any] = {"n_samples": int(len(y)), "n_pos": int(y.sum()), "arms": {}}
    for name, cols in arms.items():
        p = cv_probabilities(x[:, cols], y)
        tau, prec, rec = choose_threshold(p, y, min_precision=0.8)
        pred = (p >= tau).astype(int)
        out["arms"][name] = {
            "n_features": len(cols),
            "auc": round(float(roc_auc_score(y, p)), 4),
            "f1": round(float(f1_score(y, pred)), 4),
            "precision_at_tau": round(prec, 4),
            "recall_at_tau": round(rec, 4),
        }
    return out


def ablate_deep_dive_model() -> dict[str, Any]:
    import numpy as np
    from sklearn.linear_model import Ridge
    from sklearn.model_selection import KFold
    from sklearn.preprocessing import StandardScaler

    from scripts.train_deep_dive_ml import build_matrix, load_labels, top_k_agreement
    from src.digest.deep_dive_features import DD_FEATURE_NAMES
    from src.storage.run_history import RunHistoryRepository

    labels_path = REPO_ROOT / "data/mlx/deep_dive_labels.jsonl"
    rows = load_labels(labels_path)
    repo = RunHistoryRepository()
    x, y, _ = build_matrix(rows, repo, kinds={})
    if len(y) < 20:
        return {"skipped": True, "n_samples": int(len(y))}
    kind_drop = {i for i, n in enumerate(DD_FEATURE_NAMES) if n.startswith("kind=")}
    arms = {
        "arm0_full": list(range(len(DD_FEATURE_NAMES))),
        "arm1_drop_event_kind": [i for i in range(len(DD_FEATURE_NAMES)) if i not in kind_drop],
    }
    out: dict[str, Any] = {"n_samples": int(len(y)), "arms": {}}
    for name, cols in arms.items():
        x_sub = x[:, cols]
        oof = np.zeros(len(y))
        for tr, te in KFold(5, shuffle=True, random_state=0).split(x_sub):
            sc = StandardScaler().fit(x_sub[tr])
            m = Ridge(alpha=1.0).fit(sc.transform(x_sub[tr]), y[tr])
            oof[te] = m.predict(sc.transform(x_sub[te]))
        corr = float(np.corrcoef(y, oof)[0, 1]) if np.std(oof) > 0 else 0.0
        out["arms"][name] = {
            "n_features": len(cols),
            "pearson_r": round(corr, 4),
            "top20_agree": round(float(top_k_agreement(y, oof, k=20)), 4),
        }
    return out


def ablate_detect_model() -> dict[str, Any]:
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import f1_score, roc_auc_score
    from sklearn.model_selection import StratifiedKFold
    from sklearn.preprocessing import StandardScaler

    from scripts.train_detect_ml import GOLD, KIND_FILES, _jsonl
    from src.storage.run_history import RunHistoryRepository
    from src.synthesis.grounded.detect_features import FEATURE_NAMES, feature_vector
    from src.synthesis.grounded.detect_ml import build_detect_articles

    gold = {str(g["article_id"]): g for g in _jsonl(REPO_ROOT / GOLD)}
    kinds = {
        str(r["article_id"]): str(r["kind"]) for f in KIND_FILES for r in _jsonl(REPO_ROOT / f)
    }
    repo = RunHistoryRepository()
    arts = build_detect_articles(repo, sorted(gold), kinds)
    ids = [aid for aid in sorted(gold) if aid in arts]
    if len(ids) < 20:
        return {"skipped": True, "n_samples": len(ids)}
    x = np.array([feature_vector(arts[aid]) for aid in ids], dtype=float)
    y = np.array([1 if bool(gold[aid].get("gold_open")) else 0 for aid in ids], dtype=int)

    kind_drop = {i for i, n in enumerate(FEATURE_NAMES) if n.startswith("kind=")}
    axes_drop = {i for i, n in enumerate(FEATURE_NAMES) if n.startswith("axis_")}
    arms = {
        "arm0_full": list(range(len(FEATURE_NAMES))),
        "arm1_drop_event_kind": [i for i in range(len(FEATURE_NAMES)) if i not in kind_drop],
        "arm2_drop_kind_and_axes": [
            i for i in range(len(FEATURE_NAMES)) if i not in (kind_drop | axes_drop)
        ],
    }
    out: dict[str, Any] = {"n_samples": int(len(y)), "n_pos": int(y.sum()), "arms": {}}
    if y.sum() < 5:
        out["skipped_reason"] = f"too_few_positives ({int(y.sum())})"
        return out
    for name, cols in arms.items():
        x_sub = x[:, cols]
        oof = np.zeros(len(y))
        for tr, te in StratifiedKFold(5, shuffle=True, random_state=0).split(x_sub, y):
            sc = StandardScaler().fit(x_sub[tr])
            clf = LogisticRegression(C=0.3, class_weight="balanced", max_iter=1000).fit(
                sc.transform(x_sub[tr]), y[tr]
            )
            oof[te] = clf.predict_proba(sc.transform(x_sub[te]))[:, 1]
        out["arms"][name] = {
            "n_features": len(cols),
            "auc": round(float(roc_auc_score(y, oof)), 4),
            "f1_at_05": round(float(f1_score(y, (oof >= 0.5).astype(int))), 4),
        }
    return out


def ablate_severity_s3_model() -> dict[str, Any]:
    import numpy as np
    from sklearn.metrics import f1_score, roc_auc_score

    from scripts.train_severity_s3_model import (
        ITEMS,
        SEVDIR,
        choose_threshold,
        feature_names,
        load_probes,
        meta_of,
        oof_probabilities,
    )
    from src.cti import severity_c as sc
    from src.eval.severity_gold_marks import gold_exclusion

    raw_items = [
        json.loads(ln)
        for ln in (REPO_ROOT / ITEMS).read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    items = [
        r
        for r in raw_items
        if gold_exclusion(str(r["article_id"]), str(r.get("event_kind") or "")) is None
    ]
    probes_sft = load_probes(
        "kuebiko-sft:s24b", path=REPO_ROOT / SEVDIR / "probe_kuebiko-sft_s24b.jsonl"
    )
    probes_26b = load_probes("gemma4:26b", path=REPO_ROOT / SEVDIR / "probe_gemma4_26b.jsonl")

    both = [r for r in items if r["article_id"] in probes_sft and r["article_id"] in probes_26b]
    fnames = feature_names(both)
    y = np.array(
        [
            1
            if str(r.get("gold_severity") or r.get("label") or "").upper() == "S3" or r.get("is_s3")
            else 0
            for r in both
        ],
        dtype=int,
    )

    def _mat(probe_map: dict[str, dict[str, float | None]]) -> Any:
        return np.array(
            [sc.feature_vector(fnames, probe_map[r["article_id"]], meta_of(r)) for r in both],
            dtype=float,
        )

    x_sft = _mat(probes_sft)
    x_26b = _mat(probes_26b)
    kind_drop = {i for i, n in enumerate(fnames) if n.startswith(sc.KIND_PREFIX)}
    probe_drop = {i for i, n in enumerate(fnames) if n.startswith(sc.PROBE_PREFIX)}

    arm_specs = [
        ("arm0_sft_full", x_sft, list(range(len(fnames)))),
        ("arm1_sft_drop_event_kind", x_sft, [i for i in range(len(fnames)) if i not in kind_drop]),
        ("arm2_fixed_gemma4_26b_full", x_26b, list(range(len(fnames)))),
        (
            "arm2b_fixed_gemma4_26b_drop_kind",
            x_26b,
            [i for i in range(len(fnames)) if i not in kind_drop],
        ),
        (
            "arm3_meta_only_no_probe_no_kind",
            x_sft,
            [i for i in range(len(fnames)) if i not in (kind_drop | probe_drop)],
        ),
    ]
    out: dict[str, Any] = {"n_samples": int(len(y)), "n_s3": int(y.sum()), "arms": {}}
    if y.sum() < 5:
        out["skipped_reason"] = f"too_few_s3 ({int(y.sum())})"
        return out
    for name, mat, cols in arm_specs:
        p = oof_probabilities(mat[:, cols], y)
        tau, rec, prec, _ = choose_threshold(p, y, recall=0.90)
        out["arms"][name] = {
            "n_features": len(cols),
            "auc": round(float(roc_auc_score(y, p)), 4),
            "prec_at_90rec": round(prec, 4),
            "f1_at_tau": round(float(f1_score(y, (p >= tau).astype(int))), 4),
        }
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="P2-02 Core ML S-feature ablation")
    ap.add_argument("--out", type=Path, default=Path("data/eval/phase2/ml_s_ablation.json"))
    args = ap.parse_args()

    _ensure_host_pg_env()
    report = {
        "pair_judge_v3": ablate_pair_judge_v3(),
        "relation_model": ablate_relation_model(),
        "deep_dive_model": ablate_deep_dive_model(),
        "detect_model": ablate_detect_model(),
        "severity_s3_model": ablate_severity_s3_model(),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
