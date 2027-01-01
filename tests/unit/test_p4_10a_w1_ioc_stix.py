"""P4-10a-W1: IOC 構文 SSoT・TLD 検証・articles.ioc_curation_ver・STIX 型直結の回帰テスト。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from src.cti.actor_normalizer import ActorAliasRegistry
from src.cti.iana_tlds import is_valid_domain_tld
from src.cti.ioc_extractor import (
    classify_ioc_value,
    extract_iocs,
    filter_llm_iocs,
    is_valid_ioc_domain,
    looks_like_filename,
)
from src.cti.stix.facts import facts_from_db
from src.cti.stix_from_briefing import briefing_to_stix_bytes
from src.pipeline.persistence import _persist_article_entities
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord
from src.tools.discord_publisher import BriefingIncident, BriefingMessage, Source


@pytest.mark.parametrize(
    "sample",
    [
        "PhotoCache_v1.4.2.59.exe",
        "ScreenConnect.ClientSetup.exe",
        "mh-vendors-1.a9062d7.js",
        "Fiber.Program.dll",
        "tpcp.tar.gz",
        "C_27098.NLS",
        "bundle.pkg",
        "xvd.service",
        "web.config",
        "uefi_eraser.efi",
        "zzzz_adlrt.pth",
        "nable_wrapper.pl",
        "install.sh",
        "nn.py",
        "payload.zip",
    ],
)
def test_multidot_and_single_dot_filenames_rejected(sample: str) -> None:
    assert looks_like_filename(sample) is True
    assert is_valid_ioc_domain(sample) is False
    assert classify_ioc_value(sample) is None
    assert filter_llm_iocs([sample]) == []


@pytest.mark.parametrize(
    "sample",
    [
        "blanco.solidity",
        "com.apple.updateservice.core",
        "com.apple.updateservice.plist",
        "com.lunex.explorer",
        "v7v.localn",
    ],
)
def test_non_iana_pseudo_domains_rejected(sample: str) -> None:
    assert is_valid_domain_tld(sample) is False
    assert is_valid_ioc_domain(sample) is False
    assert classify_ioc_value(sample) is None
    assert filter_llm_iocs([sample]) == []


@pytest.mark.parametrize(
    "sample",
    [
        "kodot75oc47rngrtmv3ogty4ry2o27qtd26htegm2lraci3szfjdxeyd.onion",
        "hidden.i2p",
        "malware.bit",
        "shop.bazar",
        "xn--evil-example.xn--p1ai",
        "c2-panel.site",
        "dropper.top",
        "exfil.cfd",
        "stage2.online",
        "callback.pro",
        "verify.windows-upgrade.app",
        "api.example.pl",
        "sub.evil.sh",
        "c2_node.evil-infra.com",
        "_dmarc.attacker-mail.org",
    ],
)
def test_valid_attacker_domains_special_tlds_and_dns_underscore_preserved(sample: str) -> None:
    assert is_valid_domain_tld(sample) is True
    assert is_valid_ioc_domain(sample) is True
    assert classify_ioc_value(sample) == "ioc_domain"
    assert filter_llm_iocs([sample]) == [sample]


def test_domain_regex_does_not_truncate_cctld_domains_but_keeps_sentence_period() -> None:
    text = (
        "Victim sites bsh[.]com[.]bh, vizagcitypolice.gov.in, and salvador.ba.gov.br were "
        "mentioned. Meanwhile attacker host evil-c2.net. was observed."
    )
    extracted = extract_iocs(text)
    assert "bsh.com" not in extracted.domains
    assert "vizagcitypolice.gov" not in extracted.domains
    assert "salvador.ba.gov" not in extracted.domains
    assert "evil-c2.net" in extracted.domains


def test_facts_from_db_curated_zero_ioc_never_resurrects_from_raw_body(tmp_path: Path) -> None:
    """M1/M2: ioc_curation_ver >= 1 で ioc_* が 0 件なら生本文から再抽出しない (TTP/CVE 維持)。"""
    repo = RunHistoryRepository(db_path=tmp_path / "stix_curated.db")
    run_id = repo.start_run(
        RunRecord(started_at=datetime(2027, 1, 1, 0, 0, tzinfo=UTC), pipeline="grok", dry_run=False)
    )
    aid = "grok:test:1#999"
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id=aid,
            url="https://x.com/example/status/999",
            title="Rhysida lists Greater Miami CVB",
            summary="Rhysida listed Greater Miami CVB on its leak site.",
            feed_title="@example",
            importance="medium",
            category="breach",
            status="posted",
            ioc_curation_ver=1,
        )
    )
    repo.update_article_body(
        aid,
        "Rhysida listed Greater Miami CVB (gmcvb[.]com) exploiting CVE-2026-9999 with T1190.",
        source="grok",
    )
    repo.add_article_entities(aid, [("victim_org", "Greater Miami CVB")])

    facts = facts_from_db(repo, aid)
    assert facts is not None
    assert facts.iocs == ()
    assert "CVE-2026-9999" in facts.cves
    assert "T1190" in facts.ttps


def test_facts_from_db_curated_preserves_non_33_tld_entities_directly(tmp_path: Path) -> None:
    """M3: 審査済記事の .site / .onion / .cfd は文字列再抽出を通さず型直結で STIX に出る。"""
    repo = RunHistoryRepository(db_path=tmp_path / "stix_non33.db")
    run_id = repo.start_run(
        RunRecord(started_at=datetime(2027, 1, 1, 0, 0, tzinfo=UTC), pipeline="rss", dry_run=False)
    )
    aid = "rss:https://blog.example.test/c2"
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id=aid,
            url="https://blog.example.test/c2",
            title="C2 infrastructure report",
            summary="Observed C2 domains.",
            feed_title="Test Blog",
            importance="high",
            category="malware",
            status="posted",
            ioc_curation_ver=1,
        )
    )
    repo.add_article_entities(
        aid,
        [
            ("ioc_domain", "directormanage.site"),
            ("ioc_domain", "abra-cadabra.cfd"),
            ("ioc_domain", "kodot75oc47rngrtmv3ogty4ry2o27qtd26htegm2lraci3szfjdxeyd.onion"),
        ],
    )

    facts = facts_from_db(repo, aid)
    assert facts is not None
    ioc_map = set(facts.iocs)
    assert ("domain", "directormanage.site") in ioc_map
    assert ("domain", "abra-cadabra.cfd") in ioc_map
    assert (
        "domain",
        "kodot75oc47rngrtmv3ogty4ry2o27qtd26htegm2lraci3szfjdxeyd.onion",
    ) in ioc_map


def test_briefing_to_stix_preserves_non_33_tlds_and_filters_incidents_and_filenames() -> None:
    """M3/M4: Discord STIX は .site/.top を保持し、ファイル名・出典・incidents ノイズを遮断。"""
    msg = BriefingMessage(
        title="Malware campaign against Acme Corp",
        bluf="C2 observed",
        importance="high",
        category="malware",
        summary="Attack targeting Acme Corp using C2 domains.",
        iocs=[
            "directormanage.site",
            "cctv-update.top",
            "PhotoCache_v1.4.2.59.exe",
            "C_27098.NLS",
            "blanco.solidity",
            "acme.com",
        ],
        mitre_techniques=["T1071.001"],
        incidents=[
            BriefingIncident(
                heading="Sub incident",
                body="Extra indicator",
                iocs=["evil-stage.cfd", "office.com", "acme.com"],
                ttps=[],
            )
        ],
        sources=[Source(title="Feed", url="https://news.example.test/post/1", language="en")],
        metadata={"article_type": "breaking", "victim_orgs": ["Acme Corp"]},
    )
    raw = briefing_to_stix_bytes(msg, registry=ActorAliasRegistry(actors=()), article_id="rss:1")
    assert raw is not None
    bundle = json.loads(raw.decode("utf-8"))
    patterns = [o.get("pattern", "") for o in bundle["objects"] if o.get("type") == "indicator"]
    joined = "\n".join(patterns)
    assert "directormanage.site" in joined
    assert "cctv-update.top" in joined
    assert "evil-stage.cfd" in joined
    assert "PhotoCache_v1.4.2.59.exe" not in joined
    assert "C_27098.NLS" not in joined
    assert "blanco.solidity" not in joined
    assert "office.com" not in joined
    assert "acme.com" not in joined


def test_persistence_saves_ioc_curation_ver_and_filters_non_iana_domains(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "persist_w1.db")
    run_id = repo.start_run(
        RunRecord(started_at=datetime(2027, 1, 1, 0, 0, tzinfo=UTC), pipeline="rss", dry_run=False)
    )
    aid = "rss:https://example.test/w1"
    msg = BriefingMessage(
        title="Test",
        bluf="b",
        importance="high",
        category="malware",
        summary="s",
        iocs=["evil.site", "PhotoCache_v1.4.2.59.exe", "blanco.solidity", "C_27098.NLS"],
        sources=[Source(title="Feed", url="https://example.test/w1", language="en")],
        metadata={"ioc_curation_ver": 1},
    )
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id=aid,
            url="https://example.test/w1",
            title=msg.title,
            summary=msg.summary,
            feed_title="Feed",
            importance="high",
            category="malware",
            status="posted",
            ioc_curation_ver=1,
        )
    )
    _persist_article_entities(dedup_repo=repo, article_id=aid, msg=msg)

    row = repo.get_article(aid)
    assert row is not None
    assert row.ioc_curation_ver == 1
    ents = repo.count_entities_for_articles([aid])
    assert set(ents.get("ioc_domain", {})) == {"evil.site"}
