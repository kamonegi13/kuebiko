"""P1-18: runtime_flags.yaml のラチェット型再膨張防止ゲート。

1. `state: final` かつ二値/三値トグルに分類される旗は `allow/final_binary_toggles.txt` に
   明示列挙された集合からの増加を 1 本でも禁止する (ラチェット)。
2. `state: shadow` または `state: judging` のすべての旗は `decide_by` (YYYY-MM-DD) を必須とする。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[3]
_FLAGS_YAML = _REPO_ROOT / "config" / "runtime_flags.yaml"
_ALLOW_FILE = _REPO_ROOT / "tests" / "unit" / "gates" / "allow" / "final_binary_toggles.txt"
_BINARY_VALUES = frozenset({"0|1", "0|shadow|1", "0|1|shadow", "off|shadow|1", "always|drop_first"})
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _load_flags() -> list[dict[str, Any]]:
    raw = yaml.safe_load(_FLAGS_YAML.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        return list(raw.get("flags") or [])
    return list(raw or [])


def _load_allowlist() -> set[str]:
    return {
        ln.strip()
        for ln in _ALLOW_FILE.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    }


def test_final_binary_toggles_do_not_increase() -> None:
    """final 二値トグルが許可リストから 1 本でも増えていないこと (ラチェット)。"""
    allow = _load_allowlist()
    actual = {
        str(f["name"])
        for f in _load_flags()
        if f.get("state") == "final" and str(f.get("values")) in _BINARY_VALUES
    }
    added = sorted(actual - allow)
    assert not added, (
        "新しい state=final 二値トグルの追加は禁止です (既存分岐を焼却するか decide_by 付きで "
        f"shadow/judging 登録してください): {added}"
    )


def test_active_non_final_flags_require_decide_by() -> None:
    """state が shadow / judging の全旗は YYYY-MM-DD 形式の decide_by を持つこと。"""
    missing: list[str] = []
    for f in _load_flags():
        if f.get("state") in ("shadow", "judging"):
            due = str(f.get("decide_by") or "").strip()
            if not _ISO_DATE_RE.match(due):
                missing.append(f"{f.get('name')} (state={f.get('state')}, decide_by={due!r})")
    assert not missing, f"decide_by が欠落/不正な非 final 旗があります: {missing}"
