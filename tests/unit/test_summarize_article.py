"""Tests for unified summarize_article guard chain and output shape logging (M8 / LM-01/01b/02)."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest

from src.pipeline import summarize as summarize_mod
from src.pipeline.summarize import SummarizeResult, log_summary_output_shape, summarize_article
from src.pipeline.summary import MitreEvidence, SummaryEvidenceOutput, SummaryOutput
from src.tools.llm_client import LLMStructuredOutputError
from src.tools.llm_truncation import note_hit_cap, note_observed, note_response_stats
from src.tools.model_registry import SUMMARY_CAPS_DEFAULT, summary_caps_for

_REPO_ROOT = Path(__file__).resolve().parents[2]
_REP_SENTENCE = "攻撃者は既知の脆弱性を悪用して認証を回避しました。"


def _make_summary(**overrides: Any) -> SummaryOutput:
    base: dict[str, Any] = {
        "title_ja": "テスト記事の見出し",
        "bluf": "要点を 1 文で述べます。",
        "importance": "medium",
        "category": "breach",
        "summary": "通常の要約文です。",
    }
    base.update(overrides)
    return SummaryOutput(**base)


class _ScriptedLLM:
    def __init__(
        self,
        steps: list[tuple[SummaryOutput | Exception, bool]],
        *,
        model: str = "kuebiko-sft:s27det28c",
    ) -> None:
        self.model = model
        self._steps = list(steps)
        self.calls: list[dict[str, Any]] = []

    async def generate_structured(
        self,
        prompt: str,
        *,
        schema: Any,
        think: bool = False,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> Any:
        self.calls.append(
            {
                "prompt": prompt,
                "schema": schema,
                "think": think,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }
        )
        outcome, hit_cap = self._steps.pop(0)
        note_observed()
        if hit_cap:
            note_hit_cap()
        if isinstance(outcome, Exception):
            raise outcome
        raw = outcome.model_dump_json()
        note_response_stats(len(raw), sum(1 for ch in raw if ch.isspace()))
        return outcome


def test_output_shape_log_has_no_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """LM-01: summary_output_shape logs only numbers/enums and never emits article text."""
    captured: list[tuple[str, dict[str, object]]] = []

    class _CapLog:
        def info(self, event: str, **kwargs: object) -> None:
            captured.append((event, kwargs))

    monkeypatch.setattr(summarize_mod, "_log", _CapLog())

    secret_tokens = [
        "SECRET_TITLE_TOKEN",
        "SECRET_SUMMARY_BODY",
        "SECRET_BLUF_SENTENCE",
        "SECRET_NOTE_TEXT",
        "SECRET_REMEDY_TEXT",
        "SECRET_QUOTE_EXCERPT",
        "secret-victim-corp.invalid",
        "SecretMalwareX",
    ]
    summary = SummaryEvidenceOutput(
        title_ja="SECRET_TITLE_TOKEN",
        bluf="SECRET_BLUF_SENTENCE",
        importance="high",
        category="breach",
        summary="SECRET_SUMMARY_BODY",
        analyst_note="SECRET_NOTE_TEXT",
        remediation="SECRET_REMEDY_TEXT",
        iocs=["secret-victim-corp.invalid"],
        mitre_techniques=["T1190"],
        mitre_evidence=[MitreEvidence(technique="T1190", quote="SECRET_QUOTE_EXCERPT")],
        malware_families=["SecretMalwareX"],
        tools=["PsExec"],
        victim_orgs=["SecretCorp"],
        victim_country="JP",
        involved_countries=["JP", "US"],
        pmesii_axes=["I-cyber"],
        routing_flags={"dedup_key": "secret-key"},
        diamond={"technical": "SECRET_TECH"},
    )

    payload = log_summary_output_shape(
        summary,
        article_id="rss:test-1",
        model="kuebiko-sft:s27det28c",
        denied=False,
        attempts=1,
        cap_hit=False,
        max_tokens=4096,
        raw_chars=500,
        ws_chars=50,
    )

    assert len(captured) == 1
    event_name, logged = captured[0]
    assert event_name == "summary_output_shape"
    assert logged == payload
    assert "len_technical_total" not in logged

    expected_keys = {
        "article_id",
        "model",
        "denied",
        "attempts",
        "cap_hit",
        "max_tokens",
        "raw_chars",
        "ws_ratio",
        "len_title_ja",
        "len_bluf",
        "len_summary",
        "len_analyst_note",
        "len_remediation",
        "n_iocs",
        "n_mitre",
        "n_malware",
        "n_tools",
        "n_victim_orgs",
        "n_countries",
        "n_pmesii",
        "n_mitre_evidence",
        "len_mitre_evidence",
        "len_routing_flags",
        "len_diamond",
    }
    assert set(logged.keys()) == expected_keys
    assert logged["raw_chars"] == 500
    assert logged["ws_ratio"] == 0.1
    assert logged["n_mitre_evidence"] == 1
    len_me = logged["len_mitre_evidence"]
    assert isinstance(len_me, int) and len_me > 0

    serialized = json.dumps(logged, ensure_ascii=False)
    for secret in secret_tokens:
        assert secret not in serialized


@pytest.mark.asyncio
async def test_denied_summary_runs_runaway_guard() -> None:
    """LM-02: 取得拒否記事も SummaryOutput + 2048 cap で暴走関門を通る。"""
    llm = _ScriptedLLM(
        [
            (_make_summary(summary=_REP_SENTENCE * 5), False),
            (_make_summary(summary="正常な概要要約です。"), False),
        ]
    )
    res = await summarize_article(
        llm,  # type: ignore[arg-type]
        "prompt",
        denied=True,
        think=False,
        article_id="a-denied",
        url="https://example.invalid/1",
    )
    assert isinstance(res, SummarizeResult)
    assert res.attempts == 2
    assert res.cap_hit is False
    assert res.summary.summary == "正常な概要要約です。"
    assert llm.calls[0]["schema"] is SummaryOutput
    assert llm.calls[0]["max_tokens"] == summary_caps_for(llm.model).denied == 2048
    assert llm.calls[1]["max_tokens"] == 2048


@pytest.mark.asyncio
async def test_cap_hit_without_repetition_triggers_retry() -> None:
    """LM-01b: 繰り返しが無くても上限に当たったら 1 回作り直す。"""
    llm = _ScriptedLLM(
        [
            (_make_summary(summary="途中で切れた要約"), True),
            (_make_summary(summary="収まった要約"), False),
        ]
    )
    res = await summarize_article(
        llm,  # type: ignore[arg-type]
        "prompt",
        denied=False,
        think=False,
        article_id="a-cap1",
        url="https://example.invalid/2",
    )
    assert res.attempts == 2
    assert res.cap_hit is False
    assert res.summary.summary == "収まった要約"
    assert llm.calls[1]["temperature"] is not None


@pytest.mark.asyncio
async def test_second_cap_hit_is_repaired_and_flagged(monkeypatch: pytest.MonkeyPatch) -> None:
    """LM-01b: 2 回目も上限に当たれば repair して cap_hit=True + warning。"""
    warnings: list[tuple[str, dict[str, Any]]] = []
    real_warn = summarize_mod._log.warning

    def _cap_warn(event: str, **kw: Any) -> Any:
        warnings.append((event, kw))
        return real_warn(event, **kw)

    monkeypatch.setattr(summarize_mod._log, "warning", _cap_warn)

    llm = _ScriptedLLM(
        [
            (_make_summary(summary=_REP_SENTENCE * 5), True),
            (_make_summary(summary=_REP_SENTENCE * 4), True),
        ]
    )
    res = await summarize_article(
        llm,  # type: ignore[arg-type]
        "prompt",
        denied=False,
        think=False,
        article_id="a-cap2",
        url="https://example.invalid/3",
    )
    assert res.attempts == 2
    assert res.cap_hit is True
    assert res.summary.summary == _REP_SENTENCE
    assert any(ev == "summary_cap_hit_used" for ev, _ in warnings)


@pytest.mark.asyncio
async def test_retry_parse_error_repairs_first_attempt() -> None:
    """2 回目が構造化出力エラーなら 1 回目を repair して返す。"""
    llm = _ScriptedLLM(
        [
            (_make_summary(summary=_REP_SENTENCE * 5), True),
            (LLMStructuredOutputError("bad json"), False),
        ]
    )
    res = await summarize_article(
        llm,  # type: ignore[arg-type]
        "prompt",
        denied=False,
        think=False,
        article_id="a-err",
        url="https://example.invalid/4",
    )
    assert res.attempts == 2
    assert res.cap_hit is True
    assert res.summary.summary == _REP_SENTENCE


@pytest.mark.asyncio
async def test_at_most_three_generations() -> None:
    """暴走/上限で作り直した場合、繰り返し関門で更に生成せず最大 3 回 (実測 2 回) 以内に収まる。"""
    eng_repeat = "The attacker exploited the edge appliance for initial access. " * 3
    llm = _ScriptedLLM(
        [
            (_make_summary(summary=_REP_SENTENCE * 5), False),
            (_make_summary(summary=eng_repeat), False),
            (_make_summary(summary="should never be called"), False),
        ]
    )
    res = await summarize_article(
        llm,  # type: ignore[arg-type]
        "prompt",
        denied=False,
        think=False,
        article_id="a-max3",
        url="https://example.invalid/5",
    )
    assert res.attempts <= 3
    assert len(llm.calls) == 2
    assert res.summary.summary.count("The attacker exploited") == 1


@pytest.mark.asyncio
async def test_five_clean_inputs_match_byte_for_byte() -> None:
    """通常入力 5 件で関門通過後の出力が元の SummaryOutput とバイト一致する。"""
    samples = [
        _make_summary(
            title_ja=f"記事見出し {i}",
            bluf=f"要点 {i}。",
            summary=f"具体的な事実の要約 {i}。",
            iocs=[f"CVE-2026-000{i}"],
        )
        for i in range(1, 6)
    ]
    for i, expected in enumerate(samples, start=1):
        llm = _ScriptedLLM([(expected, False)], model="gemma4:26b")
        res = await summarize_article(
            llm,  # type: ignore[arg-type]
            f"prompt-{i}",
            denied=False,
            think=False,
            article_id=f"art-{i}",
            url=f"https://example.invalid/art-{i}",
        )
        assert res.attempts == 1
        assert res.cap_hit is False
        assert res.summary.model_dump_json() == expected.model_dump_json()
        assert llm.calls[0]["max_tokens"] == SUMMARY_CAPS_DEFAULT.normal


def test_no_other_module_requests_summary_output() -> None:
    """SummaryOutput 系を schema として生成呼出するのは summarize.py と rubric preview だけ。"""
    allowed = {"src/pipeline/summarize.py", "src/ui/api/prompt_rubric.py"}
    offenders: list[str] = []
    for py_path in sorted((_REPO_ROOT / "src").rglob("*.py")):
        rel = py_path.relative_to(_REPO_ROOT).as_posix()
        if rel in allowed:
            continue
        tree = ast.parse(py_path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if not (
                isinstance(node.func, ast.Attribute) and node.func.attr == "generate_structured"
            ):
                continue
            src_seg = ast.unparse(node)
            if any(
                tok in src_seg
                for tok in ("SummaryOutput", "SummaryEvidenceOutput", "summary_schema_for")
            ):
                offenders.append(f"{rel}:{node.lineno}")
    assert offenders == [], f"summarize.py 以外で SummaryOutput を生成しています: {offenders}"
