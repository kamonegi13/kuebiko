"""取得拒否 (host_blocked / access_denied) 時の決定論ガードのテスト (2026-12-25)。

LLM モックが概要に無い数字・対策・所見・構造化欄を返しても、
保存 (BriefingMessage / metadata) と Discord 文面のどちらにも出ないこと、
また通常記事・timeout 等の他理由 fallback は変わらないことを検証する。
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import jinja2
import pytest

from src.pipeline.briefing import _summarize_and_build
from src.pipeline.summary import MitreEvidence, SummaryEvidenceOutput, SummaryOutput
from src.tools.article_model import Article
from src.tools.discord_publisher import DiscordPublisher
from src.tools.host_block import ACCESS_DENIED_REASON, HOST_BLOCKED_REASON


@pytest.fixture(autouse=True)
def _legacy_flag_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUMMARY_ANALYST_NOTE", "1")


_NOW = datetime(2026, 12, 25, 9, 0, tzinfo=UTC)
_EXCERPT = (
    "西日本三菱自動車販売は2026年12月24日、Microsoft 365への不正アクセスにより、"
    "最大9,919件の個人情報が漏洩した恐れがあると公表しました。現在、影響範囲を..."
)
_TITLE = (
    "西日本三菱自動車販売、9,919件の個人情報漏洩の恐れ "
    "Microsoft 365に不正アクセス、奈良中央でもメール流出"
)


def _article(title: str = _TITLE, body: str = _EXCERPT) -> Article:
    return Article(
        id="rss:https://rocket-boys.co.jp/?p=54177",
        title=title,
        url="https://rocket-boys.co.jp/?p=54177",
        summary_html=f"<p>{body}</p>",
        published=_NOW,
        feed_title="Security News",
        feed_url="https://rocket-boys.co.jp/feed/",
    )


def _hallucinated_summary() -> SummaryEvidenceOutput:
    return SummaryEvidenceOutput(
        title_ja="勝手に書き換えた見出し1,311件",
        bluf="速やかにサーバーを隔離し、外部の専門機関と連携した。",
        importance="high",
        category="breach",
        summary=(
            "奈良中央の漏洩は1,311件。クレジットカード番号・購入履歴などは含まれていない。"
            "速やかにサーバーを隔離し、外部の専門機関と連携して調査中。"
        ),
        iocs=["evil-hallucinated.example.com", "https://bad.example.net/x"],
        mitre_techniques=["T1078", "T1566"],
        mitre_evidence=[
            MitreEvidence(technique="T1078", quote="認証情報が悪用された。"),
            MitreEvidence(technique="T1566", quote="不正アクセスにより、"),
        ],
        malware_families=["LockBit", "GhostLoader"],
        tools=["Microsoft 365", "Cobalt Strike"],
        analyst_note="自社システムへの侵入は確認されていない。",
        remediation="速やかにサーバーを隔離し、パスワードを変更してください。",
        victim_orgs=["西日本三菱自動車販売", "根拠のない株式会社"],
        victim_sector="製造",
        victim_country="JP",
        victim_city="奈良市",
        involved_countries=["US", "JP"],
        diamond={
            "socio_political": {"intent": "financial", "confidence": "high", "rationale": "推測"},
            "technical": "推測された技術軸",
        },
        event_date="2026-12-24",
        event_date_basis="disclosed",
        compromise_date="2026-11-01",
    )


class _FakeLLM:
    def __init__(self, out: SummaryOutput) -> None:
        self._out = out
        self.model = "fake-s"

    async def generate_structured(self, prompt: str, schema: type, **_kw: object) -> object:
        return self._out

    async def generate(self, prompt: str, **_kw: object) -> object:
        raise AssertionError("unexpected generate call")


def _template() -> jinja2.Template:
    return jinja2.Template("{{ article.title }}\n{{ body }}")


async def _run(
    *,
    reason: str | None,
    title: str = _TITLE,
    body: str = _EXCERPT,
    out: SummaryOutput | None = None,
) -> tuple[object, list[str]]:
    llm = _FakeLLM(out or _hallucinated_summary())
    with (
        patch(
            "src.cti.judgment_classifier.classify_judgment",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "src.cti.importance_v2_inline.classify_axes_inline",
            new=AsyncMock(return_value=({}, "")),
        ),
        patch(
            "src.pipeline.title_translation.ensure_japanese_title",
            new=AsyncMock(side_effect=lambda s, *_a, **_kw: s),
        ),
        patch(
            "src.pipeline.briefing._guard_repetition",
            new=AsyncMock(side_effect=lambda s, *_a, **_kw: s),
        ),
        patch("src.pipeline.briefing.record_summary_identifier_shadow"),
        patch("src.cti.actor_candidates.harvest_candidates", return_value=[]),
        patch("src.cti.victim_country_fill.infer_victim_country", return_value=None),
        patch(
            "src.pipeline.subject_harm_routing.apply_subject_harm_gate",
            new=AsyncMock(side_effect=lambda m, **_kw: m),
        ),
    ):
        msg = await _summarize_and_build(
            _article(title=title, body=body),
            body,
            llm,  # type: ignore[arg-type]
            _template(),
            body_source="feed_summary" if reason else "trafilatura",
            extraction_failure_reason=reason,
        )
    pub = DiscordPublisher(webhook_url="https://discord.example/hook", username="test")
    embeds = [
        pub._compose_description(msg),
        pub._build_compact_text(msg) if hasattr(pub, "_build_compact_text") else "",
    ]
    return msg, embeds


@pytest.mark.asyncio
@pytest.mark.parametrize("denied", [HOST_BLOCKED_REASON, ACCESS_DENIED_REASON])
async def test_denied_article_replaces_summary_and_strips_ungrounded_fields(denied: str) -> None:
    msg, embeds = await _run(reason=denied)
    meta = msg.metadata  # type: ignore[attr-defined]

    # 本文系は決定論差し替え
    assert msg.summary == _EXCERPT  # type: ignore[attr-defined]
    assert msg.bluf == ""  # type: ignore[attr-defined]
    assert msg.analyst_note is None  # type: ignore[attr-defined]
    assert "remediation" not in meta
    assert msg.title == _TITLE  # type: ignore[attr-defined]
    # importance と category は保持
    assert msg.importance == "high"  # type: ignore[attr-defined]
    assert msg.category == "breach"  # type: ignore[attr-defined]

    # 構造化欄: 根拠ありだけ残し、根拠なしは落とす
    assert meta.get("victim_orgs") == ["西日本三菱自動車販売"]
    assert "victim_sector_raw" not in meta
    assert "victim_sector_canonical" not in meta
    # 「西日本」が title に含まれるため JP は nation_gazetteer で裏付けあり
    assert meta.get("victim_country_iso") == "JP"
    assert "victim_city" not in meta
    assert "involved_country_isos" not in meta
    assert meta.get("tools") == ["Microsoft 365"]
    assert "malware_families" not in meta
    assert "socio_political_intent" not in meta
    assert "technical_axis_summary" not in meta
    assert meta.get("event_date") == "2026-12-24"
    assert "compromise_date" not in meta
    assert list(msg.iocs) == []  # type: ignore[attr-defined]
    assert list(meta.get("mitre_techniques") or []) == []

    # 保存・Discord 文面のどちらにも幻覚が出ない
    blob = f"{msg.title}\n{msg.summary}\n{msg.bluf}\n{msg.analyst_note}\n{meta}\n{' '.join(embeds)}"  # type: ignore[attr-defined]
    for hallucinated in (
        "1,311",
        "速やかにサーバーを隔離",
        "外部の専門機関と連携",
        "クレジットカード番号",
        "自社システムへの侵入は確認されていない",
        "evil-hallucinated.example.com",
        "GhostLoader",
        "LockBit",
        "Cobalt Strike",
        "根拠のない株式会社",
    ):
        assert hallucinated not in blob


@pytest.mark.asyncio
@pytest.mark.parametrize("other_reason", [None, "timeout"])
async def test_full_body_and_other_fallback_reasons_stay_unchanged(
    other_reason: str | None,
) -> None:
    msg, _ = await _run(reason=other_reason)
    meta = msg.metadata  # type: ignore[attr-defined]
    assert "1,311件" in msg.summary  # type: ignore[attr-defined]
    assert msg.analyst_note == "自社システムへの侵入は確認されていない。"  # type: ignore[attr-defined]
    assert "速やかにサーバーを隔離" in str(meta.get("remediation") or "")
    assert meta.get("socio_political_intent") == "financial"
    assert meta.get("victim_sector_raw") == "製造"
    assert meta.get("compromise_date") == "2026-11-01"


@pytest.mark.asyncio
async def test_denied_article_with_english_title_keeps_translated_title() -> None:
    en_title = "Example Corp suffers data breach affecting 500 users"
    en_body = "Example Corp confirmed a breach involving 500 users on 2026-12-20."
    out = _hallucinated_summary().model_copy(
        update={
            "title_ja": "Example Corp で 500 人影響の漏えい",
            "victim_orgs": ["Example Corp"],
            "event_date": "2026-12-20",
        }
    )
    msg, _ = await _run(reason=HOST_BLOCKED_REASON, title=en_title, body=en_body, out=out)
    assert msg.title == "Example Corp で 500 人影響の漏えい"  # type: ignore[attr-defined]
    assert msg.summary == en_body  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_denied_article_does_not_fill_victim_country_or_source_event_date() -> None:
    from src.cti.victim_country_fill import CountryFill

    out = _hallucinated_summary().model_copy(
        update={"victim_country": None, "event_date": None, "event_date_basis": None}
    )
    llm = _FakeLLM(out)
    with (
        patch("src.cti.judgment_classifier.classify_judgment", new=AsyncMock(return_value=None)),
        patch(
            "src.cti.importance_v2_inline.classify_axes_inline",
            new=AsyncMock(return_value=({}, "")),
        ),
        patch(
            "src.pipeline.title_translation.ensure_japanese_title",
            new=AsyncMock(side_effect=lambda s, *_a, **_kw: s),
        ),
        patch(
            "src.pipeline.briefing._guard_repetition",
            new=AsyncMock(side_effect=lambda s, *_a, **_kw: s),
        ),
        patch("src.pipeline.briefing.record_summary_identifier_shadow"),
        patch("src.cti.actor_candidates.harvest_candidates", return_value=[]),
        patch(
            "src.cti.victim_country_fill.infer_victim_country",
            return_value=CountryFill(iso="JP", rule="jp_suffix"),
        ),
        patch(
            "src.pipeline.subject_harm_routing.apply_subject_harm_gate",
            new=AsyncMock(side_effect=lambda m, **_kw: m),
        ),
    ):
        msg = await _summarize_and_build(
            _article(
                title="ベルク、78万件漏えい",
                body="ベルクはメールアドレスが漏洩したと公表しました。",
            ),
            "ベルクはメールアドレスが漏洩したと公表しました。",
            llm,  # type: ignore[arg-type]
            _template(),
            body_source="feed_summary",
            extraction_failure_reason=HOST_BLOCKED_REASON,
        )
    assert "victim_country_iso" not in msg.metadata
    assert "event_date" not in msg.metadata


def test_reprocess_passes_no_extraction_failure_reason() -> None:
    """遮断解除後の再取得経路は extraction_failure_reason を渡さず全文で再要約する。"""
    import inspect

    from src.pipeline.reprocess import reprocess_article_body

    src = inspect.getsource(reprocess_article_body)
    assert "extraction_failure_reason" not in src


@pytest.mark.asyncio
async def test_denied_article_uses_summary_output_without_mitre_evidence_and_caps_tokens() -> None:
    from src.pipeline.denied_body_grounding import DENIED_SUMMARY_MAX_TOKENS

    calls: list[tuple[type, dict[str, object]]] = []

    class _RecordingLLM:
        model = "kuebiko-sft:s27det28c"

        async def generate_structured(self, prompt: str, schema: type, **kw: object) -> object:
            calls.append((schema, dict(kw)))
            return _hallucinated_summary()

    with (
        patch("src.cti.judgment_classifier.classify_judgment", new=AsyncMock(return_value=None)),
        patch(
            "src.cti.importance_v2_inline.classify_axes_inline",
            new=AsyncMock(return_value=({}, "")),
        ),
        patch(
            "src.pipeline.title_translation.ensure_japanese_title",
            new=AsyncMock(side_effect=lambda s, *_a, **_kw: s),
        ),
        patch(
            "src.pipeline.briefing._guard_repetition",
            new=AsyncMock(side_effect=AssertionError("should not run")),
        ),
        patch("src.pipeline.briefing.record_summary_identifier_shadow"),
        patch("src.cti.actor_candidates.harvest_candidates", return_value=[]),
        patch(
            "src.pipeline.subject_harm_routing.apply_subject_harm_gate",
            new=AsyncMock(side_effect=lambda m, **_kw: m),
        ),
    ):
        await _summarize_and_build(
            _article(),
            _EXCERPT,
            _RecordingLLM(),  # type: ignore[arg-type]
            _template(),
            body_source="feed_summary",
            extraction_failure_reason=HOST_BLOCKED_REASON,
        )
    assert len(calls) == 1
    assert calls[0][0] is SummaryOutput
    assert calls[0][1].get("max_tokens") == DENIED_SUMMARY_MAX_TOKENS


def test_day_first_english_date_is_grounded() -> None:
    from src.pipeline.denied_body_grounding import is_date_grounded

    assert is_date_grounded("2026-12-11", "Disclosed on 11 December 2026 by NCSC.")
    assert is_date_grounded("2026-12-11", "On 11th of Dec, attackers targeted the host.")
    assert is_date_grounded("2026-09-05", "Incident began on 5 Sept.")


def test_day_first_with_other_year_is_not_grounded() -> None:
    from src.pipeline.denied_body_grounding import is_date_grounded

    assert not is_date_grounded("2026-12-11", "The earlier breach on 11 December 2024.")


def test_version_number_before_month_is_ignored() -> None:
    from src.pipeline.denied_body_grounding import is_date_grounded

    assert not is_date_grounded("2026-05-02", "Version 1.2 may expose credentials.")


def test_word_starting_like_a_month_is_ignored() -> None:
    from src.pipeline.denied_body_grounding import is_date_grounded

    assert not is_date_grounded("2026-03-05", "Expanding across 5 markets this quarter.")


def test_fill_uses_feed_text_not_llm_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    """JB-10: fill_denied_victim_country inspects feed_text, not summary.summary."""
    from src.pipeline.denied_body_grounding import fill_denied_victim_country
    from src.pipeline.summary import SummaryOutput

    monkeypatch.setenv("DENIED_DETERMINISTIC_FILL", "1")
    summary = SummaryOutput(
        title_ja="侵害報告",
        importance="high",
        category="breach",
        # LLM 要約には株式会社があるが、配信元概要 (feed_text) には無い
        summary="テスト株式会社が侵害された。",
        article_type="breaking",
        victim_orgs=[],
    )
    iso, raw = fill_denied_victim_country(
        summary,
        "Data breach reported",
        "An unnamed company disclosed a breach.",
        None,
        None,
        article_id="rss:jb10-1",
    )
    assert iso is None and raw is None

    iso2, raw2 = fill_denied_victim_country(
        summary,
        "不正アクセスについて",
        "サンプル株式会社は不正アクセスを公表した。",
        None,
        None,
        article_id="rss:jb10-2",
    )
    assert iso2 == "JP"
    assert raw2 == "inferred:jp_legal_form"


def test_shadow_does_not_change_values(monkeypatch: pytest.MonkeyPatch) -> None:
    """JB-10: shadow mode logs denied_victim_fill_shadow without modifying country."""
    from src.pipeline import denied_body_grounding as dbg
    from src.pipeline.summary import SummaryOutput

    monkeypatch.setenv("DENIED_DETERMINISTIC_FILL", "shadow")
    logged: list[tuple[str, dict[str, object]]] = []

    class _CapLog:
        def info(self, event: str, **kwargs: object) -> None:
            logged.append((event, kwargs))

    monkeypatch.setattr(dbg, "_log", _CapLog())
    summary = SummaryOutput(
        title_ja="不正アクセス",
        importance="high",
        category="breach",
        summary="summary",
        article_type="breaking",
        victim_orgs=["サンプル株式会社"],
    )
    iso, raw = dbg.fill_denied_victim_country(
        summary,
        "サンプル株式会社への不正アクセス",
        "サンプル株式会社が公表した。",
        None,
        None,
        article_id="rss:jb10-shadow",
    )
    assert iso is None and raw is None
    assert len(logged) == 1
    assert logged[0][0] == "denied_victim_fill_shadow"
    assert logged[0][1]["rule"] == "jp_legal_form"
    assert logged[0][1]["iso"] == "JP"
    assert logged[0][1]["safe"] is True


def test_only_safe_rules_apply(monkeypatch: pytest.MonkeyPatch) -> None:
    """JB-10: even in mode=1, non-safe rules (e.g. org_legal_suffix) only shadow-log."""
    from src.pipeline import denied_body_grounding as dbg
    from src.pipeline.summary import SummaryOutput

    monkeypatch.setenv("DENIED_DETERMINISTIC_FILL", "1")
    logged: list[tuple[str, dict[str, object]]] = []

    class _CapLog:
        def info(self, event: str, **kwargs: object) -> None:
            logged.append((event, kwargs))

    monkeypatch.setattr(dbg, "_log", _CapLog())
    summary = SummaryOutput(
        title_ja="Breach at Acme",
        importance="high",
        category="breach",
        summary="summary",
        article_type="breaking",
        victim_orgs=["Acme Pty Ltd"],
    )
    iso, raw = dbg.fill_denied_victim_country(
        summary,
        "Acme Pty Ltd discloses breach",
        "Acme Pty Ltd reported a data breach.",
        None,
        None,
        article_id="rss:jb10-au",
    )
    assert iso is None and raw is None
    assert len(logged) == 1
    assert logged[0][1]["rule"] == "org_legal_suffix"
    assert logged[0][1]["safe"] is False
