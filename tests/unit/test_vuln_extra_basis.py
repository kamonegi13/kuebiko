"""VULN_EXTRA_BASIS (配布経路の汚染・国家系の広域キャンペーンを vuln へ) のテスト。"""

from __future__ import annotations

from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

import pytest

from src.cti import vuln_extra_basis as veb
from src.cti.router import get_source_quality
from src.cti.routing_rules import evaluate_routing_rules, validate_routing_rules
from src.cti.routing_signals import RoutingSignals
from src.cti.routing_v2 import M3B_RULES
from src.pipeline import briefing
from src.tools.discord_publisher import BriefingMessage

_ENV = veb.VULN_EXTRA_BASIS_ENV

_STATE_WIDE: dict[str, str] = {
    "actor": "state",
    "scope": "multi_org_or_provider",
    "confirmation": "confirmed",
    "impact": "data_exposure",
    "target": "general_org",
}


def _basis(
    *,
    severity: str | None = "S2",
    severity_basis: str = "harm",
    axes: Mapping[str, object] | None = None,
    victim_sector: str = "",
) -> str:
    return veb.extra_vuln_basis(
        severity=severity,
        severity_basis=severity_basis,
        axes=_STATE_WIDE if axes is None else axes,
        victim_sector=victim_sector,
    )


class TestExtraVulnBasis:
    def test_distribution_compromise_basis(self) -> None:
        got = _basis(severity="S3", severity_basis="distribution_compromise", axes={})
        assert got == veb.BASIS_DISTRIBUTION

    def test_state_campaign_wide_non_ci(self) -> None:
        assert _basis() == veb.BASIS_STATE_CAMPAIGN

    @pytest.mark.parametrize("scope", ["multi_org_or_provider", "sector_wide", "national"])
    def test_all_wide_scopes(self, scope: str) -> None:
        assert _basis(axes={**_STATE_WIDE, "scope": scope}) == veb.BASIS_STATE_CAMPAIGN

    @pytest.mark.parametrize("target", ["government", "defense", "critical_infra"])
    def test_ci_targets_excluded(self, target: str) -> None:
        assert _basis(axes={**_STATE_WIDE, "target": target}) == ""

    def test_critical_infra_outside_nisc_counts_as_non_ci(self) -> None:
        # P7 と同じ線: 大学・研究機関は critical_infra でも重要インフラにしない
        axes = {**_STATE_WIDE, "target": "critical_infra"}
        assert _basis(axes=axes, victim_sector="education") == veb.BASIS_STATE_CAMPAIGN

    @pytest.mark.parametrize(
        "field,value",
        [
            ("actor", "criminal"),
            ("scope", "single_org"),
            ("confirmation", "possible"),
            ("impact", "attempted"),
            ("impact", "none"),
        ],
    )
    def test_narrow_conditions(self, field: str, value: str) -> None:
        assert _basis(axes={**_STATE_WIDE, field: value}) == ""

    @pytest.mark.parametrize("severity", [None, ""])
    def test_no_severity_never_extra(self, severity: str | None) -> None:
        # 非サイバー・派生・復旧だけ・軸なし (severity=None) は外す
        assert _basis(severity=severity, severity_basis="non_cyber") == ""
        assert _basis(severity=severity, severity_basis="distribution_compromise") == ""

    @pytest.mark.parametrize("b", ["kev", "exploited", "exploited_product"])
    def test_existing_vuln_bases_not_duplicated(self, b: str) -> None:
        assert _basis(severity="S3", severity_basis=b) == ""

    def test_missing_axes(self) -> None:
        assert _basis(axes={}) == ""

    def test_python_bool_and_case_tolerant(self) -> None:
        axes = {**_STATE_WIDE, "actor": "STATE", "distribution_compromise": False}
        assert _basis(axes=axes) == veb.BASIS_STATE_CAMPAIGN


def _sig(**kw: object) -> RoutingSignals:
    base: dict[str, object] = {
        "source": "briefing",
        "importance": "medium",
        "article_type": "breaking",
    }
    base.update(kw)
    return RoutingSignals(**base)  # type: ignore[arg-type]


def _decide(signals: RoutingSignals) -> tuple[str, str]:
    d = evaluate_routing_rules(signals, get_source_quality(), {}, rules=M3B_RULES)
    assert d is not None
    return d.channel, d.rule_id


class TestRule:
    def test_rules_validate(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from src.cti import routing_rules

        monkeypatch.setattr(
            routing_rules,
            "valid_channels",
            lambda: frozenset({"alert", "watch", "japan_watch", "vuln"}),
        )
        assert validate_routing_rules(M3B_RULES, set()) == []

    def test_empty_property_never_matches(self) -> None:
        # 旗 0 / shadow の property は空 = 従来の判定と同じ
        assert _decide(_sig(severity="S2", jp="none")) == ("watch", "V2.fallback")
        assert _decide(_sig(severity="S2", jp="affected")) == ("japan_watch", "V2.japan_watch")

    @pytest.mark.parametrize("b", list(veb.EXTRA_BASES))
    def test_extra_routes_to_vuln_before_japan_watch(self, b: str) -> None:
        sig = _sig(severity="S2", jp="affected", relevant=True, vuln_extra_basis=b)
        assert _decide(sig) == ("vuln", "V2.vuln_extra")

    def test_alert_still_wins(self) -> None:
        sig = _sig(severity="S3", relevant=True, vuln_extra_basis=veb.BASIS_DISTRIBUTION)
        assert _decide(sig)[0] == "alert"


def _v2(**kw: Any) -> SimpleNamespace:
    base = {"severity": "S2", "severity_basis": "harm", "jp": "none", "relevant": False}
    return SimpleNamespace(**{**base, **kw})


def _msg() -> BriefingMessage:
    return BriefingMessage(title="t", bluf="", importance="high", category="breach", summary="s")


class TestDecideChannel:
    @pytest.fixture(autouse=True)
    def _engine(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import src.cti.importance_v2_inline as inline_mod
        import src.cti.routing_rules as rules_mod

        monkeypatch.setenv("ROUTING_RULES_ENGINE", "1")
        monkeypatch.setattr(rules_mod, "load_routing_rules", lambda *a, **kw: M3B_RULES)
        monkeypatch.setattr(inline_mod, "build_importance_v2_inline", lambda **_: _v2())

    @pytest.fixture
    def logs(self, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
        """briefing の logger を記録係に差し替える (先行テストで logger が固定されても拾う)。"""
        got: list[dict[str, Any]] = []

        class _Rec:
            def info(self, event: str, **kw: Any) -> None:
                got.append({"event": event, **kw})

            def warning(self, event: str, **kw: Any) -> None:
                got.append({"event": event, **kw})

        monkeypatch.setattr(briefing, "_log", _Rec())
        return got

    def _decide(self) -> Any:
        return briefing.decide_channel(
            _msg(), body_text="b", feed_title="f", severity_axes=_STATE_WIDE, article_id="a1"
        )

    @pytest.mark.parametrize("flag", [None, "0"])
    def test_off_is_unchanged_and_silent(
        self, monkeypatch: pytest.MonkeyPatch, flag: str | None, logs: list[dict[str, Any]]
    ) -> None:
        if flag is None:
            monkeypatch.delenv(_ENV, raising=False)
        else:
            monkeypatch.setenv(_ENV, flag)
        d = self._decide()
        assert d.channel == "watch"
        assert "vuln_extra_basis" not in str(d.signals_snapshot)
        assert not [e for e in logs if e["event"] == veb.SHADOW_EVENT]

    def test_shadow_logs_would_channel_without_changing(
        self, monkeypatch: pytest.MonkeyPatch, logs: list[dict[str, Any]]
    ) -> None:
        monkeypatch.setenv(_ENV, "shadow")
        d = self._decide()
        assert d.channel == "watch"
        ev = [e for e in logs if e["event"] == veb.SHADOW_EVENT]
        assert len(ev) == 1
        assert ev[0]["article_id"] == "a1"
        assert ev[0]["basis"] == veb.BASIS_STATE_CAMPAIGN
        assert (ev[0]["channel"], ev[0]["would_channel"], ev[0]["changed"]) == (
            "watch",
            "vuln",
            True,
        )

    def test_on_routes_to_vuln(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_ENV, "1")
        d = self._decide()
        assert (d.channel, d.rule_id) == ("vuln", "V2.vuln_extra")

    def test_on_without_axes_unchanged(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_ENV, "1")
        d = briefing.decide_channel(
            _msg(), body_text="b", feed_title="f", severity_axes=None, article_id="a1"
        )
        assert d.channel == "watch"
