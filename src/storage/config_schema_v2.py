"""DB ``app_config_versions.schema_version=1/2`` 併存移行 & 検証 (WF-3-00b1 / B-3・R-2)。

- ``schema_version=None`` の manifest 解決は ``ENVELOPE_PROMPT_CONFIG_KEYS`` のみに厳格限定する。
  非プロンプト設定（``model_tiers``, ``feeds``, ``pir``, ``release_manifest`` 等）は
  v2 manifest 下でも常に ``schema_version=1`` 固定とする (R-2)。
- 保存時の変数検査は ``schema_version == 2`` かつ ``five_slot`` 対象キーのみに適用し、
  Jinja 制御と予約プレースホルダのみ禁止（JSON 例 ``{...}`` は許可）(B-3 / H-5)。
"""

from __future__ import annotations

import contextlib
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from src.logging_config import get_logger
from src.tools.release_manifest import resolve_policy_schema_version

_log = get_logger(__name__)

TRIAGE_GEO_RESCUE_CONFIG_KEY = "triage_geo_rescue_rubric"

#: five_slot 移行対象かつ DB 編集可能なプロンプト config_key 集合
_FIVE_SLOT_PROMPT_KEYS: frozenset[str] = frozenset(
    {
        "summarizer_rubric",
        "triage_rubric",
        "judgment_rubric",
        "pir_daily_focus_rubric",
        "pir_spotlight_rubric",
        "weekly_recap_rubric",
        "ground_ach_rubric",
        "ground_incremental_rubric",
        "adversarial_rubric",
    }
)

#: verbatim 維持・fallback 系 DB プロンプト config_key 集合
_VERBATIM_PROMPT_KEYS: frozenset[str] = frozenset(
    {
        TRIAGE_GEO_RESCUE_CONFIG_KEY,
        "ioc_llm_verifier_rubric",
        "deep_dive_rubric",
        "detect_new_rubric",
        "nominate_rubric",
        "status_synthesis_rubric",
        "synthesis_render_rubric",
    }
)

#: EnvelopeSpec 登録済み DB プロンプトキー全集合 (manifest 解決対象を厳格限定、R-2)
ENVELOPE_PROMPT_CONFIG_KEYS: frozenset[str] = _FIVE_SLOT_PROMPT_KEYS | _VERBATIM_PROMPT_KEYS

_FORBIDDEN_V2_TOKENS: tuple[str, ...] = (
    "{{",
    "{%",
    "{#",
    "{candidates}",
    "{body}",
    "{summary}",
    "{title}",
    "{articles}",
)
_FORBIDDEN_V2_RE = re.compile("|".join(re.escape(tok) for tok in _FORBIDDEN_V2_TOKENS))


class PolicyDocumentV2(BaseModel):
    """v2 構造の汎用プロンプト編集層ペイロード (summarizer_rubric 以外)。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[2] = 2
    prompt_id: str
    policy_text: str


def ensure_schema_version_column(conn: Any) -> None:
    """``app_config_versions`` へ ``schema_version`` 列と索引を冪等追加する (PG/SQLite)。"""
    try:
        conn.execute(
            "ALTER TABLE app_config_versions ADD COLUMN schema_version INTEGER NOT NULL DEFAULT 1"
        )
    except Exception as exc:  # noqa: BLE001 — 既設列の重複エラーのみ正常扱い
        msg = str(exc).lower()
        if "duplicate column" not in msg and "already exists" not in msg:
            raise
        with contextlib.suppress(Exception):
            conn.rollback()
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_app_config_key_schema_version "
        "ON app_config_versions(config_key, schema_version, version)"
    )


def resolve_effective_schema_version(key: str, requested: int | None) -> int:
    """``config_store`` 読取時の有効 ``schema_version`` を解決する (R-2)。

    ``requested`` が明示されていればそれを返し、未指定 (``None``) の場合は
    ``ENVELOPE_PROMPT_CONFIG_KEYS`` 登録キーのみ manifest の版へ解決する。
    それ以外の全設定キーは常に ``1`` 固定。
    """
    if requested is not None:
        return int(requested)
    if key not in ENVELOPE_PROMPT_CONFIG_KEYS:
        return 1
    return int(resolve_policy_schema_version())


def _extract_policy_texts(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        texts: list[str] = []
        if isinstance(value.get("policy_text"), str):
            texts.append(value["policy_text"])
        if isinstance(value.get("text"), str):
            texts.append(value["text"])
        sections = value.get("sections")
        if isinstance(sections, list):
            for sec in sections:
                if isinstance(sec, dict):
                    for k in ("body", "text", "description", "instruction"):
                        if isinstance(sec.get(k), str):
                            texts.append(sec[k])
        return texts
    return []


def validate_v2_policy_text(key: str, value: Any, *, schema_version: int) -> None:
    """保存時変数検査 (B-3・H-5)。

    ``schema_version == 2`` かつ ``five_slot`` 対象キーのみに適用する。
    v1 編集や ``verbatim`` 対象キー、JSON 例 ``{...}`` は一切拒否しない。
    """
    if schema_version != 2 or key not in _FIVE_SLOT_PROMPT_KEYS:
        return
    for text in _extract_policy_texts(value):
        m = _FORBIDDEN_V2_RE.search(text)
        if m is not None:
            raise ValueError(
                f"v2 five_slot ポリシー ({key}) に禁止トークン {m.group(0)!r} は使用できません"
            )
