"""事前登録 §4 の量を計算する (LLM なし)。

    uv run python scripts/claim_probe_v2/analyze.py kuebiko-sft_s26r [--secondary]

``--secondary``: 新しい層で 2 回の判定 (verdict) が一致すれば boundary の印を無視する感度の分析 (主ではない)。
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

DIR = Path(__file__).resolve().parents[2] / "data" / "eval" / "claim_probe_v2"
FORMS = ["F0", "FA", "FB", "FC", "FD", "B0", "B1", "FL", "BL"]
FL_FEATS = ["F0", "FA", "FB", "FC", "B0", "B1"]
BL_FEATS = ["B0", "B1", "n_atoms", "len", "n_articles"]


def auc(pos: list[float], neg: list[float]) -> float:
    """pos (unsupported) の『裏付けありの点』が neg より低いほど 1。"""
    if not pos or not neg:
        return float("nan")
    s = sum((n > p) + 0.5 * (n == p) for p in pos for n in neg)
    return s / (len(pos) * len(neg))


def wilson(k: int, n: int) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    z = 1.96
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (c - h, c + h)


def pick_threshold(sup: list[float], cap: float = 0.05) -> float | None:
    """C の supported の誤発火 (点 < t) ≤ cap を満たす最大の t。"""
    best = None
    for t in sorted(set(sup) | {0.0}):
        ff = sum(s < t for s in sup) / len(sup)
        if ff <= cap:
            best = t
    # 同点の値そのものでは誤発火しないので、次の値の直前までを許す
    if best is None:
        return None
    above = sorted(s for s in set(sup) if s > best)
    nxt = above[0] if above else best + 1e-9
    if sum(s < nxt for s in sup) / len(sup) <= cap:
        return nxt
    return best


def load(model: str, secondary: bool) -> list[dict]:
    items = {json.loads(ln)["id"]: json.loads(ln) for ln in (DIR / "items.jsonl").open()}
    labels = {}
    for ln in (DIR / "labels.jsonl").open():
        r = json.loads(ln)
        lab = r["final"]
        if secondary and lab == "boundary" and r.get("pass1") and r.get("pass2"):
            b1 = "supported" if r["pass1"]["verdict"] == "supported" else "unsupported"
            b2 = "supported" if r["pass2"]["verdict"] == "supported" else "unsupported"
            if b1 == b2:
                lab = b1
        labels[r["id"]] = lab
    rows = []
    for ln in (DIR / f"scores_{model}.jsonl").open():
        s = json.loads(ln)
        it = items[s["id"]]
        lab = it["label"] if it["label"] is not None else labels.get(s["id"])
        s.update(source=it["source"], split=it["split"], label=lab)
        s["FD"] = 0.0 if s["B1"] == 0 else s["F0"]
        rows.append(s)
    return rows


def fit_lr(train: list[dict], feats: list[str], name: str, rows: list[dict]) -> None:
    """標準化 + L2 (C=1) のロジスティック回帰を Newton 法で (sklearn の既定に相当)。"""
    ok = [r for r in train if all(r.get(f) is not None for f in feats)]
    x = np.array([[r[f] for f in feats] for r in ok], dtype=float)
    y = np.array([r["label"] == "supported" for r in ok], dtype=float)
    mu, sd = x.mean(0), x.std(0) + 1e-9
    xs = np.hstack([np.ones((len(x), 1)), (x - mu) / sd])
    w = np.zeros(xs.shape[1])
    reg = np.eye(len(w))
    reg[0, 0] = 0.0
    for _ in range(50):
        p = 1 / (1 + np.exp(-xs @ w))
        g = xs.T @ (p - y) + reg @ w
        h = xs.T @ (xs * (p * (1 - p))[:, None]) + reg
        w -= np.linalg.solve(h, g)
    for r in rows:
        if all(r.get(f) is not None for f in feats):
            v = (np.array([r[f] for f in feats], dtype=float) - mu) / sd
            r[name] = float(1 / (1 + np.exp(-(w[0] + v @ w[1:]))))
        else:
            r[name] = None


def main() -> None:
    model = sys.argv[1]
    secondary = "--secondary" in sys.argv
    rows = load(model, secondary)
    main_rows = [r for r in rows if r["label"] in ("supported", "unsupported")]
    calib = [r for r in main_rows if r["split"] == "calib"]
    meas = [r for r in main_rows if r["split"] == "measure"]
    fit_lr(calib, FL_FEATS, "FL", rows)
    fit_lr(calib, BL_FEATS, "BL", rows)
    print(f"# {model} secondary={secondary}  C={len(calib)} M={len(meas)}")
    for split_name, data in (("C", calib), ("M", meas)):
        u = sum(r["label"] == "unsupported" for r in data)
        print(f"{split_name}: unsupported={u} supported={len(data) - u}")
    print("| 形 | AUC(C) | AUC(M) | t (C で決定) | 誤発火 M | 回収 M | null |")
    print("|---|---|---|---|---|---|---|")
    out = {}
    for f in FORMS:
        cs = [r for r in calib if r.get(f) is not None]
        ms = [r for r in meas if r.get(f) is not None]
        nul = sum(r.get(f) is None for r in meas)
        a_c = auc([r[f] for r in cs if r["label"] == "unsupported"],
                  [r[f] for r in cs if r["label"] == "supported"])
        mpos = [r[f] for r in ms if r["label"] == "unsupported"]
        mneg = [r[f] for r in ms if r["label"] == "supported"]
        a_m = auc(mpos, mneg)
        t = pick_threshold([r[f] for r in cs if r["label"] == "supported"])
        ff = sum(s < t for s in mneg) if t is not None else 0
        rc = sum(s < t for s in mpos) if t is not None else 0
        lo, hi = wilson(ff, len(mneg))
        print(f"| {f} | {a_c:.3f} | {a_m:.3f} | {t if t is None else round(t, 4)} | "
              f"{ff}/{len(mneg)}={ff / max(len(mneg), 1):.1%} [{lo:.1%},{hi:.1%}] | "
              f"{rc}/{len(mpos)}={rc / max(len(mpos), 1):.1%} | {nul} |")
        out[f] = {"auc_c": a_c, "auc_m": a_m, "t": t}
        # 層ごと
        for src in sorted({r["source"] for r in ms}):
            sp = [r[f] for r in ms if r["source"] == src and r["label"] == "unsupported"]
            sn = [r[f] for r in ms if r["source"] == src and r["label"] == "supported"]
            ffs = sum(s < t for s in sn) if t is not None else 0
            rcs = sum(s < t for s in sp) if t is not None else 0
            print(f"|  └ {src} | | {auc(sp, sn):.3f} | | {ffs}/{len(sn)} | {rcs}/{len(sp)} | |")
    # 別掲: df_flagged
    fl = [r for r in rows if r["source"] == "df_flagged"]
    print("\ndf_flagged (F0 shadow が落とした文):")
    for r in fl:
        vals = " ".join(f"{f}={r[f]:.2f}" if r.get(f) is not None else f"{f}=-" for f in FORMS)
        print(f"  {r['label']:12s} {vals}")
    (DIR / f"summary_{model}{'_sec' if secondary else ''}.json").write_text(
        json.dumps(out, indent=2, default=str))


if __name__ == "__main__":
    main()
