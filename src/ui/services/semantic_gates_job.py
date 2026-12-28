# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""意味の関門の影の判定の段 (毎時保守チェーンの最後、2026-11-28)。

登録簿 (``semantic_gates.registry.GATES``) の旗が 0 でない関門について、直近の対象のうち
記録の無いものを、全関門で共有の時間の予算 (``BUDGET_SECONDS``) まで判定し、``semantic_gate_decisions``
に書き、``semantic_gate_shadow`` を出す。旗がすべて 0 なら DB に触れない。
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
SUPPORT_PER_RUN = 20
_SUPPORT_DELTAS: tuple[str, ...] = ("opened", "claim_revised", "escalated", "hypothesis_flip")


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


def _inline_only_items(
    repo: Any, store: DecisionStore, config: AppConfig
) -> list[tuple[str, Callable[[], Awaitable[GateDecision | None]]]]:
    """配信の経路の中で問う関門 (主題の被害、``src/pipeline/subject_harm_routing.py``)。毎時の段では何もしない。"""
    return []


def _support_items(
    repo: Any, store: DecisionStore, config: AppConfig
) -> list[tuple[str, Callable[[], Awaitable[GateDecision | None]]]]:
    """CT-04: 直近 48 時間の未判定な台帳改訂と支持抜粋 (最大 8 件) を最大 SUPPORT_PER_RUN 件集める。"""
    from src.semantic_gates.claim_support import CLAIM_SUPPORT, MAX_EXCERPTS, judge_claim_support
    from src.tools.model_tiers import resolve_step_model
    from src.tools.probe_format import probe_format_for

    since_iso = (datetime.now(UTC) - timedelta(hours=WINDOW_HOURS)).isoformat()
    delta_ph = ",".join("?" for _ in _SUPPORT_DELTAS)
    with repo._connect() as conn:  # noqa: SLF001
        revs = conn.execute(
            "SELECT id, situation_id, claim FROM situation_revisions"
            f" WHERE created_at >= ? AND delta_type IN ({delta_ph})"
            " ORDER BY created_at DESC",
            (since_iso, *_SUPPORT_DELTAS),
        ).fetchall()
        if not revs:
            return []
        rev_ids = [str(r["id"]) for r in revs]
        model = resolve_step_model(CLAIM_SUPPORT.step)
        fmt = probe_format_for(CLAIM_SUPPORT.step.value)
        judged = store.latest(
            CLAIM_SUPPORT.name,
            rev_ids,
            model,
            fmt,
            CLAIM_SUPPORT.question_version,
        )
        items: list[tuple[str, Callable[[], Awaitable[GateDecision | None]]]] = []
        for r in revs:
            rid = str(r["id"])
            if rid in judged:
                continue
            claim = str(r["claim"] or "").strip()
            if not claim:
                continue
            ev_rows = conn.execute(
                "SELECT excerpt FROM situation_evidence"
                " WHERE situation_id = ? AND polarity = 'supports'"
                " AND COALESCE(excerpt, '') <> ''"
                " ORDER BY added_at DESC LIMIT ?",
                (str(r["situation_id"]), MAX_EXCERPTS),
            ).fetchall()
            excerpts = [str(er["excerpt"]) for er in ev_rows if str(er["excerpt"] or "").strip()]
            if not excerpts:
                continue

            async def _call(
                _rid: str = rid,
                _claim: str = claim,
                _excerpts: list[str] = excerpts,
            ) -> GateDecision | None:
                return await judge_claim_support(
                    _rid,
                    _claim,
                    _excerpts,
                    config=config,
                    store=store,
                )

            items.append((rid, _call))
            if len(items) >= SUPPORT_PER_RUN:
                break
    return items


_COLLECTORS: dict[
    str,
    Callable[
        [Any, DecisionStore, AppConfig],
        list[tuple[str, Callable[[], Awaitable[GateDecision | None]]]],
    ],
] = {
    "subject_harm": _inline_only_items,
    "claim_support": _support_items,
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
        collector = _COLLECTORS.get(gate.name)
        if collector is None:
            out[gate.name] = {"judged": 0, "unavailable": 0, "failed": 0, "deferred": 0}
            continue
        try:
            items = collector(repo, store, config)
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
