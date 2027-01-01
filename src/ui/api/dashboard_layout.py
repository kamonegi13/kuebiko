"""ダッシュボード レイアウト永続化 (v2: 明示座標グリッド)。

ユーザが配置した widget の座標 (x,y,w,h) と共有既定 config を保存する。
- GET  /api/v1/dashboard/layout : 現レイアウト (無ければ default)
- PUT  /api/v1/dashboard/layout : 保存 (READ_ONLY instance は app.py middleware が 403)

widget の中身 (registry) は frontend 側で定義。ここは「どの id を / どの座標に」だけを
保持する (server は widget 実装を知らない = 疎結合、将来 widget 追加が容易)。

保存先 (2026-07-14): **config_store (app_config_versions) が SSoT** — 「運用 config は DB +
版履歴」の原則に整合し、保存ごとに版が残り /api/v1/config-history/dashboard_layout で
履歴閲覧・revert できる。旧ファイル data/dashboard_layout.json は初回 seed 専用
(source_store の yaml seed と同じ規約。以後ファイルには書かない)。

v2 (2026-07-10): 旧 v1 (順序 + span + 実測 masonry) は編集 chrome を含んで高さを測る →
保存で chrome が消えて再計算 → ズレが連鎖する構造的欠陥があったため、12 カラム × 8px 行の
明示座標 (react-grid-layout) に移行。v1 値は GET で素通しし、frontend が座標へ移行して
次回 PUT で v2 化する (書込境界は v2 のみ受理)。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from src.export.public_safety_query import (
    is_public_safe_request,
    mark_public_safe_applied,
    public_purge_epoch,
)
from src.logging_config import get_logger
from src.storage.config_store import get_config, save_config, seed_config_if_absent
from src.ui.read_only_policy import request_auth_state

_log = get_logger(__name__)

dashboard_layout_api = APIRouter(prefix="/api/v1/dashboard", tags=["dashboard"])

# config_store のキー (版履歴の単位)。config_history._KNOWN_KEYS にも登録済み。
_LAYOUT_KEY = "dashboard_layout"
# tests が monkeypatch する DB パス (None = 既定 = DATABASE_URL / dev SQLite)。
_DB_PATH: Path | None = None

# 初回 seed 専用の旧ファイル (CWD 非依存の絶対パス。security-review L3 準拠)。
# src/ui/api/dashboard_layout.py → parents[3] = リポジトリルート。
_LAYOUT_PATH = Path(__file__).resolve().parents[3] / "data" / "dashboard_layout.json"

# グリッド定数 (frontend の react-grid-layout 設定と一致させる)。
# 12 カラム × 8px 行、margin 12px → 1 行増加あたり実効 20px。
GRID_COLS = 12

# default layout (v2 明示座標)。file が無いときに返す。h の目安: 20 行 ≈ 390px。
# 既定レイアウト = 二眼(戦術×戦略)概観。上から KPI → システム → 統合 narrative →
# 脅威の構成と変化 / 今動いているアクター / 重要脆弱性 / PIR → ニュース脈。
# y は隙間なく連続させる (vertical compaction が no-op になる値)。
_DEFAULT_WIDGETS: list[dict[str, object]] = [
    {"id": "kpi_row", "x": 0, "y": 0, "w": 12, "h": 7},
    {"id": "status_strip", "x": 0, "y": 7, "w": 12, "h": 5},
    # Step A1 (1D): 朝トリアージを既定配置へ追加 (既存保存済レイアウトはツールボックスから追加)
    {"id": "morning_triage", "x": 0, "y": 12, "w": 12, "h": 14},
    {"id": "standing_assessment", "x": 0, "y": 26, "w": 12, "h": 13},
    {"id": "situation", "x": 0, "y": 39, "w": 6, "h": 20},
    {"id": "geo_ranking", "x": 6, "y": 39, "w": 6, "h": 20},
    {"id": "geo_trend", "x": 0, "y": 59, "w": 12, "h": 11},
    {"id": "threat_picture", "x": 0, "y": 70, "w": 6, "h": 22},
    {"id": "jp_ci_threat", "x": 6, "y": 70, "w": 6, "h": 22, "config": {"days": 90}},
    {"id": "notable_actors", "x": 0, "y": 92, "w": 6, "h": 18},
    {"id": "vulnerabilities_kev", "x": 6, "y": 92, "w": 6, "h": 18},
    {"id": "pir_coverage", "x": 0, "y": 110, "w": 6, "h": 16},
    {"id": "holdings", "x": 6, "y": 110, "w": 6, "h": 16},
    # 事象ニュース (2026-08-24): 同一事象の複数報道を束ねた読み物。既定配置に入れる
    # (**保存済みレイアウトには影響しない** — 既存利用者はツールボックスから追加)。
    {
        "id": "eventnews",
        "x": 0,
        "y": 126,
        "w": 6,
        "h": 16,
        "config": {"importance": "high,medium", "per": 6},
    },
    {"id": "latest_headlines", "x": 0, "y": 142, "w": 12, "h": 24, "config": {"axis": "pmesii"}},
    # /app/health ページ廃止 (P4) に伴い死活監視を既定配置 (保存済みレイアウトには
    # 影響しない — 既存利用者はツールボックスから追加)。
    {"id": "health", "x": 0, "y": 166, "w": 6, "h": 14},
]


class WidgetPlacement(BaseModel):
    """v2: 12 カラム × 8px 行グリッドの明示座標。編集/表示が同一座標 = 保存でズレない。"""

    # legacy キー (span 等) の混入を書込境界で拒否 (v1/v2 の判別を決定的に保つ)。
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64)
    # 一意インスタンス ID (同一 widget の設定違い複数配置用)。空なら frontend が採番。
    uid: str = Field(default="", max_length=64)
    x: int = Field(default=0, ge=0, le=GRID_COLS - 1)
    y: int = Field(default=0, ge=0, le=100_000)
    w: int = Field(default=6, ge=1, le=GRID_COLS)
    # 高さ (行数)。1 行 ≈ 20px、300 行 ≈ 6000px を上限とする。
    h: int = Field(default=15, ge=3, le=300)
    # per-widget 設定 (軸/件数/期間 等)。server は中身を解釈せず保持するだけ
    # (frontend widget が定義 = 疎結合、configurable widget の汎用基盤)。
    config: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _within_grid(self) -> WidgetPlacement:
        if self.x + self.w > GRID_COLS:
            msg = f"widget exceeds grid: x={self.x} + w={self.w} > {GRID_COLS}"
            raise ValueError(msg)
        return self


class DashboardLayout(BaseModel):
    widgets: list[WidgetPlacement] = Field(default_factory=list)


def _default_layout() -> dict[str, Any]:
    return DashboardLayout.model_validate({"widgets": _DEFAULT_WIDGETS}).model_dump()


def _is_legacy_layout(raw: dict[str, Any]) -> bool:
    """v1 (順序+span) 形式か。v2 は span を書かない (extra=forbid) ため決定的に判別できる。"""
    widgets = raw.get("widgets")
    return isinstance(widgets, list) and any(isinstance(w, dict) and "span" in w for w in widgets)


def _seed_from_file() -> dict[str, Any] | None:
    """旧ファイルが在れば config_store へ一度だけ取り込む (yaml seed と同じ規約)。"""
    if not _LAYOUT_PATH.exists():
        return None
    try:
        raw = json.loads(_LAYOUT_PATH.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        _log.warning("dashboard_layout_seed_failed", error=str(e))
        return None
    if not isinstance(raw, dict):
        return None
    seed_config_if_absent(
        _LAYOUT_KEY, raw, note="seed (data/dashboard_layout.json import)", db_path=_DB_PATH
    )
    return raw


def _load_layout() -> dict[str, Any]:
    """保存済みレイアウトを返す。legacy v1 は素通し (frontend が座標へ移行し次回 PUT で v2 化)。"""
    raw = get_config(_LAYOUT_KEY, db_path=_DB_PATH)
    if raw is None:
        raw = _seed_from_file()
    if raw is None or not isinstance(raw, dict):
        return _default_layout()
    if _is_legacy_layout(raw):
        return raw
    try:
        return DashboardLayout.model_validate(raw).model_dump()
    except ValidationError as e:
        _log.warning("dashboard_layout_invalid", error=str(e))
        return _default_layout()


def _save_layout(layout: DashboardLayout) -> None:
    version = save_config(
        _LAYOUT_KEY,
        layout.model_dump(),
        note=f"ウィジェット {len(layout.widgets)} 件を保存",
        db_path=_DB_PATH,
    )
    _log.info("dashboard_layout_saved_version", version=version)


@dashboard_layout_api.get("/layout")
def get_layout() -> dict[str, Any]:
    return _load_layout()


@dashboard_layout_api.put("/layout", response_model=DashboardLayout)
def put_layout(layout: DashboardLayout) -> DashboardLayout:
    _save_layout(layout)
    _log.info("dashboard_layout_saved", widget_count=len(layout.widgets))
    return layout


# ── 概観 (overview) 集計: 変化 + 内訳 ──


@dashboard_layout_api.get("/overview")
def get_overview(days: int = 7) -> dict[str, Any]:
    """二眼概観の集計 (セクター/地域/敵対国籍の前期比 + KEV脆弱 + notable + 信頼度構成)。

    返す count は「報道/観測 件数」(攻撃件数ではない)。read-only・counts のみ (secret 非露出)。
    計算時刻は応答の ``as_of``。stale-while-revalidate (overview_cache)。
    """
    from src.ui.services.overview_cache import overview_cache

    return overview_cache.get(max(1, min(90, days)))


_MORNING_TRIAGE_TTL_SECONDS = 120.0
# キー: (db_key, public_safe, auth_tier, hours, purge_epoch) -> (monotonic_ts, payload)
_morning_triage_cache: dict[tuple[str, bool, str, int, int], tuple[float, dict[str, Any]]] = {}


def clear_morning_triage_cache() -> None:
    """テスト・緊急パージ用: morning-triage キャッシュを破棄する。"""
    _morning_triage_cache.clear()


def _morning_triage_cache_key(
    request: Request | None, *, hours: int, public_safe: bool, purge_epoch: int = 0
) -> tuple[str, bool, str, int, int]:
    db_key = str(_DB_PATH) if _DB_PATH is not None else "default"
    if request is None:
        auth_tier = "local"
    else:
        authed, auth_avail = request_auth_state(request)
        if authed:
            auth_tier = "tier1"
        elif auth_avail:
            auth_tier = "tier0"
        else:
            auth_tier = "local"
    return (db_key, public_safe, auth_tier, hours, purge_epoch)


@dashboard_layout_api.get("/morning-triage")
def get_morning_triage(
    request: Request,
    response: Response = None,  # type: ignore[assignment]
    hours: int = 24,
    public_safe: bool = False,
) -> dict[str, Any]:
    """Phase 1-14b Morning Triage View (レーン A1〜A4・PIR・10 戦域注目)。"""
    from src.storage.run_history import RunHistoryRepository
    from src.ui.services.morning_triage import build_morning_triage

    clamped = max(1, min(168, hours))
    ps = is_public_safe_request(request, explicit_param=public_safe)
    # テスト用 _DB_PATH 指定時はキャッシュを使わず毎回 DB 実測を返す
    if _DB_PATH is not None:
        res = build_morning_triage(RunHistoryRepository(_DB_PATH), hours=clamped, public_safe=ps)
        if ps:
            mark_public_safe_applied(response)
        return res

    epoch = public_purge_epoch()
    key = _morning_triage_cache_key(request, hours=clamped, public_safe=ps, purge_epoch=epoch)
    now_m = time.monotonic()
    hit = _morning_triage_cache.get(key)
    if hit is not None and (now_m - hit[0]) < _MORNING_TRIAGE_TTL_SECONDS:
        if ps:
            mark_public_safe_applied(response)
        return hit[1]
    result = build_morning_triage(RunHistoryRepository(), hours=clamped, public_safe=ps)
    _morning_triage_cache[key] = (now_m, result)
    if ps:
        mark_public_safe_applied(response)
    return result
