"""共有 STIX SDO が記事ごとの値で揺れないことを固定する (SF-31)。"""

from __future__ import annotations

from typing import Any

from src.cti.actor_normalizer import ActorAlias, ActorAliasRegistry
from src.cti.stix.article import ArticleFacts, build_article_bundle
from src.cti.stix.core import EXTENSION_ID, REFERENCE_TS
from tests.unit.stix_validation import assert_extensions_match_schema, assert_valid_stix


def _registry() -> ActorAliasRegistry:
    return ActorAliasRegistry(
        actors=(
            ActorAlias(
                id="apt28",
                canonical="APT28",
                aliases=("Fancy Bear",),
                nation="ru",
                mitre_group="G0007",
            ),
        )
    )


def test_same_id_has_same_content_across_articles() -> None:
    """別々の記事から生成された同じ id の共有オブジェクトが 1 バイトも違わないこと。"""
    reg = _registry()
    b1 = build_article_bundle(
        ArticleFacts(
            article_id="rss:https://example.test/a1",
            title="Article 1",
            url="https://example.test/a1",
            feed_title="Feed A",
            summary="Summary 1",
            created="2026-12-01T00:00:00.000Z",
            published="2026-12-01T00:00:00.000Z",
            importance="high",
            category="apt",
            subject_actor_ids=("apt28",),
            subject_source="title",
            malware=("LockBit", "CustomMalware"),
            tools=("Cobalt Strike", "MyTool"),
            iocs=(("ipv4", "203.0.113.5"),),
            victim_orgs=("Example  Corp",),
            victim_sector="government",
            intent="espionage",
        ),
        reg,
    )
    b2 = build_article_bundle(
        ArticleFacts(
            article_id="rss:https://example.test/a2",
            title="Article 2",
            url="https://example.test/a2",
            feed_title="Feed B",
            summary="Summary 2",
            created="2026-12-15T12:00:00.000Z",
            published="2026-12-14T06:00:00.000Z",
            importance="medium",
            category="apt",
            subject_actor_ids=("apt28",),
            subject_source="title",
            malware=("lockbit", "custommalware"),
            tools=("cobalt strike", "mytool"),
            iocs=(("ipv4", "203.0.113.5"),),
            victim_orgs=("example corp",),
            victim_sector="financial",
            intent="disruption",
        ),
        reg,
    )

    assert_valid_stix(b1)
    assert_valid_stix(b2)
    assert_extensions_match_schema(b1)
    assert_extensions_match_schema(b2)

    by_id_1: dict[str, dict[str, Any]] = {x["id"]: x for x in b1["objects"]}
    by_id_2: dict[str, dict[str, Any]] = {x["id"]: x for x in b2["objects"]}
    shared_ids = sorted(set(by_id_1) & set(by_id_2))
    assert shared_ids
    for oid in shared_ids:
        assert by_id_1[oid] == by_id_2[oid], f"共有オブジェクト {oid} の中身が記事ごとに違う"

    # primary_motivation は actor SDO ではなく report の kuebiko 拡張へ移った
    actors = [x for x in b1["objects"] if x["type"] == "intrusion-set"]
    assert actors and all("primary_motivation" not in a for a in actors)
    rep1_ext = next(x for x in b1["objects"] if x["type"] == "report")["extensions"][EXTENSION_ID]
    rep2_ext = next(x for x in b2["objects"] if x["type"] == "report")["extensions"][EXTENSION_ID]
    assert rep1_ext["primary_motivation"] != rep2_ext["primary_motivation"]

    # indicator の valid_from は固定の REFERENCE_TS
    ind1 = next(x for x in b1["objects"] if x["type"] == "indicator")
    assert ind1["valid_from"] == REFERENCE_TS
    assert ind1["created"] == REFERENCE_TS
