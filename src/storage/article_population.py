"""記事の母集団を定義する共有 SQL ヘルパ (M9)。

「どの記事を数えるか」(時刻の錨・重複の除外・分析専用の除外・1 記事 1 行化) を
各画面や集計サービスが独自に書かないようにするための SSoT。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from src.storage import event_time

Anchor = Literal["event", "ingest"]

_ALIAS_RE = re.compile(r"^([a-z]+\.)?$")
_STATUS_RE = re.compile(r"^[a-z_]+$")


@dataclass(frozen=True)
class Population:
    """記事の母集団を表す WHERE 断片・バインド引数・時刻式。"""

    where: str
    params: tuple[str, ...]
    time_expr: str


def population(
    *,
    alias: str = "",
    since: datetime | None = None,
    until: datetime | None = None,
    anchor: Anchor = "event",
    exclude_duplicates: bool = True,
    exclude_analysis_only: bool = True,
    one_row_per_article: bool = True,
    status: str = "posted",
) -> Population:
    """``articles`` 表から条件に合う母集団を切る WHERE 断片と引数を返す。

    Args:
        alias: ``"a."`` のように末尾ドット込みの表別名。無指定は ``""``。
        since: 窓の開始 (以上)。
        until: 窓の終了 (未満)。
        anchor: ``"event"`` (事象時刻: ``event_time.event_ts_dt_sql``) または
            ``"ingest"`` (取込時刻: ``datetime(created_at)``)。
        exclude_duplicates: ``duplicate_of IS NULL`` を付けるか。
        exclude_analysis_only: ``analysis_only IS NULL`` を付けるか。
        one_row_per_article: 同一 ``article_id`` を最小 ``id`` の 1 行に畳むか。
            内側の副問い合わせにも同じ status・除外条件を入れる。
        status: ``articles.status`` の一致値 (既定 ``"posted"``)。
    """
    if not _ALIAS_RE.fullmatch(alias):
        msg = f"Invalid SQL table alias: {alias!r}"
        raise ValueError(msg)
    if not _STATUS_RE.fullmatch(status):
        msg = f"Invalid article status: {status!r}"
        raise ValueError(msg)
    if anchor == "event":
        time_expr = event_time.event_ts_dt_sql(alias)
    elif anchor == "ingest":
        time_expr = f"datetime({alias}created_at)"
    else:
        msg = f"Invalid anchor: {anchor!r}"
        raise ValueError(msg)

    inner_clauses: list[str] = [f"status = '{status}'"]
    outer_clauses: list[str] = [f"{alias}status = '{status}'"]
    if exclude_duplicates:
        inner_clauses.append("duplicate_of IS NULL")
        outer_clauses.append(f"{alias}duplicate_of IS NULL")
    if exclude_analysis_only:
        inner_clauses.append("analysis_only IS NULL")
        outer_clauses.append(f"{alias}analysis_only IS NULL")

    params: list[str] = []
    if since is not None:
        outer_clauses.append(f"{time_expr} >= datetime(?)")
        params.append(since.isoformat())
    if until is not None:
        outer_clauses.append(f"{time_expr} < datetime(?)")
        params.append(until.isoformat())

    if one_row_per_article:
        inner_where = " AND ".join(inner_clauses)
        outer_clauses.append(
            f"{alias}id IN (SELECT MIN(id) FROM articles WHERE {inner_where} GROUP BY article_id)"
        )

    return Population(
        where=" AND ".join(outer_clauses),
        params=tuple(params),
        time_expr=time_expr,
    )


def representative_row_sql() -> str:
    """同一 ``article_id`` の複数行から代表 1 行の ``(id, article_id)`` を選ぶ副問い合わせ (DA-22)。

    優先順:
      1. ``status = 'posted'`` を優先
      2. 重要度 (``high`` > ``medium`` > その他)
      3. ``id`` の大きい行
    """
    return (
        "(SELECT id, article_id FROM ("
        " SELECT id, article_id, ROW_NUMBER() OVER ("
        "   PARTITION BY article_id"
        "   ORDER BY CASE WHEN status = 'posted' THEN 0 ELSE 1 END,"
        "            CASE importance WHEN 'high' THEN 2 WHEN 'medium' THEN 1 ELSE 0 END DESC,"
        "            id DESC"
        " ) AS rn FROM articles"
        ") _rep_ranked WHERE rn = 1)"
    )


__all__ = ["Anchor", "Population", "population", "representative_row_sql"]
