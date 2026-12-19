"""注目すべき脆弱性の専用ページ用の集計 (判定は ``vuln_notability_query`` が SSoT)。

ダッシュボードのウィジェットは上位 12 件までだが、専用ページは全件 (階層順) と件数の要約を返す。
読み取り専用・本文なし (記事の題・URL・id のみ)。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

TIERS: tuple[str, ...] = ("T0", "T1", "T2", "T3")
_NEW_REASON = "新規"
_JP_AFFECTED = frozenset({"targeted", "affected"})


def summarize(cards: list[dict[str, Any]]) -> dict[str, Any]:
    """階層ごと・日本関連・新規の件数 (カードの欄だけから数える)。"""
    by_tier = {t: sum(1 for c in cards if c["tier"] == t) for t in TIERS}
    return {
        "total": len(cards),
        "by_tier": by_tier,
        "japan": sum(1 for c in cards if c["jp"] in _JP_AFFECTED),
        "new": sum(1 for c in cards if _NEW_REASON in c["reasons"]),
    }


def build_notable_vulnerabilities(*, db_path: Path | None = None) -> dict[str, Any]:
    from src.ui.services.overview import DEFAULT_DB_PATH, _connect
    from src.ui.services.vuln_actor_links import attach_actor_links
    from src.ui.services.vuln_notability_query import notable_cards_at

    now = datetime.now(UTC)
    con = _connect(db_path or DEFAULT_DB_PATH)
    try:
        cards = attach_actor_links(con, notable_cards_at(con, [now], limit=None)[0])
    finally:
        con.close()
    return {"as_of": now.isoformat(), "summary": summarize(cards), "cards": cards}
