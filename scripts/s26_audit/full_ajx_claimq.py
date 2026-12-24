# ruff: noqa: E501
"""s26 全件監査の追加: ach の claim が問いの文のまま残った行を、答えの 1 文に直す (調整役の判断 11-13)。

前回の claim が問いの文なのは上流の不具合で、「変えないなら前回のまま返す」は前回が正しい答えであることが前提。
直す元 = overlay の現行の出力 (無ければ article_id を外した元の出力)。直した後は決定論の検査と読み直しを通す。

    .venv/bin/python -m scripts.s26_audit.full_ajx_claimq fix | verify | merge
merge は通った行を overlay (fix_overlay_ajx.jsonl) の assistant に入れ (前の版は .bak)、通らない行を OUT/claimq_fail.json に書く。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
from datetime import UTC, datetime
from typing import Any

from scripts.s26_audit import full_ajx_opus as M
from scripts.s26_audit.full_ajx_common import OUT, OVERLAY, load_rows, read_jsonl, sha, strip_article_id, user_of
from scripts.s26_audit.full_ajx_det import check_output
from scripts.s26_audit.full_ajx_finalize import _source_sha_map, new_blocking, reorder_like

REASON = (
    "claim が問いの文そのままで、問いへの答えになっていない。前回の claim が問いの文なのは上流の不具合で、"
    "「変えないなら前回のまま返す」は前回が正しい答えであることが前提なのでここには当てはまらない。"
    "leading 仮説と確度に沿った、問いへの答えの 1 文に直す (他の欄は変えない)"
)


def _overlay() -> dict[str, dict[str, Any]]:
    return {r["input_sha"]: r for r in read_jsonl(OVERLAY)}


def _excluded() -> set[str]:
    return {e["id"] for e in json.loads((OUT / "exclude_candidates.json").read_text("utf-8"))}


def targets() -> list[tuple[dict[str, Any], str]]:
    ov, ex = _overlay(), _excluded()
    out = []
    for d in load_rows():
        if d["task"] != "ach" or d["id"] in ex:
            continue
        cur = ov[d["key"]]["assistant"] if d["key"] in ov else strip_article_id("ach", d["row"]["messages"][-1]["content"])
        if any(f["code"] == "schema:claim_is_question" for f in check_output("ach", user_of(d["row"]), cur)):
            out.append((d, cur))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["fix", "verify", "merge"])
    a = ap.parse_args()
    ts = targets() if a.stage != "merge" else []
    budget = M.Budget(200)
    if a.stage == "fix":
        M.CACHE = OUT / "opus_cache_claimq_fix.jsonl"
        print("対象", len(ts))
        tg = [(d, cur, [{"field": "claim", "quote": str(json.loads(cur).get("claim", ""))[:40], "kind": "形式・契約の違反", "severity": "重い", "reason": REASON}]) for d, cur in ts]
        asyncio.run(M.run_fix("claimq_fix", tg, budget, False))
        M._ledger("claimq_fix", budget, False)  # noqa: SLF001
        return 0
    fx = {r["id"]: r for r in read_jsonl(OUT / "claimq_fix.jsonl")}
    if a.stage == "verify":
        M.CACHE = OUT / "opus_cache_claimq_verify.jsonl"
        rows = {d["id"]: d for d in load_rows()}
        tg = [(rows[i], r["fixed"]) for i, r in fx.items() if r.get("fixed")]
        print("対象", len(tg))
        asyncio.run(M.run_audit("claimq_verify", tg, budget, False))
        M._ledger("claimq_verify", budget, False)  # noqa: SLF001
        return 0
    vf = {r["id"]: r for r in read_jsonl(OUT / "claimq_verify.jsonl")}
    rows = {d["id"]: d for d in load_rows()}
    ov = _overlay()
    ok, fail = 0, []
    for i, r in fx.items():
        d = rows[i]
        old = d["row"]["messages"][-1]["content"]
        base = ov[d["key"]]["assistant"] if d["key"] in ov else strip_article_id("ach", old)
        new = reorder_like(base, r["fixed"]) if r.get("fixed") else ""
        v = vf.get(i)
        why = ""
        if not new:
            why = "直しが出なかった"
        elif new_blocking("ach", user_of(d["row"]), old, new):
            why = "決定論の検査に新しく当たる: " + ",".join(new_blocking("ach", user_of(d["row"]), old, new))
        elif not v or not v.get("ok") or v.get("output_sha") != sha(r["fixed"]):
            why = "読み直しが無い"
        elif any(f["severity"] == "重い" for f in v["result"]["findings"]):
            why = "読み直しで重い: " + "; ".join(f"{f['field']}:{f['kind']}" for f in v["result"]["findings"] if f["severity"] == "重い")
        if why:
            fail.append({"id": i, "task": "ach", "key": d["key"], "reason": f"claim が問いのまま (直しても通らない: {why})"})
            continue
        ok += 1
        if d["key"] in ov:
            e = ov[d["key"]]
            e["assistant"] = new
            e["fix"] = {**e["fix"], "claimq": "claim を問いの文から答えの 1 文に直した (11-13 調整役の判断)", "finding_kinds": sorted({*e["fix"]["finding_kinds"], "重い:形式・契約の違反 (claim が問いの文のまま)"})}
        else:
            ov[d["key"]] = {"task": "ach", "input_sha": d["key"], "user_sha": sha(user_of(d["row"])), "old_assistant_sha256": sha(old), "assistant": new,
                            "fix": {"kind": "s26_full_audit:opus", "fixed_by": "claude-opus-5-5/medium", "fixed_at": datetime.now(UTC).isoformat(timespec="seconds"),
                                    "finding_kinds": ["重い:形式・契約の違反 (claim が問いの文のまま)"], "n_confirmed": 1, "note": "claim を問いの文から答えの 1 文に直した (11-13 調整役の判断)"}}
            src = _source_sha_map().get(sha(user_of(d["row"])))
            if src and src != sha(old):
                ov[d["key"]]["teacher_old_sha256"] = src
            meta = d["row"].get("meta") or {}
            if meta.get("input_sha_before_vnext"):
                ov[d["key"]]["input_sha_before_vnext"] = meta["input_sha_before_vnext"]
    shutil.copy2(OVERLAY, OVERLAY.with_name(OVERLAY.name + ".bak_pre_claimq"))
    OVERLAY.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in sorted(ov.values(), key=lambda r: (r["task"], r["input_sha"]))), "utf-8")
    (OUT / "claimq_fail.json").write_text(json.dumps(fail, ensure_ascii=False, indent=1), "utf-8")
    print("通った", ok, "通らない", len(fail), "overlay", len(ov))
    return 0


if __name__ == "__main__":
    sys.exit(main())
