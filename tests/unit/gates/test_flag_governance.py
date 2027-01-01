"""P1-18 + 統合計画ガバナンス: runtime_flags.yaml のラチェット・期限超過・off 抜け道防止ゲート。

1. `state: final` かつ二値/三値トグルに分類される旗は `allow/final_binary_toggles.txt` に
   明示列挙された集合からの増加を 1 本でも禁止する (ラチェット)。
2. `state: shadow` または `state: judging` のすべての旗は `decide_by` (YYYY-MM-DD) を必須とし、
   かつ期日超過 (`decide_by < date.today()`) を禁止する。
3. `state: off` の旗は恒久運用スイッチ 4 本を除き `decide_by` を必須とする (抜け道封鎖)。
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[3]
_FLAGS_YAML = _REPO_ROOT / "config" / "runtime_flags.yaml"
_ALLOW_FILE = _REPO_ROOT / "tests" / "unit" / "gates" / "allow" / "final_binary_toggles.txt"
_BINARY_VALUES = frozenset({"0|1", "0|shadow|1", "0|1|shadow", "off|shadow|1", "always|drop_first"})
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

#: `decide_by` なしで `state: off` を許可する恒久運用・モード切替スイッチのみ (増加禁止)。
_PERMANENT_OPERATIONAL_OFF_FLAGS: frozenset[str] = frozenset(
    {
        "BODY_PURGE_DAYS",
        "GROK_BACKFILL",
        "HOSTILE_FETCH_PAUSE",
        "READ_ONLY",
    }
)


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
    """shadow / judging 全旗は YYYY-MM-DD 形式の decide_by を持ち、期限超過していないこと。"""
    missing: list[str] = []
    overdue: list[str] = []
    today = date.today()
    for f in _load_flags():
        if f.get("state") in ("shadow", "judging"):
            due_str = str(f.get("decide_by") or "").strip()
            if not _ISO_DATE_RE.match(due_str):
                missing.append(f"{f.get('name')} (state={f.get('state')}, decide_by={due_str!r})")
                continue
            due_date = date.fromisoformat(due_str)
            if due_date < today:
                overdue.append(f"{f.get('name')} (state={f.get('state')}, decide_by={due_str})")
    assert not missing, f"decide_by が欠落/不正な非 final 旗があります: {missing}"
    assert not overdue, (
        "decide_by を超過した未判定旗があります "
        f"(判定・10 項目削除するか根拠付きで期日更新してください): {overdue}"
    )


def test_off_flags_require_decide_by_unless_permanent_operational() -> None:
    """恒久運用スイッチ以外の state=off 旗は decide_by (YYYY-MM-DD) を必須とする。"""
    missing: list[str] = []
    for f in _load_flags():
        if f.get("state") != "off":
            continue
        name = str(f.get("name") or "")
        if name in _PERMANENT_OPERATIONAL_OFF_FLAGS:
            continue
        due_str = str(f.get("decide_by") or "").strip()
        if not _ISO_DATE_RE.match(due_str):
            missing.append(f"{name} (state=off, decide_by={due_str!r})")
    assert not missing, (
        "恒久運用スイッチ以外の state=off 旗には decide_by (YYYY-MM-DD) が必須です "
        f"(放置を防ぐため P4-05 で撤去するか期限を設定してください): {missing}"
    )
