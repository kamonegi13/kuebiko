# ruff: noqa: E501
"""2 回目の直し: 1 回目の直しが検査 (finalize) に通らなかった行を、1 回目の直しを土台に直し直す。

対象 = exclude_candidates.json のうち「読み直しで重い指摘」「決定論の検査が増えた」「機械検査が増えた」の行と、
1 回目で unfixable にならず失敗した行。土台は 1 回目の直し (無ければ元の出力)、指摘は読み直しの指摘 + 検査の理由。

    .venv/bin/python -m scripts.s26_audit.summary_full.opus2 fix2|reaudit2 [--dry-run]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any

from scripts.s26_audit import common as c
from scripts.s26_audit.run import Budget, StopError, call
from scripts.s26_audit.summary_full import det
from scripts.s26_audit.summary_full.opus import (
    AUDIT_RUBRIC,
    EFFORT,
    FIX_RUBRIC,
    ITEM,
    LOCK,
    MAX_TOKENS,
    OUT,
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

CATS = "apt / apt_leak / vulnerability / malware / incident / breach / advisory / policy / geopolitical / research / other"
SECTORS = "金融 / 医療 / エネルギー / 製造 / 政府 / 防衛 / 通信 / 重要インフラ / 小売 / 食品・農業 / IT / 教育 / メディア / NGO / 宇宙 / 研究機関 / 国家安全保障 / 専門サービス / 企業全般 / 複数セクター / その他"
FIX2_RUBRIC = FIX_RUBRIC + f"""
## 追加の契約 (2 回目の直し)
- 「教師の要約 JSON」は 1 回目の直しの結果です。「監査役の指摘」は 1 回目の直しの読み直し・検査で出た指摘です。指摘の箇所だけを直してください。
- category は次のどれか 1 つだけ: {CATS}
- victim_sector は次のどれか 1 つか null: {SECTORS}
- summary は 952 字以内、remediation は 2 文以内・160 字以内。本文に無い事実は足さない (直すときは削る方へ)。
"""


def _targets() -> dict[str, list[dict[str, Any]]]:
    rej = json.loads((OUT / "exclude_candidates.json").read_text("utf-8"))
    reaudit = _read("reaudit.jsonl")
    out: dict[str, list[dict[str, Any]]] = {}
    for r in rej:
        reason = r["reason"]
        if r.get("no_change") or reason.startswith("直せない") or reason.startswith("読み直しが無い"):
            continue
        fs: list[dict[str, Any]] = []
        ra = reaudit.get(r["id"])
        if ra and ra.get("ok"):
            fs += [{k: f[k] for k in ("field", "quote", "kind", "severity", "reason")} for f in ra["result"]["findings"] if f["severity"] == "重い"]
        for part in reason.split(" / "):
            if part.startswith(("決定論", "機械")):
                fs.append({"field": "(検査)", "quote": "", "kind": "欄の契約違反", "severity": "重い", "reason": part[:200]})
        if fs:
            out[r["id"]] = fs
    return out


async def stage_fix2(budget: Budget, dry: bool) -> None:
    rows, fixes = _rows(), _read("fix.jsonl")
    targets = _targets()
    rubric = f"{FIX2_RUBRIC}\n<!-- s26-summary-full-fix2-v1 -->"
    results = _read("fix2.jsonl")

    async def one(i: str) -> dict[str, Any] | None:
        m = material(rows[i]["row"])
        base = merged_output(m["output"], fixes[i]["result"]) if i in fixes and fixes[i].get("ok") else m["output"]
        inputs = {**audit_inputs(m, base), "監査役の指摘": targets[i]}
        v = await call(QUESTIONS["fix"], inputs, FixedOutput, rubric=rubric, effort=EFFORT, budget=budget, max_tokens=MAX_TOKENS["fix"], dry=dry)
        if v is None:
            return None if i in results else {"id": i, "ok": False, "result": None}
        return {"id": i, "base_sha": det.sha(json.dumps(base, ensure_ascii=False)), "ok": True, "result": v.model_dump()}

    await _gather(sorted(targets), one, results, "fix2.jsonl", dry)


async def stage_reaudit2(budget: Budget, dry: bool) -> None:
    rows, fixes2 = _rows(), _read("fix2.jsonl")
    ids = sorted(i for i, r in fixes2.items() if r.get("ok") and not r["result"]["unfixable"])
    rubric = f"{AUDIT_RUBRIC}\n<!-- s26-summary-full-audit-v1 -->"
    results = _read("reaudit2.jsonl")

    async def one(i: str) -> dict[str, Any] | None:
        m = material(rows[i]["row"])
        new = merged_output(m["output"], fixes2[i]["result"])
        v = await call(QUESTIONS["reaudit"], audit_inputs(m, new), RowAudit, rubric=rubric, effort=EFFORT, budget=budget, max_tokens=MAX_TOKENS["reaudit"], dry=dry)
        if v is None:
            return None if i in results else {"id": i, "ok": False, "result": None}
        return {"id": i, "fixed_sha": det.sha(json.dumps(new, ensure_ascii=False)), "ok": True, "result": v.model_dump()}

    await _gather(ids, one, results, "reaudit2.jsonl", dry)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["fix2", "reaudit2"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--budget", type=int, default=300)
    args = ap.parse_args()
    budget = Budget(args.stage, args.budget)
    sys.path.insert(0, str(c.ROOT))
    from scripts.replay._lock import adjudication_lock

    code = 0
    with adjudication_lock(LOCK.with_suffix(f".{args.stage}.lock"), owner=f"{ITEM}:{args.stage}"):
        try:
            asyncio.run({"fix2": stage_fix2, "reaudit2": stage_reaudit2}[args.stage](budget, args.dry_run))
        except StopError as exc:
            print("止めた:", exc)
            code = 2
        finally:
            _ledger(budget, args.stage, args.dry_run)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
