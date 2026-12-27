"""AN-07: 常設の問い収穫における CI 分野 (critical_infra 含む) の照合テスト。"""

from __future__ import annotations

from src.assessment.standing import _match_rules


def test_critical_infra_victim_matches_r2() -> None:
    """victim_sector='critical_infra' が国家系アクターの隣接動機 (R2) で収穫される。"""
    row = {
        "article_id": "art-ci-1",
        "intent": "disruption",
        "victim_country": "US",
        "victim_sector": "critical_infra",
    }
    rule = _match_rules(
        row,
        entity_keys={"actor:volt_typhoon"},
        nation="cn",
        nation_by_key={"volt_typhoon": "cn"},
        actor_only=True,
    )
    assert rule == "R2"
