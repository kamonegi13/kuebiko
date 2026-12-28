"""内容の関門 (M13) の仕様型と実行モード解決。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from src.tools import env

Mode = Literal["0", "shadow", "1"]
Action = Literal["rewrite", "drop", "prefix", "fallback", "correct", "observe"]
FailureMode = Literal[
    "fabricated_id",
    "wrong_number",
    "unsupported",
    "wrong_subject",
    "repetition",
    "copied",
    "format",
    "superseded",
    "wrong_source",
]


@dataclass(frozen=True)
class CheckSpec:
    """決定論の内容関門 1 件の宣言。"""

    name: str
    product: str
    fields: tuple[str, ...]
    failure: FailureMode
    compares: str
    action: Action
    mode_env: str | None
    where: str
    checker: str
    lexical: str = ""


@dataclass(frozen=True)
class CheckHit:
    """検査器が返した当たり 1 件。"""

    field_name: str
    rule: str
    before: str
    after: str | None = None
    detail: str = ""


def check_mode(spec: CheckSpec) -> Mode:
    """検査器の実行モードを返す。

    ``mode_env`` が None なら常に ``"1"``。あれば M1 の ``flag(spec.mode_env, "shadow")`` を
    読み、未知の値は安全側 ``"0"`` に倒す。
    """
    if spec.mode_env is None:
        return "1"
    raw = env.flag(spec.mode_env, "shadow").strip().lower()
    if raw == "1":
        return "1"
    if raw == "shadow":
        return "shadow"
    return "0"
