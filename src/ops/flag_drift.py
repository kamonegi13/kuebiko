"""runtime flag registry (config/runtime_flags.yaml) の乖離・超過・矛盾検知 (M1 / M3)。

見るもの:
- (i) 実プロセスの環境変数の実効値が registry の ``prod_expected`` と違う旗
- (ii) state が shadow / judging のまま ``decide_by`` を過ぎた旗
- (iii) ``requires`` を満たさない有効旗・``overridden_by`` で隠れた pending 旗

LLM なし。失敗してもハートビート本体は止めない (None を返す)。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import yaml

from src.logging_config import get_logger
from src.ops.findings import Finding
from src.tools import env as runtime_env

_log = get_logger(__name__)

REGISTRY_PATH = Path(__file__).resolve().parents[2] / "config" / "runtime_flags.yaml"
_PENDING_STATES = frozenset({"shadow", "judging"})
_INACTIVE_VALUES = frozenset({"", "0", "off", "false", "no"})
_DEFAULT_PASSTHROUGH: tuple[str, ...] = ("kuebiko", "readonly")
_MAX_OVERDUE_NAMES = 5


@dataclass(frozen=True)
class FlagEntry:
    name: str
    state: str
    decide_by: date | None
    prod_expected: str | None
    code_default: str = ""
    judge_cmd: str = ""
    requires: tuple[str, ...] = ()
    overridden_by: tuple[str, ...] = ()
    passthrough: tuple[str, ...] = _DEFAULT_PASSTHROUGH


def load_registry(path: Path = REGISTRY_PATH) -> tuple[FlagEntry, ...]:
    """registry を読む。形が壊れていれば例外 (呼び手が握る)。"""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    entries: list[FlagEntry] = []
    for raw in data["flags"]:
        decide_by = raw.get("decide_by")
        prod = raw.get("prod_expected")
        cd = raw.get("code_default")
        pt = raw.get("passthrough")
        entries.append(
            FlagEntry(
                name=str(raw["name"]),
                state=str(raw["state"]),
                decide_by=date.fromisoformat(str(decide_by)) if decide_by else None,
                prod_expected=None if prod is None else str(prod),
                code_default="" if cd is None else str(cd),
                judge_cmd=str(raw.get("judge_cmd") or ""),
                requires=tuple(str(x) for x in (raw.get("requires") or ())),
                overridden_by=tuple(str(x) for x in (raw.get("overridden_by") or ())),
                passthrough=_DEFAULT_PASSTHROUGH if pt is None else tuple(str(x) for x in pt),
            )
        )
    return tuple(entries)


def effective_actual(entry: FlagEntry, environ: Mapping[str, str]) -> str:
    """実環境の値 (未設定・空白のみは ``code_default``、M1)。"""
    raw = environ.get(entry.name)
    if raw is not None and raw.strip() != "":
        return raw.strip()
    return entry.code_default


def effective_expected(entry: FlagEntry) -> str:
    """期待値 (``prod_expected`` が非 None ならそれ、無ければ ``code_default``)。"""
    if entry.prod_expected is not None:
        return entry.prod_expected
    return entry.code_default


def find_value_drift(entries: tuple[FlagEntry, ...], environ: Mapping[str, str]) -> list[str]:
    """実効値が期待値と違う旗の名前 (昇順)。"""
    return sorted(e.name for e in entries if effective_actual(e, environ) != effective_expected(e))


def find_overdue(entries: tuple[FlagEntry, ...], *, today: date) -> list[str]:
    """shadow / judging のまま ``decide_by`` を過ぎた旗の名前 (期日の古い順→名前順)。"""
    overdue = [
        e
        for e in entries
        if e.state in _PENDING_STATES and e.decide_by is not None and e.decide_by < today
    ]
    overdue.sort(key=lambda e: (e.decide_by or date.max, e.name))
    return [e.name for e in overdue]


def _condition_holds(
    expr: str,
    by_name: Mapping[str, FlagEntry],
    environ: Mapping[str, str],
) -> bool:
    if "=" not in expr:
        return False
    key, rhs = expr.split("=", 1)
    key = key.strip()
    allowed = {v.strip() for v in rhs.split("|") if v.strip()}
    if not allowed:
        return False
    entry = by_name.get(key)
    actual = effective_actual(entry, environ) if entry is not None else environ.get(key, "").strip()
    return actual in allowed


def find_contradictions(
    entries: tuple[FlagEntry, ...],
    environ: Mapping[str, str],
) -> list[tuple[str, str]]:
    """矛盾する旗 ``(name, condition_desc)`` の一覧を返す (M1 / FL-07)。

    - ``requires``: 旗が有効 (非 0/off/空) または非既定なのに前提条件が満たされない
    - ``overridden_by``: ``state`` が shadow / judging なのに上書き条件が成り立っている
    """
    by_name = {e.name: e for e in entries}
    out: list[tuple[str, str]] = []
    for e in sorted(entries, key=lambda x: x.name):
        actual = effective_actual(e, environ)
        if e.requires and (actual.lower() not in _INACTIVE_VALUES or actual != e.code_default):
            for cond in e.requires:
                if not _condition_holds(cond, by_name, environ):
                    out.append((e.name, f"requires {cond}"))
        if e.overridden_by and e.state in _PENDING_STATES:
            for cond in e.overridden_by:
                if _condition_holds(cond, by_name, environ):
                    out.append((e.name, f"overridden_by {cond}"))
    return out


def _names(names: list[str], *, truncate: bool = True) -> str:
    if not truncate:
        return ", ".join(names)
    shown = ", ".join(names[:_MAX_OVERDUE_NAMES])
    extra = len(names) - _MAX_OVERDUE_NAMES
    return shown + (f" …他 {extra} 件" if extra > 0 else "")


def format_line(drift: list[str], overdue: list[str]) -> str:
    if not drift and not overdue:
        return "旗: 乖離なし"
    parts: list[str] = []
    if drift:
        parts.append(f"本番値と registry のずれ {len(drift)} 件 ({_names(drift, truncate=False)})")
    if overdue:
        parts.append(f"判定期日超過 {len(overdue)} 件 ({_names(overdue, truncate=True)})")
    return "⚠️旗: " + " / ".join(parts)


def check_flag_findings(
    repo: object,
    now: datetime,
    *,
    environ: Mapping[str, str] | None = None,
    path: Path = REGISTRY_PATH,
) -> list[Finding]:
    """M3 監視: 旗のずれ・期日超過・矛盾・直近 24h の構成変更を Finding で返す (M1 / JB-15)。"""
    from src.ops.runtime_changes import build_runtime_change_line

    entries = load_registry(path)
    by_name = {e.name: e for e in entries}
    env = runtime_env.environ_view() if environ is None else environ
    today = now.astimezone(UTC).date()
    findings: list[Finding] = []

    for name in find_value_drift(entries, env):
        e = by_name[name]
        exp = effective_expected(e)
        act = effective_actual(e, env)
        findings.append(
            Finding(
                key=f"flags.drift:{name}",
                severity="warn",
                title=f"旗 {name} の値が登録簿とずれ (期待={exp!r}, 実値={act!r})",
                detail={"expected": exp, "actual": act},
            )
        )

    for name in find_overdue(entries, today=today):
        e = by_name[name]
        assert e.decide_by is not None
        days = (today - e.decide_by).days
        findings.append(
            Finding(
                key=f"flags.overdue:{name}",
                severity="warn",
                title=f"旗 {name} が判定期日を超過 ({days} 日、期日 {e.decide_by.isoformat()})",
                detail={
                    "decide_by": e.decide_by.isoformat(),
                    "days": days,
                    "judge_cmd": e.judge_cmd,
                },
            )
        )

    for name, cond in find_contradictions(entries, env):
        findings.append(
            Finding(
                key=f"flags.contradiction:{name}",
                severity="info",
                title=f"旗 {name} に条件の矛盾 ({cond})",
                detail={"condition": cond},
            )
        )

    rc_line = build_runtime_change_line(repo, now=now)  # type: ignore[arg-type]
    if rc_line and "なし" not in rc_line:
        findings.append(
            Finding(
                key="flags.runtime_change",
                severity="info",
                title=rc_line[:200],
                detail={"summary": rc_line[:280]},
            )
        )
    return findings


def build_flag_findings(
    repo: object,
    now: datetime,
    *,
    environ: Mapping[str, str] | None = None,
    path: Path = REGISTRY_PATH,
) -> list[Finding]:
    """``check_flag_findings`` の別名 (M1 仕様名)。"""
    return check_flag_findings(repo, now, environ=environ, path=path)


def build_flag_drift_line(
    *,
    now: datetime | None = None,
    environ: Mapping[str, str] | None = None,
    path: Path = REGISTRY_PATH,
) -> str | None:
    """ハートビートの 1 行。失敗は None (ハートビート本体は止めない)。"""
    try:
        entries = load_registry(path)
        today = (now or datetime.now(UTC)).date()
        env = runtime_env.environ_view() if environ is None else environ
        return format_line(find_value_drift(entries, env), find_overdue(entries, today=today))
    except Exception as e:  # noqa: BLE001 — heartbeat 本体を止めない
        _log.warning("flag_drift_line_failed", error_type=type(e).__name__)
        return None
