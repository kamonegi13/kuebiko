"""Phase 1-04: Tier0 公開面 fail-closed 安全フィルタ単体テスト。"""

from __future__ import annotations

from src.export.public_safety_filter import (
    MASK_PLACEHOLDER,
    VictimConfirmation,
    evaluate_public_entry,
    is_grok_only_sources,
    is_public_suppressed,
    is_unresolved_victim_incident,
    scrub_unconfirmed_names,
    unconfirmed_victim_names,
)


def test_public_suppressed_blocks_entry() -> None:
    dec = evaluate_public_entry(
        category="vuln",
        source_types=["rss"],
        victims=[],
        text_fields={"headline": "CVE-2026-0001"},
        public_suppressed=True,
    )
    assert dec.allowed is False
    assert dec.reason == "public_suppressed"
    assert is_public_suppressed({"public_suppressed": 1}) is True
    assert is_public_suppressed({"public_suppressed": 0}) is False


def test_grok_only_sources_blocked_but_mixed_allowed() -> None:
    assert is_grok_only_sources(["grok"]) is True
    assert is_grok_only_sources(["grok", "grok"]) is True
    assert is_grok_only_sources(["grok", "rss"]) is False
    assert is_grok_only_sources([]) is False

    dec = evaluate_public_entry(
        category="vuln",
        source_types=["grok"],
        victims=[],
        text_fields={"headline": "Grok only note"},
    )
    assert dec.allowed is False
    assert dec.reason == "grok_only_sources"


def test_unresolved_victim_incident_fail_closed() -> None:
    # 被害事案カテゴリで被害レコード 0 件 -> fail-closed 非公開
    assert is_unresolved_victim_incident("breach", []) is True
    assert (
        is_unresolved_victim_incident(
            "ransomware", [VictimConfirmation("Acme Corp", "claimed_only")]
        )
        is True
    )
    assert (
        is_unresolved_victim_incident("breach", [VictimConfirmation("Acme Corp", "confirmed")])
        is False
    )
    # 脆弱性等 (非被害カテゴリ) は被害組織 0 件でも通過
    assert is_unresolved_victim_incident("vuln", []) is False


def test_unconfirmed_org_scrubbed_from_all_free_text() -> None:
    victims = [
        VictimConfirmation("Confirmed Co", "confirmed"),
        VictimConfirmation("Secret Corp", "claimed_only", aliases=("シークレット株式会社",)),
    ]
    names = unconfirmed_victim_names(victims)
    assert "Secret Corp" in names
    assert "シークレット株式会社" in names
    assert "Confirmed Co" not in names

    cleaned, count = scrub_unconfirmed_names(
        "Confirmed Co and Secret Corp (シークレット株式会社) were mentioned.", names
    )
    assert count == 2
    assert "Confirmed Co" in cleaned
    assert "Secret Corp" not in cleaned
    assert "シークレット株式会社" not in cleaned
    assert cleaned.count(MASK_PLACEHOLDER) == 2


def test_mixed_confirmed_and_claimed_masks_only_unconfirmed() -> None:
    dec = evaluate_public_entry(
        category="breach",
        source_types=["rss"],
        victims=[
            VictimConfirmation("Alpha Inc", "confirmed"),
            VictimConfirmation("Beta Ltd", "possible"),
        ],
        text_fields={
            "headline": "Alpha Inc breach may also affect Beta Ltd",
            "summary": "Beta Ltd has not confirmed.",
        },
    )
    assert dec.allowed is True
    assert dec.reason == "ok_masked"
    assert dec.masked_count == 2
    assert "Alpha Inc" in dec.sanitized_fields["headline"]
    assert "Beta Ltd" not in dec.sanitized_fields["headline"]
    assert "Beta Ltd" not in dec.sanitized_fields["summary"]
