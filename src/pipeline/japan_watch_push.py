"""japan_watch (保存のみ) のうち、日本の組織の確認済みの被害だけを Discord に出す (2026-11-29)。

利用者判断 (11-29): ``japan_watch`` の channel は保存のみ (push=False) のまま変えない。
配信の時点の深刻度の軸 (inline、``msg.metadata["_severity_axes"]``) で
``confirmation == confirmed`` かつ ``impact`` が実際の被害 (data_exposure / disruption /
unauthorized_access / destructive) の記事だけを push する (約 19 件/日のうち約 10 件)。

旗 ``JAPAN_WATCH_PUSH_CONFIRMED`` (コードの既定 0):

- ``0``: 何もしない (従来と同一。ログも出さない)
- ``shadow``: push はしない。push するはずの記事をログ ``japan_watch_push_shadow``
  (記事 id・impact のみ) に出す
- ``1``: その記事を japan_watch の webhook へ push する

軸が無い記事 (inline の軸を取らなかった・失敗した) は決して push しない。値は文字列で比べる —
inline の軸は ``model_dump()`` の値がそのまま入る (真偽値の欄は Python の True。d5120bfa の
不具合と同じ型の取り違えを避けるため、比較の前に文字列へ正規化する)。
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from src.logging_config import get_logger

_log = get_logger(__name__)

JAPAN_WATCH_PUSH_CONFIRMED_ENV = "JAPAN_WATCH_PUSH_CONFIRMED"
JAPAN_WATCH_CHANNEL = "japan_watch"
SHADOW_EVENT = "japan_watch_push_shadow"

#: 実際の被害を表す impact (``importance_v2._HARMED`` と同じ集合。attempted / none は含めない)
CONFIRMED_DAMAGE_IMPACTS: frozenset[str] = frozenset(
    {"data_exposure", "disruption", "unauthorized_access", "destructive"}
)
_CONFIRMED = "confirmed"


def mode() -> str:
    """``0`` / ``shadow`` / ``1`` (不明な値は 0)。"""
    raw = os.environ.get(JAPAN_WATCH_PUSH_CONFIRMED_ENV, "0").strip().lower()
    if raw in ("1", "on", "true"):
        return "1"
    return "shadow" if raw == "shadow" else "0"


def _text(value: object) -> str:
    if value is None:
        return ""
    return str(getattr(value, "value", value)).strip().lower()


def confirmed_damage_impact(axes: object) -> str:
    """軸が確認済みの被害を示すなら impact を、そうでなければ空文字を返す (純粋関数)。"""
    if not isinstance(axes, Mapping) or not axes:
        return ""
    if _text(axes.get("confirmation")) != _CONFIRMED:
        return ""
    impact = _text(axes.get("impact"))
    return impact if impact in CONFIRMED_DAMAGE_IMPACTS else ""


def should_push(
    *,
    channel: str,
    channel_pushes: bool,
    metadata: Mapping[str, object],
    article_id: str,
) -> bool:
    """保存のみの japan_watch を例外として push するか。旗 0 なら何もせず False。

    shadow はログだけ出して False。例外は握って False (配信を増やす側に倒さない)。
    """
    current = mode()
    if current == "0" or channel != JAPAN_WATCH_CHANNEL or channel_pushes:
        return False
    try:
        impact = confirmed_damage_impact(metadata.get("_severity_axes"))
    except Exception as e:  # noqa: BLE001 — 判定の失敗は保存のみ (従来) に倒す
        _log.warning("japan_watch_push_failed", error_type=type(e).__name__)
        return False
    if not impact:
        return False
    if current == "shadow":
        _log.info(SHADOW_EVENT, article_id=article_id, impact=impact)
        return False
    _log.info("japan_watch_push_confirmed", article_id=article_id, impact=impact)
    return True


__all__ = [
    "CONFIRMED_DAMAGE_IMPACTS",
    "JAPAN_WATCH_CHANNEL",
    "JAPAN_WATCH_PUSH_CONFIRMED_ENV",
    "SHADOW_EVENT",
    "confirmed_damage_impact",
    "mode",
    "should_push",
]
