# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""意味の関門の影の判定の段 (毎時保守チェーンの最後、2026-11-28)。

登録簿 (``semantic_gates.registry.GATES``) の旗が 0 でない関門について、直近 48 時間の対象のうち
記録の無いものを、全関門で共有の時間の予算 (``BUDGET_SECONDS``) まで判定し、``semantic_gate_decisions``
に書き、``semantic_gate_shadow`` を出す。本番の判定 (辞書) は変えない。旗がすべて 0 なら DB に触れない。

- 記事の範囲: 要約のある記事 (``articles`` の article_id ごとの最新の行)、新しい順に最大 ``SCOPE_PER_RUN``
- 向き: 向きを持つ見立ての台帳の改訂 (``situation_revisions``)、新しい順に最大 ``DIRECTION_PER_RUN``
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import structlog

if TYPE_CHECKING:
    from src.config_loader import AppConfig
    from src.semantic_gates.spec import GateDecision
    from src.semantic_gates.store import DecisionStore

_log = structlog.get_logger(__name__)

WINDOW_HOURS = 48
BUDGET_SECONDS = 120.0
PER_CALL_TIMEOUT_SECONDS = 30.0
SCOPE_PER_RUN = 80
DIRECTION_PER_RUN = 30
#: 比べる値に渡す本文の冒頭 (日報の定型文の判定と同じ字数)
BODY_HEAD_CHARS = 1500

_SCOPE_SQL = (
    "SELECT a.article_id, a.title, a.summary, a.url, a.original_title, a.category,"
    " k.kind, substr(a.body, 1, ?) AS body_head"
    " FROM articles a LEFT JOIN article_kinds k ON k.article_id = a.article_id"
    " WHERE a.id IN (SELECT MAX(id) FROM articles WHERE created_at >= ?"
    " AND summary IS NOT NULL AND summary <> '' GROUP BY article_id)"
    " ORDER BY a.id DESC LIMIT ?"
)


def _direction_sql(n: int) -> str:
    marks = ",".join("?" for _ in range(n))
    return (
        "SELECT situation_id, rev, leading_hypothesis, claim FROM situation_revisions"
        f" WHERE created_at >= ? AND leading_hypothesis IN ({marks})"  # noqa: S608 — 置き換えは ? のみ
        " ORDER BY id DESC LIMIT ?"
    )


def _since() -> str:
    return (datetime.now(UTC) - timedelta(hours=WINDOW_HOURS)).isoformat()


def _rows(repo: Any, sql: str, params: Sequence[Any]) -> list[Any]:
    with repo._connect() as conn:  # noqa: SLF001
        return list(conn.execute(sql, tuple(params)).fetchall())


class _Budget:
    def __init__(self, seconds: float) -> None:
        self._deadline = time.monotonic() + seconds

    def left(self) -> float:
        return self._deadline - time.monotonic()


async def _run_items(
    items: Sequence[tuple[str, Callable[[], Awaitable[GateDecision | None]]]],
    budget: _Budget,
) -> dict[str, int]:
    """判定を予算の範囲で順に行う。失敗・時間切れは数えて次へ。"""
    counts = {"judged": 0, "unavailable": 0, "failed": 0, "deferred": 0}
    for subject_id, call in items:
        if budget.left() <= 0:
            counts["deferred"] += 1
            continue
        try:
            d = await asyncio.wait_for(call(), timeout=min(PER_CALL_TIMEOUT_SECONDS, budget.left()))
        except Exception as e:  # noqa: BLE001 — 1 件の失敗で段を止めない
            _log.warning("semantic_gate_failed", subject_id=subject_id, error_type=type(e).__name__)
            counts["failed"] += 1
            continue
        counts["judged" if d is not None else "unavailable"] += 1
    return counts


def _scope_items(
    repo: Any, store: DecisionStore, config: AppConfig
) -> list[tuple[str, Callable[[], Awaitable[GateDecision | None]]]]:
    from src.semantic_gates.article_scope import (
        judge_article_scope,
        lookup_article_scope,
        regex_scope,
    )

    rows = _rows(repo, _SCOPE_SQL, (BODY_HEAD_CHARS, _since(), SCOPE_PER_RUN * 2))
    done = lookup_article_scope([str(r["article_id"]) for r in rows], store=store)
    items: list[tuple[str, Callable[[], Awaitable[GateDecision | None]]]] = []
    for r in rows:
        aid = str(r["article_id"])
        if aid in done or len(items) >= SCOPE_PER_RUN:
            continue
        base = regex_scope(
            article_id=aid,
            title=str(r["title"] or ""),
            original_title=str(r["original_title"] or ""),
            url=str(r["url"] or ""),
            body=str(r["body_head"] or ""),
            kind=r["kind"],
            category=r["category"],
        )

        def call(
            r: Any = r, aid: str = aid, label: str = base.label
        ) -> Awaitable[GateDecision | None]:
            return judge_article_scope(
                aid,
                str(r["title"] or ""),
                str(r["summary"] or ""),
                config=config,
                store=store,
                baseline=label,
            )

        items.append((aid, call))
    return items


def _direction_items(
    repo: Any, store: DecisionStore, config: AppConfig
) -> list[tuple[str, Callable[[], Awaitable[GateDecision | None]]]]:
    from src.semantic_gates.claim_direction import (
        CLAIM_DIRECTION,
        CLAIM_DIRECTION_STEP,
        DIRECTIONAL_HYPOTHESES,
        judge_claim_direction,
    )
    from src.tools.model_tiers import resolve_step_model
    from src.tools.probe_format import probe_format_for

    hyps = sorted(DIRECTIONAL_HYPOTHESES)
    rows = _rows(repo, _direction_sql(len(hyps)), (_since(), *hyps, DIRECTION_PER_RUN * 2))
    ids = [f"{r['situation_id']}#r{r['rev']}" for r in rows]
    done = store.latest(
        CLAIM_DIRECTION.name,
        ids,
        resolve_step_model(CLAIM_DIRECTION_STEP),
        probe_format_for(CLAIM_DIRECTION_STEP.value),
        CLAIM_DIRECTION.question_version,
    )
    items: list[tuple[str, Callable[[], Awaitable[GateDecision | None]]]] = []
    for rid, r in zip(ids, rows, strict=True):
        if rid in done or len(items) >= DIRECTION_PER_RUN:
            continue

        def call(r: Any = r, rid: str = rid) -> Awaitable[GateDecision | None]:
            return judge_claim_direction(
                rid, str(r["leading_hypothesis"]), str(r["claim"] or ""), config=config, store=store
            )

        items.append((rid, call))
    return items


def _inline_only_items(
    repo: Any, store: DecisionStore, config: AppConfig
) -> list[tuple[str, Callable[[], Awaitable[GateDecision | None]]]]:
    """配信の経路の中で問う関門 (主題の被害、``src/pipeline/subject_harm_routing.py``)。毎時の段では何もしない。"""
    return []


_COLLECTORS = {
    "article_scope": _scope_items,
    "claim_direction": _direction_items,
    "subject_harm": _inline_only_items,
}


async def run_gates(
    repo: Any, config: AppConfig, *, budget_seconds: float = BUDGET_SECONDS
) -> dict[str, Any]:
    """旗が 0 でない関門を予算の範囲で回す (テスト用に repo・config を受ける)。"""
    from src.semantic_gates.registry import active_gates
    from src.semantic_gates.store import DecisionStore

    gates = active_gates()
    if not gates:
        return {"skipped": "flag_off"}
    store = DecisionStore(repo)
    store.purge()
    budget = _Budget(budget_seconds)
    out: dict[str, Any] = {}
    for gate in gates:
        try:
            items = _COLLECTORS[gate.name](repo, store, config)
        except Exception as e:  # noqa: BLE001 — 候補の読み出しの失敗で他の関門を止めない
            _log.warning(
                "semantic_gate_candidates_failed", gate=gate.name, error_type=type(e).__name__
            )
            out[gate.name] = {"error": type(e).__name__}
            continue
        out[gate.name] = await _run_items(items, budget)
    _log.info("semantic_gates_hourly", **{k: v for k, v in out.items() if isinstance(v, dict)})
    return out


async def run_semantic_gates_hourly() -> dict[str, Any]:
    """毎時ジョブの入口。戻り値は run_history に載せる要約 (件数だけ)。"""
    from src.semantic_gates.registry import active_gates

    if not active_gates():
        _log.info("semantic_gates_hourly_disabled")
        return {"skipped": "flag_off"}
    from src.config_loader import load_app_config
    from src.storage.run_history import RunHistoryRepository

    return await run_gates(RunHistoryRepository(), load_app_config())


__all__ = ["BUDGET_SECONDS", "run_gates", "run_semantic_gates_hourly"]
