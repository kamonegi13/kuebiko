"""s26 全件監査の直し (data/mlx/s26_aux_carry_fix.jsonl) を教師の元ファイルにも当てる (先に .bak_<日付> を残す)。

    .venv/bin/python -m scripts.s26_audit.full_aux_carry_apply_teacher [--apply]
既定は dry-run (当たる件数だけ)。pair / 知識 QA の元は data/mlx/dataset_s22 (凍結の継承 dataset) なので触らない
(overlay が組み立ての書き出し直前に当たる)。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
TEACHER = ROOT / "data" / "mlx" / "teacher"
OVERLAY = ROOT / "data" / "mlx" / "s26_aux_carry_fix.jsonl"
FILES = {
    "ioc_verify": "ioc_verify_s24b.jsonl",
    "dedup_judge": "dedup_judge_s24b.jsonl",
    "org_identity": "org_identity_s26_v2q.jsonl",
    "detect_claim": "detect_claim_s26.jsonl",
    "kind": "event_kind_kind_v2.jsonl",
}
STAMP = "20261113_auxcarry"


def sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def patch_line(task: str, r: dict[str, Any], table: dict[str, dict[str, Any]], c: Counter[str]) -> dict[str, Any]:
    if task == "kind":
        fix = table.get(sha(r["prompt"]))
        if fix and sha(r["completion"]) == fix["old_output_sha256"]:
            c[task] += 1
            return {**r, "completion": fix["new_assistant"]}
        return r
    fix = table.get(str(r.get("meta", {}).get("input_sha", "")))
    if fix and sha(r["messages"][-1]["content"]) == fix["old_output_sha256"]:
        c[task] += 1
        msgs = [*r["messages"][:-1], {**r["messages"][-1], "content": fix["new_assistant"]}]
        return {**r, "messages": msgs, "meta": {**r["meta"], **fix.get("meta_update", {}), "full_audit_fix": "s26-full-auxcarry-1113"}}
    return r


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    table = {json.loads(x)["input_sha"]: json.loads(x) for x in OVERLAY.read_text("utf-8").splitlines() if x.strip() and not json.loads(x).get("drop")}
    want = Counter(t["task"] for t in table.values())
    c: Counter[str] = Counter()
    for task, name in FILES.items():
        path = TEACHER / name
        lines = path.read_text("utf-8").splitlines()
        out = []
        for x in lines:
            if not x.strip():
                out.append(x)
                continue
            r = json.loads(x)
            p = patch_line(task, r, table, c)
            out.append(x if p is r else json.dumps(p, ensure_ascii=False))  # 当たらない行は元の文字列のまま
        if a.apply and c[task]:
            bak = path.with_name(f"{name}.bak_{STAMP}")
            if not bak.exists():
                shutil.copy2(path, bak)
            path.write_text("\n".join(out) + "\n", "utf-8")
    print("overlay の件数", dict(want))
    print("教師の元ファイルで当たった件数", dict(c), "(apply)" if a.apply else "(dry-run)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
