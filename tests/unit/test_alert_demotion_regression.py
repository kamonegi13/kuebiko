"""日本速報の誤降格防止・抽出失敗境界の匿名化合成回帰テスト (Commit 3b / M10・S6)。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock

import pytest

from src.cti.alert_demotion import ALERT_CHANNEL, maybe_demote_alert
from src.pipeline.denied_body_grounding import clamp_denied_summary
from src.tools.discord_publisher import BriefingMessage


def _msg(
    *,
    title: str,
    summary: str,
    confirmation: str = "confirmed",
    jp: str = "affected",
    victim_country_iso: str | None = "JP",
    victim_orgs: list[dict[str, Any]] | None = None,
) -> BriefingMessage:
    meta: dict[str, Any] = {
        "_severity_axes": {"confirmation": confirmation, "exploitation": "active"},
        "routing_snapshot": {"severity": "S1", "severity_basis": "incident", "jp": jp},
    }
    if victim_country_iso is not None:
        meta["victim_country_iso"] = victim_country_iso
    if victim_orgs is not None:
        meta["victim_orgs"] = victim_orgs
    return BriefingMessage(
        title=title,
        summary=summary,
        importance="high",
        category="breach",
        metadata=meta,
    )


@pytest.mark.asyncio
class TestAlertDemotionRegressionM10:
    """M10 / S6: 実被害 2 件 + 抽出失敗・境界 5 ケースすべてで KEEP_ALERT (None) を維持。"""

    @pytest.mark.parametrize(
        "label,msg_kwargs",
        [
            (
                "jp_confirmed_ransomware",
                {
                    "title": "合成株式会社A、ランサムウェア攻撃で業務システム暗号化を確認",
                    "summary": "社内サーバが暗号化され一部業務が停止した。",
                    "victim_orgs": [
                        {
                            "name": "合成株式会社A",
                            "country": "JP",
                            "role": "victim",
                            "confidence": "confirmed",
                        }
                    ],
                },
            ),
            (
                "jp_confirmed_large_breach",
                {
                    "title": "合成機関B、不正アクセスにより2万件超の個人情報漏えいを公表",
                    "summary": "外部からの不正アクセスで顧客情報が流出した。",
                    "victim_orgs": [
                        {
                            "name": "合成機関B",
                            "country": "JP",
                            "role": "victim",
                            "confidence": "confirmed",
                        }
                    ],
                },
            ),
            (
                "empty_victim_orgs",
                {
                    "title": "合成団体C、ネットワーク侵入事案を公表",
                    "summary": "内部ネットワークへの侵入を確認し調査中。",
                    "victim_orgs": [],
                },
            ),
            (
                "country_none",
                {
                    "title": "合成企業D、システム障害の原因がサイバー攻撃と判明",
                    "summary": "不正アクセスによる障害を確認した。",
                    "victim_country_iso": None,
                    "victim_orgs": [{"name": "合成企業D", "country": None, "role": "victim"}],
                },
            ),
            (
                "anonymous_victim",
                {
                    "title": "国内製造業者に対する不正アクセス被害を確認",
                    "summary": "社名非公表の国内製造業者がランサムウェア被害を受けた。",
                    "victim_orgs": [{"name": "国内製造業者", "country": "JP", "role": "victim"}],
                },
            ),
            (
                "jp_overseas_subsidiary",
                {
                    "title": "合成ホールディングス米国子会社で不正アクセス被害を確認",
                    "summary": "日本親会社の海外拠点サーバから顧客情報が流出した。",
                    "jp": "affected",
                    "victim_country_iso": "US",
                    "victim_orgs": [
                        {
                            "name": "Synthetic US Inc.",
                            "country": "US",
                            "role": "victim",
                            "confidence": "confirmed",
                        }
                    ],
                },
            ),
            (
                "confidence_suspected_not_claimed_only",
                {
                    "title": "合成インフラ事業者Eで不正アクセスの疑い",
                    "summary": "異常通信が観測され調査を継続している。",
                    "confirmation": "suspected",
                    "victim_orgs": [
                        {
                            "name": "合成インフラ事業者E",
                            "country": "JP",
                            "role": "victim",
                            "confidence": "suspected",
                        }
                    ],
                },
            ),
        ],
    )
    async def test_confirmed_and_boundary_cases_keep_alert(
        self,
        monkeypatch: pytest.MonkeyPatch,
        label: str,
        msg_kwargs: dict[str, Any],
    ) -> None:
        monkeypatch.setenv("ALERT_DEMOTION_V2", "1")
        res = await maybe_demote_alert(
            _msg(**msg_kwargs),
            article_url="https://example.test/incident",
            article_id=f"art-{label}",
            category="breach",
            feed_title="TestFeed",
            published_at=datetime(2026, 12, 30, tzinfo=UTC),
            embedding=None,
            config=MagicMock(),
            dedup_repo=None,
            channel=ALERT_CHANNEL,
        )
        assert res is None, f"expected KEEP_ALERT for {label}, got {res}"

    async def test_claimed_only_still_demoted_to_japan_watch(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ALERT_DEMOTION_V2", "1")
        res = await maybe_demote_alert(
            _msg(
                title="合成企業F、ランサムウェアグループのリークサイトに掲載",
                summary="攻撃者が犯行声明を掲載した。",
                confirmation="claimed_only",
            ),
            article_url="https://example.test/dls",
            article_id="art-dls",
            category="breach",
            feed_title="ransomware.live",
            published_at=datetime(2026, 12, 30, tzinfo=UTC),
            embedding=None,
            config=MagicMock(),
            dedup_repo=None,
            channel=ALERT_CHANNEL,
        )
        assert res is not None
        assert res.target_channel == "japan_watch"


def test_denied_body_grounding_clamps_ungrounded_numbers() -> None:
    """本文未取得記事で本文に無い被害件数の幻覚を否定接地ガードが抑える。"""
    from src.pipeline.summary import SummaryOutput

    summary = SummaryOutput(
        title_ja="合成企業Gの侵害報告",
        summary="合成企業Gは50万件の漏えいを公表した。",
        importance="high",
        category="breach",
        event_date="2026-12-20",
        event_date_basis="disclosed",
    )
    clamped = clamp_denied_summary(
        summary,
        body="合成企業Gがセキュリティ事案を公表した。",
        original_title="合成企業Gの侵害報告",
    )
    assert clamped.event_date is None
