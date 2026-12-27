"""主題の組織自身の被害のつなぎの関門 (SUBJECT_HARM_GATE、2026-12-11)。

docs/design/per_org_record.md §6.1。旗 0 / shadow は配信不変、1 で否なら jp_urgent を外して
当て直す (→ japan_watch)、はいなら alert のまま。LLM が使えなければ fail_open。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, cast

import pytest
import structlog

from src.cti import jp_urgent_alert as ju
from src.cti.routing_decision import RoutingDecision
from src.cti.routing_signals import RoutingSignals
from src.cti.routing_v2 import M3B_RULES
from src.ops.shadow_event_sink import SHADOW_EVENT_ALLOWLIST
from src.pipeline import subject_harm_routing as shr
from src.semantic_gates import subject_harm as sh
from src.semantic_gates.registry import GATES
from src.semantic_gates.spec import GateDecision
from src.tools.discord_publisher import BriefingMessage
from src.tools.model_tiers import STEP_REGISTRY, Step, Tier
from src.tools.probe_format import GEMMA4_FORMAT_STEPS
from src.tools.task_prefix import TASK_MARKERS

_DISRUPTION = {"confirmation": "confirmed", "impact": "disruption", "victim_size": "unknown"}


def _route(signals: RoutingSignals) -> RoutingDecision:
    from src.cti.router import get_source_quality
    from src.cti.routing_rules import evaluate_routing_rules

    dec = evaluate_routing_rules(signals, get_source_quality(), {}, rules=M3B_RULES)
    assert dec is not None
    return dec


def _signals(*, jp_urgent: str = "", severity: str = "S2", basis: str = "") -> RoutingSignals:
    return RoutingSignals(
        source="briefing",
        importance="medium",
        article_type="breaking",
        severity=severity,
        severity_basis=basis,
        jp="affected",
        jp_urgent_basis=jp_urgent,
    )


def _msg(signals: RoutingSignals) -> BriefingMessage:
    dec = _route(signals)
    return BriefingMessage(
        title="A 社でシステム障害",
        importance="medium",
        category="breach",
        summary="A 社の委託先 B 社でシステム障害",
        metadata={
            "target_channel": dec.channel,
            "routing_rule_id": dec.rule_id,
            "routing_reason": dec.reason,
        },
    )


def _decision(label: str, p_no: float) -> GateDecision:
    return GateDecision(
        gate="subject_harm",
        subject_id="a1",
        label=label,
        probs={sh.YES: 1 - p_no, sh.NO: p_no, sh.UNKNOWN: 0.0},
        calibrated=False,
        model="m",
        probe_format="gemma4_turns_bos",
        question_version=sh.SUBJECT_HARM.question_version,
    )


class _Judge:
    def __init__(self, result: GateDecision | None = None, exc: Exception | None = None) -> None:
        self.result = result
        self.exc = exc
        self.calls: list[tuple[str, str, str, str]] = []

    async def __call__(
        self, article_id: str, title: str, summary: str, body: str
    ) -> GateDecision | None:
        self.calls.append((article_id, title, summary, body))
        if self.exc is not None:
            raise self.exc
        return self.result


async def _gate(
    signals: RoutingSignals,
    *,
    mode: str,
    judge: _Judge,
    axes: Mapping[str, str] | None = None,
) -> BriefingMessage:
    msg = _msg(signals)
    return await shr.gate_routing(
        msg,
        signals=signals,
        severity_axes=_DISRUPTION if axes is None else axes,
        body_text="本文",
        article_id="a1",
        mode=mode,
        judge=judge,
        route_fn=_route,
    )


# ---------- 宣言 ----------


def test_spec_is_registered_fast_tier_without_task_marker() -> None:
    assert sh.SUBJECT_HARM in GATES
    assert sh.SUBJECT_HARM_STEP is Step.SUBJECT_HARM_JUDGE
    assert STEP_REGISTRY[Step.SUBJECT_HARM_JUDGE].tier is Tier.FAST
    assert Step.SUBJECT_HARM_JUDGE not in TASK_MARKERS
    assert Step.SUBJECT_HARM_JUDGE.value in GEMMA4_FORMAT_STEPS
    assert sh.SUBJECT_HARM.positive == sh.NO
    assert sh.SUBJECT_HARM.on_unavailable == "fail_open"
    assert sh.SUBJECT_HARM.choices == (sh.YES, sh.NO, sh.UNKNOWN)


def test_shadow_event_is_allowlisted() -> None:
    assert sh.SHADOW_EVENT in SHADOW_EVENT_ALLOWLIST


@pytest.mark.parametrize(
    ("raw", "want"), [(None, "shadow"), ("0", "0"), ("shadow", "shadow"), ("1", "1"), ("x", "0")]
)
def test_mode(monkeypatch: pytest.MonkeyPatch, raw: str | None, want: str) -> None:
    if raw is None:
        monkeypatch.delenv(sh.MODE_ENV, raising=False)
    else:
        monkeypatch.setenv(sh.MODE_ENV, raw)
    assert sh.SUBJECT_HARM.mode() == want


# ---------- 入力 ----------


def test_body_head_cuts_at_paragraph_boundary() -> None:
    para = "あ" * 1500
    body = "\n\n".join([para, para, para])
    head = sh.body_head(body)
    assert head == f"{para}\n{para}"
    assert len(head) <= sh.BODY_HEAD_CHARS


def test_body_head_cuts_single_long_paragraph() -> None:
    assert sh.body_head("い" * 5000) == "い" * sh.BODY_HEAD_CHARS


def test_body_head_empty() -> None:
    assert sh.body_head("") == ""


def test_question_contains_inputs_and_choices() -> None:
    q = sh.SUBJECT_HARM.question(sh.subject_harm_inputs("見出し{x}", "要約", "段落1\n段落2"))
    assert "見出し: 見出し{x}" in q
    assert "要約: 要約" in q
    assert "本文の先頭:\n段落1\n段落2" in q
    for c in sh.SUBJECT_HARM.choices:
        assert f"{c}: " in q


# ---------- 配信 ----------


async def test_flag_zero_does_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(sh.MODE_ENV, raising=False)
    signals = _signals(jp_urgent=ju.BASIS_DISRUPTION)
    msg = _msg(signals)
    judge = _Judge(_decision(sh.NO, 0.9))
    out = await shr.apply_subject_harm_gate(
        msg,
        body_text="本文",
        feed_title="",
        severity_axes=_DISRUPTION,
        article_id="a1",
        judge=judge,
        route_fn=_route,
    )
    assert out is msg
    assert judge.calls == []


@pytest.mark.parametrize("mode", ["shadow", "1"])
async def test_non_alert_message_skips_signal_rebuild(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    # 関門が働くのは alert の記事だけ。それ以外は signals を作り直さずそのまま返す。
    monkeypatch.setenv(sh.MODE_ENV, mode)
    msg = _msg(_signals())
    msg.metadata["target_channel"] = "watch"

    rebuilt: list[int] = []

    def _count(*_a: Any, **_k: Any) -> RoutingSignals:
        rebuilt.append(1)
        return _signals()

    monkeypatch.setattr("src.pipeline.briefing.routing_signals_for", _count)
    judge = _Judge(_decision(sh.NO, 0.9))
    out = await shr.apply_subject_harm_gate(
        msg,
        body_text="本文",
        feed_title="",
        severity_axes=_DISRUPTION,
        article_id="a1",
        judge=judge,
        route_fn=_route,
    )
    assert out is msg
    assert judge.calls == []
    assert rebuilt == []


@pytest.mark.parametrize("mode", ["shadow", "1"])
async def test_yes_keeps_alert(mode: str) -> None:
    out = await _gate(
        _signals(jp_urgent=ju.BASIS_DISRUPTION), mode=mode, judge=_Judge(_decision(sh.YES, 0.1))
    )
    assert out.metadata["target_channel"] == "alert"


async def test_shadow_denied_keeps_alert_and_logs() -> None:
    with structlog.testing.capture_logs() as logs:
        out = await _gate(
            _signals(jp_urgent=ju.BASIS_DISRUPTION),
            mode="shadow",
            judge=_Judge(_decision(sh.NO, 0.8)),
        )
    assert out.metadata["target_channel"] == "alert"
    ev = next(e for e in logs if e["event"] == sh.SHADOW_EVENT)
    assert ev["article_id"] == "a1"
    assert ev["leg"] == shr.LEG_JP_URGENT
    assert ev["basis"] == ju.BASIS_DISRUPTION
    assert ev["p_no"] == 0.8
    assert ev["denied"] is True
    assert ev["channel"] == "alert"
    assert ev["would_channel"] == "japan_watch"
    assert ev["applied"] is False
    assert not any(k in ev for k in ("title", "summary", "body"))


async def test_flag_one_denied_goes_to_japan_watch() -> None:
    out = await _gate(
        _signals(jp_urgent=ju.BASIS_DISRUPTION), mode="1", judge=_Judge(_decision(sh.NO, 0.9))
    )
    assert out.metadata["target_channel"] == "japan_watch"
    assert out.metadata["routing_rule_id"] != "V2.alert_jp_urgent"


async def test_flag_one_when_alert_jp_urgent_not_in_property(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # ALERT_JP_URGENT が 0 / shadow なら property は空 → 規則は当たらず、関門は当て直しても同じ
    signals = _signals()
    judge = _Judge(_decision(sh.NO, 0.9))
    out = await _gate(signals, mode="1", judge=judge)
    assert judge.calls  # 足は _basis_for から立つので問いは当てる
    assert out.metadata["target_channel"] == "japan_watch"


@pytest.mark.parametrize("mode", ["shadow", "1"])
async def test_probe_exception_fails_open(mode: str) -> None:
    out = await _gate(
        _signals(jp_urgent=ju.BASIS_DISRUPTION), mode=mode, judge=_Judge(exc=RuntimeError("x"))
    )
    assert out.metadata["target_channel"] == "alert"


async def test_probe_unavailable_fails_open() -> None:
    out = await _gate(_signals(jp_urgent=ju.BASIS_DISRUPTION), mode="1", judge=_Judge(None))
    assert out.metadata["target_channel"] == "alert"


@pytest.mark.parametrize("mode", ["shadow", "1"])
async def test_no_leg_no_probe(mode: str) -> None:
    judge = _Judge(_decision(sh.NO, 0.9))
    small = {"confirmation": "confirmed", "impact": "data_exposure", "victim_size": "unknown"}
    out = await _gate(_signals(), mode=mode, judge=judge, axes=small)
    assert judge.calls == []
    assert out.metadata["target_channel"] == "japan_watch"


async def test_judge_receives_title_summary_body() -> None:
    judge = _Judge(_decision(sh.YES, 0.1))
    await _gate(_signals(jp_urgent=ju.BASIS_DISRUPTION), mode="shadow", judge=judge)
    assert judge.calls == [("a1", "A 社でシステム障害", "A 社の委託先 B 社でシステム障害", "本文")]


async def test_s3_leg_is_recorded_but_never_applied() -> None:
    signals = RoutingSignals(
        source="briefing",
        importance="high",
        article_type="breaking",
        severity="S3",
        severity_basis="large_magnitude",
        jp="affected",
        relevant=True,
    )
    msg = _msg(signals)
    assert msg.metadata["routing_rule_id"] == shr.S3_RULE_ID
    judge = _Judge(_decision(sh.NO, 0.95))
    small = {"confirmation": "confirmed", "impact": "data_exposure", "victim_size": "unknown"}
    with structlog.testing.capture_logs() as logs:
        out = await shr.gate_routing(
            msg,
            signals=signals,
            severity_axes=small,
            body_text="",
            article_id="a1",
            mode="1",
            judge=judge,
            route_fn=_route,
        )
    assert out.metadata["target_channel"] == "alert"
    ev = next(e for e in logs if e["event"] == sh.SHADOW_EVENT)
    assert ev["leg"] == shr.LEG_S3
    assert ev["would_channel"] == "alert"
    assert ev["applied"] is False


async def test_apply_swallows_signal_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(sh.MODE_ENV, "1")
    import src.pipeline.briefing as briefing

    def boom(*_: Any, **__: Any) -> RoutingSignals:
        raise RuntimeError("x")

    monkeypatch.setattr(briefing, "routing_signals_for", boom)
    msg = _msg(_signals(jp_urgent=ju.BASIS_DISRUPTION))
    out = await shr.apply_subject_harm_gate(
        msg,
        body_text="",
        feed_title="",
        severity_axes=_DISRUPTION,
        article_id="a1",
        judge=_Judge(_decision(sh.NO, 0.9)),
        route_fn=_route,
    )
    assert out is msg


async def test_judge_subject_harm_uses_runner(tmp_path: Any) -> None:
    from src.config_loader import AppConfig

    _CONFIG = cast("AppConfig", object())  # noqa: N806 — probe は config を読まない
    from src.semantic_gates.store import DecisionStore
    from src.storage.run_history import RunHistoryRepository

    store = DecisionStore(RunHistoryRepository(db_path=tmp_path / "t.db"))
    seen: list[str] = []

    async def probe(step: Step, question: str, choices: Any, **_: Any) -> dict[str, float]:
        seen.append(question)
        return {sh.YES: 0.2, sh.NO: 0.7, sh.UNKNOWN: 0.1}

    d = await sh.judge_subject_harm(
        "a1",
        "見出し",
        "要約",
        "本文",
        config=_CONFIG,
        store=store,
        model="m",
        probe=probe,
    )
    assert d is not None and d.label == sh.NO and not d.calibrated
    assert sh.is_denied(d) and sh.p_no(d) == pytest.approx(0.7)
    again = await sh.judge_subject_harm(
        "a1",
        "見出し",
        "要約",
        "本文",
        config=_CONFIG,
        store=store,
        model="m",
        probe=probe,
    )
    assert again is not None and again.cached
    assert len(seen) == 1
