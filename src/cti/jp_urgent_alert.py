"""日本の緊急の alert (``ALERT_JP_URGENT``、D1、2026-12-11 利用者判断)。

日本の組織に**確認された被害**のうち、**緊急**のものを alert (即応) に送る。今の alert は
「S3 ∧ 関連性」か「日本の防衛が標的」だけで、日本の単一組織の確認済みの被害は S2 → japan_watch
に落ちていた (docs/alert_miss_analysis.md)。事前登録 docs/replay_prereg/alert_japan_urgent_d1.md の
新しい標本 (12-07 抽出、Opus 盲検 180 件) で、回収 0.256 → 0.576・適合 0.975 → 0.949・
追加の集合の適合 0.92。量の線 (8 件/日) だけ届かず (13.6 件/日) — 利用者判断 (12-11):
「alert にすべきなら alert で通知するのが正しい」= 量より回収を取る。

J の条件 (すべて):

1. ``jp ∈ {targeted, affected}`` (``importance_v2`` の jp)
2. 軸の ``confirmation == confirmed``
3. 軸の ``impact`` が実際の被害 (``importance_v2.HARMED_IMPACTS``)
4. 記事の型が recap / tutorial / opinion / press でない (V2.alert と同じ)、法執行の発表でない

緊急 (どれか): 停止 (``impact ∈ {disruption, destructive}``) / 件数 (本文の被害件数 ≥ 1 万) /
規模 (軸の ``victim_size == large`` で「1 万件未満」と書かれていない)。

件数は ``importance_v2.stated_victim_count`` (要約 + 本文。本番の ``VICTIM_COUNT_SCOPED`` に従う。
測定は 0 で行った — 1 は委託先全体・会員数を数えないので件数の足は狭くなる向き)。

旗 ``ALERT_JP_URGENT`` (コードの既定 0):

- ``0``: routing の property ``jp_urgent_basis`` は常に空 (規則 V2.alert_jp_urgent は一致しない)
- ``shadow``: property は空のまま。該当をログ ``jp_urgent_alert_shadow`` に出す
- ``1``: property に足の名前を入れる。**本番のルールセットは DB (key=routing_rules)** なので、
  ``scripts/apply_m3b_routing_rules.py --apply`` で V2.alert_jp_urgent を DB に足すこと
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from src.cti.importance_v2 import HARMED_IMPACTS, stated_victim_count
from src.cti.law_enforcement_gate import has_law_enforcement_keyword

FLAG_ENV = "ALERT_JP_URGENT"
SHADOW_EVENT = "jp_urgent_alert_shadow"

BASIS_DISRUPTION = "jp_urgent_disruption"
BASIS_COUNT = "jp_urgent_count"
BASIS_SIZE = "jp_urgent_size"
BASES: tuple[str, ...] = (BASIS_DISRUPTION, BASIS_COUNT, BASIS_SIZE)

JP_URGENT_COUNT_MIN = 10_000
_JP_RELATED = frozenset({"targeted", "affected"})
_EXCLUDED_TYPES = frozenset({"recap", "tutorial", "opinion", "press"})
_STOP_IMPACTS = frozenset({"disruption", "destructive"})


def mode() -> str:
    """``0`` / ``shadow`` / ``1`` (不明な値は 0)。"""
    raw = os.environ.get(FLAG_ENV, "0").strip().lower()
    if raw in ("1", "on", "true"):
        return "1"
    return "shadow" if raw == "shadow" else "0"


def _text(value: object) -> str:
    if value is None:
        return ""
    return str(getattr(value, "value", value)).strip().lower()


def _base_ok(
    jp: str, axes: Mapping[str, object], article_type: str, title: str, summary: str
) -> bool:
    return (
        _text(jp) in _JP_RELATED
        and _text(axes.get("confirmation")) == "confirmed"
        and _text(axes.get("impact")) in HARMED_IMPACTS
        and _text(article_type) not in _EXCLUDED_TYPES
        and not has_law_enforcement_keyword(title, summary)
    )


def jp_urgent_basis(
    *,
    jp: str,
    axes: Mapping[str, object] | None,
    article_type: str,
    title: str,
    summary: str,
    body_text: str,
) -> str:
    """緊急の足 (``BASES`` のどれか) を返す。当たらなければ空 (純粋関数)。"""
    axes_map: Mapping[str, object] = axes if isinstance(axes, Mapping) else {}
    if not axes_map or not _base_ok(jp, axes_map, article_type, title, summary):
        return ""
    if _text(axes_map.get("impact")) in _STOP_IMPACTS:
        return BASIS_DISRUPTION
    count = stated_victim_count(f"{summary}\n{body_text}")
    if count >= JP_URGENT_COUNT_MIN:
        return BASIS_COUNT
    if _text(axes_map.get("victim_size")) == "large" and not 0 < count < JP_URGENT_COUNT_MIN:
        return BASIS_SIZE
    return ""


__all__ = [
    "BASES",
    "BASIS_COUNT",
    "BASIS_DISRUPTION",
    "BASIS_SIZE",
    "FLAG_ENV",
    "JP_URGENT_COUNT_MIN",
    "SHADOW_EVENT",
    "jp_urgent_basis",
    "mode",
]
