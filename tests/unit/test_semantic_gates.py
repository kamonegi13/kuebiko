# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""意味の関門の登録簿 (src/semantic_gates/、2026-11-28) の単体テスト。"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from src.ops.shadow_event_sink import SHADOW_EVENT_ALLOWLIST
from src.semantic_gates import article_scope as sc
from src.semantic_gates import claim_direction as cd
from src.semantic_gates.registry import GATES, active_gates, missing_thresholds
from src.semantic_gates.runner import SHADOW_EVENT, decide
from src.semantic_gates.spec import gate_mode, input_sha, label_for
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


def test_question_versions_are_frozen() -> None:
    # 文面を変えると記録の鍵が変わる (古い目盛りを使わない)。変えるのは意図したときだけ —
    # 変えたら較正の標本を流し直し、この値も更新する
    assert sc.ARTICLE_SCOPE.question_version == "9d60d03a2d72"
    assert cd.CLAIM_DIRECTION.question_version == "155111942434"


def test_question_text_sha_is_frozen() -> None:
    q = sc.scope_question("見出し", "要約")
    assert hashlib.sha256(q.encode()).hexdigest()[:12] == "791e9c47b6a0"


def test_gates_use_fast_tier_small_probe_steps() -> None:
    for g in GATES:
        assert STEP_REGISTRY[g.step].tier is Tier.FAST
        assert len({c[0] for c in g.choices}) == len(g.choices)  # 先頭の字が互いに違う
        assert g.positive in g.choices
        assert g.on_unavailable in ("fail_open", "fail_closed") and g.unavailable_reason


def test_shadow_event_is_allowlisted() -> None:
    assert SHADOW_EVENT in SHADOW_EVENT_ALLOWLIST


@pytest.mark.parametrize(
    ("raw", "mode"), [(None, "0"), ("0", "0"), ("shadow", "shadow"), ("1", "1"), ("x", "0")]
)
def test_gate_mode(monkeypatch: pytest.MonkeyPatch, raw: str | None, mode: str) -> None:
    if raw is None:
        monkeypatch.delenv("X_GATE", raising=False)
    else:
        monkeypatch.setenv("X_GATE", raw)
    assert gate_mode("X_GATE") == mode


def test_question_does_not_interpret_braces_in_values() -> None:
    q = sc.scope_question("a {title} b", "{summary}")
    assert "a {title} b" in q and "要約: {summary}" in q


def test_label_for_threshold_and_argmax() -> None:
    probs = {sc.SINGLE: 0.5, sc.MULTI: 0.3, sc.NONE: 0.2}
    assert label_for(sc.ARTICLE_SCOPE, probs, None) == (sc.SINGLE, False)
    assert label_for(sc.ARTICLE_SCOPE, probs, 0.25) == (sc.MULTI, True)
    assert label_for(sc.ARTICLE_SCOPE, probs, 0.4) == (sc.SINGLE, True)


def test_scope_is_four_way_and_codes_are_stable() -> None:
    # 11-28 調整役の決定: 単一 / 一括 (1 つの発行元の複数の項目) / 複数 (独立した事案の束) / なし
    assert sc.ARTICLE_SCOPE.choices == (sc.SINGLE, sc.BULLETIN, sc.MULTI, sc.NONE)
    assert dict(sc.SCOPE_CODES) == {
        sc.SINGLE: "single",
        sc.BULLETIN: "bulletin",
        sc.MULTI: "multi",
        sc.NONE: "none",
    }
    # まとめの重要度の上限が読むのは「複数」だけ (しきい値は複数の確率に掛かる)
    assert sc.ARTICLE_SCOPE.positive == sc.MULTI


def test_bulletin_is_not_multi_under_threshold() -> None:
    probs = {sc.SINGLE: 0.1, sc.BULLETIN: 0.6, sc.MULTI: 0.25, sc.NONE: 0.05}
    assert label_for(sc.ARTICLE_SCOPE, probs, 0.5) == (sc.BULLETIN, True)
    assert label_for(sc.ARTICLE_SCOPE, probs, 0.2) == (sc.MULTI, True)


def test_registry_lists_only_enabled_gates(monkeypatch: pytest.MonkeyPatch) -> None:
    assert active_gates() == ()
    monkeypatch.setenv(sc.MODE_ENV, "shadow")
    assert active_gates() == (sc.ARTICLE_SCOPE,)
    # shadow の関門は切替の検査に入らない
    assert missing_thresholds("kuebiko-sft:s26r") == []
    monkeypatch.setenv(sc.MODE_ENV, "1")
    assert missing_thresholds("kuebiko-sft:s26r") == ["article_scope"]


# ---------- 判定と記録 ----------


async def test_decide_records_once_and_reuses(repo: RunHistoryRepository) -> None:
    store = DecisionStore(repo)
    probe = _FakeProbe({sc.SINGLE: 0.1, sc.MULTI: 0.8, sc.NONE: 0.1})
    inputs = {"title": "週報", "summary": "3 件のまとめ"}
    first = await decide(
        sc.ARTICLE_SCOPE, "a1", inputs, config=_CONFIG, store=store, model="m", probe=probe
    )
    again = await decide(
        sc.ARTICLE_SCOPE, "a1", inputs, config=_CONFIG, store=store, model="m", probe=probe
    )
    assert first is not None and again is not None
    assert first.label == sc.MULTI and not first.calibrated and not first.cached
    assert again.cached and again.label == sc.MULTI
    assert len(probe.calls) == 1
    # 入力が変われば問い直す
    await decide(
        sc.ARTICLE_SCOPE,
        "a1",
        {"title": "週報", "summary": "別の要約"},
        config=_CONFIG,
        store=store,
        model="m",
        probe=probe,
    )
    assert len(probe.calls) == 2


async def test_decide_unavailable_writes_nothing(repo: RunHistoryRepository) -> None:
    store = DecisionStore(repo)
    out = await decide(
        sc.ARTICLE_SCOPE,
        "a1",
        {"title": "t", "summary": "s"},
        config=_CONFIG,
        store=store,
        model="m",
        probe=_FakeProbe(None),
    )
    assert out is None
    assert sc.lookup_article_scope(["a1"], store=store, model="m") == {}


async def test_lookup_reads_records_without_llm(repo: RunHistoryRepository) -> None:
    store = DecisionStore(repo)
    probe = _FakeProbe({sc.SINGLE: 0.2, sc.MULTI: 0.1, sc.NONE: 0.7})
    await sc.judge_article_scope(
        "a2", "t", "s", config=_CONFIG, store=store, model="m", probe=probe, baseline="-"
    )
    got = sc.lookup_article_scope(["a2", "missing"], store=store, model="m")
    assert set(got) == {"a2"}
    assert sc.scope_code(got["a2"]) == "none" and got["a2"].baseline == "-"
    # 別のモデルの記録は使わない
    assert sc.lookup_article_scope(["a2"], store=store, model="other") == {}


def test_store_purges_old_rows(repo: RunHistoryRepository) -> None:
    old = DecisionStore(repo, now=datetime(2026, 1, 1, tzinfo=UTC))
    d = sc.ARTICLE_SCOPE
    from src.semantic_gates.spec import GateDecision

    dec = GateDecision(
        d.name, "a", sc.SINGLE, {sc.SINGLE: 1.0}, False, "m", "f", d.question_version
    )
    old.put(dec, input_sha(d, {"title": "t", "summary": "s"}))
    DecisionStore(repo, now=datetime(2026, 11, 28, tzinfo=UTC)).purge()
    assert DecisionStore(repo).latest(d.name, ["a"], "m", "f", d.question_version) == {}


# ---------- 記事の範囲の比べる辞書 ----------


def test_regex_scope_calls_production_detectors() -> None:
    weekly = sc.regex_scope(article_id="x", title="Weekly Threat Roundup #12")
    assert weekly.periodical_title and weekly.roundup_article and weekly.label == sc.MULTI
    leak = sc.regex_scope(article_id="rl_123", title="example victim")
    # 掲載の形は記録するが範囲の「複数」には数えない (1 件の掲載は範囲としては単一)
    assert leak.leak_form and leak.label == sc.BASELINE_NOT_MULTI
    single = sc.regex_scope(article_id="y", title="Vendor patches a critical flaw")
    assert not single.multi and single.label == sc.BASELINE_NOT_MULTI
    assert set(single.flags()) == {
        "periodical_title",
        "roundup_article",
        "digest",
        "leak_form",
        "recap_type",
    }


# ---------- 向き ----------


def test_direction_inputs_use_ontology_and_skip_non_directional() -> None:
    got = cd.direction_inputs("trend_worsening", "悪化している")
    assert got is not None and got["label"] == "悪化している" and got["description"]
    assert cd.direction_inputs("organized_state_op", "x") is None
    assert "trend_flat" in cd.DIRECTIONAL_HYPOTHESES


def test_word_table_baseline_matches_claim_guard() -> None:
    assert (
        cd.word_table_baseline("trend_worsening", "悪化を示す直接の証拠は乏しく、据え置く。")
        == cd.CONFLICT
    )
    assert cd.word_table_baseline("trend_worsening", "悪化している。") == cd.BASELINE_NO_CONFLICT


async def test_judge_claim_direction(repo: RunHistoryRepository) -> None:
    store = DecisionStore(repo)
    probe = _FakeProbe({cd.AGREE: 0.1, cd.CONFLICT: 0.85, cd.UNSTATED: 0.05})
    d = await cd.judge_claim_direction(
        "s#r1",
        "trend_worsening",
        "証拠は乏しく据え置く",
        config=_CONFIG,
        store=store,
        model="m",
        probe=probe,
    )
    assert d is not None and d.label == cd.CONFLICT and d.baseline == cd.CONFLICT
    assert "悪化している" in probe.calls[0]
    assert (
        await cd.judge_claim_direction(
            "s#r2", "organized_state_op", "x", config=_CONFIG, store=store, probe=probe
        )
        is None
    )


# ---------- 毎時の段 ----------


def _seed(repo: RunHistoryRepository) -> None:
    now = datetime.now(UTC).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute("INSERT INTO runs (id, started_at, pipeline) VALUES (1, ?, 'p')", (now,))
        for aid, title in (("a1", "Weekly Roundup #3"), ("a2", "Vendor fixes flaw")):
            conn.execute(
                "INSERT INTO articles (run_id, article_id, title, url, status, created_at, summary)"
                " VALUES (1, ?, ?, 'https://kuebiko.example/x', 'posted', ?, '要約')",
                (aid, title, now),
            )
        conn.execute(
            "INSERT INTO situation_revisions (situation_id, rev, claim, leading_hypothesis,"
            " confidence, delta_type, created_at) VALUES ('s', 1, '証拠は乏しい', 'trend_worsening',"
            " 'low', 'no_change', ?)",
            (now,),
        )


async def test_job_skips_without_touching_db_when_flags_off() -> None:
    from src.ui.services.semantic_gates_job import run_gates

    broken = MagicMock()
    broken._connect.side_effect = AssertionError("DB に触れた")
    assert await run_gates(broken, _CONFIG) == {"skipped": "flag_off"}


async def test_job_judges_candidates_once(
    repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.ui.services import semantic_gates_job as job

    _seed(repo)
    monkeypatch.setenv(sc.MODE_ENV, "shadow")
    monkeypatch.setenv(cd.MODE_ENV, "shadow")
    scope_probe = _FakeProbe({sc.SINGLE: 0.2, sc.MULTI: 0.7, sc.NONE: 0.1})
    dir_probe = _FakeProbe({cd.AGREE: 0.1, cd.CONFLICT: 0.8, cd.UNSTATED: 0.1})
    monkeypatch.setattr(sc, "probe_choice", scope_probe)
    monkeypatch.setattr(cd, "probe_choice", dir_probe)
    out = await job.run_gates(repo, _CONFIG)
    assert out["article_scope"]["judged"] == 2
    assert out["claim_direction"]["judged"] == 1
    again = await job.run_gates(repo, _CONFIG)
    assert again["article_scope"]["judged"] == 0 and len(scope_probe.calls) == 2
    store = DecisionStore(repo)
    got = sc.lookup_article_scope(["a1", "a2"], store=store)
    assert got["a1"].baseline == sc.MULTI and got["a2"].baseline == sc.BASELINE_NOT_MULTI
    rows = json.loads(json.dumps({k: v.label for k, v in got.items()}))
    assert rows == {"a1": sc.MULTI, "a2": sc.MULTI}


async def test_job_budget_defers(
    repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.ui.services import semantic_gates_job as job

    _seed(repo)
    monkeypatch.setenv(sc.MODE_ENV, "shadow")
    monkeypatch.setattr(sc, "probe_choice", _FakeProbe({sc.SINGLE: 1.0}))
    out = await job.run_gates(repo, _CONFIG, budget_seconds=0.0)
    assert out["article_scope"]["deferred"] == 2 and out["article_scope"]["judged"] == 0
