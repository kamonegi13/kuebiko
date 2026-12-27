"""開設時の seed の問いと E2 除外スイッチ (LEDGER_SEED_E2)。

事前登録 docs/replay_prereg/evidence_link_probe.md §9: seed の層で問い + しきい値が線 1 を満たした。
問いの文面・しきい値・形式は測定と同じ値で固定する。
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

import pytest

from src.assessment import seed_probe as sp
from src.assessment.assign_probe import assign_probe_question
from src.ops.shadow_event_sink import SHADOW_EVENT_ALLOWLIST
from src.tools.model_tiers import Step
from src.tools.probe_format import PROBE_FORMAT_GEMMA3, probe_format_for

CLAIM = "アクメ製作所は 11 月 26 日、社内サーバーへの不正アクセスを公表した。"
ANCHORS = frozenset({"victim_org:アクメ製作所", "involved_country:JP"})
S26R = "kuebiko-sft:s26r"


class _Repo:
    def __init__(self, n: int = 3) -> None:
        self.recs = {f"a{i}": SimpleNamespace(title=f"題{i}", summary=f"要約{i}") for i in range(n)}

    def get_articles_by_ids(self, ids: list[str]) -> Mapping[str, Any]:
        return {i: self.recs[i] for i in ids if i in self.recs}


class _Probe:
    def __init__(self, ps: Mapping[str, float | None]) -> None:
        self.ps = dict(ps)
        self.questions: list[str] = []

    async def __call__(self, step: Step, question: str, choices: tuple[str, ...], **_: Any) -> Any:
        assert step is Step.ASSIGN_EVIDENCE_JUDGE
        assert choices == ("Yes", "No")
        self.questions.append(question)
        title = question.split("見出し: ")[1].split("\n")[0]
        p = self.ps[title]
        return None if p is None else {"Yes": p, "No": 1 - p}


def _run(**kw: Any) -> Any:
    import asyncio

    base: dict[str, Any] = {
        "claim": CLAIM,
        "article_ids": ["a0", "a1", "a2"],
        "anchors": ANCHORS,
        "repo": _Repo(),
        "config": object(),
        "model": S26R,
    }
    base.update(kw)
    return asyncio.run(sp.run_seed_probe_shadow(**base))


def test_fixed_measurement_constants() -> None:
    assert sp.SEED_E2_ENV == "LEDGER_SEED_E2"
    assert sp.SEED_PROBE_EVENT == "ledger_seed_probe_shadow"
    assert sp.SEED_PROBE_THRESHOLDS == {S26R: 0.2018132270610754}
    assert sp.SEED_PROBE_STEP is Step.ASSIGN_EVIDENCE_JUDGE
    # 本番の形式は Gemma 3 (測定の主の書式)
    assert probe_format_for(Step.ASSIGN_EVIDENCE_JUDGE) == PROBE_FORMAT_GEMMA3


def test_question_text_is_pinned() -> None:
    q = assign_probe_question(
        situation_title="T", anchors=frozenset(), article_title="A", article_summary="S"
    )
    assert hashlib.sha256(q.encode()).hexdigest()[:16] == sp.SEED_PROBE_QUESTION_SHA


def test_event_is_in_shadow_allowlist() -> None:
    assert sp.SEED_PROBE_EVENT in SHADOW_EVENT_ALLOWLIST


def test_e2_flag_zero_keeps_all_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(sp.SEED_E2_ENV, "0")
    assert sp.seed_e2_enabled() is False
    e2_on = sp.seed_e2_enabled()
    applied = sp.apply_e2(["c1", "e1"], ["h1"], ("e1", "h1") if e2_on else ())
    assert applied.expanded == ("c1", "e1")
    assert applied.hist_ids == ("h1",)
    assert applied.removed_count == 0


def test_e2_default_removes_rejected_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(sp.SEED_E2_ENV, raising=False)
    assert sp.seed_e2_enabled() is True
    e2_on = sp.seed_e2_enabled()
    applied = sp.apply_e2(["c1", "e1"], ["h1"], ("e1", "h1") if e2_on else ())
    assert applied.expanded == ("c1",)
    assert applied.hist_ids == ()
    assert applied.removed_count == 2


def test_event_records_e2_applied(monkeypatch: pytest.MonkeyPatch) -> None:
    import structlog
    from structlog.testing import capture_logs

    with capture_logs() as logs:
        monkeypatch.setattr(sp, "_log", structlog.get_logger(sp.__name__))
        _run(probe=_Probe({"題0": 0.9, "題1": 0.1, "題2": 0.5}), e2_applied=False)
    ev = [x for x in logs if x["event"] == sp.SEED_PROBE_EVENT]
    assert len(ev) == 1
    assert ev[0]["e2_applied"] is False
    assert ev[0]["claim"] == CLAIM


def test_uses_measured_question_and_threshold() -> None:
    probe = _Probe({"題0": 0.9, "題1": 0.2018, "題2": 0.2019})
    res = _run(probe=probe)
    assert probe.questions[0] == assign_probe_question(
        situation_title=CLAIM, anchors=ANCHORS, article_title="題0", article_summary="要約0"
    )
    assert res.n_probed == 3
    assert res.would_drop == ("a1",)  # p < 0.2018132... の行だけ
    assert res.threshold == 0.2018132270610754


def test_unknown_model_records_probabilities_without_threshold() -> None:
    res = _run(probe=_Probe({"題0": 0.1, "題1": 0.1, "題2": 0.1}), model="other:model")
    assert res.threshold is None
    assert res.would_drop == ()
    assert res.n_probed == 3


def test_failures_are_counted_and_swallowed() -> None:
    class Boom(_Probe):
        async def __call__(
            self, step: Step, question: str, choices: tuple[str, ...], **k: Any
        ) -> Any:
            if "題1" in question:
                raise RuntimeError("down")
            return await super().__call__(step, question, choices, **k)

    res = _run(probe=Boom({"題0": 0.5, "題2": None}))
    assert res.n_probed == 1
    assert res.n_failed == 2  # 例外 1 + 判定不能 (None) 1
    assert res.probabilities == {"a0": 0.5}


def test_row_cap_and_run_deadline() -> None:
    ids = [f"a{i}" for i in range(sp.SEED_PROBE_MAX_ROWS + 5)]
    ps = {f"題{i}": 0.5 for i in range(len(ids))}
    res = _run(article_ids=ids, repo=_Repo(len(ids)), probe=_Probe(ps))
    assert res.n_probed == sp.SEED_PROBE_MAX_ROWS
    assert res.n_skipped == 5
    # 実行全体の期限が過ぎていれば 1 件も問わない
    res = _run(probe=_Probe({}), run_deadline=10.0, clock=lambda: 11.0)
    assert res.n_probed == 0
    assert res.n_skipped == 3


def test_logs_ids_and_probabilities_only(monkeypatch: pytest.MonkeyPatch) -> None:
    import structlog
    from structlog.testing import capture_logs

    with capture_logs() as logs:
        monkeypatch.setattr(sp, "_log", structlog.get_logger(sp.__name__))
        _run(probe=_Probe({"題0": 0.9, "題1": 0.1, "題2": 0.5}), situation_ref="cid1")
    ev = [x for x in logs if x["event"] == sp.SEED_PROBE_EVENT]
    assert len(ev) == 1
    blob = repr(ev[0])
    for text in ("題0", "要約0"):
        assert text not in blob
    assert ev[0]["claim"] == CLAIM
    assert ev[0]["e2_applied"] is True
    assert ev[0]["probabilities"] == {"a0": 0.9, "a1": 0.1, "a2": 0.5}
    assert ev[0]["would_drop_ids"] == ["a1"]
    assert ev[0]["rows"] == 3


def test_open_anchors_from_entities() -> None:
    # claim が強 entity を名指しする場合、claim に無い別記事の CVE は混ぜない
    ents = {"a0": {"victim_org:X社", "involved_country:JP"}, "a1": {"cve:CVE-2026-1"}}
    anchors = sp.seed_probe_anchors("X社の侵害", ["a0", "a1"], ents)
    assert anchors == frozenset({"victim_org:X社"})
    # 単一記事で claim に国が無い場合だけ記事の国を補う
    single = sp.seed_probe_anchors("X社の侵害", ["a0"], ents)
    assert single == frozenset({"victim_org:X社", "involved_country:JP"})


def test_open_anchors_drops_mismatched_victim_and_roundup_actors() -> None:
    ents = {
        "a0": {"victim_org:Thermalex, Inc.", "involved_country:US"},
        "a1": {
            "victim_org:Bank of Baroda",
            "actor:safepay",
            "involved_country:IN",
            "involved_country:BR",
        },
        "a2": {"actor:qilin", "actor:akira", "actor:anubis", "malware_family:Kairos"},
        "a3": {"cve:CVE-2026-111497", "involved_country:FR"},
    }
    anchors = sp.seed_probe_anchors(
        "米国 Thermalex, Inc. が Kairos 被害", ["a0", "a1", "a2", "a3"], ents
    )
    assert anchors == frozenset(
        {"victim_org:Thermalex, Inc.", "involved_country:US", "malware_family:Kairos"}
    )


def test_origins_cluster_wins_over_expanded_and_hist() -> None:
    o = sp.seed_origins(["c1"], ["c1", "e1"], ["e1", "h1"])
    assert o == {"c1": "cluster", "e1": "expanded", "h1": "past_context"}


@pytest.mark.parametrize(
    ("origin", "p", "cos", "keep"),
    [
        ("cluster", 0.0, 0.0, True),  # 塊は常に残す
        ("expanded", 0.15, 0.5, True),
        ("expanded", 0.1499, 0.9, False),
        ("past_context", 0.9, 0.4999, False),
        ("past_context", 0.9, None, True),  # cos 欠測は通す
    ],
)
def test_e2_rule(origin: str, p: float, cos: float | None, keep: bool) -> None:
    assert sp.e2_would_keep(origin, p, cos) is keep


def test_shadow_records_e2_counts_by_origin() -> None:
    probe = _Probe({"題0": 0.0, "題1": 0.9, "題2": 0.9})
    res = _run(
        probe=probe,
        origin_by_id={"a0": "cluster", "a1": "expanded", "a2": "past_context"},
        cos_by_id={"a1": 0.9, "a2": 0.1},
    )
    assert res.e2_kept == ("a0", "a1")
    assert res.e2_removed == ("a2",)
    assert res.e2_counts() == {
        "cluster": {"kept": 1, "removed": 0},
        "expanded": {"kept": 1, "removed": 0},
        "past_context": {"kept": 0, "removed": 1},
    }


def test_no_origin_means_no_e2() -> None:
    res = _run(probe=_Probe({"題0": 0.5, "題1": 0.5, "題2": 0.5}))
    assert res.e2_kept == () and res.e2_removed == ()


def test_claim_cosines_with_injected_embed() -> None:
    import asyncio

    import numpy as np

    class R:
        def load_summary_embeddings(self, ids: Any) -> dict[str, Any]:
            return {"a0": np.array([1.0, 0.0]), "a1": np.array([0.0, 1.0])}

    async def embed(texts: Any) -> list[Any]:
        return [np.array([1.0, 0.0], dtype=np.float32)]

    got = asyncio.run(sp.claim_cosines("c", ["a0", "a1", "a2"], R(), embed))
    assert got["a0"] == pytest.approx(1.0) and got["a1"] == pytest.approx(0.0)
    assert "a2" not in got


def test_apply_e2_removes_only_removed_ids_and_keeps_order() -> None:
    expanded = ["c1", "e1", "e2", "e3"]
    hist = ["h1", "h2"]
    out = sp.apply_e2(expanded, hist, removed=("e2", "h1", "zzz"))
    assert out.expanded == ("c1", "e1", "e3")
    assert out.hist_ids == ("h2",)
    assert out.removed_count == 2  # 実在した 2 件 (zzz は数えない)
    assert expanded == ["c1", "e1", "e2", "e3"]  # 入力は変えない


def test_apply_e2_without_removed_is_identity() -> None:
    out = sp.apply_e2(["a", "b"], ["h"], removed=())
    assert (out.expanded, out.hist_ids, out.removed_count) == (("a", "b"), ("h",), 0)
