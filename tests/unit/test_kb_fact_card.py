"""Stage 2 最小事実カード (`render_fact_card`) の単体テスト (KB-4-01 / M4・M-a)。"""

from __future__ import annotations

import pytest

from src.kb.fact_card import (
    FACT_CARD_HEADER,
    MAX_FACT_CARD_CHARS,
    is_fact_card_enabled_for_step,
    render_fact_card,
)
from src.kb.models import KBResolution, MergedEntity


def _ent(
    cluster_id: str,
    name: str,
    *,
    name_ja: str | None = None,
    name_en: str | None = None,
    kind: str = "organization",
    country: str | None = "US",
    sector: str | None = "technology",
    nisc: str | None = None,
    ci: bool = False,
    sources: frozenset[str] = frozenset({"wikidata"}),
) -> MergedEntity:
    return MergedEntity(
        cluster_id=cluster_id,
        entity_ids=(cluster_id,),
        entity_kind=kind,  # type: ignore[arg-type]
        canonical_name=name,
        canonical_name_ja=name_ja,
        canonical_name_en=name_en,
        country_iso=country,
        sector_canonical=sector,
        nisc_sector=nisc,
        is_critical_infra=ci,
        is_systemic_node=False,
        website_hosts=(),
        website_reg_domains=(),
        aliases=(),
        hq_lat=None,
        hq_lon=None,
        sources=sources,
    )


def _res(
    ent: MergedEntity,
    *,
    confidence: str = "high",
    query: str = "q",
) -> KBResolution:
    return KBResolution(
        query=query,
        norm_key=query.lower(),
        kind="entity",
        entity=ent,
        confidence=confidence,  # type: ignore[arg-type]
    )


def test_empty_and_low_confidence_returns_empty_string() -> None:
    """空・未解決・medium/low はヘッダごと空文字を返す。"""
    assert render_fact_card([]) == ""
    low = _res(_ent("wd:Q1", "Foo Corp"), confidence="medium")
    miss = KBResolution(query="Unknown", norm_key="unknown", kind="miss", confidence="low")
    assert render_fact_card([low, miss]) == ""


def test_deterministic_ordering_ignores_input_order() -> None:
    """CI > JP > kind_rank > cluster_id の単一決定的ソート鍵で入力順に依らず同一出力。"""
    tepco = _res(
        _ent(
            "wd:Q333519",
            "東京電力",
            name_ja="東京電力",
            name_en="TEPCO",
            country="JP",
            sector="energy",
            nisc="electricity",
            ci=True,
            sources=frozenset({"jp_ci_roster", "wikidata"}),
        )
    )
    jp_bank = _res(
        _ent(
            "wd:Q200",
            "テスト銀行",
            name_ja="テスト銀行",
            country="JP",
            sector="financial",
        )
    )
    us_org = _res(_ent("wd:Q100", "Acme Corp", name_en="Acme Corp", country="US"))
    prod = _res(
        _ent(
            "prod:ivanti:connect_secure",
            "Ivanti Connect Secure",
            kind="product",
            country=None,
            sector=None,
            sources=frozenset({"nvd_cpe"}),
        )
    )
    tier_c = KBResolution(
        query="株式会社サンプル工業",
        norm_key="サンプル工業",
        kind="country_only",
        country_only_iso="JP",
        matched_via="nta_sqlite",
        confidence="high",
    )

    out1 = render_fact_card(
        [tier_c, prod, us_org, jp_bank, tepco],
        product_vendors={"prod:ivanti:connect_secure": ("Ivanti", "US")},
    )
    out2 = render_fact_card(
        [tepco, jp_bank, us_org, prod, tier_c],
        product_vendors={"prod:ivanti:connect_secure": ("Ivanti", "US")},
    )
    assert out1 == out2
    assert len(out1) <= MAX_FACT_CARD_CHARS
    lines = out1.splitlines()
    assert lines[0] == FACT_CARD_HEADER
    assert "東京電力 (TEPCO)" in lines[1] and "重要インフラ(電力・energy)" in lines[1]
    assert "テスト銀行" in lines[2]
    assert "株式会社サンプル工業: 日本の登録法人 (確認済)" in lines[3]
    assert "Acme Corp" in lines[4]
    assert "Ivanti Connect Secure: 製品 (提供元: Ivanti / US)" in lines[5]


def test_max_chars_300_drops_whole_line_never_truncates_midline() -> None:
    """300 字超過・5 件超過時は行丸ごと落とし、途中切断しない。"""
    items = [
        _res(
            _ent(
                f"wd:Q{1000 + i}",
                f"非常に長い組織名称テスト株式会社第{i}事業本部エンティティ",
                name_ja=f"非常に長い組織名称テスト株式会社第{i}事業本部エンティティ",
                country="JP",
                sector="manufacturing",
            )
        )
        for i in range(8)
    ]
    card = render_fact_card(items)
    assert card != ""
    assert len(card) <= MAX_FACT_CARD_CHARS
    body_lines = card.splitlines()[1:]
    assert 1 <= len(body_lines) <= 5
    for line in body_lines:
        assert line.startswith("- ")
        assert line.endswith("製造")


def test_local_override_is_always_excluded() -> None:
    """M-a: local: エンティティや local_override 混入エンティティは 1 バイトも出ない。"""
    loc = _res(
        _ent(
            "local:secret_client",
            "機密クライアント株式会社",
            name_ja="機密クライアント株式会社",
            country="JP",
            sector="financial",
            sources=frozenset({"local_override"}),
        )
    )
    merged_with_local = _res(
        _ent(
            "wd:Q999",
            "公開企業",
            name_ja="公開企業",
            country="JP",
            sector="technology",
            sources=frozenset({"wikidata", "local_override"}),
        )
    )
    assert render_fact_card([loc, merged_with_local]) == ""


def test_step_flag_gating(monkeypatch: pytest.MonkeyPatch) -> None:
    """KB_PROMPT_FACT_CARD_STEPS の既定空・CSV 判定を確認。"""
    monkeypatch.delenv("KB_PROMPT_FACT_CARD_STEPS", raising=False)
    assert is_fact_card_enabled_for_step("severity_axes") is False

    monkeypatch.setenv("KB_PROMPT_FACT_CARD_STEPS", "severity_axes, judgment_classifier")
    assert is_fact_card_enabled_for_step("severity_axes") is True
    assert is_fact_card_enabled_for_step("judgment_classifier") is True
    assert is_fact_card_enabled_for_step("article_summary") is False
