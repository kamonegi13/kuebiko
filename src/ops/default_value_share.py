"""IS-12 / IS-09: 分類欄の既定値への寄せを測る監視 (content.default_value_share)。

生成の挙動は変えず、直近 14 日の既定値割合がしきい値を超えた場合のみ
severity ``info`` の所見を出す (分母が 100 未満の欄は判定しない)。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from src.ops.findings import Finding
from src.storage import db_backend
from src.storage.run_history import RunHistoryRepository

WINDOW_DAYS = 14
MIN_SAMPLE_SIZE = 100
_QUERY_TIMEOUT = "20s"

#: IS-12 / IS-09 の各欄しきい値 (定数)
THRESHOLD_ARTICLE_TYPE_BREAKING = 0.70
THRESHOLD_EDITORIAL_STANCE_FACTUAL = 0.95
THRESHOLD_TRIAGE_FALLBACK = 0.02
THRESHOLD_INTENT_LOW = 0.60

_FIELD_SPECS: tuple[tuple[str, str, float], ...] = (
    ("article_type", "article_type=breaking", THRESHOLD_ARTICLE_TYPE_BREAKING),
    ("editorial_stance", "editorial_stance=factual_report", THRESHOLD_EDITORIAL_STANCE_FACTUAL),
    ("triage_fallback", "triage 失敗率", THRESHOLD_TRIAGE_FALLBACK),
    ("intent_low", "intent_confidence=low", THRESHOLD_INTENT_LOW),
)


def _fetch_counts(
    conn: Any,
    *,
    is_pg: bool,
    since_iso: str,
) -> dict[str, tuple[int, int]]:
    """14 日窓の (分子, 分母) を 4 欄分取得する。"""
    if is_pg:
        conn.execute(f"SET LOCAL statement_timeout='{_QUERY_TIMEOUT}'")
        art_row = conn.execute(
            """
            WITH r AS (
              SELECT DISTINCT ON (article_id)
                     article_type, editorial_stance, socio_political_intent, intent_confidence
                FROM articles
               WHERE created_at::timestamptz > ?::timestamptz
               ORDER BY article_id, created_at DESC
            )
            SELECT count(*) FILTER (WHERE coalesce(article_type, '') <> '') AS at_den,
                   count(*) FILTER (WHERE article_type = 'breaking') AS at_num,
                   count(*) FILTER (WHERE coalesce(editorial_stance, '') <> '') AS es_den,
                   count(*) FILTER (WHERE editorial_stance = 'factual_report') AS es_num,
                   count(*) FILTER (
                       WHERE coalesce(socio_political_intent, '') NOT IN ('', 'unknown')
                   ) AS in_den,
                   count(*) FILTER (
                       WHERE coalesce(socio_political_intent, '') NOT IN ('', 'unknown')
                         AND intent_confidence = 'low'
                   ) AS in_num
              FROM r
            """,
            (since_iso,),
        ).fetchone()
        run_row = conn.execute(
            """
            SELECT coalesce(sum(triage_error_count), 0) AS tr_num,
                   coalesce(sum(total_fetched), 0) AS tr_den
              FROM runs
             WHERE started_at::timestamptz > ?::timestamptz
            """,
            (since_iso,),
        ).fetchone()
    else:
        art_row = conn.execute(
            """
            WITH ranked AS (
              SELECT article_type, editorial_stance, socio_political_intent, intent_confidence,
                     ROW_NUMBER() OVER (PARTITION BY article_id ORDER BY created_at DESC) AS rn
                FROM articles
               WHERE created_at > ?
            ),
            r AS (
              SELECT article_type, editorial_stance, socio_political_intent, intent_confidence
                FROM ranked
               WHERE rn = 1
            )
            SELECT coalesce(sum(CASE WHEN coalesce(article_type, '') <> '' THEN 1 ELSE 0 END), 0)
                       AS at_den,
                   coalesce(sum(CASE WHEN article_type = 'breaking' THEN 1 ELSE 0 END), 0)
                       AS at_num,
                   coalesce(
                       sum(CASE WHEN coalesce(editorial_stance, '') <> '' THEN 1 ELSE 0 END), 0
                   ) AS es_den,
                   coalesce(
                       sum(CASE WHEN editorial_stance = 'factual_report' THEN 1 ELSE 0 END), 0
                   ) AS es_num,
                   coalesce(
                       sum(
                           CASE
                               WHEN coalesce(socio_political_intent, '') NOT IN ('', 'unknown')
                               THEN 1
                               ELSE 0
                           END
                       ),
                       0
                   ) AS in_den,
                   coalesce(
                       sum(
                           CASE
                               WHEN coalesce(socio_political_intent, '') NOT IN ('', 'unknown')
                                AND intent_confidence = 'low'
                               THEN 1
                               ELSE 0
                           END
                       ),
                       0
                   ) AS in_num
              FROM r
            """,
            (since_iso,),
        ).fetchone()
        run_row = conn.execute(
            """
            SELECT coalesce(sum(triage_error_count), 0) AS tr_num,
                   coalesce(sum(total_fetched), 0) AS tr_den
              FROM runs
             WHERE started_at > ?
            """,
            (since_iso,),
        ).fetchone()

    return {
        "article_type": (int(art_row["at_num"] or 0), int(art_row["at_den"] or 0)),
        "editorial_stance": (int(art_row["es_num"] or 0), int(art_row["es_den"] or 0)),
        "triage_fallback": (int(run_row["tr_num"] or 0), int(run_row["tr_den"] or 0)),
        "intent_low": (int(art_row["in_num"] or 0), int(art_row["in_den"] or 0)),
    }


def check_default_value_share(
    repo: RunHistoryRepository,
    now: datetime,
) -> list[Finding] | None:
    """直近 14 日の既定値割合を検査する。全欄の分母が 100 未満なら ``None``。"""
    since_iso = (now.astimezone(UTC) - timedelta(days=WINDOW_DAYS)).isoformat()
    is_pg = db_backend.is_pg_enabled()
    with repo._connect() as conn:  # noqa: SLF001
        if is_pg:
            with db_backend.atomic(conn):
                counts = _fetch_counts(conn, is_pg=True, since_iso=since_iso)
        else:
            counts = _fetch_counts(conn, is_pg=False, since_iso=since_iso)

    evaluated = 0
    findings: list[Finding] = []
    for field, label, threshold in _FIELD_SPECS:
        num, den = counts[field]
        if den < MIN_SAMPLE_SIZE:
            continue
        evaluated += 1
        share = num / den
        if share >= threshold:
            findings.append(
                Finding(
                    key=f"content.default_value_share:{field}",
                    severity="info",
                    title=(
                        f"分類欄 {label} の既定値割合が高い "
                        f"({share:.1%}, {num}/{den} 件・直近 {WINDOW_DAYS} 日)"
                    ),
                    detail={
                        "field": field,
                        "share": round(share, 4),
                        "numerator": num,
                        "denominator": den,
                        "threshold": threshold,
                        "window_days": WINDOW_DAYS,
                    },
                )
            )

    if evaluated == 0:
        return None
    return findings
