"""Phase 1-02: L2 同一性永続キャッシュ 2 表 (``org_identity_cache`` / ``event_pair_cache``)。

設計契約 (``02_detail_phase1_safety_and_core.md §1.2``):
- ペアキーは常に正規化順 (``a <= b``) で保存・照会する。
- ``org_identity_cache`` は ``kb_snapshot_id`` を主キーに含めるため、KB スナップショット切替時に
  古い否定キャッシュが構造的に自動失効する。
- ``event_pair_cache`` は ``input_sha`` に両記事の ``event_kind`` 値とモデル版を含め、
  下流は ``verdict`` ではなく確率値 ``p_same`` / ``p_contain`` を共有する。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class OrgIdentityCacheEntry:
    norm_a: str
    norm_b: str
    kb_snapshot_id: str
    judge_version: str
    verdict: str  # 'same' | 'different' | 'uncertain'
    score: float | None
    source: str  # 'kb_exact' | 'kb_nta' | 'llm_probe'
    created_at: str


@dataclass(frozen=True)
class EventPairCacheEntry:
    article_a: str
    article_b: str
    input_sha: str
    judge_version: str
    p_same: float
    p_contain: float
    verdict: str  # 診断参照用 (下流は p_same / p_contain で独自閾値判定)
    created_at: str


def canonical_pair(a: str, b: str) -> tuple[str, str]:
    """ペアを辞書順 ``(min, max)`` へ正規化する。"""
    sa, sb = a.strip(), b.strip()
    return (sa, sb) if sa <= sb else (sb, sa)


def compute_pair_input_sha(
    *,
    article_a: str,
    title_a: str,
    summary_a: str,
    kind_a: str,
    kind_model_a: str,
    article_b: str,
    title_b: str,
    summary_b: str,
    kind_b: str,
    kind_model_b: str,
) -> str:
    """記事ペア判定入力の決定論 SHA-256 (``event_kind`` 値＋モデル版を含む、順序不変)。"""
    rec_a = f"{article_a}|{title_a}|{summary_a}|{kind_a}|{kind_model_a}"
    rec_b = f"{article_b}|{title_b}|{summary_b}|{kind_b}|{kind_model_b}"
    first, second = (rec_a, rec_b) if article_a <= article_b else (rec_b, rec_a)
    return hashlib.sha256(f"{first}||{second}".encode()).hexdigest()


def get_org_identity_cache(
    repo: Any,
    norm_a: str,
    norm_b: str,
    *,
    kb_snapshot_id: str,
    judge_version: str,
) -> OrgIdentityCacheEntry | None:
    """組織ペアのキャッシュを引く (KB スナップショットまたは版が異なればミス)。"""
    a, b = canonical_pair(norm_a, norm_b)
    with repo._connect() as conn:  # noqa: SLF001
        row = conn.execute(
            "SELECT norm_a, norm_b, kb_snapshot_id, judge_version, verdict, score, source, "
            "       created_at "
            "FROM org_identity_cache "
            "WHERE norm_a = ? AND norm_b = ? AND kb_snapshot_id = ? AND judge_version = ?",
            (a, b, kb_snapshot_id, judge_version),
        ).fetchone()
    if row is None:
        return None
    return OrgIdentityCacheEntry(
        norm_a=str(row["norm_a"]),
        norm_b=str(row["norm_b"]),
        kb_snapshot_id=str(row["kb_snapshot_id"]),
        judge_version=str(row["judge_version"]),
        verdict=str(row["verdict"]),
        score=float(row["score"]) if row["score"] is not None else None,
        source=str(row["source"]),
        created_at=str(row["created_at"]),
    )


def put_org_identity_cache(
    repo: Any,
    norm_a: str,
    norm_b: str,
    *,
    kb_snapshot_id: str,
    judge_version: str,
    verdict: str,
    score: float | None,
    source: str,
    now: datetime | None = None,
) -> None:
    """組織ペアのキャッシュを冪等 UPSERT する。"""
    a, b = canonical_pair(norm_a, norm_b)
    at_iso = (now or datetime.now(UTC)).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO org_identity_cache ("
            "  norm_a, norm_b, kb_snapshot_id, judge_version, verdict, score, source, created_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(norm_a, norm_b, kb_snapshot_id, judge_version) DO UPDATE SET "
            "  verdict = excluded.verdict, score = excluded.score, "
            "  source = excluded.source, created_at = excluded.created_at",
            (a, b, kb_snapshot_id, judge_version, verdict, score, source, at_iso),
        )


def get_event_pair_cache(
    repo: Any,
    article_a: str,
    article_b: str,
    *,
    input_sha: str,
    judge_version: str,
) -> EventPairCacheEntry | None:
    """記事ペアの同一事象確率キャッシュを引く。"""
    a, b = canonical_pair(article_a, article_b)
    with repo._connect() as conn:  # noqa: SLF001
        row = conn.execute(
            "SELECT article_a, article_b, input_sha, judge_version, p_same, p_contain, "
            "       verdict, created_at "
            "FROM event_pair_cache "
            "WHERE article_a = ? AND article_b = ? AND input_sha = ? AND judge_version = ?",
            (a, b, input_sha, judge_version),
        ).fetchone()
    if row is None:
        return None
    return EventPairCacheEntry(
        article_a=str(row["article_a"]),
        article_b=str(row["article_b"]),
        input_sha=str(row["input_sha"]),
        judge_version=str(row["judge_version"]),
        p_same=float(row["p_same"]),
        p_contain=float(row["p_contain"]),
        verdict=str(row["verdict"]),
        created_at=str(row["created_at"]),
    )


def put_event_pair_cache(
    repo: Any,
    article_a: str,
    article_b: str,
    *,
    input_sha: str,
    judge_version: str,
    p_same: float,
    p_contain: float = 0.0,
    verdict: str = "uncertain",
    now: datetime | None = None,
) -> None:
    """記事ペアの同一事象確率キャッシュを冪等 UPSERT する。"""
    a, b = canonical_pair(article_a, article_b)
    at_iso = (now or datetime.now(UTC)).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "INSERT INTO event_pair_cache ("
            "  article_a, article_b, input_sha, judge_version, p_same, p_contain, "
            "  verdict, created_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(article_a, article_b, input_sha, judge_version) DO UPDATE SET "
            "  p_same = excluded.p_same, p_contain = excluded.p_contain, "
            "  verdict = excluded.verdict, created_at = excluded.created_at",
            (a, b, input_sha, judge_version, float(p_same), float(p_contain), verdict, at_iso),
        )


__all__ = [
    "EventPairCacheEntry",
    "OrgIdentityCacheEntry",
    "canonical_pair",
    "compute_pair_input_sha",
    "get_event_pair_cache",
    "get_org_identity_cache",
    "put_event_pair_cache",
    "put_org_identity_cache",
]
