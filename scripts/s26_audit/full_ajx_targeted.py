# ruff: noqa: E501
"""s26 全件監査の後の「効くところだけ」の直し (11-13 夜、axes / judgment / ach / ach_aux)。

対象 = 外す一覧に無い行のうち
  (a) 現行の出力 (overlay 後) の最新の読み直しに「繰り返し・水増し」か重い指摘が残る行
  (b) ach / ach_aux の採点の形で、欄の項目どうし (key_assumptions・missing_evidence・indicators・claim・implication) が
      ほぼ同じ文 (正規化後の SequenceMatcher 比 0.6 以上) の行 — 決定論の検出、Opus が本当に違反かを確かめる
直しの段で違反かを確かめ、違反の箇所だけ直し、決定論の検査と読み直しを通す。通らなければ外す一覧へ。

    .venv/bin/python -m scripts.s26_audit.full_ajx_targeted list | fix | verify | merge
"""

from __future__ import annotations

import argparse
import asyncio
import difflib
import json
import re
import shutil
import sys
from collections import Counter
from typing import Any

from scripts.s26_audit import full_ajx_opus as M
from scripts.s26_audit.full_ajx_common import OUT, OVERLAY, ROOT, load_rows, read_jsonl, sha, strip_article_id, user_of
from scripts.s26_audit.full_ajx_finalize import _source_sha_map, new_blocking, reorder_like

sys.path.insert(0, str(ROOT / "data/mlx/s26_teacher"))
import ajx_fix_overlay as O  # noqa: E402

SIM = 0.6
LIST_FIELDS = ("key_assumptions", "missing_evidence", "indicators")
_NORM = re.compile(r"[\s、。,.・「」()（）]")


def _ld(name: str) -> dict[str, dict[str, Any]]:
    p = OUT / f"{name}.jsonl"
    return {r["id"]: r for r in read_jsonl(p)} if p.exists() else {}


def near_dups(output: str) -> list[tuple[str, str]]:
    try:
        o = json.loads(output)
    except json.JSONDecodeError:
        return []
    if not isinstance(o, dict) or "evidence" not in o:
        return []
    items = [(f"{k}[{n}]", str(x)) for k in LIST_FIELDS for n, x in enumerate(o.get(k) or [])]
    items += [(k, str(o[k])) for k in ("claim", "implication") if o.get(k)]
    out = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = _NORM.sub("", items[i][1]), _NORM.sub("", items[j][1])
            if min(len(a), len(b)) >= 8 and difflib.SequenceMatcher(None, a, b).ratio() >= SIM:
                out.append((items[i][0], items[j][0]))
    return out


def current() -> list[tuple[dict[str, Any], str]]:
    rows = load_rows()
    new = O.apply([d["row"] for d in rows], Counter())
    ex = set(O.load_exclude())
    return [(d, r["messages"][-1]["content"]) for d, r in zip(rows, new) if d["key"] not in ex]


def latest_read(d: dict[str, Any], out: str, reads: list[dict[str, dict[str, Any]]]) -> dict[str, Any] | None:
    osha = sha(out)
    for s in reads:
        x = s.get(d["id"])
        if x and x.get("ok") and x.get("output_sha") == osha:
            return x
    au = reads[-1].get(d["id"])
    if au and strip_article_id(d["task"], d["row"]["messages"][-1]["content"]) == out:
        return au  # article_id を外しただけの行は元の監査が現行の読み
    return None


def targets() -> tuple[list[tuple[dict[str, Any], str, list[dict[str, Any]]]], Counter[str]]:
    reads = [_ld(n) for n in ("claimq_verify", "verify2", "verify", "audit")]
    c: Counter[str] = Counter()
    out = []
    for d, cur in current():
        fs: list[dict[str, Any]] = []
        rd = latest_read(d, cur, reads)
        if rd is None:
            c["読みが無い"] += 1
        else:
            rep = [f for f in rd["result"]["findings"] if f["kind"] == "繰り返し・水増し"]
            hv = [f for f in rd["result"]["findings"] if f["severity"] == "重い" and f["kind"] != "繰り返し・水増し"]
            fs += rep + hv
            c["(a) 繰り返し・水増しの指摘が残る行"] += bool(rep)
            c["(a) 重い指摘が残る行"] += bool(hv)
        nd = near_dups(cur)
        if nd:
            c["(b) 欄の間のほぼ同じ文 (決定論)"] += 1
            covered = {f["field"] for f in fs}
            for a, b in nd:
                if a in covered and b in covered:
                    continue
                fs.append({"field": f"{a} / {b}", "quote": "", "kind": "繰り返し・水増し", "severity": "軽い",
                           "reason": f"{a} と {b} がほぼ同じ文の言い直しになっている (欄の役割が違うのに同じ内容を繰り返す)。片方を役割に合う別の内容に直すか、項目を減らす (1-3 件の範囲)"})
        if fs:
            out.append((d, cur, fs))
    c["対象の行"] = len(out)
    return out, c


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["list", "fix", "verify", "merge"])
    ap.add_argument("--budget", type=int, default=200)
    a = ap.parse_args()
    budget = M.Budget(a.budget)
    if a.stage in ("list", "fix"):
        tg, c = targets()
        print(dict(c), Counter(d["task"] for d, _, _ in tg))
        if a.stage == "fix":
            M.CACHE = OUT / "opus_cache_tgt_fix.jsonl"
            asyncio.run(M.run_fix("tgt_fix", tg, budget, False))
            M._ledger("tgt_fix", budget, False)  # noqa: SLF001
        return 0
    fx = _ld("tgt_fix")
    rows = {d["id"]: d for d in load_rows()}
    if a.stage == "verify":
        M.CACHE = OUT / "opus_cache_tgt_verify.jsonl"
        tg = [(rows[i], r["fixed"]) for i, r in fx.items() if r.get("fixed")]
        print("対象", len(tg))
        asyncio.run(M.run_audit("tgt_verify", tg, budget, False))
        M._ledger("tgt_verify", budget, False)  # noqa: SLF001
        return 0
    vf = _ld("tgt_verify")
    ov = {r["input_sha"]: r for r in read_jsonl(OVERLAY)}
    cur = {d["id"]: o for d, o in current()}
    c: Counter[str] = Counter()
    fail = []
    for i, r in fx.items():
        d = rows[i]
        c["確かめた"] += 1
        conf = [x for x in r["result"]["items"] if x["verdict"] == "違反"] if r.get("ok") else []
        if not conf:
            c["本当でなかった (変更なし)"] += 1
            continue
        c["本当だった"] += 1
        old, base = d["row"]["messages"][-1]["content"], cur[i]
        new = reorder_like(base, r["fixed"]) if r.get("fixed") else ""
        v = vf.get(i)
        why = ""
        if not new:
            why = "直しが出なかった"
        elif new_blocking(d["task"], user_of(d["row"]), old, new):
            why = "決定論の検査に新しく当たる"
        elif len(near_dups(new)) > len(near_dups(base)):
            why = "欄の間のほぼ同じ文が増えた"
        elif not v or not v.get("ok") or v.get("output_sha") != sha(r["fixed"]):
            why = "読み直しが無い"
        elif any(f["severity"] == "重い" for f in v["result"]["findings"]):
            why = "読み直しで重い指摘が残る"
        if why:
            c["外す候補"] += 1
            fail.append({"id": i, "task": d["task"], "key": d["key"], "reason": f"効くところの直しで通らない: {why}",
                         "finding_kinds": sorted({f"{f['severity']}:{f['kind']}" for f in r.get("findings", [])})})
            continue
        c["直した"] += 1
        if d["key"] in ov:
            e = ov[d["key"]]
            e["superseded_assistant_sha256"] = sorted({*e.get("superseded_assistant_sha256", []), sha(e["assistant"])})
            e["assistant"] = new
            e["fix"] = {**e["fix"], "targeted": "繰り返し・重い指摘の直し (11-13 夜)"}
        else:
            ov[d["key"]] = {"task": d["task"], "input_sha": d["key"], "user_sha": sha(user_of(d["row"])), "old_assistant_sha256": sha(old), "assistant": new,
                            "fix": {"kind": "s26_full_audit:opus", "fixed_by": "claude-opus-5-5/medium", "finding_kinds": ["繰り返し・重い指摘の直し (11-13 夜)"], "n_confirmed": len(conf), "note": r["result"]["note"][:200]}}
            src = _source_sha_map().get(sha(user_of(d["row"])))
            if src and src != sha(old):
                ov[d["key"]]["teacher_old_sha256"] = src
            meta = d["row"].get("meta") or {}
            if meta.get("input_sha_before_vnext"):
                ov[d["key"]]["input_sha_before_vnext"] = meta["input_sha_before_vnext"]
    shutil.copy2(OVERLAY, OVERLAY.with_name(OVERLAY.name + ".bak_pre_targeted"))
    OVERLAY.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in sorted(ov.values(), key=lambda x: (x["task"], x["input_sha"]))), "utf-8")
    (OUT / "targeted_fail.json").write_text(json.dumps(fail, ensure_ascii=False, indent=1), "utf-8")
    print(dict(c), "overlay", len(ov))
    return 0


if __name__ == "__main__":
    sys.exit(main())
