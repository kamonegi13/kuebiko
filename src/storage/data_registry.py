"""保存物の台帳 (config/data_registry.yaml) の読み込みと型定義 (M10 / W-2-2-01)。

表ごとに「誰が書き、誰が読み、いつまで残すか」を 1 か所で宣言する。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

import yaml

DEFAULT_PATH = Path("config/data_registry.yaml")

Purpose = Literal["prod", "eval", "shadow"]
Disposition = Literal["keep", "stop_writing", "drop_after_export", "add_reader"]
PurgeKind = Literal["registry", "custom", "cascade", "none"]
ReaderScope = Literal["src", "scripts", "monitor", "none"]

_VALID_PURPOSES: frozenset[str] = frozenset({"prod", "eval", "shadow"})
_VALID_DISPOSITIONS: frozenset[str] = frozenset(
    {"keep", "stop_writing", "drop_after_export", "add_reader"}
)
_VALID_PURGES: frozenset[str] = frozenset({"registry", "custom", "cascade", "none"})
_VALID_SCOPES: frozenset[str] = frozenset({"src", "scripts", "monitor", "none"})
_IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]*$")


@dataclass(frozen=True)
class Retention:
    """1 表の保持期間と削除方式。"""

    days: int | None
    column: str | None
    purge: PurgeKind


@dataclass(frozen=True)
class TableEntry:
    """1 表の台帳項目。"""

    name: str
    purpose: Purpose
    disposition: Disposition
    retention: Retention
    linked_flag: str | None
    writers: tuple[str, ...]
    readers: tuple[str, ...]
    reader_scope: ReaderScope
    monitors: tuple[str, ...] = ()
    note: str = ""


def _parse_date(val: Any, *, field: str) -> date:
    if isinstance(val, date):
        return val
    if isinstance(val, str):
        return date.fromisoformat(val)
    raise ValueError(f"{field}: expected ISO date, got {type(val).__name__}")


def _parse_retention(name: str, raw: Any) -> Retention:
    if not isinstance(raw, dict):
        raise ValueError(f"table {name}: retention must be a mapping")
    purge = raw.get("purge")
    if purge not in _VALID_PURGES:
        raise ValueError(f"table {name}: invalid retention.purge={purge!r}")
    days_raw = raw.get("days")
    days: int | None
    if days_raw is None:
        days = None
    elif isinstance(days_raw, int) and not isinstance(days_raw, bool) and days_raw > 0:
        days = days_raw
    else:
        raise ValueError(f"table {name}: invalid retention.days={days_raw!r}")
    col_raw = raw.get("column")
    col: str | None
    if col_raw is None:
        col = None
    elif isinstance(col_raw, str) and _IDENT_RE.match(col_raw):
        col = col_raw
    else:
        raise ValueError(f"table {name}: invalid retention.column={col_raw!r}")
    return Retention(days=days, column=col, purge=purge)


def _str_tuple(raw: Any, *, field: str) -> tuple[str, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        raise ValueError(f"{field}: expected list[str]")
    return tuple(raw)


def load_data_registry(
    path: Path = DEFAULT_PATH,
) -> tuple[dict[str, TableEntry], dict[str, date]]:
    """``config/data_registry.yaml`` を読み込み、(tables, backups) を返す。"""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: root must be a mapping")

    tables_raw = raw.get("tables")
    if not isinstance(tables_raw, dict):
        raise ValueError(f"{path}: 'tables' must be a mapping")

    tables: dict[str, TableEntry] = {}
    for name, item in tables_raw.items():
        if not isinstance(name, str) or not _IDENT_RE.match(name):
            raise ValueError(f"invalid table name: {name!r}")
        if not isinstance(item, dict):
            raise ValueError(f"table {name}: entry must be a mapping")
        purpose = item.get("purpose")
        if purpose not in _VALID_PURPOSES:
            raise ValueError(f"table {name}: invalid purpose={purpose!r}")
        disposition = item.get("disposition")
        if disposition not in _VALID_DISPOSITIONS:
            raise ValueError(f"table {name}: invalid disposition={disposition!r}")
        scope = item.get("reader_scope")
        if scope not in _VALID_SCOPES:
            raise ValueError(f"table {name}: invalid reader_scope={scope!r}")
        retention = _parse_retention(name, item.get("retention"))
        lf = item.get("linked_flag")
        if lf is not None and not isinstance(lf, str):
            raise ValueError(f"table {name}: linked_flag must be str or null")
        tables[name] = TableEntry(
            name=name,
            purpose=purpose,
            disposition=disposition,
            retention=retention,
            linked_flag=lf,
            writers=_str_tuple(item.get("writers"), field=f"{name}.writers"),
            readers=_str_tuple(item.get("readers"), field=f"{name}.readers"),
            reader_scope=scope,
            monitors=_str_tuple(item.get("monitors"), field=f"{name}.monitors"),
            note=str(item.get("note") or ""),
        )

    backups_raw = raw.get("backups") or {}
    if not isinstance(backups_raw, dict):
        raise ValueError(f"{path}: 'backups' must be a mapping")
    backups: dict[str, date] = {}
    for bname, binfo in backups_raw.items():
        if not isinstance(bname, str) or not _IDENT_RE.match(bname):
            raise ValueError(f"invalid backup table name: {bname!r}")
        if not isinstance(binfo, dict) or "expires" not in binfo:
            raise ValueError(f"backup {bname}: must specify 'expires'")
        backups[bname] = _parse_date(binfo["expires"], field=f"backups.{bname}.expires")

    return tables, backups
