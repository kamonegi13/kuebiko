# ruff: noqa: E501
"""s26 全件監査 (11-13 夜): ioc_verify / dedup_judge / org_identity / detect_claim / 継承 (kind・pair・知識 QA) の共通部品。

対象は s26 の学習に使った data/mlx/dataset_s26_rb3_sirword (cloud-runs/s26 の updates 1253 × accum 4 ≒ train 5,014 行で照合)。
行の鍵 = meta.input_sha (無ければ非 assistant の messages の sha256、scripts.s26_audit.inherited.row_key と同じ)。
本文・教師の出力はログ・報告に出さない (件数・鍵・型だけ)。
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "data" / "mlx" / "dataset_s26_rb3_sirword"
OUT = ROOT / "data" / "eval" / "s26_full_audit" / "aux_carry"
TASKS = ("ioc_verify", "dedup_judge", "org_identity", "detect_claim", "kind", "pair", "none")
_TASK_RE = re.compile(r"\[task: (\w+)\]")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text("utf-8").split("\n") if x.strip()]


def task_of(row: dict[str, Any]) -> str:
    u = "\n".join(m["content"] for m in row["messages"] if m["role"] != "assistant")
    m = _TASK_RE.search(u)
    return m.group(1) if m else "none"


def input_text(row: dict[str, Any]) -> str:
    return "\n".join(m["content"] for m in row["messages"] if m["role"] != "assistant")


def row_key(row: dict[str, Any]) -> str:
    sha = row.get("meta", {}).get("input_sha") if isinstance(row.get("meta"), dict) else None
    if sha:
        return str(sha)
    return hashlib.sha256(json.dumps([m for m in row["messages"] if m["role"] != "assistant"], ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def out_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_rows() -> list[dict[str, Any]]:
    """対象課題の行 (split, line, task, key, row)。"""
    out = []
    for split in ("train", "valid"):
        for i, r in enumerate(read_jsonl(DATASET / f"{split}.jsonl")):
            t = task_of(r)
            if t in TASKS:
                out.append({"split": split, "line": i, "task": t, "key": row_key(r), "row": r})
    return out


def untranslated_detector() -> Any:
    wt = "/path/to/kuebiko-wt"
    if wt not in sys.path:
        sys.path.insert(0, wt)
    from src.cti.translation_untranslated import find_untranslated  # type: ignore[import-not-found]

    return find_untranslated
