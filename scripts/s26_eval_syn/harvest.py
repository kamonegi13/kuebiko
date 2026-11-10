# ruff: noqa: E501
"""EVAL-S26-SYN / 型 D 教師の共通部品: 常設の問いの証拠を過去の記事から決定論で収穫する。

本番の ``standing._harvest_declarative`` と同じ照合 (範囲 ``scope_for_question`` → 型の照合
``_frame_rule`` (型 D のみ。無い版では declarative) → 宣言条件 ``_eval_condition``) を、
**事象時刻** (``EVENT_TS_EXPR`` と同じ式: 公開時刻・取込で上限・欠損は取込時刻) の窓で回す。
本番の候補プールの上限 (1,000 件) と 1 run の上限 (30 件) は掛けない (窓の全件を返す)。

DB は読み取りのみ。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class Candidate:
    article_id: str
    event_ts: datetime
    row: dict[str, Any]


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def event_ts(published_at: str | None, created_at: str | None) -> datetime | None:
    """``src/storage/event_time.EVENT_TS_EXPR`` と同じ (公開時刻 ≤ 取込なら公開時刻、他は取込)。"""
    pub, cre = _parse(published_at), _parse(created_at)
    if cre is None:
        return pub
    if pub is not None and pub <= cre:
        return pub
    return cre


def fetch_candidates(start: datetime, end: datetime) -> list[Candidate]:
    """posted × まとめ (category=recap) 除外 × 事象時刻が [start, end) の記事。article_id で 1 件に畳む。"""
    from src.storage.db_backend import connect
    from src.storage.run_history import DEFAULT_DB_PATH

    conn = connect(DEFAULT_DB_PATH)
    try:
        rows = conn.execute(
            "SELECT article_id, published_at, created_at, socio_political_intent, victim_country_iso,"
            " victim_sector_canonical, importance, category, article_type, editorial_stance"
            " FROM articles WHERE status = 'posted' AND COALESCE(category, '') != 'recap'"
        ).fetchall()
    finally:
        conn.close()
    best: dict[str, Candidate] = {}
    for r in rows:
        aid = str(r[0])
        ts = event_ts(r[1], r[2])
        if ts is None or not (start <= ts < end):
            continue
        cur = best.get(aid)
        cre = _parse(r[2])
        if cur is not None and (_parse(cur.row["_created_at"]) or ts) <= (cre or ts):
            continue
        best[aid] = Candidate(
            article_id=aid,
            event_ts=ts,
            row={
                "article_id": aid,
                "intent": r[3],
                "victim_country": r[4],
                "victim_sector": r[5],
                "importance": r[6],
                "category": r[7],
                "article_type": r[8],
                "stance": r[9],
                "_created_at": r[2],
            },
        )
    return sorted(best.values(), key=lambda c: (c.event_ts, c.article_id))


def _frame_rule(q: dict[str, Any], row: dict[str, Any], keys: frozenset[str]) -> str | None:
    try:
        from src.assessment.standing import _frame_rule as fr  # 型 D の入った版だけにある
    except ImportError:
        return "declarative"
    return fr(q, row, keys)


def harvest(question: dict[str, Any], candidates: list[Candidate]) -> list[tuple[Candidate, str]]:
    """問い 1 件の証拠 (候補, 規則) を事象時刻の昇順で返す。"""
    from src.assessment.standing import _actor_lookup, signals_from_candidate
    from src.assessment.standing_scope import (
        category_in_scope,
        criminal_actor_in_scope,
        scope_for_question,
    )
    from src.cti.router import get_source_quality
    from src.cti.routing_rules import _eval_condition
    from src.storage.run_history import RunHistoryRepository

    repo = RunHistoryRepository()
    ids = [c.article_id for c in candidates]
    entities: dict[str, set[str]] = {}
    for i in range(0, len(ids), 2000):
        entities.update(
            repo.entity_keys_for_articles(
                ids[i : i + 2000], types=("actor", "involved_country", "ttp")
            )
        )
    sq = get_source_quality()
    scope = scope_for_question(question)
    nation_by_key = _actor_lookup(scope.state_only)
    cond = question.get("evidence_condition") or {}
    out: list[tuple[Candidate, str]] = []
    for c in candidates:
        if not category_in_scope(scope, c.row.get("category")):
            continue
        keys = frozenset(entities.get(c.article_id, set()))
        if not criminal_actor_in_scope(scope, keys):
            continue
        rule = _frame_rule(question, c.row, keys)
        if rule is None:
            continue
        sig = signals_from_candidate(c.row, entity_keys=keys, nation_by_key=nation_by_key)
        if _eval_condition(cond, sig, sq):
            out.append((c, rule))
    return out
