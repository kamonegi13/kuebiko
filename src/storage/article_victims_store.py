"""Phase 1-12a: ``article_victims`` 永続ストア (読み書き SSoT)。

記事 1 件あたり複数の被害組織行を ``(article_id, row_idx)`` で原子置換・照会する。
公開面 fail-closed フィルタ (``src/export/public_safety_filter.py``) や
将来の C1〜C12 消費者が共通で参照する。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from src.export.public_safety_filter import VictimConfirmation, is_non_org_victim_name
from src.logging_config import get_logger

_log = get_logger(__name__)


@dataclass(frozen=True)
class ArticleVictimRow:
    article_id: str
    row_idx: int
    name: str
    role: str = "subject"  # subject | supplier | customer | other
    impact: str = "unknown"
    confirmation: str = "possible"  # confirmed | claimed_only | possible
    count_expr: str | None = None
    count_scope: str = "unknown"
    size: str = "unknown"
    access_confirmed: bool = False
    country_llm: str | None = None
    country_resolved: str | None = None
    sector_llm: str | None = None
    sector_resolved: str | None = None
    kb_entity_id: str | None = None
    is_critical_infra: bool = False
    resolution_source: str = "none"  # article | kb_exact | kb_nta | none
    created_at: str = ""


def upsert_article_victims(
    repo: Any,
    article_id: str,
    rows: Sequence[ArticleVictimRow],
    *,
    now: datetime | None = None,
) -> int:
    """1 記事の被害組織レコードを全置換で保存する (冪等・非組織名の上流ガード付)。"""
    at_iso = (now or datetime.now(UTC)).isoformat()
    filtered: list[ArticleVictimRow] = []
    for r in rows:
        if is_non_org_victim_name(r.name):
            _log.info(
                "article_victim_non_org_dropped",
                article_id=article_id,
                name=r.name,
                confirmation=r.confirmation,
            )
            continue
        filtered.append(r)
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute("DELETE FROM article_victims WHERE article_id = ?", (article_id,))
        for idx, r in enumerate(filtered):
            conn.execute(
                "INSERT INTO article_victims ("
                "  article_id, row_idx, name, role, impact, confirmation, count_expr,"
                "  count_scope, size, access_confirmed, country_llm, country_resolved,"
                "  sector_llm, sector_resolved, kb_entity_id, is_critical_infra,"
                "  resolution_source, created_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    article_id,
                    idx,
                    r.name.strip(),
                    r.role,
                    r.impact,
                    r.confirmation,
                    r.count_expr,
                    r.count_scope,
                    r.size,
                    1 if r.access_confirmed else 0,
                    r.country_llm,
                    r.country_resolved,
                    r.sector_llm,
                    r.sector_resolved,
                    r.kb_entity_id,
                    1 if r.is_critical_infra else 0,
                    r.resolution_source,
                    r.created_at or at_iso,
                ),
            )
    return len(filtered)


def list_article_victims(repo: Any, article_id: str) -> list[ArticleVictimRow]:
    """1 記事の被害組織レコードを ``row_idx`` 順で取得する。"""
    with repo._connect() as conn:  # noqa: SLF001
        rows = conn.execute(
            "SELECT article_id, row_idx, name, role, impact, confirmation, count_expr,"
            "       count_scope, size, access_confirmed, country_llm, country_resolved,"
            "       sector_llm, sector_resolved, kb_entity_id, is_critical_infra,"
            "       resolution_source, created_at "
            "FROM article_victims WHERE article_id = ? ORDER BY row_idx ASC",
            (article_id,),
        ).fetchall()
    return [
        ArticleVictimRow(
            article_id=str(r["article_id"]),
            row_idx=int(r["row_idx"]),
            name=str(r["name"]),
            role=str(r["role"]),
            impact=str(r["impact"]),
            confirmation=str(r["confirmation"]),
            count_expr=str(r["count_expr"]) if r["count_expr"] is not None else None,
            count_scope=str(r["count_scope"]),
            size=str(r["size"]),
            access_confirmed=bool(r["access_confirmed"]),
            country_llm=str(r["country_llm"]) if r["country_llm"] is not None else None,
            country_resolved=(
                str(r["country_resolved"]) if r["country_resolved"] is not None else None
            ),
            sector_llm=str(r["sector_llm"]) if r["sector_llm"] is not None else None,
            sector_resolved=(
                str(r["sector_resolved"]) if r["sector_resolved"] is not None else None
            ),
            kb_entity_id=str(r["kb_entity_id"]) if r["kb_entity_id"] is not None else None,
            is_critical_infra=bool(r["is_critical_infra"]),
            resolution_source=str(r["resolution_source"]),
            created_at=str(r["created_at"]),
        )
        for r in rows
    ]


def to_public_confirmations(
    rows: Sequence[ArticleVictimRow],
    *,
    trusted_source: bool = False,
) -> list[VictimConfirmation]:
    """``public_safety_filter`` 用の確認度リストへ変換する。"""
    return [
        VictimConfirmation(
            org_name=r.name,
            confirmation=r.confirmation,
            access_confirmed=r.access_confirmed,
            role=r.role,
            trusted_source=trusted_source,
        )
        for r in rows
    ]


__all__ = [
    "ArticleVictimRow",
    "list_article_victims",
    "to_public_confirmations",
    "upsert_article_victims",
]
