"""CT-05 別名ごとの照合条件 (alias_rules) のテスト。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.cti.actor_normalizer import ActorAlias, ActorAliasRegistry, AliasRule
from src.cti.subject_actor import resolve_actor_by_name


def _sandworm_registry() -> ActorAliasRegistry:
    actor = ActorAlias(
        id="sandworm",
        canonical="Sandworm",
        aliases=("APT44", "ELECTRUM"),
        alias_rules={
            "ELECTRUM": AliasRule(case_sensitive=True, requires_context=True),
        },
        mitre_group="G0034",
        associated_malware=("Industroyer",),
    )
    return ActorAliasRegistry(actors=(actor,))


def test_case_sensitive_alias_ignores_title_case() -> None:
    """case_sensitive な別名 ELECTRUM は財布ソフト Electrum (Title Case) に当たらない。"""
    reg = _sandworm_registry()
    assert reg.find("Electrum wallet users targeted by phishing campaign") is None
    assert reg.find_all("Electrum bitcoin wallet attack") == []
    assert reg.matched_names_for(reg.actors[0], "Electrum wallet") == ()


def test_requires_context_alias_needs_other_evidence() -> None:
    """requires_context な別名は大文字一致だけでは当たらず、同一性証拠の共起で当たる。"""
    reg = _sandworm_registry()
    # 大文字だが財布ソフト文脈 (同一性証拠なし) → 当たらない
    assert reg.find("ELECTRUM wallet vulnerability disclosed") is None
    # 大文字 + 関連マルウェア (E2 証拠) または隣接修飾 (E4/E5) → 当たる
    assert reg.find("ELECTRUM deployed Industroyer against grid") is not None
    assert reg.find("Threat group ELECTRUM targeted energy sector") is not None
    assert reg.matched_names_for(reg.actors[0], "ELECTRUM deployed Industroyer") == ("ELECTRUM",)


def test_failed_alias_does_not_hide_other_name() -> None:
    """条件に落ちた別名が先に出ても、同じアクターの別の有効な名前を隠さない。"""
    actor = ActorAlias(
        id="sandworm",
        canonical="ELECTRUM",
        aliases=("Sandworm", "APT44"),
        alias_rules={
            "ELECTRUM": AliasRule(case_sensitive=True, requires_context=True),
        },
    )
    reg = ActorAliasRegistry(actors=(actor,))
    # canonical の ELECTRUM は条件に落ちるが、後続の APT44 で正しく当たる
    found = reg.find("Electrum wallet news mentions APT44 operations")
    assert found is not None
    assert found.id == "sandworm"


def test_rule_for_unknown_alias_is_rejected() -> None:
    """all_names に存在しない鍵を alias_rules に書くと ValidationError (ValueError) になる。"""
    with pytest.raises(ValidationError, match="未知の別名"):
        ActorAlias(
            id="sandworm",
            canonical="Sandworm",
            aliases=("APT44",),
            alias_rules={"NONEXISTENT": AliasRule(case_sensitive=True)},
        )


def test_name_only_resolution_refuses_context_alias() -> None:
    """resolve_actor_by_name は requires_context 付きの別名単体では None を返す。"""
    reg = _sandworm_registry()
    assert resolve_actor_by_name("ELECTRUM", reg) is None
    assert resolve_actor_by_name("electrum", reg) is None
    # 通常の別名 APT44 は引き続き解決できる
    resolved = resolve_actor_by_name("APT44", reg)
    assert resolved is not None
    assert resolved.id == "sandworm"


def test_production_yaml_applies_electrum_rule() -> None:
    """config/cti/actor_aliases.yaml の sandworm.ELECTRUM に大文字一致+文脈条件が付いている。"""
    from src.cti.actor_normalizer import load_actor_aliases

    reg = load_actor_aliases()
    sandworm = reg.by_id("sandworm")
    assert sandworm is not None
    rule = sandworm.alias_rules.get("ELECTRUM")
    assert rule is not None
    assert rule.case_sensitive is True
    assert rule.requires_context is True
    assert reg.find("Electrum wallet phishing steals Bitcoin") is None
    assert reg.find("ELECTRUM wallet phishing steals Bitcoin") is None
    assert reg.find("ELECTRUM deployed Industroyer2") is not None
