# ruff: noqa: E501
"""直した出力を検査に通し、通ったものを overlay (data/mlx/s26_summary_full_fix.jsonl) に書く。

検査 (全部通ったものだけ採用):
  1. 15 欄 + importance の JSON (欄の集合が元と同じ、importance は元のまま)
  2. 決定論の検査 (det.check_row) の検出が直す前より増えない
  3. summary_common.mechanical_problems (引用の逐語・CVE・関与国・業種) が直す前より増えない
  4. Opus の読み直し (reaudit.jsonl) に重い指摘が無い
通らない行・直せない (unfixable) 行は exclude_candidates.json に理由つきで出す。本文は書かない。

    .venv/bin/python -m scripts.s26_audit.summary_full.finalize [--write]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from scripts.s26_audit import common as c
from scripts.s26_audit.summary_full import det
from scripts.s26_audit.summary_full.opus import OUT, _read, _rows, material, merged_output

OVERLAY = c.ROOT / "data/mlx/s26_summary_full_fix.jsonl"
UNTRANS = det.UNTRANS_WT


def _det_set(out: dict[str, Any], m: dict[str, Any], fu: Any) -> set[str]:
    return {x for x in det.check_row(out, m["title"], m["feed"], m["body"], fu) if not x.startswith("ident:num3")}


def evaluate() -> tuple[list[dict[str, Any]], list[dict[str, Any]], Counter[str]]:
    sys.path.insert(0, str(UNTRANS))
    from src.cti.translation_untranslated import find_untranslated

    sys.path.insert(0, str(c.ROOT / "data/mlx/s24_teacher"))
    from summary_common import mechanical_problems  # type: ignore[import-not-found]

    rows = _rows()
    audit, fixes1, reaudit1 = _read("audit.jsonl"), _read("fix.jsonl"), _read("reaudit.jsonl")
    fixes2, reaudit2 = _read("fix2.jsonl"), _read("reaudit2.jsonl")
    # 2 回目の直しがある行はそちらを採る (土台は 1 回目の直し)
    fixes = {**fixes1, **{i: r for i, r in fixes2.items() if r.get("ok")}}
    reaudit = {**reaudit1, **{i: reaudit2[i] for i in fixes2 if fixes2[i].get("ok") and i in reaudit2}}
    reaudit = {i: r for i, r in reaudit.items() if not (i in fixes2 and fixes2[i].get("ok") and i not in reaudit2)}
    accepted, rejected = [], []
    stats: Counter[str] = Counter()
    for i in sorted(fixes):
        f = fixes[i]
        if not f.get("ok"):
            rejected.append({"id": i, "reason": "直しの呼び出しが失敗"})
            continue
        res = f["result"]
        heavy0 = [x for x in audit[i]["result"]["findings"] if x["severity"] == "重い"]
        if res["unfixable"]:
            rejected.append({"id": i, "reason": f"直せない: {res['unfixable_reason'][:120]}", "heavy_before": len(heavy0)})
            continue
        row = rows[i]["row"]
        m = material(row)
        old = m["output"]
        new = merged_output(old, res)
        changed = [k for k in old if old[k] != new[k]]
        if not changed:
            stats["変更なし (指摘を誤りと判断)"] += 1
            rejected.append({"id": i, "reason": "直しが何も変えなかった (指摘を誤りと判断)", "heavy_before": len(heavy0), "no_change": True})
            continue
        problems = []
        new_det = _det_set(new, m, find_untranslated) - _det_set(old, m, find_untranslated)
        if new_det:
            problems.append(f"決定論の検査が増えた: {sorted(new_det)}")
        mp_new = set(mechanical_problems(new, m["title"], m["body"])) - set(mechanical_problems(old, m["title"], m["body"]))
        if mp_new:
            problems.append(f"機械検査が増えた: {sorted(mp_new)}")
        ra = reaudit.get(i)
        if ra is None or not ra.get("ok"):
            problems.append("読み直しが無い")
        elif ra["fixed_sha"] != det.sha(json.dumps(new, ensure_ascii=False)):
            problems.append("読み直しの対象が今の直しと違う")
        else:
            heavy = [x for x in ra["result"]["findings"] if x["severity"] == "重い"]
            if heavy:
                problems.append("読み直しで重い指摘: " + "; ".join(f"{x['field']}/{x['kind']}" for x in heavy))
        if problems:
            rejected.append({"id": i, "reason": " / ".join(problems), "heavy_before": len(heavy0)})
            continue
        asst = row["messages"][-1]["content"]
        kinds = sorted({x["kind"] for x in audit[i]["result"]["findings"]})
        accepted.append({
            "key": det.sha(row["messages"][0]["content"]),
            "old_assistant_sha256": det.sha(asst),
            "assistant": json.dumps(new, ensure_ascii=False),
            "fix": {"round": 2 if i in fixes2 and fixes2[i].get("ok") else 1, "kind": kinds, "changed_fields": changed, "fixed_by": f"{c.JUDGE} (medium)", "fixed_at": datetime.now(UTC).date().isoformat(), "row_id_rb3_sirword": i, "origin": row["meta"].get("origin")},
        })
        for k in changed:
            stats[f"変えた欄 {k}"] += 1
    return accepted, rejected, stats


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    accepted, rejected, stats = evaluate()
    print("採用", len(accepted), "不採用", len(rejected))
    print(json.dumps(stats, ensure_ascii=False))
    (OUT / "exclude_candidates.json").write_text(json.dumps(rejected, ensure_ascii=False, indent=1), "utf-8")
    if args.write:
        OVERLAY.write_text("".join(json.dumps(a, ensure_ascii=False) + "\n" for a in accepted), "utf-8")
        print("書いた", OVERLAY.relative_to(c.ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
