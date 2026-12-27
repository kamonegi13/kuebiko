# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""群化の対の判定 v2 の学習 (docs/eventnews_grouping_plan_v2.md §15)。

  # 1) 特徴量 (コンテナ内。本番と同じ judge_v2.feature_vector で作る)
  docker compose run --rm --no-deps -T -v "$PWD/src:/app/src:ro" -v "$PWD/scripts:/app/scripts:ro" kuebiko \
      python scripts/train_pair_judge_v2.py features --out data/eval/pair_judge_v2/features.jsonl
  # 2) 学習と書き出し (sklearn のある環境。本番には sklearn を持ち込まない)
  python scripts/train_pair_judge_v2.py train --features data/eval/pair_judge_v2/features.jsonl \
      --out config/models/pair_judge_v2.json

正解は指示 v2 の Opus の判定 (S1・V1・v2 で判定済みの組)。問いの確率は data/eval/grouping_v2_s1/pair_probe.jsonl
(``pair_probe.QUESTION_VERSION`` と同じ文面で取った値) を使う。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, "/app")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

E = Path("data/eval")
LABELED = [
    (E / "grouping_v2_s1/pairs.jsonl", E / "grouping_v2_s1/gold.jsonl"),
    (E / "grouping_v2_v1/pairs.jsonl", E / "grouping_v2_v1/gold.jsonl"),
    (E / "cairn_split_1121/dev_pairs.jsonl", E / "cairn_split_1121/dev_gold_v2.jsonl"),
    (E / "cairn_split_1121/sample3.jsonl", E / "cairn_split_1121/gold3.jsonl"),
    (E / "cairn_split_1121/sample4.jsonl", E / "cairn_split_1121/gold4.jsonl"),
    (E / "recall_1122/pairs.jsonl", E / "recall_1122/gold.jsonl"),
]
PROBES = E / "grouping_v2_s1/pair_probe.jsonl"
SEED = 20261127


def _rj(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.open(encoding="utf-8") if x.strip()]


def features(out: Path) -> None:
    from src.eventnews.judge_v2 import PairProbe, feature_vector
    from src.storage.run_history import RunHistoryRepository
    from src.ui.services import eventnews_merge_job as merge_job
    from src.ui.services.pair_candidates import _sides

    probes = {x["key"]: x for x in _rj(PROBES)}
    repo = RunHistoryRepository()
    inputs = merge_job.load_merge_inputs(repo)
    sides = _sides(repo, inputs)
    rows, missing = [], 0
    for pf, gf in LABELED:
        gold = {x["key"]: x["final"] for x in _rj(gf)}
        for p in _rj(pf):
            k = p["a"] + "|" + p["b"]
            if k not in gold or gold[k] == "boundary":
                continue
            if p["a"] not in sides or p["b"] not in sides or k not in probes:
                missing += 1
                continue
            pr = probes[k]
            f = feature_vector(
                sides[p["a"]], sides[p["b"]], PairProbe(pr.get("p_def"), pr.get("p_cur"))
            )
            rows.append(
                {
                    "key": k,
                    "label": gold[k],
                    "ia": inputs.item_of[p["a"]],
                    "ib": inputs.item_of[p["b"]],
                    "x": f,
                }
            )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
    )
    print(f"特徴量 {len(rows)} 組 (窓の外・確率なしで外した {missing})")


def train(features_path: Path, out: Path, *, probe_model: str, kinds_model: str) -> None:
    import numpy as np
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.model_selection import GroupKFold

    from scripts.train_pair_model import export_trees
    from src.eventnews.judge_v2 import FEATURE_NAMES_V2
    from src.eventnews.pair_probe import QUESTION_VERSION

    rows = _rj(features_path)
    xs = np.array([r["x"] for r in rows], float)
    y = np.array([r["label"] == "same" for r in rows], int)
    parent: dict[str, str] = {}

    def root(a: str) -> str:
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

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
    order = np.argsort(-oof)
    tp = fp = 0
    threshold, best = 1.0, 0.0
    for i in order:
        tp += y[i]
        fp += 1 - y[i]
        if tp / (tp + fp) >= 0.95 and tp / y.sum() > best:
            best, threshold = tp / y.sum(), float(oof[i])
    model = rf().fit(xs, y)
    payload = {
        "version": 1,
        "feature_names": list(FEATURE_NAMES_V2),
        "threshold": threshold,
        "cv_recall_at_precision_095": best,
        "n_samples": len(y),
        "n_same": int(y.sum()),
        "question_version": QUESTION_VERSION,
        "probe_model": probe_model,
        "kinds_model": kinds_model,
        "trees": export_trees(model.estimators_),
    }
    out.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    print(
        f"学習 {len(y)} 組 (same {int(y.sum())}) しきい値 {threshold:.4f} 交差検証の回収 {best:.3f} → {out}"
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("features")
    f.add_argument("--out", type=Path, required=True)
    t = sub.add_parser("train")
    t.add_argument("--features", type=Path, required=True)
    t.add_argument("--out", type=Path, required=True)
    t.add_argument("--probe-model", required=True)
    t.add_argument("--kinds-model", required=True)
    a = ap.parse_args()
    if a.cmd == "features":
        features(a.out)
    else:
        train(a.features, a.out, probe_model=a.probe_model, kinds_model=a.kinds_model)


if __name__ == "__main__":
    main()
