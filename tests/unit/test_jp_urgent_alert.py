"""日本の緊急の alert (ALERT_JP_URGENT、D1、2026-12-11 利用者判断)。

docs/replay_prereg/alert_japan_urgent_d1.md §1 の J の条件
(jp・確認済み・被害あり・記事の型・法執行) と緊急の 3 つの足
(停止・件数 1 万以上・規模 large で 1 万件未満と書かれていない) を固定する。
"""

from __future__ import annotations

import pytest

from src.cti import jp_urgent_alert as ju
from src.cti.routing_v2 import M3B_RULES

_CONFIRMED_LEAK = {"confirmation": "confirmed", "impact": "data_exposure", "victim_size": "unknown"}


def _basis(
    *,
    jp: str = "affected",
    axes: dict[str, str] | None = None,
    article_type: str = "news",
    title: str = "A 社で不正アクセス",
    summary: str = "",
    body: str = "",
) -> str:
    return ju.jp_urgent_basis(
        jp=jp,
        axes=_CONFIRMED_LEAK if axes is None else axes,
        article_type=article_type,
        title=title,
        summary=summary,
        body_text=body,
    )


class TestUrgentLegs:
    def test_disruption_is_urgent(self) -> None:
        axes = {**_CONFIRMED_LEAK, "impact": "disruption"}
        assert _basis(axes=axes) == ju.BASIS_DISRUPTION

    def test_count_at_least_10000_is_urgent(self) -> None:
        body = "不正アクセスにより顧客情報 12,000 件が漏えいした可能性があります。"
        assert _basis(body=body) == ju.BASIS_COUNT

    def test_large_org_without_small_count_is_urgent(self) -> None:
        axes = {**_CONFIRMED_LEAK, "victim_size": "large"}
        assert _basis(axes=axes) == ju.BASIS_SIZE

    def test_large_org_with_small_stated_count_is_not_urgent(self) -> None:
        axes = {**_CONFIRMED_LEAK, "victim_size": "large"}
        body = "不正アクセスにより顧客情報 300 件が漏えいしました。"
        assert _basis(axes=axes, body=body) == ""

    def test_small_confirmed_leak_is_not_urgent(self) -> None:
        assert _basis() == ""


class TestBaseConditions:
    @pytest.mark.parametrize("jp", ["", "mentioned", "none"])
    def test_requires_japan_targeted_or_affected(self, jp: str) -> None:
        axes = {**_CONFIRMED_LEAK, "impact": "disruption"}
        assert _basis(jp=jp, axes=axes) == ""

    def test_requires_confirmed(self) -> None:
        axes = {**_CONFIRMED_LEAK, "impact": "disruption", "confirmation": "claimed"}
        assert _basis(axes=axes) == ""

    @pytest.mark.parametrize("impact", ["none", "attempted", ""])
    def test_requires_harm(self, impact: str) -> None:
        axes = {**_CONFIRMED_LEAK, "impact": impact, "victim_size": "large"}
        assert _basis(axes=axes) == ""

    @pytest.mark.parametrize("article_type", ["recap", "tutorial", "opinion", "press"])
    def test_excluded_article_types(self, article_type: str) -> None:
        axes = {**_CONFIRMED_LEAK, "impact": "disruption"}
        assert _basis(axes=axes, article_type=article_type) == ""

    def test_law_enforcement_announcement_is_excluded(self) -> None:
        axes = {**_CONFIRMED_LEAK, "impact": "disruption"}
        assert _basis(axes=axes, title="警察がランサムウェア攻撃の容疑者を逮捕") == ""

    def test_missing_axes_never_alerts(self) -> None:
        assert _basis(axes={}) == ""


class TestMode:
    @pytest.mark.parametrize(
        ("raw", "want"), [("", "0"), ("0", "0"), ("shadow", "shadow"), ("1", "1"), ("x", "0")]
    )
    def test_mode(self, monkeypatch: pytest.MonkeyPatch, raw: str, want: str) -> None:
        monkeypatch.setenv(ju.FLAG_ENV, raw)
        assert ju.mode() == want


class TestRule:
    def test_rule_sits_right_after_v2_alert_and_before_vuln(self) -> None:
        ids = [r["id"] for r in M3B_RULES]
        i = ids.index("V2.alert_jp_urgent")
        assert ids[i - 1] == "V2.alert"
        assert ids.index("V2.vuln") > i
        assert ids.index("V2.japan_watch") > i

    def test_rule_matches_only_the_basis_values(self) -> None:
        rule = next(r for r in M3B_RULES if r["id"] == "V2.alert_jp_urgent")
        assert rule["channel"] == "alert"
        assert set(rule["when"]["value"]) == set(ju.BASES)


class TestRoutingWiring:
    """配信の経路 (src/pipeline/jp_urgent_routing.py) は旗 1 のときだけ規則を効かせる。"""

    @staticmethod
    def _signals() -> object:
        from src.cti.routing_signals import RoutingSignals

        return RoutingSignals(
            source="briefing",
            importance="medium",
            article_type="breaking",
            severity="S2",
            jp="affected",
        )

    @staticmethod
    def _msg() -> object:
        from src.tools.discord_publisher import BriefingMessage

        return BriefingMessage(
            title="A 社でシステム障害", importance="medium", category="breach", summary=""
        )

    @staticmethod
    def _route(signals: object) -> str:
        from src.cti.router import get_source_quality
        from src.cti.routing_rules import evaluate_routing_rules

        dec = evaluate_routing_rules(signals, get_source_quality(), {}, rules=M3B_RULES)  # type: ignore[arg-type]
        return dec.channel if dec is not None else ""

    @pytest.mark.parametrize(
        ("flag", "want"), [("0", "japan_watch"), ("shadow", "japan_watch"), ("1", "alert")]
    )
    def test_flag_controls_routing(
        self, monkeypatch: pytest.MonkeyPatch, flag: str, want: str
    ) -> None:
        from src.pipeline.jp_urgent_routing import with_jp_urgent

        monkeypatch.setenv(ju.FLAG_ENV, flag)
        axes = {**_CONFIRMED_LEAK, "impact": "disruption"}
        out = with_jp_urgent(self._signals(), severity_axes=axes, msg=self._msg(), body_text="")  # type: ignore[arg-type]
        assert self._route(out) == want
