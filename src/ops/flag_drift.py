"""runtime flag registry (config/runtime_flags.yaml) の乖離検知 (日次ハートビートの 1 行)。

見るもの:
- (i) 実プロセスの環境変数の値が registry の ``prod_expected`` と違う旗
      (.env の書き換えや再作成漏れで、文書と実際がずれた型)
- (ii) state が shadow / judging のまま ``decide_by`` を過ぎた旗 (判定の先送りの検知)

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
_MAX_NAMES = 5


@dataclass(frozen=True)
class FlagEntry:
    name: str
    state: str
    decide_by: date | None
    prod_expected: str | None
    compose_default: str | None = None


def load_registry(path: Path = REGISTRY_PATH) -> tuple[FlagEntry, ...]:
    """registry を読む。形が壊れていれば例外 (呼び手が握る)。"""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    entries: list[FlagEntry] = []
    for raw in data["flags"]:
        decide_by = raw.get("decide_by")
        prod = raw.get("prod_expected")
        comp = raw.get("compose_default")
        entries.append(
            FlagEntry(
                name=str(raw["name"]),
                state=str(raw["state"]),
                decide_by=date.fromisoformat(str(decide_by)) if decide_by else None,
                prod_expected=None if prod is None else str(prod),
                compose_default=None if comp is None else str(comp),
            )
        )
    return tuple(entries)


def effective_actual(entry: FlagEntry, environ: Mapping[str, str]) -> str | None:
    """実環境の値 (未設定・空文字は compose_default にフォールバック、FL-05)。"""
    raw = environ.get(entry.name)
    if raw is not None and raw != "":
        return raw
    return entry.compose_default


def effective_expected(entry: FlagEntry) -> str | None:
    """期待値 (prod_expected が非 None ならそれ、無ければ compose_default)。"""
    if entry.prod_expected is not None:
        return entry.prod_expected
    return entry.compose_default


def find_value_drift(entries: tuple[FlagEntry, ...], environ: Mapping[str, str]) -> list[str]:
    """実環境の値が prod_expected と違う旗の名前 (空文字は未設定扱い、FL-05)。"""
    return sorted(e.name for e in entries if effective_actual(e, environ) != effective_expected(e))


def find_overdue(entries: tuple[FlagEntry, ...], *, today: date) -> list[str]:
    """shadow / judging のまま decide_by を過ぎた旗の名前。"""
    return sorted(
        e.name
        for e in entries
        if e.state in _PENDING_STATES and e.decide_by is not None and e.decide_by < today
    )


def _names(names: list[str], *, truncate: bool = True) -> str:
    if not truncate:
        return ", ".join(names)
    shown = ", ".join(names[:_MAX_NAMES])
    extra = len(names) - _MAX_NAMES
    return shown + (f" …他 {extra} 件" if extra > 0 else "")


def format_line(drift: list[str], overdue: list[str]) -> str:
    if not drift and not overdue:
        return "旗: 乖離なし"
    parts: list[str] = []
    if drift:
        parts.append(f"本番値と registry のずれ {len(drift)} 件 ({_names(drift, truncate=False)})")
    if overdue:
        parts.append(f"判定期日超過 {len(overdue)} 件 ({_names(overdue, truncate=False)})")
    return "⚠️旗: " + " / ".join(parts)


def check_flag_findings(
    repo: object,
    now: datetime,
    *,
    environ: Mapping[str, str] | None = None,
    path: Path = REGISTRY_PATH,
) -> list[Finding]:
    """M3 監視: 旗のずれ・期日超過・直近 24h の構成変更を旗ごとの Finding で返す (JB-15)。"""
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
                detail={
                    "expected": "" if exp is None else exp,
                    "actual": "" if act is None else act,
                },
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
                detail={"decide_by": e.decide_by.isoformat(), "days": days},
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
