# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""日本の組織の被害の重要度の下限 (``JP_VICTIM_IMPORTANCE_FLOOR``、2026-11-28)。

docs/replay_prereg/jp_victim_importance_floor.md。被害国 JP ∧ category ∈ {breach, incident} ∧
article_type = breaking ∧ importance = low ∧ 見出しに攻撃の語 (攻撃でない事故の語なし) なら medium にする
(high にはしない)。
s26r が自社公表の小さな情報漏えいを low にする型 (段 2 で 4 件) の受け皿。

- ``0``: 何もしない / ``shadow``: 当たる件数をログに出すだけ / ``1`` (コードの既定、2026-12-29 確定): medium にする
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from src.tools import env
from src.tools.discord_publisher import Importance

MODE_ENV = "JP_VICTIM_IMPORTANCE_FLOOR"
FLOOR_CATEGORIES = frozenset({"breach", "incident"})
FLOOR_ARTICLE_TYPES = frozenset({"breaking"})
# v2 (11-28、1 回目の判定の後): 外部からの攻撃の語が見出しにあり、攻撃でない事故 (紛失・誤送信・設定不備・
# 内部不正・個人の犯罪の逮捕) の語が無いときだけ。1 回目で Opus が low とした記事は全てこの事故の型だった
ATTACK_TITLE = re.compile(
    r"不正アクセス|ランサム|サイバー攻撃|マルウェア|侵害|ハッキング|DDoS|脆弱性を(?:狙|悪用)|リークサイト|被害者と主張"
)
NON_ATTACK_TITLE = re.compile(r"逮捕|書類送検|職員が|紛失|誤送信|誤送付|設定不備|所在不明|閲覧可能")


@dataclass(frozen=True)
class FloorResult:
    importance: Importance
    would_floor: bool
    applied: bool


def mode() -> str:
    v = env.flag(MODE_ENV, "1").strip().lower()
    return v if v in ("shadow", "1") else "0"


def floor_jp_victim_importance(
    importance: Importance,
    *,
    victim_country_iso: str | None,
    category: str | None,
    article_type: str | None,
    title: str = "",
    mode_override: str | None = None,
) -> FloorResult:
    """条件に当たる low を medium にする (旗が 1 のときだけ)。"""
    m = mode() if mode_override is None else mode_override
    hit = (
        m != "0"
        and importance == "low"
        and (victim_country_iso or "").upper() == "JP"
        and (category or "").strip().lower() in FLOOR_CATEGORIES
        and (article_type or "").strip().lower() in FLOOR_ARTICLE_TYPES
        and bool(ATTACK_TITLE.search(title))
        and not NON_ATTACK_TITLE.search(title)
    )
    if not hit:
        return FloorResult(importance, False, False)
    applied = m == "1"
    return FloorResult("medium" if applied else importance, True, applied)


__all__ = ["MODE_ENV", "FloorResult", "floor_jp_victim_importance", "mode"]
