"""Phase 1-08: Ollama 過負荷縮退ガード & 同一事象クールダウン単体テスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from src.cti.event_alert_cooldown import (
    AlertSnapshot,
    detect_material_changes,
    evaluate_same_event_cooldown,
)
from src.scheduler.overload_guard import (
    DEGRADED_FALLBACK_CHANNEL,
    DEGRADED_GATE_PREFIX,
    PROTECTED_URGENT_STEPS,
    OverloadSnapshot,
    OverloadState,
    evaluate_overload,
    fallback_on_gate_unavailable,
    should_skip_job_on_overload,
)


class TestOverloadGuard:
    def test_triggers_on_p95_or_timeouts_or_collect_elapsed(self) -> None:
        s0 = OverloadState()
        s1 = evaluate_overload(s0, OverloadSnapshot(p95_ms_15m=35_000.0, recent_timeouts_10=0))
        assert s1.active is True
        assert should_skip_job_on_overload("body-translate-backlog", s1) is True
        assert should_skip_job_on_overload("pir-spotlight", s1) is True
        assert should_skip_job_on_overload("hourly-collect", s1) is False

        s2 = evaluate_overload(s0, OverloadSnapshot(p95_ms_15m=5_000.0, recent_timeouts_10=3))
        assert s2.active is True

        s3 = evaluate_overload(
            s0,
            OverloadSnapshot(
                p95_ms_15m=5_000.0, recent_timeouts_10=0, hourly_collect_elapsed_sec=1_250.0
            ),
        )
        assert s3.active is True

    def test_requires_two_consecutive_healthy_cycles_to_recover(self) -> None:
        active = OverloadState(active=True, healthy_streak=0, reason="p95")
        healthy = OverloadSnapshot(p95_ms_15m=10_000.0, recent_timeouts_10=0)
        mid = evaluate_overload(active, healthy)
        assert mid.active is True
        assert mid.healthy_streak == 1

        # 途中で p95 が 15,000ms を超えたら連続カウントリセット
        bumpy = evaluate_overload(mid, OverloadSnapshot(p95_ms_15m=20_000.0, recent_timeouts_10=0))
        assert bumpy.active is True
        assert bumpy.healthy_streak == 0

        # 2 周期連続で健全なら解除
        r1 = evaluate_overload(bumpy, healthy)
        r2 = evaluate_overload(r1, healthy)
        assert r2.active is False
        assert r2.reason == "recovered"

    def test_gate_unavailable_never_alerts_and_marks_recheck(self) -> None:
        fb = fallback_on_gate_unavailable(
            requested_channel="alert", gate_name="subject_harm_judge", error_reason="timeout"
        )
        assert fb.channel == DEGRADED_FALLBACK_CHANNEL
        assert fb.title_prefix == DEGRADED_GATE_PREFIX
        assert fb.overload_recheck_pending is True
        assert "triage" in PROTECTED_URGENT_STEPS
        assert "subject_harm_judge" in PROTECTED_URGENT_STEPS


class TestSameEventCooldown:
    def test_suppresses_duplicate_within_72h_without_material_change(self) -> None:
        now = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
        prior = AlertSnapshot(
            severity="S2",
            is_kev=False,
            confirmation="confirmed",
            jp="affected",
            posted_at=now - timedelta(hours=6),
        )
        curr = AlertSnapshot(severity="S2", is_kev=False, confirmation="confirmed", jp="affected")
        dec = evaluate_same_event_cooldown(prior, curr, now=now)
        assert dec.allow_push is False
        assert dec.reason == "same_event_cooldown_suppressed"

    def test_allows_push_on_kev_or_severity_or_jp_escalation(self) -> None:
        now = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
        prior = AlertSnapshot(
            severity="S2",
            is_kev=False,
            confirmation="claimed_only",
            jp="none",
            posted_at=now - timedelta(hours=3),
        )
        curr = AlertSnapshot(
            severity="S3",
            is_kev=True,
            confirmation="confirmed",
            jp="affected",
        )
        changes = detect_material_changes(prior, curr)
        assert "kev_added" in changes
        assert any(c.startswith("severity_up:") for c in changes)
        assert any(c.startswith("confirmation_up:") for c in changes)
        assert any(c.startswith("jp_direct:") for c in changes)
        dec = evaluate_same_event_cooldown(prior, curr, now=now)
        assert dec.allow_push is True

    def test_allows_push_after_cooldown_expires(self) -> None:
        now = datetime(2026, 12, 31, 6, 0, tzinfo=UTC)
        prior = AlertSnapshot(severity="S3", posted_at=now - timedelta(hours=80))
        curr = AlertSnapshot(severity="S3")
        dec = evaluate_same_event_cooldown(prior, curr, now=now)
        assert dec.allow_push is True
        assert dec.reason == "cooldown_expired"
