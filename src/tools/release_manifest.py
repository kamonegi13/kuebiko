"""リリース原子切替マニフェスト (``release_manifest``) のスキーマと読取/解決 API (WF-3-00c)。

設計: docs/design/workflow_prompt_optimization/02b_scope_matrix_and_system_interfaces.md §2 J-8

不変条件:
- ``config_store`` key=``release_manifest`` は常に ``schema_version=1`` で保存される。
- 優先順位は **``RELEASE_MANIFEST_FORCE_V1=1``（最上位緊急キルスイッチ） >
  ``release_manifest`` > ``.env`` / DB 既定** とする。
- ジョブ実行開始時に ``release_manifest_scope()`` で ContextVar へスナップショット固定し、
  ジョブ途中で v1/v2 が混在しないようにする。
- 未登録・読取失敗時は fail-open で既定 ``DEFAULT_V1_MANIFEST`` (``policy_schema_version=1``)
  を返す（既存 v1 本番経路に一切影響しない）。
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from src.logging_config import get_logger
from src.tools import env

_log = get_logger(__name__)

RELEASE_MANIFEST_CONFIG_KEY = "release_manifest"
RELEASE_MANIFEST_FORCE_V1_ENV = "RELEASE_MANIFEST_FORCE_V1"
_ON_VALUES = frozenset({"1", "true", "yes", "on"})
RELEASES_ROOT = Path("config/models/releases")


class ReleaseManifest(BaseModel):
    """S+N モデル・ポリシー版・ML 成果物・旗を原子的に束ねるリリース定義。"""

    model_config = ConfigDict(frozen=True, extra="ignore")

    release_id: str = "v1"
    policy_schema_version: Literal[1, 2] = 1
    model_tiers: dict[str, str] = Field(default_factory=dict)
    policy_versions: dict[str, int] = Field(default_factory=dict)
    flags: dict[str, str] = Field(default_factory=dict)
    ml_model_dir: str = ""
    probe_thresholds_path: str = ""
    feature_models_allowlist: tuple[str, ...] = ()
    kb_fact_card_steps: tuple[str, ...] = ()
    trained_policy_shas: dict[str, str] = Field(default_factory=dict)


DEFAULT_V1_MANIFEST = ReleaseManifest()

_CURRENT_MANIFEST: ContextVar[ReleaseManifest | None] = ContextVar(
    "kuebiko_release_manifest", default=None
)
_CACHED_MANIFEST: ReleaseManifest | None = None


def release_manifest_force_v1_enabled() -> bool:
    """緊急キルスイッチ ``RELEASE_MANIFEST_FORCE_V1=1`` が有効か (既定 0)。"""
    return env.flag(RELEASE_MANIFEST_FORCE_V1_ENV, "0").strip().lower() in _ON_VALUES


def invalidate_release_manifest_cache() -> None:
    """プロセス内キャッシュを破棄する (``config_history._invalidate`` から呼ぶ)。"""
    global _CACHED_MANIFEST
    _CACHED_MANIFEST = None


def load_release_manifest(*, db_path: Path | None = None) -> ReleaseManifest:
    """DB ``config_store`` から現行 ``release_manifest`` を読む (未設定・障害時は v1)。"""
    global _CACHED_MANIFEST
    if release_manifest_force_v1_enabled():
        return DEFAULT_V1_MANIFEST
    if db_path is None and _CACHED_MANIFEST is not None:
        return _CACHED_MANIFEST
    try:
        from src.storage import config_store

        raw = config_store.get_config(RELEASE_MANIFEST_CONFIG_KEY, db_path=db_path)
        if not raw or not isinstance(raw, dict):
            manifest = DEFAULT_V1_MANIFEST
        else:
            manifest = ReleaseManifest.model_validate(raw)
    except Exception as exc:  # noqa: BLE001 — fail-open で v1 既定に倒す (インフラ障害は再送出)
        from src.storage.db_backend import raise_if_infrastructure

        raise_if_infrastructure(exc, context="release_manifest")
        _log.warning("release_manifest_load_failed", error=type(exc).__name__)
        manifest = DEFAULT_V1_MANIFEST
    if db_path is None:
        _CACHED_MANIFEST = manifest
    return manifest


def active_release_manifest(*, db_path: Path | None = None) -> ReleaseManifest:
    """現在の実行文脈で有効な ``ReleaseManifest`` を返す。

    優先順位:
    1. ``RELEASE_MANIFEST_FORCE_V1=1`` → 常に ``DEFAULT_V1_MANIFEST``
    2. ``release_manifest_scope`` で固定された ContextVar スナップショット
    3. DB ``config_store`` の ``release_manifest`` (未設定時は ``DEFAULT_V1_MANIFEST``)
    """
    if release_manifest_force_v1_enabled():
        return DEFAULT_V1_MANIFEST
    pinned = _CURRENT_MANIFEST.get()
    if pinned is not None:
        return pinned
    return load_release_manifest(db_path=db_path)


@contextmanager
def release_manifest_scope(
    manifest: ReleaseManifest | None = None,
    *,
    db_path: Path | None = None,
) -> Iterator[ReleaseManifest]:
    """ジョブ実行中、マニフェストのスナップショットを ContextVar に固定する。"""
    resolved = (
        DEFAULT_V1_MANIFEST
        if release_manifest_force_v1_enabled()
        else (manifest if manifest is not None else load_release_manifest(db_path=db_path))
    )
    token = _CURRENT_MANIFEST.set(resolved)
    try:
        yield resolved
    finally:
        _CURRENT_MANIFEST.reset(token)


def resolve_policy_schema_version(manifest: ReleaseManifest | None = None) -> Literal[1, 2]:
    """有効なプロンプトスキーマ版 (1 または 2) を返す。"""
    m = manifest if manifest is not None else active_release_manifest()
    if release_manifest_force_v1_enabled():
        return 1
    return m.policy_schema_version


def resolve_release_flag(
    name: str,
    fallback: str,
    *,
    manifest: ReleaseManifest | None = None,
) -> str:
    """``release_manifest.flags`` を ``.env`` 既定より優先して解決する。"""
    if release_manifest_force_v1_enabled():
        return fallback
    m = manifest if manifest is not None else active_release_manifest()
    if name in m.flags:
        return str(m.flags[name])
    return fallback


def resolve_model_tier_override(
    tier_or_step_key: str,
    fallback: str | None = None,
    *,
    manifest: ReleaseManifest | None = None,
) -> str | None:
    """``release_manifest.model_tiers`` を DB ``model_tiers`` より優先して解決する。"""
    if release_manifest_force_v1_enabled():
        return fallback
    m = manifest if manifest is not None else active_release_manifest()
    if tier_or_step_key in m.model_tiers:
        return str(m.model_tiers[tier_or_step_key])
    return fallback


def resolve_ml_artifact_path(
    filename: str,
    *,
    legacy_path: Path,
    manifest: ReleaseManifest | None = None,
) -> Path:
    """ML モデル成果物のパスを ``config/models/releases/<id>/`` 優先で解決する。"""
    if release_manifest_force_v1_enabled():
        return legacy_path
    m = manifest if manifest is not None else active_release_manifest()
    if m.ml_model_dir:
        candidate = Path(m.ml_model_dir) / filename
        if candidate.exists():
            return candidate
    if m.release_id and m.release_id != "v1":
        candidate = RELEASES_ROOT / m.release_id / filename
        if candidate.exists():
            return candidate
    return legacy_path


def resolve_probe_thresholds_path(
    *,
    legacy_path: Path,
    manifest: ReleaseManifest | None = None,
) -> Path:
    """プローブ閾値ファイルパスをマニフェスト優先で解決する。"""
    if release_manifest_force_v1_enabled():
        return legacy_path
    m = manifest if manifest is not None else active_release_manifest()
    if m.probe_thresholds_path:
        candidate = Path(m.probe_thresholds_path)
        if candidate.exists():
            return candidate
    return resolve_ml_artifact_path("probe_thresholds.json", legacy_path=legacy_path, manifest=m)
