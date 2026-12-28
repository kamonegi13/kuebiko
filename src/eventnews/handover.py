"""事象ニュース行の受け渡し構造 (IN-07 手順2-3)。

モデルが毎回出力している行ごとの ``date`` / ``date_role`` / ``subject`` / ``anchor`` を
捨てずに ``event_item_versions.rows_json`` へ残す。
``anchor`` は ``status`` の決定論判定にのみ使い、保存時には必ず除外する (DA-06 と同方針)。
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from src.cti.source_basis import classify_source_tier
from src.eventnews.models import FactItem, MemberArticle
from src.eventnews.v8_rows import EventNewsDraftV8, EventNewsDraftV9Slim

EventStatus = Literal["confirmed", "attempted", "claimed", "suspected", "unstated"]

#: IN-07: anchor と文の両方に順に当て、最初に当たった値を採用する。
#: 「調査した」は当局/被害組織の調査と区別できないため入れない。
_STATUS_RULES: tuple[tuple[EventStatus, re.Pattern[str]], ...] = (
    (
        "claimed",
        re.compile(r"主張|犯行声明|claim(?:s|ed)?\b|alleg", re.IGNORECASE),
    ),
    (
        "suspected",
        re.compile(
            r"可能性|疑い|おそれ|恐れ|とみられ|may have|suspected|possibl",
            re.IGNORECASE,
        ),
    ),
    (
        "attempted",
        re.compile(
            r"試み|試行|偵察|標的に|attempt|prob(?:e|ed|ing)\b|scann|targeted",
            re.IGNORECASE,
        ),
    ),
    (
        "confirmed",
        re.compile(r"確認|公表|認め|confirm|disclos|acknowledg", re.IGNORECASE),
    ),
)

_CAPTURED_ROWS: ContextVar[list[tuple[HandoverFact, ...]] | None] = ContextVar(
    "eventnews_handover_rows", default=None
)


class HandoverFact(BaseModel):
    """下流 step・詳細 API へ渡す事実行の構造化表現 (anchor は保存しない)。"""

    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str
    article_id: str
    source_tier: str
    subject: str
    date: str
    date_role: str
    status: EventStatus
    anchor: str


def event_status(anchor: str, text: str) -> EventStatus:
    """anchor と文の両方から行為の確度・段階を決定論で分類する (IN-07)。"""
    combined = f"{anchor}\n{text}"
    for label, pattern in _STATUS_RULES:
        if pattern.search(combined):
            return label
    return "unstated"


def _member_info(selected: Sequence[MemberArticle], source_index: int) -> tuple[str, str]:
    if 1 <= source_index <= len(selected):
        m = selected[source_index - 1]
        tier = classify_source_tier(m.feed_title, m.feed_url, account_class=m.account_class)
        return m.article_id, tier
    return "", ""


def handover_facts(
    draft: EventNewsDraftV9Slim | EventNewsDraftV8,
    selected: Sequence[MemberArticle],
) -> tuple[HandoverFact, ...]:
    """v8 / v9-slim 草稿の facts から ``HandoverFact`` 列を組み立てる。"""
    out: list[HandoverFact] = []
    for row in draft.facts:
        aid, tier = _member_info(selected, row.source_index)
        out.append(
            HandoverFact(
                text=row.text,
                article_id=aid,
                source_tier=tier,
                subject=row.subject,
                date=row.date,
                date_role=row.date_role,
                status=event_status(row.anchor, row.text),
                anchor=row.anchor,
            )
        )
    return tuple(out)


def serialize_handover_rows(rows: Sequence[HandoverFact]) -> str:
    """``anchor`` を除いた JSON 配列へ直列化する (IN-07 手順3)。"""
    return json.dumps([r.model_dump(exclude={"anchor"}) for r in rows], ensure_ascii=False)


def parse_handover_rows(raw: str | None) -> list[dict[str, Any]]:
    """``event_item_versions.rows_json`` を読み出す (旧版 NULL や破損時は空配列)。"""
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [row for row in parsed if isinstance(row, dict)]


@contextmanager
def capture_handover_rows() -> Iterator[list[tuple[HandoverFact, ...]]]:
    """生成中に得られた ``HandoverFact`` 列を捕捉する (最後の生成分が末尾に入る)。"""
    buf: list[tuple[HandoverFact, ...]] = []
    token = _CAPTURED_ROWS.set(buf)
    try:
        yield buf
    finally:
        _CAPTURED_ROWS.reset(token)


def record_captured_rows(rows: tuple[HandoverFact, ...]) -> None:
    buf = _CAPTURED_ROWS.get()
    if buf is not None:
        buf.append(rows)


def align_rows_to_facts(
    captured: Sequence[HandoverFact],
    facts: Sequence[FactItem],
    selected: Sequence[MemberArticle],
) -> tuple[HandoverFact, ...]:
    """最終的な ``facts`` (識別子解決・行落とし後) に合わせて ``HandoverFact`` を整列する。"""
    by_pair: dict[tuple[str, str], list[HandoverFact]] = {}
    by_article: dict[str, list[HandoverFact]] = {}
    for row in captured:
        by_pair.setdefault((row.article_id, row.date), []).append(row)
        by_article.setdefault(row.article_id, []).append(row)

    used_ids: set[int] = set()
    aligned: list[HandoverFact] = []
    for fact in facts:
        aid, tier = _member_info(selected, fact.source_index)
        date_val = str(getattr(fact, "date", "") or "")
        date_role = str(getattr(fact, "date_role", "") or "")
        matched: HandoverFact | None = None
        for cand in [*by_pair.get((aid, date_val), ()), *by_article.get(aid, ())]:
            if id(cand) not in used_ids:
                matched = cand
                used_ids.add(id(cand))
                break
        if matched is not None:
            aligned.append(
                matched.model_copy(
                    update={
                        "text": fact.text,
                        "date": date_val or matched.date,
                        "date_role": date_role or matched.date_role,
                    }
                )
            )
        else:
            aligned.append(
                HandoverFact(
                    text=fact.text,
                    article_id=aid,
                    source_tier=tier,
                    subject="",
                    date=date_val,
                    date_role=date_role,
                    status=event_status("", fact.text),
                    anchor="",
                )
            )
    return tuple(aligned)
