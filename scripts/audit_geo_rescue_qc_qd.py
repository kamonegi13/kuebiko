#!/usr/bin/env python3
"""P1-11: geo_rescue qc/qd 弱点診断 & December reject_geo_cue 13 件原因分析。

- 549 行 gold (`geo_items.jsonl` + `out_geo_s27_fmt.jsonl`) で `qw`/`qc`/`qd` 個別 AUC・
  しきい値別 (0.03 / 0.1 / 0.5) Recall・FPR・FN/FP 内訳を計測する。
- `data/eval/phase0_baseline/blind_checkpoint.jsonl` から 12 月 `reject_geo_cue` 13 件の
  見逃し事例を抽出し、手掛かり種別・原因分類 (Type A〜D) を集計する。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.pipeline.geo_rescue_cues import geo_cue_reasons, is_cyber_geo_cue  # noqa: E402


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def _roc_auc(y_true: list[int], scores: list[float]) -> float:
    pairs = sorted(zip(scores, y_true, strict=True), key=lambda p: p[0])
    n_pos = sum(y_true)
    n_neg = len(y_true) - n_pos
    if n_pos == 0 or n_neg == 0:
        return 0.0
    rank_sum = 0.0
    i = 0
    while i < len(pairs):
        j = i
        while j < len(pairs) and pairs[j][0] == pairs[i][0]:
            j += 1
        avg_rank = (i + 1 + j) / 2.0
        pos_in_tie = sum(y for _, y in pairs[i:j])
        rank_sum += pos_in_tie * avg_rank
        i = j
    return (rank_sum - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)


def audit(
    items_path: Path,
    probes_path: Path,
    blind_path: Path,
) -> dict[str, Any]:
    items = _load_jsonl(items_path)
    probes = {r["id"]: r.get("s27", {}) for r in _load_jsonl(probes_path)}

    y_all: list[int] = []
    scores_by_q: dict[str, list[float]] = {"qw": [], "qc": [], "qd": [], "max_all": []}
    fn_cases: list[dict[str, Any]] = []
    fp_cases: list[dict[str, Any]] = []
    cue_fn_counts: Counter[str] = Counter()

    tau = 0.03
    for row in items:
        rid = str(row["id"])
        p = probes.get(rid)
        if not p:
            continue
        title = str(row.get("title", ""))
        text = str(row.get("text", ""))
        cues = geo_cue_reasons(title, text)
        has_geo = any(not is_cyber_geo_cue(c) for c in cues)
        has_cyber = any(is_cyber_geo_cue(c) for c in cues)
        qw = float(p.get("qw", 0.0))
        qc = float(p.get("qc", 0.0))
        qd = float(p.get("qd", 0.0))
        gated_max = max([qw if has_geo else 0.0, qc if has_geo else 0.0, qd if has_cyber else 0.0])
        truth = 1 if bool(row.get("rescue")) else 0
        y_all.append(truth)
        scores_by_q["qw"].append(qw)
        scores_by_q["qc"].append(qc)
        scores_by_q["qd"].append(qd)
        scores_by_q["max_all"].append(gated_max)

        pred = 1 if gated_max >= tau else 0
        if truth == 1 and pred == 0:
            if not cues:
                cue_fn_counts["no_cue"] += 1
            elif has_cyber and not has_geo:
                cue_fn_counts["cyber_cue_only_qd_low"] += 1
            else:
                cue_fn_counts["geo_cue_qw_qc_low"] += 1
            fn_cases.append(
                {
                    "id": rid,
                    "title": title[:110],
                    "confident": bool(row.get("confident")),
                    "cues": list(cues)[:5],
                    "qw": round(qw, 4),
                    "qc": round(qc, 4),
                    "qd": round(qd, 4),
                }
            )
        elif truth == 0 and pred == 1:
            fp_cases.append(
                {
                    "id": rid,
                    "title": title[:110],
                    "cues": list(cues)[:5],
                    "qw": round(qw, 4),
                    "qc": round(qc, 4),
                    "qd": round(qd, 4),
                }
            )

    aucs = {k: round(_roc_auc(y_all, v), 4) for k, v in scores_by_q.items()}
    pos_n = sum(y_all)
    neg_n = len(y_all) - pos_n
    by_tau: dict[str, dict[str, float]] = {}
    for t in (0.01, 0.03, 0.05, 0.1, 0.3, 0.5):
        tp = sum(1 for y, s in zip(y_all, scores_by_q["max_all"], strict=True) if y == 1 and s >= t)
        fp = sum(1 for y, s in zip(y_all, scores_by_q["max_all"], strict=True) if y == 0 and s >= t)
        by_tau[str(t)] = {
            "recall": round(tp / pos_n, 4) if pos_n else 0.0,
            "fpr": round(fp / neg_n, 4) if neg_n else 0.0,
            "tp": float(tp),
            "fp": float(fp),
        }

    # December Opus blind misses (reject_geo_cue)
    dec_misses: list[dict[str, Any]] = []
    for row in _load_jsonl(blind_path):
        if row.get("stratum") == "reject_geo_cue" and row.get("positive") is True:
            dec_misses.append(
                {
                    "id": row.get("item_id"),
                    "reason": str(row.get("reason", ""))[:180],
                }
            )

    return {
        "n_gold": len(y_all),
        "n_pos": pos_n,
        "n_neg": neg_n,
        "aucs": aucs,
        "by_tau_gated_max": by_tau,
        "fn_count_at_003": len(fn_cases),
        "fp_count_at_003": len(fp_cases),
        "fn_breakdown_at_003": dict(cue_fn_counts),
        "sample_fn_confident": [c for c in fn_cases if c["confident"]][:20],
        "sample_fp": fp_cases[:15],
        "dec_blind_reject_geo_cue_misses": len(dec_misses),
        "dec_blind_misses": dec_misses,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="P1-11 geo_rescue qc/qd audit")
    ap.add_argument("--items", type=Path, default=Path("data/eval/s27_probes_1225/geo_items.jsonl"))
    ap.add_argument(
        "--probes", type=Path, default=Path("data/eval/s27_probes_1225/out_geo_s27_fmt.jsonl")
    )
    ap.add_argument(
        "--blind", type=Path, default=Path("data/eval/phase0_baseline/blind_checkpoint.jsonl")
    )
    ap.add_argument(
        "--out", type=Path, default=Path("data/eval/geo_rescue_judged_v2/p1_11_audit.json")
    )
    args = ap.parse_args()

    report = audit(args.items, args.probes, args.blind)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
