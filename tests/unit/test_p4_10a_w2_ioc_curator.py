"""P4-10a-W2: IOC 単一キュレーション関門・本文実在チェック・_HOSTING_CUE 近傍化の回帰テスト。"""

from __future__ import annotations

from typing import Any

import pytest

from src.cti.ioc_curator import CURATION_VERSION, curate_article_iocs
from src.cti.ioc_llm_verifier import IocDecision, IocVerifyOutput
from src.cti.ioc_victim_filter import has_hosting_cue, is_victim_own_host


class _FakeVerifyLLM:
    """指定した値を DROP する検証用 Fake LLMClient。"""

    def __init__(self, drop_values: set[str], *, fail: bool = False) -> None:
        self.drop_values = {v.lower() for v in drop_values}
        self.fail = fail
        self.seen_prompts: list[str] = []

    async def generate_structured(self, prompt: str, **_: Any) -> IocVerifyOutput:
        self.seen_prompts.append(prompt)
        if self.fail:
            raise RuntimeError("simulated verifier timeout")
        decisions: list[IocDecision] = []
        for line in prompt.splitlines():
            if ". type=" not in line or " value='" not in line:
                continue
            idx_str, rest = line.split(". type=", 1)
            if not idx_str.strip().isdigit():
                continue
            val = rest.split(" value='", 1)[1].split("'", 1)[0]
            action = "drop" if val.lower() in self.drop_values else "keep"
            decisions.append(
                IocDecision(
                    id=int(idx_str.strip()),
                    action=action,  # type: ignore[arg-type]
                    reason="test_drop" if action == "drop" else "test_keep",
                )
            )
        return IocVerifyOutput(decisions=decisions)


@pytest.mark.asyncio
async def test_verifier_drops_are_never_reinjected_by_summary_iocs() -> None:
    """欠陥 1 根治: verifier が DROP した被害組織・共有基盤は summary.iocs にあっても復活しない。"""
    llm = _FakeVerifyLLM({"gmcvb.com", "dbridge.com.cn", "ethereum-sepolia-rpc.publicnode.com"})
    body = (
        "Leak post lists Greater Miami CVB (gmcvb[.]com) and Dalian BJB (dbridge[.]com[.]cn). "
        "Also queried ethereum-sepolia-rpc.publicnode.com and C2 evil-c2.site."
    )
    res = await curate_article_iocs(
        body=body,
        summary_iocs=[
            "gmcvb.com",
            "dbridge.com.cn",
            "ethereum-sepolia-rpc.publicnode.com",
            "evil-c2.site",
        ],
        article_id="grok:test:1",
        verify_llm=llm,  # type: ignore[arg-type]
    )
    assert res.curation_ver == CURATION_VERSION
    assert res.degraded is False
    assert res.extracted.domains == ("evil-c2.site",)
    assert res.flat_iocs == ["evil-c2.site"]


@pytest.mark.asyncio
async def test_summary_iocs_hallucinations_dropped_by_grounding_before_llm() -> None:
    """M6: 本文・リンク先に実在しない summary.iocs 幻覚は LLM 審査前に決定論で落ちる。"""
    llm = _FakeVerifyLLM(set())
    body = "Malware contacted zsvvverty.site for stage2."
    res = await curate_article_iocs(
        body=body,
        summary_iocs=[
            "zsvvverty.site",
            "zsvvvertyy.site",
            "zsvvvertyyyyyy.site",
            "cf5c930843e87427444688438383838383838383",
        ],
        article_id="rss:hallucination",
        verify_llm=llm,  # type: ignore[arg-type]
    )
    assert res.extracted.domains == ("zsvvverty.site",)
    assert res.extracted.sha1 == ()
    assert len(llm.seen_prompts) == 1
    assert "zsvvvertyyyyyy.site" not in llm.seen_prompts[0]


@pytest.mark.asyncio
async def test_link_text_adds_non_url_iocs_only_and_preserves_rb_url_policy() -> None:
    """M7: URL 許可集合は body のみ。link_text は非 URL 候補の抽出・文脈根拠に限定。"""
    llm = _FakeVerifyLLM(set())
    body = "New Lazarus campaign report: https://evil-drop.c2-host.xyz/stage1.bin"
    link_text = (
        "Full breakdown at https://ref-blog.example.org/post shows C2 directormanage.site "
        "and shared host office.com."
    )
    res = await curate_article_iocs(
        body=body,
        link_text=link_text,
        summary_iocs=["https://ref-blog.example.org/post", "directormanage.site", "office.com"],
        article_url="https://x.com/researcher/status/1",
        article_id="grok:link",
        verify_llm=llm,  # type: ignore[arg-type]
    )
    assert res.extracted.urls == ("https://evil-drop.c2-host.xyz/stage1.bin",)
    assert res.extracted.domains == ("directormanage.site",)
    # office.com は pre-filter で落ち、LLM 候補として渡されない
    assert "value='office.com'" not in llm.seen_prompts[0]


@pytest.mark.asyncio
async def test_cve_separation_and_contract8_degradation_on_verifier_failure() -> None:
    """M8: verifier 失敗時は本文決定論分のみ残し summary 単独分を落とす (CVE は分離維持)。"""
    llm = _FakeVerifyLLM(set(), fail=True)
    body = "Exploited CVE-2026-44444 with C2 alpha-c2.com and fallback beta-c2.site."
    res = await curate_article_iocs(
        body=body,
        summary_iocs=["CVE-2026-44444", "beta-c2.site", "alpha-c2.com"],
        article_id="rss:degraded",
        verify_llm=llm,  # type: ignore[arg-type]
    )
    assert res.degraded is True
    assert res.curation_ver == 0
    # body regex 抽出分は残るが、summary 単独 (.site は 33 TLD 外) は縮退時に落とす
    assert "alpha-c2.com" in res.extracted.domains
    assert "beta-c2.site" not in res.extracted.domains
    assert "CVE-2026-44444" in res.extracted.cves


def test_hosting_cue_drops_ransomware_supply_chain_risk_and_negated_tamper() -> None:
    """P4-10a-W2: リーク記事のサプライチェーンリスク・否定文改ざんは被害組織除外を邪魔しない。"""
    pitt_summary = (
        "恐喝グループ Redwire が Pitt Ohio (pittohio[.]com) をリークサイトに掲載。"
        "流出データはサプライチェーン詐欺、BEC、貨物横領の計画に悪用される可能性がある。"
    )
    towa_summary = (
        "BlackNevas が Towa Elex Co., Ltd. (towaelex[.]co[.]jp) をリークサイトに掲載。"
        "サプライチェーン上のリスク、運用上のリスクが生じうると評価している。"
    )
    entouch_summary = (
        "東邦HDは子会社エンタッチ (data.entouch.jp) への不正アクセスを公表。"
        "同社はデータの暗号化・改ざん・消去は発生していないと説明している。"
    )
    assert is_victim_own_host(
        "pittohio.com", victim_orgs=["Pitt Ohio"], context_texts=(pitt_summary,)
    )
    assert is_victim_own_host(
        "towaelex.co.jp", victim_orgs=["Towa Elex Co., Ltd."], context_texts=(towa_summary,)
    )
    assert is_victim_own_host(
        "data.entouch.jp", victim_orgs=["enTouch"], context_texts=(entouch_summary,)
    )


def test_hosting_cue_protects_real_watering_hole_and_skimmer_sites() -> None:
    """P4-10a-W2: 真の改ざん・スキマー・水飲み場被害サイトは保護する。"""
    dearfoams = (
        "悪性コードが dearfoams[.]com を被害組織として名指し、GTM 経由で改ざんファイル読み込み"
    )
    westkiss = "WebRTC悪用のスキマーが westkiss.com などの決済ページに設置されカード情報を窃取"
    darksword = "ハッカーがニュースサイト khaleejtimes.com に水飲み場型で DarkSword を配布"
    assert (
        is_victim_own_host(
            "dearfoams.com", victim_orgs=["dearfoams[.]com"], context_texts=(dearfoams,)
        )
        is None
    )
    assert has_hosting_cue(westkiss, host="westkiss.com") is True
    assert has_hosting_cue(darksword, host="khaleejtimes.com") is True
    assert has_hosting_cue("supply chain compromise") is True
