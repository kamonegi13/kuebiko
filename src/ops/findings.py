"""記憶を持つ健全性の所見 (M3: health_findings) のデータモデルと共通定義。

警告を文字列ではなく永続化された所見 (Finding) として管理し、
初検知 (first_seen)・継続日数・自動解消・確認済み (ack)・7 日超の段上げを扱う。
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from src.tools import env

if TYPE_CHECKING:
    from src.storage.run_history import RunHistoryRepository

Severity = Literal["info", "warn", "critical"]

SEVERITY_RANK: dict[Severity, int] = {
    "critical": 0,
    "warn": 1,
    "info": 2,
}

#: 未確認のまま warn 以上が継続した場合に別通知で段上げする日数
ESCALATE_AFTER_DAYS = 7

#: 解消済み所見の保持日数 (daily-maintenance で purge)
RESOLVED_RETENTION_DAYS = 90


def health_findings_enabled() -> bool:
    """heartbeat の文面を M3 の所見から生成するか (HEALTH_FINDINGS=1、W-1-5-28 で 1 に切替)。"""
    return env.flag("HEALTH_FINDINGS", "1").strip().lower() in ("1", "true", "yes", "on")


def source_sid(source_key: str) -> str:
    """情報源キーから所見 key 用の 10 桁短縮 ID (`<sid>`) を導出する。"""
    return hashlib.sha1(source_key.encode("utf-8"), usedforsecurity=False).hexdigest()[:10]


@dataclass(frozen=True)
class Finding:
    """監視 check が返す 1 件の所見。"""

    key: str  # "<area>.<name>" または "<area>.<name>:<対象>"
    severity: Severity
    title: str  # 日本語 1 行。記事の見出しは入れない
    detail: Mapping[str, str | int | float] = field(default_factory=dict)


@dataclass(frozen=True)
class FindingRecord:
    """DB (`health_findings`) に永続化された 1 件の所見。"""

    key: str
    monitor: str
    severity: Severity
    title: str
    detail: Mapping[str, str | int | float]
    first_seen: datetime
    last_seen: datetime
    resolved_at: datetime | None = None
    resolved_by: str = ""
    ack_until: datetime | None = None
    ack_note: str = ""
    reopen_count: int = 0
    last_escalated_at: datetime | None = None

    @property
    def is_open(self) -> bool:
        return self.resolved_at is None

    def is_acked(self, now: datetime) -> bool:
        return self.ack_until is not None and self.ack_until > now

    def age_days(self, now: datetime) -> int:
        return max(0, int((now - self.first_seen).total_seconds() // 86400))


@dataclass(frozen=True)
class Monitor:
    """1 つの監視単位。None を返すと「確かめられなかった」(既存所見を自動解消しない)。"""

    name: str
    check: Callable[[RunHistoryRepository, datetime], list[Finding] | None]


@dataclass(frozen=True)
class FindingDiff:
    """1 回の `run_monitors` 実行の差分。"""

    new: tuple[FindingRecord, ...] = ()
    ongoing: tuple[FindingRecord, ...] = ()
    resolved: tuple[FindingRecord, ...] = ()
    failed_monitors: tuple[str, ...] = ()
