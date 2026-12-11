# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""つなぎの関門 ``SUBJECT_HARM_GATE`` を配信の経路に差し込む部品 (2026-12-11)。

設計は docs/design/per_org_record.md §6.1。問いそのものは ``src/semantic_gates/subject_harm.py``。

当てる記事 (それ以外は問いを当てない = LLM を呼ばない):

- **jp_urgent の足**: ``jp_urgent_routing._basis_for`` が足を返した記事 (``ALERT_JP_URGENT`` の旗に
  関わらず。旗 1 なら property に入っている足、それ以外は入った場合の足)
- **S3 の足 (記録だけ)**: いまの配信が規則 ``V2.alert`` で、``severity_basis`` が ``large_magnitude`` /
  ``provider_org_count`` の記事。旗 1 でも配信は変えない (広げるかは測ってから)

旗:

- ``0``: 何もしない (signals も計算しない)
- ``shadow``: 判定を ``semantic_gate_decisions`` に記録し、ログ ``subject_harm_gate_shadow``
  (記事 id・足・P(いいえ)・否か・今の channel・否なら行く channel。本文なし) を出す。配信は不変
- ``1``: shadow と同じ記録に加え、jp_urgent の足で否なら ``jp_urgent_basis`` を空にした signals で
  配信先を当て直す (→ first-match で V2.japan_watch 等)。記事は捨てない

LLM が使えない・失敗・時間切れは **fail_open** (配信は今のまま)。例外は握る。
"""

from __future__ import annotations

import asyncio
import functools
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from src.logging_config import get_logger
from src.semantic_gates import subject_harm as sh

if TYPE_CHECKING:
    from src.cti.routing_decision import RoutingDecision
    from src.cti.routing_signals import RoutingSignals
    from src.semantic_gates.spec import GateDecision
    from src.tools.discord_publisher import BriefingMessage

_log = get_logger(__name__)

LEG_JP_URGENT = "jp_urgent"
LEG_S3 = "s3"
#: S3 の足として記録する ``severity_basis`` (V2.alert の根拠のうち件数・提供者の数で立つもの)
S3_RECORD_BASES: frozenset[str] = frozenset({"large_magnitude", "provider_org_count"})
S3_RULE_ID = "V2.alert"
#: 問い 1 回の上限 (超えたら fail_open。配信の遅れを数十秒に抑える)
JUDGE_TIMEOUT_SECONDS = 60.0
FAIL_OPEN_EVENT = "subject_harm_gate_fail_open"
_PROB_DIGITS = 4

Judge = Callable[[str, str, str, str], Awaitable["GateDecision | None"]]
RouteFn = Callable[["RoutingSignals"], "RoutingDecision"]


@dataclass(frozen=True)
class Target:
    """問いを当てる理由。``leg`` は ``jp_urgent`` / ``s3``、``basis`` は足の名前。"""

    leg: str
    basis: str


def target_for(
    signals: RoutingSignals,
    *,
    severity_axes: Mapping[str, str] | None,
    msg: BriefingMessage,
    body_text: str,
    channel: str,
    rule_id: str,
) -> Target | None:
    """問いを当てるか (当てないなら ``None``)。jp_urgent の足を S3 より先に見る。"""
    from src.pipeline.jp_urgent_routing import _basis_for

    basis = signals.jp_urgent_basis or _basis_for(signals, severity_axes, msg, body_text)
    if basis:
        return Target(LEG_JP_URGENT, basis)
    if channel == "alert" and rule_id == S3_RULE_ID and signals.severity_basis in S3_RECORD_BASES:
        return Target(LEG_S3, signals.severity_basis)
    return None


@functools.cache
def _default_judge() -> Judge:
    from src.config_loader import load_app_config
    from src.semantic_gates.store import DecisionStore
    from src.storage.run_history import RunHistoryRepository

    config = load_app_config()
    store = DecisionStore(RunHistoryRepository())

    async def judge(article_id: str, title: str, summary: str, body: str) -> GateDecision | None:
        return await sh.judge_subject_harm(
            article_id, title, summary, body, config=config, store=store
        )

    return judge


def _default_route(signals: RoutingSignals) -> RoutingDecision:
    from src.cti.router import route

    return route(signals)


async def _judge_safely(
    judge: Judge, article_id: str, msg: BriefingMessage, body_text: str
) -> GateDecision | None:
    try:
        return await asyncio.wait_for(
            judge(article_id, msg.title or "", msg.summary or "", body_text or ""),
            timeout=JUDGE_TIMEOUT_SECONDS,
        )
    except Exception as e:  # noqa: BLE001 — 問いの失敗・時間切れで配信を止めない (fail_open)
        _log.warning(
            "subject_harm_gate_judge_failed", article_id=article_id, error_type=type(e).__name__
        )
        return None


def _rerouted(msg: BriefingMessage, decision: RoutingDecision) -> BriefingMessage:
    metadata = {
        **msg.metadata,
        "target_channel": decision.channel,
        "routing_reason": decision.reason,
        "routing_rule_id": decision.rule_id,
    }
    return msg.model_copy(update={"metadata": metadata})


async def gate_routing(
    msg: BriefingMessage,
    *,
    signals: RoutingSignals,
    severity_axes: Mapping[str, str] | None,
    body_text: str,
    article_id: str,
    mode: str,
    judge: Judge,
    route_fn: RouteFn,
) -> BriefingMessage:
    """``signals`` (decide_channel と同じもの) で関門を当てる。``mode`` は ``shadow`` / ``1``。"""
    channel = str(msg.metadata.get("target_channel") or "")
    rule_id = str(msg.metadata.get("routing_rule_id") or "")
    target = target_for(
        signals,
        severity_axes=severity_axes,
        msg=msg,
        body_text=body_text,
        channel=channel,
        rule_id=rule_id,
    )
    if target is None:
        return msg
    decision = await _judge_safely(judge, article_id, msg, body_text)
    if decision is None:
        _log.info(FAIL_OPEN_EVENT, article_id=article_id, leg=target.leg, basis=target.basis)
        return msg
    denied = sh.is_denied(decision)
    vetoed: RoutingDecision | None = None
    if target.leg == LEG_JP_URGENT:
        vetoed = route_fn(replace(signals, jp_urgent_basis=""))
    would_channel = vetoed.channel if vetoed is not None else channel
    applied = mode == "1" and denied and vetoed is not None and vetoed.channel != channel
    _log.info(
        sh.SHADOW_EVENT,
        article_id=article_id,
        leg=target.leg,
        basis=target.basis,
        p_no=round(sh.p_no(decision), _PROB_DIGITS),
        denied=denied,
        calibrated=decision.calibrated,
        channel=channel,
        would_channel=would_channel,
        mode=mode,
        applied=applied,
    )
    if not applied or vetoed is None:
        return msg
    _log.info(
        "routing_decision",
        article_id=article_id,
        source="subject_harm_gate",
        channel=vetoed.channel,
        rule_id=vetoed.rule_id,
        reason=vetoed.reason,
    )
    return _rerouted(msg, vetoed)


async def apply_subject_harm_gate(
    msg: BriefingMessage,
    *,
    body_text: str,
    feed_title: str,
    severity_axes: Mapping[str, str] | None,
    article_id: str,
    brief_count_24h: int = 0,
    judge: Judge | None = None,
    route_fn: RouteFn | None = None,
) -> BriefingMessage:
    """配信の経路の入口。旗 0 なら ``msg`` をそのまま返す (何も計算しない)。"""
    mode = sh.SUBJECT_HARM.mode()
    if mode == "0":
        return msg
    # 関門が配信を変えうるのは alert の記事だけ (jp_urgent・S3 の足はどちらも alert)。
    # それ以外の記事では signals を作り直さない (shadow の追加の計算を alert に限る)。
    if str(msg.metadata.get("target_channel") or "") != "alert":
        return msg
    try:
        from src.pipeline.briefing import routing_signals_for

        signals = routing_signals_for(
            msg,
            body_text=body_text,
            feed_title=feed_title,
            severity_axes=severity_axes,
            article_id=article_id,
            brief_count_24h=brief_count_24h,
        )
        return await gate_routing(
            msg,
            signals=signals,
            severity_axes=severity_axes,
            body_text=body_text,
            article_id=article_id,
            mode=mode,
            judge=judge or _default_judge(),
            route_fn=route_fn or _default_route,
        )
    except Exception as e:  # noqa: BLE001 — 関門の失敗で配信を止めない (fail_open)
        _log.warning(FAIL_OPEN_EVENT, article_id=article_id, error_type=type(e).__name__)
        return msg


__all__ = [
    "JUDGE_TIMEOUT_SECONDS",
    "LEG_JP_URGENT",
    "LEG_S3",
    "S3_RECORD_BASES",
    "Target",
    "apply_subject_harm_gate",
    "gate_routing",
    "target_for",
]
