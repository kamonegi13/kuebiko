#!/usr/bin/env python3
# ruff: noqa: E501
"""被害組織の記録の SFT 教師を第 5.1 版へ付け直す (docs/replay_prereg/victim_record_size_text_only.md)。

第 5 版の教師 (victim_record_v5.jsonl・victim_record_v5_t2.jsonl) の全行について、
(a) prompt の指示を第 5.1 版にして入力を本番の ``build_victim_record_prompt`` でバイト一致に組み直し、
(b) completion の size だけを Opus の付け直し (``sizes51.json``、``decide_size51.py``) の値にする。
他の欄とキー順は変えない。Opus は呼ばない。

    uv run python scripts/build_sft_teacher_victim_record_v51.py
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT))

from src.cti.victim_record import (  # noqa: E402
    VictimRecord,
    build_victim_record_prompt,
    render_victim_record_input,
)
from src.tools.model_tiers import Step  # noqa: E402
from src.tools.task_prefix import TASK_MARKERS  # noqa: E402

GOLD = _ROOT / "data" / "eval" / "per_org_gold_1212"
TEACHER = _ROOT / "data" / "mlx" / "teacher"
SOURCES = (
    ("victim_record_v5.jsonl", "sample_T.jsonl"),
    ("victim_record_v5_t2.jsonl", "sample_T2.jsonl"),
)
OUT = TEACHER / "victim_record_v51.jsonl"
INSTRUCTION_V5 = GOLD / "instruction_v5.txt"


def _rd(p: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in p.read_text("utf-8").split("\n") if x.strip()]


def main() -> int:
    sizes = json.loads((GOLD / "sizes51.json").read_text("utf-8"))
    marker = TASK_MARKERS[Step.VICTIM_RECORD]
    old_instruction = INSTRUCTION_V5.read_text("utf-8")
    trans: Counter[str] = Counter()
    changed_rows = rows_n = 0
    out_rows: list[dict[str, Any]] = []
    for tfile, sfile in SOURCES:
        arts = {a["article_id"]: a for a in _rd(GOLD / sfile)}
        for r in _rd(TEACHER / tfile):
            aid = r["meta"]["article_id"]
            a = arts[aid]
            title, feed, date, body = (
                a["title"],
                a["feed_title"],
                str(a["created_at"]),
                a.get("body") or "",
            )
            # 入力の部分が第 5 版の教師と同じことを確かめる (指示だけを差し替える)
            if r["prompt"] != marker + old_instruction + "\n\n" + render_victim_record_input(
                title, feed, date, body
            ):
                raise SystemExit(f"{aid}: 第 5 版の prompt を再構築できない")
            comp = json.loads(r["completion"])
            changed = False
            for v in comp["victims"]:
                if v["size"] == "unknown":
                    continue
                if aid not in sizes or v["name"] not in sizes[aid]:
                    raise SystemExit(f"{aid}: {v['name']} の size の付け直しが無い")
                new = sizes[aid][v["name"]]
                trans[f"{v['size']}->{new}"] += 1
                changed |= new != v["size"]
                v["size"] = new
            completion = json.dumps(comp, ensure_ascii=False)
            VictimRecord.model_validate_json(completion)
            rows_n += 1
            changed_rows += changed
            out_rows.append(
                {
                    **r,
                    "prompt": marker + build_victim_record_prompt(title, feed, date, body),
                    "completion": completion,
                }
            )
    OUT.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out_rows), "utf-8")
    print(
        json.dumps(
            {
                "rows": rows_n,
                "rows_with_size_change": changed_rows,
                "transitions": dict(trans),
                "out": str(OUT),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
