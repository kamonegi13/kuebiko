# ruff: noqa: E501
"""s26 全件監査 (11-13 夜): axes / judgment / ach / ach_aux の共通部品。

対象は s26 の学習に使った data/mlx/dataset_s26_rb3_sirword (plan.yaml done_20261112・cloud-runs/s26 の train 5,014 と一致)。
行の鍵 = meta.input_sha (axes は「[task: axes]」の行を除いた入力の sha、他は非 assistant の messages の sha256)。
本文・教師の出力はログ・報告に出さない (件数・鍵・型だけ)。
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "data" / "mlx" / "dataset_s26_rb3_sirword"
OUT = ROOT / "data" / "eval" / "s26_full_audit" / "ajx"
TASKS = ("axes", "judgment", "ach", "ach_aux")
TEACHER = ROOT / "data" / "mlx" / "teacher"
OVERLAY = ROOT / "data" / "mlx" / "s26_teacher" / "fix_overlay_ajx.jsonl"
_TASK_RE = re.compile(r"\[task: (\w+)\]")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text("utf-8").split("\n") if x.strip()]


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def user_of(row: dict[str, Any]) -> str:
    return "\n".join(m["content"] for m in row["messages"] if m["role"] != "assistant")


def task_of(row: dict[str, Any]) -> str:
    m = _TASK_RE.search(user_of(row))
    return m.group(1) if m else "none"


def row_key(row: dict[str, Any]) -> str:
    return str((row.get("meta") or {}).get("input_sha") or sha(user_of(row)))


def load_rows() -> list[dict[str, Any]]:
    """担当 4 課題の行 (split, line, task, key, row)。"""
    out = []
    for split in ("train", "valid"):
        for i, r in enumerate(read_jsonl(DATASET / f"{split}.jsonl")):
            t = task_of(r)
            if t in TASKS:
                out.append({"id": f"{split}:{i}", "split": split, "line": i, "task": t, "key": row_key(r), "row": r})
    return out


def ach_aux_form(out: Any) -> str:
    if isinstance(out, dict) and set(out) == {"claim"}:
        return "claim_rewrite"
    if isinstance(out, dict) and set(out) == {"reviews"}:
        return "adversarial"
    return "ground"


def strip_article_id(task: str, output: str) -> str:
    """ach の evidence[].article_id (出力の契約に無い欄。値は空か index の写しで、本番の解析は index を優先する) を外す。

    全 261 行の ach 教師が持っていた型の汚れ (11-13 の全件監査で検出)。決定論で外し、他の欄・順は変えない。
    """
    if task != "ach":
        return output
    try:
        o = json.loads(output)
    except json.JSONDecodeError:
        return output
    ev = o.get("evidence") if isinstance(o, dict) else None
    if not isinstance(ev, list) or not any(isinstance(e, dict) and "article_id" in e for e in ev):
        return output
    o = {**o, "evidence": [{k: v for k, v in e.items() if k != "article_id"} if isinstance(e, dict) else e for e in ev]}
    return json.dumps(o, ensure_ascii=False)


def is_article_id_finding(f: dict[str, Any]) -> bool:
    return "article_id" in str(f.get("field", "")) or "article_id" in str(f.get("quote", ""))
