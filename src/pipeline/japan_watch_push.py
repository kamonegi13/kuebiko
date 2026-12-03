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

まとめ記事・日報・ニュースレター (複数の独立した事案の束) は、確認済みの被害の語を含んでも push
しない (12-03。週次のまとめが 1 件 push された)。判定は既存の信号の再利用だけ:
``roundup_detector.is_roundup`` (見出しの定期刊行の語 / LLM の recap + 単一事案の手がかり無し +
breach・policy でない) ・``is_roundup_article`` (category=recap) ・
``digest_form.is_newsletter_article``。
article_kinds の kind は毎時の段で付くため配信の時点では無い。除外は push を減らす向きだけで、
旗 shadow / 1 の両方で効き、ログ ``japan_watch_push_bundle_excluded`` (記事 id・理由) を出す。

軸が無い記事 (inline の軸を取らなかった・失敗した) は決して push しない。値は文字列で比べる —
inline の軸は ``model_dump()`` の値がそのまま入る (真偽値の欄は Python の True。d5120bfa の
不具合と同じ型の取り違えを避けるため、比較の前に文字列へ正規化する)。
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from src.cti.roundup_detector import is_roundup, is_roundup_article
from src.eventnews.digest_form import is_newsletter_article
from src.logging_config import get_logger

_log = get_logger(__name__)

JAPAN_WATCH_PUSH_CONFIRMED_ENV = "JAPAN_WATCH_PUSH_CONFIRMED"
JAPAN_WATCH_CHANNEL = "japan_watch"
SHADOW_EVENT = "japan_watch_push_shadow"
BUNDLE_EXCLUDED_EVENT = "japan_watch_push_bundle_excluded"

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


def bundle_reason(*, title: str, category: str, metadata: Mapping[str, object]) -> str:
    """まとめ・日報・ニュースレターなら理由 (newsletter / roundup)、そうでなければ空文字。"""
    original_title = str(metadata.get("original_title") or "")
    body = str(metadata.get("_article_body") or "")
    if is_newsletter_article(title, original_title, "", body):
        return "newsletter"
    article_type = str(metadata.get("article_type") or "")
    if is_roundup_article(title, category=category) or is_roundup(
        title, llm_article_type=article_type, category=category
    ):
        return "roundup"
    return ""


def is_push_candidate(*, metadata: Mapping[str, object], title: str, category: str) -> bool:
    """確認済みの被害で、かつまとめ・日報でない (ログを出さない純粋な判定)。"""
    return bool(confirmed_damage_impact(metadata.get("_severity_axes"))) and not bundle_reason(
        title=title, category=category, metadata=metadata
    )


def should_push(
    *,
    channel: str,
    channel_pushes: bool,
    metadata: Mapping[str, object],
    article_id: str,
    title: str = "",
    category: str = "",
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
    reason = bundle_reason(title=title, category=category, metadata=metadata)
    if reason:
        _log.info(BUNDLE_EXCLUDED_EVENT, article_id=article_id, reason=reason, impact=impact)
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
    "BUNDLE_EXCLUDED_EVENT",
    "SHADOW_EVENT",
    "bundle_reason",
    "confirmed_damage_impact",
    "is_push_candidate",
    "mode",
    "should_push",
]
