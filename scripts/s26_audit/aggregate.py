# ruff: noqa: E501
"""集計して凍結の線と照らす。summary.json と manifest.json を書く (件数・率だけ、本文・教師の出力は書かない)。

    .venv/bin/python -m scripts.s26_audit.aggregate
"""

from __future__ import annotations

import json
import math
import random
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

from scripts.s26_audit import common as c

N_BOOT = 2000
LABELS = ("high", "medium", "low")


def wilson(k: int, n: int, z: float = 1.96) -> list[float] | None:
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(centre - half, 4), round(centre + half, 4)]


def kappa(a: Sequence[str], b: Sequence[str]) -> float | None:
    n = len(a)
    if n == 0:
        return None
    po = sum(x == y for x, y in zip(a, b, strict=True)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return None if pe == 1 else round((po - pe) / (1 - pe), 4)


def weighted_ratio(rows: list[dict[str, Any]], pop: dict[str, int], num: Callable[[dict[str, Any]], bool], den: Callable[[dict[str, Any]], bool]) -> float | None:
    n_by = Counter(r["stratum"] for r in rows)
    w = {s: pop[s] / n for s, n in n_by.items()}
    d = sum(w[r["stratum"]] for r in rows if den(r))
    if d == 0:
        return None
    return sum(w[r["stratum"]] for r in rows if den(r) and num(r)) / d


def boot(rows: list[dict[str, Any]], pop: dict[str, int], num: Callable[[dict[str, Any]], bool], den: Callable[[dict[str, Any]], bool], seed: int) -> list[float] | None:
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by[r["stratum"]].append(r)
    rng = random.Random(seed)
    vals = []
    for _ in range(N_BOOT):
        sample = [rng.choice(v) for v in by.values() for _ in v]
        x = weighted_ratio(sample, pop, num, den)
        if x is not None:
            vals.append(x)
    if not vals:
        return None
    vals.sort()
    return [round(vals[int(0.025 * len(vals))], 4), round(vals[int(0.975 * len(vals)) - 1], 4)]


def metric(rows: list[dict[str, Any]], pop: dict[str, int], num: Callable[[dict[str, Any]], bool], den: Callable[[dict[str, Any]], bool], seed: int) -> dict[str, Any]:
    dn = [r for r in rows if den(r)]
    k = sum(1 for r in dn if num(r))
    w = weighted_ratio(rows, pop, num, den)
    return {"weighted": None if w is None else round(w, 4), "boot95": boot(rows, pop, num, den, seed), "unweighted": f"{k}/{len(dn)}", "wilson95_unweighted": wilson(k, len(dn))}


def _load(name: str) -> list[dict[str, Any]]:
    p = c.OUT_DIR / name
    return c.read_jsonl(p) if p.exists() else []


def heavy_status(pass1: list[dict[str, Any]], confirm: dict[str, dict[str, Any]]) -> tuple[dict[str, bool], Counter[str], Counter[str], int]:
    """行 → 確認された重い違反の有無。種類の件数 (確認済み)、確認の結果の内訳、確かめられず重いに数えた行数。"""
    status: dict[str, bool] = {}
    kinds: Counter[str] = Counter()
    verdicts: Counter[str] = Counter()
    unconfirmed = 0
    for r in pass1:
        heavy = [f for f in r["result"]["findings"] if f["severity"] == "重い"]
        if not heavy:
            status[r["id"]] = False
            continue
        cf = confirm.get(r["id"])
        if not cf or not cf["ok"]:
            unconfirmed += 1
            status[r["id"]] = True
            kinds.update(f["kind"] for f in heavy)
            continue
        by = {x["id"]: x["verdict"] for x in cf["result"]["items"]}
        hit = False
        for n, f in enumerate(heavy):
            v = by.get(f"指摘{n + 1}", "重い違反")  # 返ってこなかった指摘は保守側
            verdicts[v] += 1
            if v == "重い違反":
                hit = True
                kinds[f["kind"]] += 1
        status[r["id"]] = hit
    return status, kinds, verdicts, unconfirmed


def main() -> int:
    design = json.loads((c.OUT_DIR / "design.json").read_text("utf-8"))
    pop_s = design["population"]["summary"]
    pop_o = design["population"]["other"]
    rows = {f"{d['split']}:{d['line']}": d for d in c.load_dataset()}
    p1s = [r for r in _load("pass1_summary.jsonl") if r["ok"]]
    p1o = [r for r in _load("pass1_other.jsonl") if r["ok"]]
    fails = {"summary": sum(1 for r in _load("pass1_summary.jsonl") if not r["ok"]), "other": sum(1 for r in _load("pass1_other.jsonl") if not r["ok"])}
    confirm = {r["id"]: r for r in _load("confirm.jsonl")}
    p2 = {r["id"]: r for r in _load("pass2.jsonl") if r["ok"]}

    srows: list[dict[str, Any]] = []
    for r in p1s:
        label = json.loads(rows[r["id"]]["row"]["messages"][-1]["content"])["importance"]
        old = r["stratum"].split("->")[0]
        res = r["result"]
        srows.append({"id": r["id"], "stratum": r["stratum"], "label": label, "old": old, "aud": res["importance"], "boundary": res["boundary"], "criterion": res["criterion"]})
    nb = [x for x in srows if not x["boundary"]]
    seed = c.SEED_BOOT
    m: dict[str, Any] = {}
    m["P1_high_agreement"] = metric(nb, pop_s, lambda x: (x["aud"] == "high") == (x["label"] == "high"), lambda x: True, seed)
    m["P2_high_precision"] = metric(nb, pop_s, lambda x: x["aud"] == "high", lambda x: x["label"] == "high", seed + 1)
    m["P3_high_recall"] = metric(nb, pop_s, lambda x: x["label"] == "high", lambda x: x["aud"] == "high", seed + 2)
    m["exact3_agreement"] = metric(nb, pop_s, lambda x: x["aud"] == x["label"], lambda x: True, seed + 3)

    status, kinds, verdicts, unconfirmed = heavy_status(p1s + p1o, confirm)
    s_heavy_rows = [{"stratum": r["stratum"], "h": status[r["id"]]} for r in p1s]
    m["P4_summary_heavy_rate"] = metric(s_heavy_rows, pop_s, lambda x: x["h"], lambda x: True, seed + 4)
    o_heavy_rows = [{"stratum": r["stratum"], "h": status[r["id"]]} for r in p1o]
    m["P5_other_heavy_rate"] = metric(o_heavy_rows, pop_o, lambda x: x["h"], lambda x: True, seed + 5)
    nbd = sum(1 for x in srows if x["boundary"])
    m["V1_boundary_share"] = {"weighted": round(nbd / len(srows), 4) if srows else None, "unweighted": f"{nbd}/{len(srows)}", "wilson95_unweighted": wilson(nbd, len(srows))}
    pairs = [(next(x["aud"] for x in srows if x["id"] == i), p2[i]["result"]["importance"]) for i in p2 if p2[i]["kind"] == "summary" and any(x["id"] == i for x in srows)]
    m["V2_kappa_importance"] = {"weighted": kappa([a for a, _ in pairs], [b for _, b in pairs]), "n": len(pairs), "agree": sum(a == b for a, b in pairs)}

    def heavy_any(res: dict[str, Any]) -> bool:
        return any(f["severity"] == "重い" for f in res["findings"])

    p1_all = {r["id"]: r for r in p1s + p1o}
    hp = [(heavy_any(p1_all[i]["result"]), heavy_any(p2[i]["result"])) for i in p2 if i in p1_all]
    selfagree_heavy = {"n": len(hp), "agree": sum(a == b for a, b in hp), "kappa": kappa([str(a) for a, _ in hp], [str(b) for _, b in hp]), "pass1_heavy": sum(a for a, _ in hp), "pass2_heavy": sum(b for _, b in hp)}
    sb_pairs = [(next(x["boundary"] for x in srows if x["id"] == i), p2[i]["result"]["boundary"]) for i in p2 if p2[i]["kind"] == "summary" and any(x["id"] == i for x in srows)]

    lines = design["pass_lines"]
    checks = {}
    for k, spec in lines.items():
        v = m[k]["weighted"]
        ok = v is not None and (v >= spec["line"] if spec["op"] == ">=" else v <= spec["line"])
        checks[k] = {"value": v, "op": spec["op"], "line": spec["line"], "ok": ok}
    p_ok = all(v["ok"] for k, v in checks.items() if k.startswith("P"))
    v_ok = all(v["ok"] for k, v in checks.items() if k.startswith("V"))
    verdict = "PASS" if p_ok and v_ok else ("判定不能" if not v_ok else "FAIL")

    per_stratum = {}
    for s in pop_s:
        xs = [x for x in nb if x["stratum"] == s]
        per_stratum[s] = {
            "n_eval": len(xs), "n_boundary": sum(1 for x in srows if x["stratum"] == s and x["boundary"]),
            "aud_eq_new": sum(x["aud"] == x["label"] for x in xs), "aud_eq_old": sum(x["aud"] == x["old"] for x in xs),
            "aud_dist": dict(Counter(x["aud"] for x in xs)),
            "heavy_rows": sum(1 for r in p1s if r["stratum"] == s and status[r["id"]]),
        }
    confusion = {lab: dict(Counter(x["aud"] for x in nb if x["label"] == lab)) for lab in LABELS}
    per_task = {t: {"n": sum(1 for r in p1o if r["stratum"] == t), "heavy_rows": sum(1 for r in p1o if r["stratum"] == t and status[r["id"]]),
                    "flagged_heavy_pass1": sum(1 for r in p1o if r["stratum"] == t and heavy_any(r["result"])),
                    "label_boundary": sum(1 for r in p1o if r["stratum"] == t and r["result"]["label_boundary"])} for t in pop_o}
    s_kinds: Counter[str] = Counter()
    o_kinds: Counter[str] = Counter()
    for r in p1s + p1o:
        target = s_kinds if r["kind"] == "summary" else o_kinds
        target.update(f"{f['kind']}/{f['severity']}" for f in r["result"]["findings"])
    ledger = _load("opus_ledger.jsonl")
    summary = {
        "item": c.ITEM, "made_at": datetime.now(UTC).isoformat(), "design_sha256": design["design_sha256"], "fixed_at": design["fixed_at"],
        "verdict": verdict, "checks": checks, "metrics": m,
        "n": {"summary_ok": len(p1s), "summary_failed": fails["summary"], "summary_boundary": nbd, "other_ok": len(p1o), "other_failed": fails["other"], "pass2_ok": len(p2), "confirm_rows": len(confirm)},
        "summary_per_stratum": per_stratum, "summary_confusion_label_to_auditor": confusion,
        "summary_auditor_criterion_high": dict(Counter(x["criterion"].split(":")[0][:12] for x in nb if x["aud"] == "high").most_common(12)),
        "other_per_task": per_task,
        "heavy_confirmed_kinds": dict(kinds), "confirm_verdicts": dict(verdicts), "heavy_unconfirmed_rows_counted_heavy": unconfirmed,
        "findings_pass1_summary_kinds": dict(s_kinds), "findings_pass1_other_kinds": dict(o_kinds),
        "selfagree_heavy_present": selfagree_heavy,
        "selfagree_boundary": {"n": len(sb_pairs), "agree": sum(a == b for a, b in sb_pairs)},
        "opus_calls_charged": sum(r["opus_calls_charged"] for r in ledger), "opus_by_stage": {r["stage"]: r["opus_calls_charged"] for r in ledger},
        "limitation": design["limitation"],
    }
    text = json.dumps(summary, ensure_ascii=False, indent=1)
    (c.OUT_DIR / "summary.json").write_text(text, "utf-8")
    files = {}
    for p in sorted(c.OUT_DIR.glob("*")):
        if p.name in ("manifest.json",) or not p.is_file():
            continue
        files[p.name] = {"sha256": c.sha256_file(p), "rows": sum(1 for _ in p.open(encoding="utf-8")) if p.suffix == ".jsonl" else None}
    manifest = {"item": c.ITEM, "dataset_files_sha256": design["dataset_files_sha256"], "files": files, "summary_sha256": c.sha256_text(text), "design_sha256": design["design_sha256"]}
    (c.OUT_DIR / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({"verdict": verdict, "checks": checks}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
