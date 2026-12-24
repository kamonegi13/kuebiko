import json, sys
from collections import Counter
sys.path.insert(0, "/path/to/kuebiko")
from scripts.replay._stats import mcnemar_exact

d = json.load(open("data/eval/rp2_pair_llm_off/group_adjudications.json"))
rows = d["rows"]
valid, disagree, failed = [], 0, 0
bits = []
for r in rows:
    a, b = r["reps"]
    if a is None or b is None:
        failed += 1; continue
    if (a["wrong_on"], a["wrong_off"]) != (b["wrong_on"], b["wrong_off"]):
        disagree += 1
    else:
        valid.append(r | {"wrong_on": a["wrong_on"], "wrong_off": a["wrong_off"]})
    bits += [(a["wrong_on"], b["wrong_on"]), (a["wrong_off"], b["wrong_off"])]
n = len(bits); po = sum(x == y for x, y in bits) / n
p1 = sum(x for x, _ in bits) / n; p2 = sum(y for _, y in bits) / n
pe = p1 * p2 + (1 - p1) * (1 - p2)
kappa = (po - pe) / (1 - pe) if pe < 1 else float("nan")
off_only = [r for r in valid if r["wrong_off"] and not r["wrong_on"]]
on_only = [r for r in valid if r["wrong_on"] and not r["wrong_off"]]
p = mcnemar_exact(len(off_only), len(on_only))  # 両側
# 片側 (なしが多い向き)
from math import comb
a, b = len(off_only), len(on_only); m = a + b
one = sum(comb(m, k) for k in range(a, m + 1)) / 2**m if m else 1.0
w_off = sum(r["weight"] for r in off_only); w_on = sum(r["weight"] for r in on_only)
total_units = d["n_total_units"]
res = {"n_units_total": total_units, "n_adjudicated": len(rows), "failed": failed, "reps_disagree_excluded": disagree,
       "n_valid": len(valid), "agreement_per_arm_bit": po, "kappa": kappa,
       "off_only_wrong": a, "on_only_wrong": b, "both_wrong": sum(r["wrong_on"] and r["wrong_off"] for r in valid),
       "mcnemar_two_sided": p, "mcnemar_one_sided_off_more": one,
       "weighted_off_only": w_off, "weighted_on_only": w_on, "weighted_diff": w_off - w_on,
       "by_direction": {k: dict(Counter((r["wrong_on"], r["wrong_off"]) .__str__() for r in valid if r["direction"] == k)) for k in {r["direction"] for r in valid}},
       "by_period": {k: {"off_only": sum(1 for r in off_only if r["period"] == k), "on_only": sum(1 for r in on_only if r["period"] == k)} for k in {r["period"] for r in valid}},
       "strata": d["strata"]}
if total_units < 20:
    res["criterion3"] = "判定不能 (単位 < 20)"
else:
    res["criterion3"] = "不合格 (なしが有意に多い)" if one < 0.05 else "合格 (有意に上回らない)"
json.dump(res, open("data/eval/rp2_pair_llm_off/group_level_result.json", "w"), ensure_ascii=False, indent=2)
print(json.dumps(res, ensure_ascii=False, indent=1))
