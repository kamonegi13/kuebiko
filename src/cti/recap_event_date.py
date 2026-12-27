"""recap (独立した複数の事案の束) の発生日の関門 (docs/article_time_contract.md T6、11-16)。

recap には主題の出来事が無い (主題アクター・群化・publication_event は既に同じ扱い)。judgment が
event_date を付けても保存しない。``RECAP_EVENT_DATE_NULL=0|shadow|1`` (コードの既定 0)。
shadow はログ ``recap_event_date_null`` (記事 id・元の basis。本文なし) だけで値は不変。
"""

from __future__ import annotations

import structlog

from src.tools import env

_log = structlog.get_logger(__name__)

ENV = "RECAP_EVENT_DATE_NULL"
RECAP_TYPE = "recap"


def recap_gate_mode() -> str:
    raw = env.flag(ENV, "0").strip().lower()
    return raw if raw in ("shadow", "1") else "0"


def apply_recap_event_date_gate(
    article_type: str | None,
    event_date: str | None,
    event_date_basis: str | None,
    *,
    article_id: str = "",
) -> tuple[str | None, str | None]:
    """(event_date, basis) を返す。recap で 1 なら (None, None)。precision は日付から導かれる。"""
    if article_type != RECAP_TYPE or not (event_date or event_date_basis):
        return event_date, event_date_basis
    mode = recap_gate_mode()
    if mode == "0":
        return event_date, event_date_basis
    _log.info(
        "recap_event_date_null",
        mode=mode,
        article_id=article_id,
        basis=event_date_basis,
        has_event_date=bool(event_date),
    )
    if mode == "1":
        return None, None
    return event_date, event_date_basis


def drop_compromise_with_event(article_type: str | None, compromise_date: str | None) -> str | None:
    """recap で発生日を null にする (旗 1) なら侵害開始日も null にする。

    発生日の無い侵害開始日を残さない。
    """
    if article_type == RECAP_TYPE and recap_gate_mode() == "1":
        return None
    return compromise_date
