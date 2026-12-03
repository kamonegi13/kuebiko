"""JAPAN_WATCH_PUSH_CONFIRMED (保存のみの japan_watch の確認済み被害だけ push) のテスト。"""

from __future__ import annotations

import pytest
import structlog

from src.pipeline import japan_watch_push as jwp

_ENV = jwp.JAPAN_WATCH_PUSH_CONFIRMED_ENV


def _meta(**axes: object) -> dict[str, object]:
    return {"_severity_axes": dict(axes)}


class TestConfirmedDamageImpact:
    @pytest.mark.parametrize(
        "impact", ["data_exposure", "disruption", "unauthorized_access", "destructive"]
    )
    def test_confirmed_with_harm_returns_impact(self, impact: str) -> None:
        assert jwp.confirmed_damage_impact({"confirmation": "confirmed", "impact": impact}) == (
            impact
        )

    @pytest.mark.parametrize("conf", ["possible", "claimed_only", "", None])
    def test_unconfirmed_returns_empty(self, conf: object) -> None:
        assert jwp.confirmed_damage_impact({"confirmation": conf, "impact": "data_exposure"}) == ""

    @pytest.mark.parametrize("impact", ["none", "attempted", "", None])
    def test_no_harm_returns_empty(self, impact: object) -> None:
        assert jwp.confirmed_damage_impact({"confirmation": "confirmed", "impact": impact}) == ""

    @pytest.mark.parametrize("axes", [None, {}, "confirmed", 1])
    def test_missing_axes_returns_empty(self, axes: object) -> None:
        assert jwp.confirmed_damage_impact(axes) == ""

    def test_inline_axes_with_python_bools_and_case(self) -> None:
        # inline の軸 (model_dump) は真偽値の欄が Python の True。文字列の欄の大小・空白も吸う
        axes = {
            "confirmation": " Confirmed ",
            "impact": "DATA_EXPOSURE",
            "distribution_compromise": True,
        }
        assert jwp.confirmed_damage_impact(axes) == "data_exposure"


class TestShouldPush:
    def test_flag_0_never_pushes_and_never_logs(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(_ENV, raising=False)
        with structlog.testing.capture_logs() as logs:
            got = jwp.should_push(
                channel="japan_watch",
                channel_pushes=False,
                metadata=_meta(confirmation="confirmed", impact="data_exposure"),
                article_id="a1",
            )
        assert got is False
        assert logs == []

    def test_shadow_logs_but_does_not_push(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_ENV, "shadow")
        with structlog.testing.capture_logs() as logs:
            got = jwp.should_push(
                channel="japan_watch",
                channel_pushes=False,
                metadata=_meta(confirmation="confirmed", impact="disruption"),
                article_id="a1",
            )
        assert got is False
        events = [e for e in logs if e["event"] == jwp.SHADOW_EVENT]
        assert events == [
            {
                "event": jwp.SHADOW_EVENT,
                "article_id": "a1",
                "impact": "disruption",
                "log_level": "info",
            }
        ]

    def test_on_pushes_confirmed_damage(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_ENV, "1")
        assert jwp.should_push(
            channel="japan_watch",
            channel_pushes=False,
            metadata=_meta(confirmation="confirmed", impact="destructive"),
            article_id="a1",
        )

    def test_on_does_not_push_without_axes(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_ENV, "1")
        assert not jwp.should_push(
            channel="japan_watch", channel_pushes=False, metadata={}, article_id="a1"
        )

    def test_on_does_not_push_claimed_only(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_ENV, "1")
        assert not jwp.should_push(
            channel="japan_watch",
            channel_pushes=False,
            metadata=_meta(confirmation="claimed_only", impact="data_exposure"),
            article_id="a1",
        )

    @pytest.mark.parametrize("channel", ["watch", "brief", "alert", "vuln"])
    def test_other_channels_untouched(self, monkeypatch: pytest.MonkeyPatch, channel: str) -> None:
        monkeypatch.setenv(_ENV, "1")
        assert not jwp.should_push(
            channel=channel,
            channel_pushes=False,
            metadata=_meta(confirmation="confirmed", impact="data_exposure"),
            article_id="a1",
        )

    def test_already_pushing_channel_is_not_an_exception(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(_ENV, "1")
        assert not jwp.should_push(
            channel="japan_watch",
            channel_pushes=True,
            metadata=_meta(confirmation="confirmed", impact="data_exposure"),
            article_id="a1",
        )

    @pytest.mark.parametrize("raw,want", [("0", "0"), ("", "0"), ("x", "0"), ("on", "1")])
    def test_mode_parsing(self, monkeypatch: pytest.MonkeyPatch, raw: str, want: str) -> None:
        monkeypatch.setenv(_ENV, raw)
        assert jwp.mode() == want


class TestBundleExclusion:
    """まとめ・日報・ニュースレターは確認済みの被害でも push しない (12-03)。"""

    _AXES = _meta(confirmation="confirmed", impact="data_exposure")

    def _push(self, **kw: object) -> bool:
        metadata: dict[str, object] = {**self._AXES, **dict(kw.pop("extra", {}))}  # type: ignore[call-overload]
        return jwp.should_push(
            channel="japan_watch",
            channel_pushes=False,
            metadata=metadata,
            article_id="a1",
            title=str(kw.pop("title", "個別の事案の見出し")),
            category=str(kw.pop("category", "breach")),
        )

    def test_periodical_title_is_not_pushed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_ENV, "1")
        assert not self._push(title="週刊セキュリティブリーフィング: 脆弱性 19 件")

    def test_llm_recap_without_single_incident_cue_is_not_pushed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(_ENV, "1")
        assert not self._push(category="vulnerability", extra={"article_type": "recap"})

    def test_category_recap_is_not_pushed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_ENV, "1")
        assert not self._push(category="recap")

    def test_newsletter_body_is_not_pushed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_ENV, "1")
        assert not self._push(extra={"_article_body": "Welcome back to World Brief, where we"})

    def test_untrusted_llm_recap_on_breach_still_pushes(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # breach カテゴリの LLM recap は単独事案の続報に多い (roundup_detector の方針)
        monkeypatch.setenv(_ENV, "1")
        assert self._push(category="breach", extra={"article_type": "recap"})

    def test_single_incident_still_pushes(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_ENV, "1")
        assert self._push(extra={"article_type": "breaking"})

    def test_exclusion_is_logged_in_shadow_and_on(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for mode in ("shadow", "1"):
            monkeypatch.setenv(_ENV, mode)
            with structlog.testing.capture_logs() as logs:
                assert not self._push(title="週刊まとめ")
            events = [e for e in logs if e["event"] == jwp.BUNDLE_EXCLUDED_EVENT]
            assert len(events) == 1
            assert events[0]["article_id"] == "a1"
            assert events[0]["reason"] == "roundup"
            assert not [e for e in logs if e["event"] == jwp.SHADOW_EVENT]

    def test_flag_0_stays_silent(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(_ENV, raising=False)
        with structlog.testing.capture_logs() as logs:
            assert not self._push(title="週刊まとめ")
        assert logs == []

    def test_push_candidate_matches_should_push_for_dedup_shadow(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(_ENV, "1")
        assert not jwp.is_push_candidate(
            metadata=dict(self._AXES), title="週刊まとめ", category="breach"
        )
        assert jwp.is_push_candidate(metadata=dict(self._AXES), title="個別", category="breach")
