# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""意味の関門の登録簿 (src/semantic_gates/、2026-11-28) の単体テスト。"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from src.ops.shadow_event_sink import SHADOW_EVENT_ALLOWLIST
from src.semantic_gates import subject_harm as sh
from src.semantic_gates.registry import GATES, active_gates, missing_thresholds
from src.semantic_gates.runner import SHADOW_EVENT, decide
from src.semantic_gates.spec import GateDecision, gate_mode, input_sha, label_for
from src.semantic_gates.store import DecisionStore
from src.storage.run_history import RunHistoryRepository
from src.tools.model_tiers import STEP_REGISTRY, Step, Tier

_CONFIG: Any = MagicMock()


class _FakeProbe:
    """確率を返す probe の代役。呼ばれた回数と問いを記録する。"""

    def __init__(self, probs: Mapping[str, float] | None) -> None:
        self.probs = None if probs is None else dict(probs)
        self.calls: list[str] = []

    async def __call__(self, step: Step, question: str, choices: tuple[str, ...], **_: Any) -> Any:
        self.calls.append(question)
        return self.probs


@pytest.fixture
def repo(tmp_path: Path) -> RunHistoryRepository:
    return RunHistoryRepository(db_path=tmp_path / "t.db")


@pytest.fixture(autouse=True)
def _flags_off(monkeypatch: pytest.MonkeyPatch) -> None:
    for g in GATES:
        monkeypatch.delenv(g.mode_env, raising=False)


# ---------- 宣言 ----------


def test_gates_use_fast_tier_small_probe_steps() -> None:
    from src.semantic_gates import claim_support as cs

    assert GATES == (sh.SUBJECT_HARM, cs.CLAIM_SUPPORT)
    for g in GATES:
        assert STEP_REGISTRY[g.step].tier is Tier.FAST
        assert len({c[0] for c in g.choices}) == len(g.choices)  # 先頭の字が互いに違う
        assert g.positive in g.choices
        assert g.on_unavailable in ("fail_open", "fail_closed") and g.unavailable_reason


def test_shadow_event_is_allowlisted() -> None:
    assert SHADOW_EVENT in SHADOW_EVENT_ALLOWLIST


@pytest.mark.parametrize(
    ("raw", "mode"), [(None, "shadow"), ("0", "0"), ("shadow", "shadow"), ("1", "1"), ("x", "0")]
)
def test_gate_mode(monkeypatch: pytest.MonkeyPatch, raw: str | None, mode: str) -> None:
    env_key = sh.SUBJECT_HARM.mode_env
    if raw is None:
        monkeypatch.delenv(env_key, raising=False)
    else:
        monkeypatch.setenv(env_key, raw)
    assert gate_mode(env_key) == mode


def test_label_for_threshold_and_argmax() -> None:
    probs = {sh.YES: 0.5, sh.NO: 0.3, sh.UNKNOWN: 0.2}
    assert label_for(sh.SUBJECT_HARM, probs, None) == (sh.YES, False)
    assert label_for(sh.SUBJECT_HARM, probs, 0.25) == (sh.NO, True)
    assert label_for(sh.SUBJECT_HARM, probs, 0.4) == (sh.YES, True)


def test_registry_lists_only_enabled_gates(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.semantic_gates import claim_support as cs

    monkeypatch.setenv(sh.SUBJECT_HARM.mode_env, "0")
    monkeypatch.setenv(cs.CLAIM_SUPPORT.mode_env, "0")
    assert active_gates() == ()
    monkeypatch.setenv(sh.MODE_ENV, "shadow")
    assert active_gates() == (sh.SUBJECT_HARM,)
    # shadow の関門は切替の検査に入らない
    assert missing_thresholds("kuebiko-sft:s26r") == []
    monkeypatch.setenv(sh.MODE_ENV, "1")
    assert missing_thresholds("kuebiko-sft:s26r") == ["subject_harm"]


# ---------- 判定と記録 ----------


async def test_decide_records_once_and_reuses(repo: RunHistoryRepository) -> None:
    store = DecisionStore(repo)
    probe = _FakeProbe({sh.YES: 0.8, sh.NO: 0.1, sh.UNKNOWN: 0.1})
    inputs = {"title": "侵入被害", "summary": "社内で被害を確認", "body_head": "本文冒頭"}
    first = await decide(
        sh.SUBJECT_HARM, "a1", inputs, config=_CONFIG, store=store, model="m", probe=probe
    )
    again = await decide(
        sh.SUBJECT_HARM, "a1", inputs, config=_CONFIG, store=store, model="m", probe=probe
    )
    assert first is not None and again is not None
    assert first.label == sh.YES and not first.calibrated and not first.cached
    assert again.cached and again.label == sh.YES
    assert len(probe.calls) == 1
    # 入力が変われば問い直す
    await decide(
        sh.SUBJECT_HARM,
        "a1",
        {"title": "侵入被害", "summary": "別の要約", "body_head": "本文冒頭"},
        config=_CONFIG,
        store=store,
        model="m",
        probe=probe,
    )
    assert len(probe.calls) == 2


async def test_decide_unavailable_writes_nothing(repo: RunHistoryRepository) -> None:
    store = DecisionStore(repo)
    out = await decide(
        sh.SUBJECT_HARM,
        "a1",
        {"title": "t", "summary": "s", "body_head": "b"},
        config=_CONFIG,
        store=store,
        model="m",
        probe=_FakeProbe(None),
    )
    assert out is None
    assert (
        store.latest(sh.SUBJECT_HARM.name, ["a1"], "m", "f", sh.SUBJECT_HARM.question_version) == {}
    )


def test_store_purges_old_rows(repo: RunHistoryRepository) -> None:
    old = DecisionStore(repo, now=datetime(2026, 1, 1, tzinfo=UTC))
    d = sh.SUBJECT_HARM
    dec = GateDecision(d.name, "a", sh.YES, {sh.YES: 1.0}, False, "m", "f", d.question_version)
    old.put(dec, input_sha(d, {"title": "t", "summary": "s", "body_head": "b"}))
    DecisionStore(repo, now=datetime(2026, 11, 28, tzinfo=UTC)).purge()
    assert DecisionStore(repo).latest(d.name, ["a"], "m", "f", d.question_version) == {}


# ---------- 毎時の段 ----------


async def test_job_skips_without_touching_db_when_flags_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.semantic_gates import claim_support as cs

    monkeypatch.setenv(sh.SUBJECT_HARM.mode_env, "0")
    monkeypatch.setenv(cs.CLAIM_SUPPORT.mode_env, "0")
    from src.ui.services.semantic_gates_job import run_gates

    broken = MagicMock()
    broken._connect.side_effect = AssertionError("DB に触れた")
    assert await run_gates(broken, _CONFIG) == {"skipped": "flag_off"}


async def test_job_succeeds_with_zero_candidates(
    repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """毎時バッチ対象の候補が 0 件でも失敗せず正常終了する (FL-08 8-1 / CT-04 向け枠維持)。"""
    from src.semantic_gates import claim_support as cs
    from src.ui.services.semantic_gates_job import run_gates

    monkeypatch.setenv(sh.MODE_ENV, "shadow")
    monkeypatch.setenv(cs.MODE_ENV, "0")
    res = await run_gates(repo, _CONFIG)
    assert res == {"subject_harm": {"judged": 0, "unavailable": 0, "failed": 0, "deferred": 0}}


def test_support_items_skip_judged_revisions(repo: RunHistoryRepository) -> None:
    """CT-04: _support_items は既に判定済みの revision を飛ばし未判定だけを返す。"""
    from src.semantic_gates.claim_support import CLAIM_SUPPORT, SUPPORTED
    from src.tools.model_tiers import resolve_step_model
    from src.tools.probe_format import probe_format_for
    from src.ui.services.semantic_gates_job import _support_items

    now_iso = datetime.now(UTC).isoformat()
    with repo._connect() as conn:
        conn.execute(
            "INSERT INTO situation_revisions"
            " (situation_id, rev, claim, leading_hypothesis, confidence, delta_type, created_at)"
            " VALUES ('s1', 1, '結論文1', 'h1', 'moderate', 'opened', ?),"
            "        ('s2', 1, '結論文2', 'h1', 'moderate', 'escalated', ?)",
            (now_iso, now_iso),
        )
        conn.execute(
            "INSERT INTO situation_evidence"
            " (situation_id, article_id, polarity, excerpt, added_at)"
            " VALUES ('s1', 'a1', 'supports', '抜粋1', ?),"
            "        ('s2', 'a2', 'supports', '抜粋2', ?)",
            (now_iso, now_iso),
        )
        revs = {
            str(r["situation_id"]): str(r["id"])
            for r in conn.execute("SELECT id, situation_id FROM situation_revisions").fetchall()
        }

    store = DecisionStore(repo)
    model = resolve_step_model(CLAIM_SUPPORT.step)
    fmt = probe_format_for(CLAIM_SUPPORT.step.value)
    store.put(
        GateDecision(
            gate=CLAIM_SUPPORT.name,
            subject_id=revs["s1"],
            label=SUPPORTED,
            probs={SUPPORTED: 0.9},
            calibrated=False,
            model=model,
            probe_format=fmt,
            question_version=CLAIM_SUPPORT.question_version,
        ),
        input_sha(CLAIM_SUPPORT, {"claim": "結論文1", "excerpts": "- 抜粋1"}),
    )

    items = _support_items(repo, store, _CONFIG)
    assert [sid for sid, _ in items] == [revs["s2"]]
