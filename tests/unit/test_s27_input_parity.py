"""s27 切替の「学習時の入力 = 本番の入力」の本番側の部品 (印・登録・期限)。

s26r の印は変更前と同一。s27 だけ logprob の問いに pair_probe / geo_judge の印が付く。
"""

from __future__ import annotations

import json
from datetime import date

import httpx
import ollama
import pytest

from src.tools import model_registry as reg
from src.tools.decision_probe import probe_choice
from src.tools.model_tiers import Step
from src.tools.task_prefix import (
    is_prefix_trained,
    prefix_for,
    probe_prefix_for,
    with_task_prefix,
)

S26R = "kuebiko-sft:s26r"
S27 = "kuebiko-sft:s27"

#: 変更前 (2026-12-17) の prefix_for(step, s26r) の全 step の値。空文字は印なし
S26R_MARKERS: dict[str, str] = {
    "article_summary": "[task: summary]\n",
    "ioc_llm_verify": "[task: ioc_verify]\n",
    "judgment_classify": "[task: judgment]\n",
    "triage": "[task: triage]\n",
    "triage_geo_rescue": "",
    "geo_rescue_judge": "",
    "dedup_cluster_judge": "[task: dedup_judge]\n",
    "pair_judge": "[task: pair]\n",
    "event_kind": "[task: kind]\n",
    "severity_axes": "[task: axes]\n",
    "digest_deep_dive_select": "[task: deep_dive_select]\n",
    "digest_deep_dive": "[task: deep_dive]\n",
    "synthesis_detect": "[task: detect]\n",
    "detect_claim_write": "[task: detect_claim]\n",
    "pir_daily_focus": "[task: pir_focus]\n",
    "pir_llm_judge": "[task: pir]\n",
    "actor_sync": "",
    "relevance_jp_cascade": "",
    "thin_body_judge": "",
    "pir_focus_claim_judge": "",
    "assign_evidence_judge": "",
    "org_identity_judge": "[task: org_identity]\n",
    "article_scope_judge": "",
    "claim_direction_judge": "",
    "subject_harm_judge": "",
    "victim_record": "",
    "article_translate": "",
    "pir_compile": "",
    "selector_proposal": "",
    "precise_search": "",
    "assistant_chat": "",
    "synthesis_analysis": "[task: ach]\n",
    "ledger_ach_aux": "[task: ach_aux]\n",
    "synthesis_narrative": "[task: synthesis]\n",
    "event_news": "[task: event_news]\n",
    "discrepancy_check": "",
    "pir_spotlight": "[task: spotlight]\n",
    "embed": "",
}

#: s27 が s26r に加えて印を持つ step (s27 の教師が学習した課題)
S27_EXTRA: dict[str, str] = {
    "pir_focus_claim_judge": "[task: claim_support]\n",
    "article_scope_judge": "[task: article_scope]\n",
    "victim_record": "[task: victim_record]\n",
}


def test_s26r_markers_are_unchanged_for_every_step() -> None:
    actual = {s.value: prefix_for(s, S26R) for s in Step}

    assert actual == S26R_MARKERS


def test_s27_markers_are_s26r_plus_trained_extras() -> None:
    actual = {s.value: prefix_for(s, S27) for s in Step}

    assert actual == {**S26R_MARKERS, **S27_EXTRA}


def test_s27_org_identity_marker_enables_sft_judge_path() -> None:
    assert prefix_for(Step.ORG_IDENTITY_JUDGE, S27) == "[task: org_identity]\n"
    assert with_task_prefix("Q", Step.ORG_IDENTITY_JUDGE, S27) == "[task: org_identity]\nQ"


def test_s27_is_registered_like_s26r() -> None:
    a, b = reg.find_capability(S26R), reg.find_capability(S27)

    assert a is not None and b is not None
    assert is_prefix_trained(S27)
    for flag in ("slot", "task_prefix", "evidence_fields", "focus_v6", "new_task_markers"):
        assert getattr(a, flag) == getattr(b, flag)
    assert a.untrained_steps == b.untrained_steps


def test_resident_slots_are_s27_and_n21b_sft() -> None:
    assert reg.RESIDENT_SLOTS == {"S": "kuebiko-sft:s27det28c", "N": "kuebiko-sft:n21b_sft"}


def test_s26r_has_dated_resident_exception_after_two_slot_deadline() -> None:
    assert reg.RESIDENT_EXCEPTIONS[S26R] == date(2027, 2, 28)


def test_probe_marker_for_s27_only() -> None:
    assert probe_prefix_for(Step.PAIR_JUDGE, S27) == "[task: pair_probe]\n"
    assert probe_prefix_for(Step.GEO_RESCUE_JUDGE, S27) == "[task: geo_judge]\n"
    assert probe_prefix_for(Step.PAIR_JUDGE, S26R) == "[task: pair]\n"
    assert probe_prefix_for(Step.GEO_RESCUE_JUDGE, S26R) == ""
    assert probe_prefix_for(Step.THIN_BODY_JUDGE, S27) == ""
    # 生成の経路の印は変えない (対の判定を生成で行う経路は [task: pair] のまま)
    assert prefix_for(Step.PAIR_JUDGE, S27) == "[task: pair]\n"


@pytest.mark.parametrize(
    ("step", "marker"),
    [(Step.PAIR_JUDGE, "[task: pair_probe]\n"), (Step.GEO_RESCUE_JUDGE, "[task: geo_judge]\n")],
)
@pytest.mark.asyncio
async def test_probe_choice_sends_s27_marker(step: Step, marker: str) -> None:
    sent: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)["prompt"])
        lp = [
            {"token": "Yes", "logprob": -0.1, "top_logprobs": [{"token": "Yes", "logprob": -0.1}]}
        ]
        return httpx.Response(
            200,
            json={
                "model": S27,
                "created_at": "2026-12-17T00:00:00Z",
                "response": 'Yes"',
                "done": True,
                "logprobs": lp,
            },
        )

    class _Cfg:
        ollama_base_url = "http://localhost:11434"

    client = ollama.AsyncClient(
        host="http://localhost:11434", transport=httpx.MockTransport(handler)
    )
    await probe_choice(step, "質問", ("Yes", "No"), config=_Cfg(), client=client, model=S27)  # type: ignore[arg-type]

    assert len(sent) == 1
    assert marker + "質問" in sent[0]


def test_s27_uses_pir_focus_v63_and_s26r_stays_v62() -> None:
    """s27 の教師の SIR 別の要点は v6.3。本番が v6.2 の文面で s27 を呼ぶと学習時の入力とずれる。"""
    from src.digest import focus_v6

    assert focus_v6.uses_v63("kuebiko-sft:s27") is True
    assert focus_v6.uses_v63("kuebiko-sft:s27-tmp") is True
    assert focus_v6.uses_v63("kuebiko-sft:s26r") is False
