# ruff: noqa: E501
"""設計を凍結する (Opus を呼ぶ前に 1 回だけ)。

    .venv/bin/python -m scripts.s26_audit.design          # design.json と items.jsonl を書く (既にあれば拒否)
    .venv/bin/python -m scripts.s26_audit.design --check  # 書かずに件数だけ表示

items.jsonl は標本の id と層だけ (本文・教師の出力は持たない。run.py が dataset から読む)。
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter, defaultdict
from datetime import UTC, datetime
from typing import Any

from scripts.s26_audit import common as c

#: 要約の層 = (旧 importance, 新 importance)。付け直しで変わった層を厚く、変わらない層も取る
SUMMARY_ALLOC = {
    ("high", "medium"): 30,
    ("medium", "high"): 30,
    ("low", "medium"): 17,
    ("medium", "low"): 30,
    ("high", "high"): 25,
    ("medium", "medium"): 25,
    ("low", "low"): 23,
}
#: 要約以外 (s25 の教師のまま、s24/s25 で各 30 の再監査に合格済み) は薄く広く
OTHER_ALLOC = {
    "triage": 15, "pir": 12, "axes": 10, "judgment": 12, "ach": 15, "pir_focus": 10,
    "ioc_verify": 10, "ach_aux": 8, "dedup_judge": 6, "kind": 10, "pair": 6, "none": 6,
}
N_PASS2_SUMMARY = 30
N_PASS2_OTHER = 10
#: 段ごとの Opus の回数の上限 (合計 = 依頼の hard cap 440)。見積もりは 180 + 120 + 40 + 50 = 390 (台帳 400 の内)
STAGE_LIMITS = {"summary": 200, "other": 135, "pass2": 45, "confirm": 60}

PASS_LINES = {
    "P1_high_agreement": {"what": "要約の importance: 審査役 (盲検) と教師 (付け直し後) の high / 非 high の一致 (層の母集団で重み付け、境界と失敗を除く)", "op": ">=", "line": 0.90},
    "P2_high_precision": {"what": "教師 high のうち審査役も high の割合 (重み付け、境界を除く)", "op": ">=", "line": 0.85},
    "P3_high_recall": {"what": "審査役 high のうち教師も high の割合 (重み付け、境界を除く)", "op": ">=", "line": 0.85},
    "P4_summary_heavy_rate": {"what": "要約の行のうち、確認された重い内容の違反 (importance 以外) が 1 件以上ある行の割合 (重み付け)", "op": "<=", "line": 0.10},
    "P5_other_heavy_rate": {"what": "要約以外の行のうち、確認された重い違反が 1 件以上ある行の割合 (課題の母集団で重み付け)", "op": "<=", "line": 0.10},
    "V1_boundary_share": {"what": "要約の標本で審査役が境界とした割合 (多すぎると P1〜P3 が測れない)", "op": "<=", "line": 0.25},
    "V2_kappa_importance": {"what": "自己一致: 要約 30 件の importance (3 値) の Cohen κ (1 回目 vs 2 回目)", "op": ">=", "line": 0.60},
}
POLICY = (
    "線は点推定で判定し、区間 (Wilson・層化 bootstrap 2,000) は記録する。P1〜P5 と V1〜V2 が全て満たされれば PASS。"
    "V のどれかが外れれば『判定不能』(PASS ではない)、P のどれかが外れれば FAIL。"
    "外れても線・物差し・標本を変えて測り直さない。dataset は変更しない。結果は調整役に報告する。"
    "重い指摘は確認の呼び出しで『重い違反』と確かめられたものだけ数える。確認の上限に達して確かめられなかった重い指摘は重いに数える (保守側)。"
    "審査役の失敗 (2 回再試行の後) は分母から除き件数を書く。"
)
LIMITATION = (
    "付け直しのラベルも Opus 5.5 (v8r7 の同じ importance 節) が付けた。審査役は教師のラベルを見ない (盲検)・1 件ずつ・effort high で、"
    "付け直し (4 件ずつ・medium・境の型の多数決) と呼び方は違うが、同じ判定役・同じ基準の文なので P1〜P3 は独立の正解との比較ではなく、"
    "主に再現性 (同じ基準の下での揺れ) を測る。基準の文そのものの良否は測らない。"
)


def _alloc_by_origin(rows: list[dict[str, Any]], n: int, rng: random.Random) -> list[dict[str, Any]]:
    """origin で比例配分 (最大剰余) し、origin の中は乱数で選ぶ。"""
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by[r["origin"]].append(r)
    total = len(rows)
    n = min(n, total)
    quotas = {o: n * len(v) / total for o, v in by.items()}
    k = {o: int(q) for o, q in quotas.items()}
    for o in sorted(quotas, key=lambda o: (-(quotas[o] - k[o]), o))[: n - sum(k.values())]:
        k[o] += 1
    out: list[dict[str, Any]] = []
    for o in sorted(by):
        pool = sorted(by[o], key=lambda r: r["id"])
        rng.shuffle(pool)
        out.extend(pool[: k[o]])
    return out


def build() -> dict[str, Any]:
    data = c.load_dataset()
    table = {r["key"]: r for r in c.read_jsonl(c.RELABEL_TABLE)}
    rng = random.Random(c.SEED_SAMPLE)
    strata: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    others: dict[str, list[dict[str, Any]]] = defaultdict(list)
    mismatch = 0
    for d in data:
        rid = f"{d['split']}:{d['line']}"
        if d["task"] == "summary":
            key = c.summary_key(d["row"])
            t = table[key]
            label = json.loads(d["row"]["messages"][-1]["content"])["importance"]
            mismatch += int(label != t["new"])
            strata[(t["old"], t["new"])].append(
                {"id": rid, "kind": "summary", "key": key, "origin": d["row"]["meta"]["origin"],
                 "stratum": f"{t['old']}->{t['new']}", "row_sha": c.row_sha(d["row"])}
            )
        else:
            others[d["task"]].append({"id": rid, "kind": "other", "task": d["task"], "stratum": d["task"], "row_sha": c.row_sha(d["row"])})
    if mismatch:
        raise RuntimeError(f"dataset の importance と付け直し表の new が {mismatch} 行で食い違う")
    items: list[dict[str, Any]] = []
    for s, n in SUMMARY_ALLOC.items():
        items.extend(_alloc_by_origin(strata[s], n, rng))
    for t, n in OTHER_ALLOC.items():
        pool = sorted(others[t], key=lambda r: r["id"])
        rng.shuffle(pool)
        items.extend(pool[:n])
    rng2 = random.Random(c.SEED_PASS2)
    summ = sorted(i["id"] for i in items if i["kind"] == "summary")
    oth = sorted(i["id"] for i in items if i["kind"] == "other")
    pass2 = set(rng2.sample(summ, N_PASS2_SUMMARY)) | set(rng2.sample(oth, N_PASS2_OTHER))
    for i in items:
        i["pass2"] = i["id"] in pass2
    population = {
        "summary": {f"{a}->{b}": len(v) for (a, b), v in strata.items()},
        "other": {t: len(v) for t, v in others.items()},
    }
    return {"items": items, "population": population}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    built = build()
    items = built["items"]
    print("標本", len(items), Counter(i["stratum"] for i in items))
    print("母集団", built["population"])
    if args.check:
        return 0
    design_path = c.OUT_DIR / "design.json"
    if design_path.exists():
        raise SystemExit("design.json は凍結済み。書き直さない")
    imp = c.load_importance_section()
    summary_rubric = c.summary_rubric(imp)
    files = {
        str(p.relative_to(c.ROOT)): c.sha256_file(p)
        for p in (c.DATASET_DIR / "train.jsonl", c.DATASET_DIR / "valid.jsonl", c.MANIFEST, c.RELABEL_TABLE, c.RUBRIC_V8R7)
    }
    items_text = "".join(json.dumps(i, ensure_ascii=False, sort_keys=True) + "\n" for i in items)
    c.OUT_DIR.mkdir(parents=True, exist_ok=True)
    (c.OUT_DIR / "items.jsonl").write_text(items_text, "utf-8")
    design = {
        "item": c.ITEM,
        "fixed_at": datetime.now(UTC).isoformat(),
        "prereg": "n/a: 教師の監査 (判定ではない)",
        "judge": c.JUDGE,
        "effort": {"summary": c.EFFORT_SUMMARY, "other": c.EFFORT_OTHER, "pass2": "1 回目と同じ", "confirm": c.EFFORT_OTHER},
        "seeds": {"sample": c.SEED_SAMPLE, "pass2_pick": c.SEED_PASS2, "bootstrap": c.SEED_BOOT},
        "dataset_files_sha256": files,
        "population": built["population"],
        "sample": {
            "summary_alloc": {f"{a}->{b}": n for (a, b), n in SUMMARY_ALLOC.items()},
            "summary_within_stratum": "origin (original / orig_title / rewrite / thin_s25) で比例配分 (最大剰余)",
            "other_alloc": OTHER_ALLOC,
            "pass2": {"summary": N_PASS2_SUMMARY, "other": N_PASS2_OTHER},
            "items_jsonl_sha256": c.sha256_text(items_text),
            "n_items": len(items),
        },
        "procedure": [
            "summary: 1 件 1 回、effort high。審査役には見出し・配信元・本文 (40,000 字まで) と、importance を外した教師の要約 JSON を渡す (盲検)。作業 1 = importance (先に) / 作業 2 = 内容の監査",
            "other: 1 件 1 回、effort medium。入力 (system + user の全文) と教師の出力を渡す",
            "pass2: 自己一致。同じ物差しを rubric の札 (-selfagree) と問いの文だけ変えて当てる (キャッシュを分ける)",
            "confirm: 1 回目の重い指摘のある行ごとに 1 回、指摘を一括で確かめる (pass2 の指摘は確認しない・合否に使わない)",
            "失敗は 2 回まで再試行 (新しい呼び出しとして数える)",
        ],
        "questions": {f"{k[0]}:{k[1]}": v for k, v in c.QUESTIONS.items()},
        "rubrics": {
            c.SUMMARY_RUBRIC_ID: {"sha256": c.sha256_text(summary_rubric), "importance_section": "data/eval/S24A_rubric_v8r7.json の field_id=importance の body を逐語で埋め込む"},
            c.OTHER_RUBRIC_ID: {"sha256": c.sha256_text(c.OTHER_RUBRIC)},
            c.CONFIRM_RUBRIC_ID: {"sha256": c.sha256_text(c.CONFIRM_RUBRIC)},
            "pass2": f"上の 2 本の札に {c.PASS2_SUFFIX} を足す (文面は同じ)",
        },
        "rubric_texts": {c.SUMMARY_RUBRIC_ID: summary_rubric, c.OTHER_RUBRIC_ID: c.OTHER_RUBRIC, c.CONFIRM_RUBRIC_ID: c.CONFIRM_RUBRIC},
        "opus_budget": {"ledger": 400, "hard_cap": 440, "stage_limits": STAGE_LIMITS, "estimate": 390},
        "pass_lines": PASS_LINES,
        "policy": POLICY,
        "limitation": LIMITATION,
        "deterministic_precheck": "dataset の要約 993 行すべてで importance = 付け直し表の new (食い違い 0、設計の時点で確認)",
    }
    design["design_sha256"] = c.sha256_text(json.dumps(design, ensure_ascii=False, sort_keys=True))
    design_path.write_text(json.dumps(design, ensure_ascii=False, indent=1), "utf-8")
    print("凍結", design["fixed_at"], design["design_sha256"][:16])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
