# ruff: noqa: E501
"""3 回目の直し: overlay に採った直しのうち、読み直しに軽い指摘 (繰り返し・定型・メタ文・対処の欄・日本語の崩れ) が
残る行だけを、採った直しを土台にもう一度直す。通れば overlay の行を差し替える (通らなければ 1・2 回目の直しのまま)。

    .venv/bin/python -m scripts.s26_audit.summary_full.opus3 fix3|reaudit3|merge
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from typing import Any

from scripts.s26_audit import common as c
from scripts.s26_audit.run import Budget, StopError, call
from scripts.s26_audit.summary_full import det
from scripts.s26_audit.summary_full.finalize import OVERLAY, _det_set
from scripts.s26_audit.summary_full.opus import (
    AUDIT_RUBRIC,
    EFFORT,
    ITEM,
    LOCK,
    MAX_TOKENS,
    QUESTIONS,
    FixedOutput,
    RowAudit,
    _gather,
    _ledger,
    _read,
    _rows,
    audit_inputs,
    material,
    merged_output,
)
from scripts.s26_audit.summary_full.opus2 import FIX2_RUBRIC

KINDS = {"繰り返し・定型・水増し", "メタ文・指示の漏れ", "対処の欄の契約違反", "日本語の崩れ・英語の残り"}
FIX3_RUBRIC = FIX2_RUBRIC.replace("(2 回目の直し)", "(3 回目の直し)").replace("1 回目の直しの結果です", "これまでの直しの結果です").replace("1 回目の直しの読み直し", "これまでの直しの読み直し")


def _overlay() -> dict[str, dict[str, Any]]:
    return {json.loads(x)["fix"]["row_id_rb3_sirword"]: json.loads(x) for x in OVERLAY.read_text("utf-8").splitlines() if x.strip()}


def _last_reaudit() -> dict[str, dict[str, Any]]:
    return {**_read("reaudit.jsonl"), **_read("reaudit2.jsonl")}


def targets() -> dict[str, list[dict[str, Any]]]:
    ov, ra = _overlay(), _last_reaudit()
    out = {}
    for i in ov:
        fs = [{k: f[k] for k in ("field", "quote", "kind", "severity", "reason")} for f in ra[i]["result"]["findings"] if f["kind"] in KINDS]
        if fs:
            out[i] = fs
    return out


async def stage_fix3(budget: Budget, dry: bool) -> None:
    rows, ov, tg = _rows(), _overlay(), targets()
    rubric = f"{FIX3_RUBRIC}\n<!-- s26-summary-full-fix3-v1 -->"
    results = _read("fix3.jsonl")

    async def one(i: str) -> dict[str, Any] | None:
        m = material(rows[i]["row"])
        base = json.loads(ov[i]["assistant"])
        v = await call(QUESTIONS["fix"], {**audit_inputs(m, base), "監査役の指摘": tg[i]}, FixedOutput, rubric=rubric, effort=EFFORT, budget=budget, max_tokens=MAX_TOKENS["fix"], dry=dry)
        if v is None:
            return None if i in results else {"id": i, "ok": False, "result": None}
        return {"id": i, "base_sha": det.sha(ov[i]["assistant"]), "ok": True, "result": v.model_dump()}

    await _gather(sorted(tg), one, results, "fix3.jsonl", dry)


async def stage_reaudit3(budget: Budget, dry: bool) -> None:
    rows, f3 = _rows(), _read("fix3.jsonl")
    ids = sorted(i for i, r in f3.items() if r.get("ok") and not r["result"]["unfixable"])
    rubric = f"{AUDIT_RUBRIC}\n<!-- s26-summary-full-audit-v1 -->"
    results = _read("reaudit3.jsonl")

    async def one(i: str) -> dict[str, Any] | None:
        m = material(rows[i]["row"])
        new = merged_output(m["output"], f3[i]["result"])
        v = await call(QUESTIONS["reaudit"], audit_inputs(m, new), RowAudit, rubric=rubric, effort=EFFORT, budget=budget, max_tokens=MAX_TOKENS["reaudit"], dry=dry)
        if v is None:
            return None if i in results else {"id": i, "ok": False, "result": None}
        return {"id": i, "fixed_sha": det.sha(json.dumps(new, ensure_ascii=False)), "ok": True, "result": v.model_dump()}

    await _gather(ids, one, results, "reaudit3.jsonl", dry)


def merge() -> None:
    """3 回目が通った行だけ overlay を差し替える。条件: 重い 0・決定論/機械検査が元より増えない・指摘の数が減る。"""
    sys.path.insert(0, str(det.UNTRANS_WT))
    from src.cti.translation_untranslated import find_untranslated

    sys.path.insert(0, str(c.ROOT / "data/mlx/s24_teacher"))
    from summary_common import mechanical_problems  # type: ignore[import-not-found]

    rows, ov, f3, r3, prev = _rows(), _overlay(), _read("fix3.jsonl"), _read("reaudit3.jsonl"), _last_reaudit()
    replaced, kept = 0, {}
    for i, f in f3.items():
        if not f.get("ok") or f["result"]["unfixable"] or i not in r3 or not r3[i].get("ok") or f["base_sha"] != det.sha(ov[i]["assistant"]):
            kept[i] = "直し・読み直しが無い/土台が違う"
            continue
        m = material(rows[i]["row"])
        old = m["output"]
        new = merged_output(old, f["result"])
        if r3[i]["fixed_sha"] != det.sha(json.dumps(new, ensure_ascii=False)):
            kept[i] = "読み直しの対象が違う"
            continue
        fs = r3[i]["result"]["findings"]
        if any(x["severity"] == "重い" for x in fs):
            kept[i] = "重い指摘"
            continue
        if _det_set(new, m, find_untranslated) - _det_set(old, m, find_untranslated) or set(mechanical_problems(new, m["title"], m["body"])) - set(mechanical_problems(old, m["title"], m["body"])):
            kept[i] = "検査が増えた"
            continue
        if len(fs) >= len(prev[i]["result"]["findings"]):
            kept[i] = "指摘が減らない"
            continue
        e = ov[i]
        e["assistant"] = json.dumps(new, ensure_ascii=False)
        e["fix"] = {**e["fix"], "round": 3, "changed_fields": [k for k in old if old[k] != new[k]], "fixed_at": datetime.now(UTC).date().isoformat()}
        replaced += 1
    OVERLAY.write_text("".join(json.dumps(ov[k], ensure_ascii=False) + "\n" for k in sorted(ov)), "utf-8")
    (det.OUT / "round3_kept.json").write_text(json.dumps(kept, ensure_ascii=False, indent=1), "utf-8")
    print("3 回目で差し替え", replaced, "据え置き", len(kept))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["fix3", "reaudit3", "merge"])
    ap.add_argument("--budget", type=int, default=400)
    args = ap.parse_args()
    if args.stage == "merge":
        merge()
        return 0
    budget = Budget(args.stage, args.budget)
    sys.path.insert(0, str(c.ROOT))
    from scripts.replay._lock import adjudication_lock

    code = 0
    with adjudication_lock(LOCK.with_suffix(f".{args.stage}.lock"), owner=f"{ITEM}:{args.stage}"):
        try:
            asyncio.run({"fix3": stage_fix3, "reaudit3": stage_reaudit3}[args.stage](budget, False))
        except StopError as exc:
            print("止めた:", exc)
            code = 2
        finally:
            _ledger(budget, args.stage, False)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
