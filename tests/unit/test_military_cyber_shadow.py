"""軍事・防衛サイバー PIR (案 1) shadow 候補ゲートと Lane B ルーティングの単体テスト。"""

from __future__ import annotations

from src.cti.router import get_source_quality
from src.cti.routing_rules import evaluate_routing_rules
from src.cti.routing_signals import RoutingSignals
from src.cti.routing_v2 import M3B_RULES
from src.pir.military_cyber_shadow import (
    MILITARY_CYBER_PIR_ID,
    match_military_cyber_candidate,
)


def test_real_military_cyber_articles_matched() -> None:
    cases = [
        ("USCYBERCOM 侵害、Salt Typhoon・Volt Typhoon が有力か", "", "defense"),
        ("米空軍「Cloud One」に侵入報道", "内部ネットワーク侵入の報道", "defense"),
        (
            "新型バックドアによる海外国防システムへの不正アクセス",
            "",
            "defense",
        ),
        (
            "NSA、国家安全保障システム運用者に PQC 移行加速と量子脆弱暗号への対応を要請",
            "",
            "national_security",
        ),
        (
            "カナダ防衛省の軍事採用ポータルとNEXCOL輸出システムにAI活用型侵害",
            "約12.5万件のデータ流出",
            "defense",
        ),
        (
            "米欧の航空宇宙・防衛サプライチェーン130超が標的、ハッカーがAIでスキャン",
            "JFrog Artifactory の脆弱性を悪用",
            "multi_sector",
        ),
        # 案 1: 軍用システムへの信号攻撃単独 (GPS/衛星妨害) を捕捉
        (
            "バルト海で軍事衛星リンク妨害と GPS 妨害が相次ぐ",
            "軍用 C4ISR 通信に影響",
            "defense",
        ),
    ]
    for title, summary, sector in cases:
        m = match_military_cyber_candidate(title, summary, sector=sector)
        assert m.matched is True, f"should match: {title}"


def test_kinetic_and_false_positive_noise_rejected() -> None:
    noise_cases = [
        ("Eurofighter、ポルトガルに Typhoon を正式提案", "", ""),
        ("PLA 航空機 7 隊が台湾 ADIZ 南西部に侵入、PLAN 艦艇 8 隻も活動", "", ""),
        ("中国、日本大使館に刃物で侵入した陸自幹部への判決に強く不満", "", "government"),
        ("米防空システム、イランの致命的ドローンに不意を突かれる", "", "defense"),
        ("ロシア、キエフの主要ミサイル生産施設を攻撃 — ロシア国防省", "", "defense"),
    ]
    for title, summary, sector in noise_cases:
        m = match_military_cyber_candidate(title, summary, sector=sector)
        assert m.matched is False, f"should NOT match noise: {title} ({m.branches})"


def test_lane_b_immediate_routes_to_alert_decoupled_from_importance() -> None:
    # medium / S2 / 非日本でも Lane B immediate なら V2.fallback (watch) に落ちず alert へ昇格
    sig = RoutingSignals(
        source="briefing",
        importance="medium",
        article_type="breaking",
        severity="S2",
        relevant=False,
        jp="none",
        lane_b_tier="immediate",
        lane_b_pir_id=MILITARY_CYBER_PIR_ID,
    )
    decision = evaluate_routing_rules(sig, get_source_quality(), {}, rules=M3B_RULES)
    assert decision is not None
    assert decision.rule_id == "V2.alert_lane_b_immediate"
    assert decision.channel == "alert"

    # opinion や daily は alert へ昇格させない (過剰通知防止)
    sig_daily = RoutingSignals(
        source="briefing",
        importance="medium",
        article_type="breaking",
        lane_b_tier="daily",
        lane_b_pir_id=MILITARY_CYBER_PIR_ID,
    )
    dec_daily = evaluate_routing_rules(sig_daily, get_source_quality(), {}, rules=M3B_RULES)
    assert dec_daily is not None
    assert dec_daily.channel == "watch"

    sig_opinion = RoutingSignals(
        source="briefing",
        importance="medium",
        article_type="opinion",
        lane_b_tier="immediate",
        lane_b_pir_id=MILITARY_CYBER_PIR_ID,
    )
    dec_op = evaluate_routing_rules(sig_opinion, get_source_quality(), {}, rules=M3B_RULES)
    assert dec_op is not None
    assert dec_op.channel == "watch"
