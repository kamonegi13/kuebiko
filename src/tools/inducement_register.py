"""誘発の台帳 (M14 / IN-01〜IN-18, IS-01〜IS-13) の読み込みと検証。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, field_validator

from src.tools.model_tiers import Step

InducementClass = Literal["I1", "I2", "I3", "I4", "I5", "I6", "I7", "I8", "I9"]
InducementStatus = Literal["open", "replay", "fixed", "accepted"]

_REPO_ROOT = Path(__file__).resolve().parents[2]
REGISTER_PATH = _REPO_ROOT / "config" / "inducements.yaml"
RUNTIME_FLAGS_PATH = _REPO_ROOT / "config" / "runtime_flags.yaml"

_VALID_STEPS: frozenset[str] = frozenset(s.value for s in Step) | {"all", "title_translate"}


class Inducement(BaseModel):
    """M14: システムが誘発する誤り 1 件の台帳エントリ。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    cls: tuple[InducementClass, ...]
    step: str
    location: str
    touches_trained_input: bool
    flag: str | None = None
    status: InducementStatus
    next_teacher: bool

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        if not (value.startswith("IN-") or value.startswith("IS-")):
            raise ValueError(f"inducement id must start with IN- or IS-: {value!r}")
        return value

    @field_validator("cls")
    @classmethod
    def _validate_cls(cls, value: tuple[InducementClass, ...]) -> tuple[InducementClass, ...]:
        if not value:
            raise ValueError("inducement cls must not be empty")
        return value

    @field_validator("step")
    @classmethod
    def _validate_step(cls, value: str) -> str:
        if value not in _VALID_STEPS:
            raise ValueError(f"unknown step in inducement register: {value!r}")
        return value


def _load_runtime_flags(flags_path: Path) -> dict[str, dict[str, Any]]:
    if not flags_path.exists():
        return {}
    raw = yaml.safe_load(flags_path.read_text(encoding="utf-8")) or {}
    flags = raw.get("flags")
    if isinstance(flags, dict):
        return {str(k): v for k, v in flags.items() if isinstance(v, dict)}
    return {}


def validate_inducements(
    items: tuple[Inducement, ...],
    *,
    flags_path: Path = RUNTIME_FLAGS_PATH,
) -> list[str]:
    """台帳の整合性を検査し、違反メッセージ一覧を返す (空 = 正常)。"""
    errors: list[str] = []
    seen_ids: set[str] = set()
    flags = _load_runtime_flags(flags_path)

    for item in items:
        if item.id in seen_ids:
            errors.append(f"duplicate id: {item.id}")
        seen_ids.add(item.id)

        if item.touches_trained_input and item.status == "fixed":
            if not item.flag:
                errors.append(
                    f"{item.id}: touches_trained_input=True and status=fixed requires a flag"
                )
            else:
                meta = flags.get(item.flag)
                ev = str((meta or {}).get("evidence_source") or "")
                if not ev.startswith("file:data/eval/replay/"):
                    errors.append(
                        f"{item.id}: fixed trained-input flag {item.flag!r} must have "
                        f"evidence_source starting with 'file:data/eval/replay/' (got {ev!r})"
                    )
    return errors


def load_inducements(
    path: Path = REGISTER_PATH,
    *,
    flags_path: Path = RUNTIME_FLAGS_PATH,
    strict: bool = True,
) -> tuple[Inducement, ...]:
    """``config/inducements.yaml`` を読み込み検証して返す。"""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    entries = raw.get("inducements")
    if not isinstance(entries, list):
        raise ValueError(f"{path}: top-level 'inducements' list is required")
    items = tuple(Inducement.model_validate(entry) for entry in entries)
    if strict:
        errors = validate_inducements(items, flags_path=flags_path)
        if errors:
            raise ValueError("; ".join(errors))
    return items
