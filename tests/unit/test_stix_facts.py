"""配信添付 STIX (facts_from_briefing) と DB 版 (facts_from_db) の一致を固定する (SF-24)。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from src.cti.actor_normalizer import ActorAlias, ActorAliasRegistry
from src.cti.ioc_extractor import extract_iocs
from src.cti.stix.facts import facts_from_briefing, facts_from_db
from src.pipeline.persistence import _persist_article_entities
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord
from src.tools.discord_publisher import BriefingMessage, Source


def test_briefing_and_db_facts_agree_on_tools_and_victim_orgs(tmp_path: Path) -> None:
    """同じ記事の facts_from_briefing と facts_from_db が
    tool / malware / victim_org / 時刻で一致する。"""
    repo = RunHistoryRepository(db_path=tmp_path / "stix_facts.db")
    run_id = repo.start_run(
        RunRecord(
            started_at=datetime(2026, 12, 20, 1, 0, tzinfo=UTC), pipeline="rss", dry_run=False
        )
    )
    pub = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    created = datetime(2026, 12, 20, 1, 5, tzinfo=UTC)
    aid = "rss:https://example.test/sf24"
    msg = BriefingMessage(
        title="Example breach using Cobalt Strike and LockBit",
        bluf="summary",
        importance="high",
        category="breach",
        summary="Attack against Example Hospital using Cobalt Strike and LockBit.",
        iocs=["CVE-2026-1234"],
        mitre_techniques=["T1566.001"],
        sources=[Source(title="Example Feed", url="https://example.test/sf24", language="en")],
        metadata={
            "article_type": "incident",
            "malware_families": ["LockBit", "Cobalt Strike"],
            "tools": ["Mimikatz"],
            "victim_orgs": ["Example Hospital", "example hospital"],
            "published_at": pub.isoformat(),
            "created_at": created.isoformat(),
            "detected_actor_ids": ["apt28"],
        },
    )
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id=aid,
            url="https://example.test/sf24",
            title=msg.title,
            summary=msg.summary,
            feed_title="Example Feed",
            importance="high",
            category="breach",
            status="posted",
            published_at=pub,
            created_at=created,
        )
    )
    _persist_article_entities(dedup_repo=repo, article_id=aid, msg=msg)

    reg = ActorAliasRegistry(actors=(ActorAlias(id="apt28", canonical="APT28", nation="ru"),))
    extracted = extract_iocs(f"{msg.title}\n{msg.summary}\nCVE-2026-1234\nT1566.001")

    db_facts = facts_from_db(repo, aid)
    assert db_facts is not None
    brief_facts = facts_from_briefing(msg, extracted, article_id=aid, registry=reg)

    assert brief_facts.tools == db_facts.tools
    assert "Mimikatz" in brief_facts.tools
    assert brief_facts.malware == db_facts.malware
    assert "LockBit" in brief_facts.malware
    assert brief_facts.victim_orgs == db_facts.victim_orgs == ("Example Hospital",)
    assert brief_facts.published == db_facts.published
    assert brief_facts.created == db_facts.created


def test_recap_article_drops_victim_orgs_in_briefing_facts() -> None:
    """recap 記事では briefing 経路でも victim_orgs が落ちる (DB 保存と同じ契約)。"""
    msg = BriefingMessage(
        title="Weekly roundup",
        bluf="summary",
        importance="medium",
        category="breach",
        summary="Weekly recap",
        sources=[Source(title="Feed", url="https://example.test/recap", language="en")],
        metadata={
            "article_type": "recap",
            "victim_orgs": ["Example Corp"],
            "tools": ["Mimikatz"],
        },
    )
    reg = ActorAliasRegistry(actors=())
    brief_facts = facts_from_briefing(msg, extract_iocs(""), article_id="rss:recap", registry=reg)
    assert brief_facts.victim_orgs == ()
    assert brief_facts.tools == ("Mimikatz",)
