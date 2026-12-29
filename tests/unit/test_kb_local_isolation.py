"""私的上書き (`config/local/kb_overrides.yaml`) の完全隔離テスト (KB-1-05 / H12・M-a)。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from src.kb.collision import redact_entity_id
from src.kb.fact_card import render_fact_card, render_fact_card_for_mentions
from src.kb.models import ResolutionContext
from src.kb.provenance import record_provenance
from src.kb.resolver import KnowledgeResolver
from src.kb.store import KBStore
from src.storage.kb_schema import ensure_kb_schema


def test_local_override_isolated_from_exports_and_articles(tmp_path: Path) -> None:
    """H12 / M-a: local_override は allow_local_override=False で非漏えい、由来記録も拒否。"""
    ov_path = tmp_path / "kb_overrides.yaml"
    ov_path.write_text(
        "entities:\n"
        "  - id: secret_org\n"
        "    canonical_name: 秘密組織X\n"
        "    country_iso: JP\n"
        "    sector_canonical: financial\n"
        "    domains: [secret-internal.example]\n",
        encoding="utf-8",
    )
    store_local = KBStore(
        allow_local_overrides=True,
        local_overrides_path=ov_path,
        operators_loader=lambda: (),
    )
    resolver = KnowledgeResolver(store_local)

    # ローカル専用文脈では解決できる
    r_priv = resolver.resolve_org("秘密組織X")
    assert r_priv.kind == "entity" and r_priv.entity is not None
    assert r_priv.entity.has_local_override is True
    assert redact_entity_id(r_priv.entity.cluster_id) == "local:<redacted>"

    # Stage 2 最小事実カードにも local: エンティティは 1 バイトも出ない (M-a)
    assert render_fact_card([r_priv]) == ""
    assert render_fact_card_for_mentions(resolver, orgs=["秘密組織X"]) == ""

    # 地図 ORG_HQ / STIX 2.1 にも local: エンティティは 1 バイトも出ない (M-a)
    from src.cti.geocoder import Geocoder
    from src.cti.stix.objects import victim_org_object

    assert Geocoder.org_from_kb("秘密組織X", kb=resolver) is None
    stix_obj = victim_org_object("秘密組織X", kb=resolver)
    assert "local:" not in str(stix_obj)
    assert "external_references" not in stix_obj

    # 公開・STIX・ORG_HQ・articles 補完文脈 (allow_local_override=False) では 1 バイトも出ない
    r_pub = resolver.resolve_org("秘密組織X", ctx=ResolutionContext(allow_local_override=False))
    assert r_pub.kind == "miss" and r_pub.entity is None
    assert (
        resolver.resolve_domain("secret-internal.example", allow_local_override=False).kind
        == "miss"
    )

    # readonly 用ストア (allow_local_overrides=False) では最初からメモリに読まない
    store_ro = KBStore(
        allow_local_overrides=False,
        local_overrides_path=ov_path,
        operators_loader=lambda: (),
    )
    assert KnowledgeResolver(store_ro).resolve_org("秘密組織X").kind == "miss"

    # articles への provenance 書込も local_override を構造的に拒否する (M-a)
    con = sqlite3.connect(":memory:")
    ensure_kb_schema(con, dialect="sqlite")
    with pytest.raises(ValueError, match="local_override"):
        record_provenance(
            con,
            article_id="a1",
            consumer="victim_country",
            field="victim_country_iso",
            prev_value=None,
            new_value="JP",
            value_source="local_override",
            kb_rule="kb_org_high",
            snapshot_id="kb-test",
        )
