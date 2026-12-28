"""日次ブリーフの遅延復旧時の予定日保持・lookback 拡張テスト (JB-03)。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.config_loader import AppConfig, PipelineConfig, ProcessorConfig, SourceConfig
from src.pipeline import runners

_JST = timezone(timedelta(hours=9))


def _cfg() -> AppConfig:
    return AppConfig(ollama_base_url="http://localhost:11434")


def _pipeline(name: str) -> PipelineConfig:
    return PipelineConfig(
        name=name,
        source=SourceConfig(type="morning_brief"),
        processor=ProcessorConfig(),
    )


@pytest.mark.asyncio
async def test_late_evening_keeps_slot_date(monkeypatch: pytest.MonkeyPatch) -> None:
    """12-26 19:30 JST 予定の夕版を翌朝 07:30 JST に再実行しても period_label は 2026-12-26。"""
    slot_at = datetime(2026, 12, 26, 19, 30, tzinfo=_JST)
    now_utc = datetime(2026, 12, 27, 7, 30, tzinfo=_JST).astimezone(UTC)

    class _FakeDateTime(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> _FakeDateTime:
            dt = now_utc if tz is UTC else now_utc.astimezone(tz)
            return cls.fromtimestamp(dt.timestamp(), tz=dt.tzinfo)

    monkeypatch.setattr(runners, "datetime", _FakeDateTime)
    monkeypatch.setattr(runners, "build_llm_for", lambda *_a, **_k: MagicMock())

    syn_rec = MagicMock()
    syn_res = MagicMock(record=syn_rec)
    syn_mock = AsyncMock(return_value=syn_res)
    monkeypatch.setattr("src.synthesis.generator.generate_synthesis", syn_mock)
    monkeypatch.setattr(
        "src.synthesis.discord.build_synthesis_message",
        lambda _r: MagicMock(summary="状況総括本文"),
    )
    monkeypatch.setattr(
        "src.synthesis.discord.build_synthesis_compact",
        lambda _r: "compact",
    )
    monkeypatch.setattr(
        "src.digest.high_threat_digest.collect_high_threats",
        lambda **_k: ([], 0),
    )
    monkeypatch.setattr(
        "src.digest.brief_payload.build_brief_payload",
        lambda **_k: {"synthesis": {"headline": "見出し"}},
    )
    monkeypatch.setattr(runners, "_safe_other_channels", lambda _h: None)
    monkeypatch.setattr(runners, "_safe_alert_digest", lambda _h: None)

    recorded: dict[str, Any] = {}
    fake_repo = MagicMock()
    fake_repo.record_daily_brief.side_effect = lambda **kw: recorded.update(kw)
    monkeypatch.setattr(runners, "RunHistoryRepository", lambda: fake_repo)
    monkeypatch.setattr(runners, "_build_publishers", lambda _c: {})

    await runners._run_daily_brief_default(
        config=_cfg(),
        pipeline=_pipeline("evening-brief"),
        dry_run=False,
        scheduled_for=slot_at,
    )

    assert recorded["period_label"] == "2026-12-26"
    assert "2026-12-26" in recorded["title"]
    assert "遅延生成 12-27 07:30。内容は生成時点まで" in recorded["title"]
    # generate_synthesis には過去時刻を渡さない (JB-03)
    assert "as_of" not in syn_mock.call_args.kwargs
    assert "scheduled_for" not in syn_mock.call_args.kwargs


@pytest.mark.asyncio
async def test_late_lookback_covers_slot_window(monkeypatch: pytest.MonkeyPatch) -> None:
    """5 時間遅れの朝版は PIR focus / high_threats / channel blocks が +5h 拡張される。"""
    slot_at = datetime(2026, 12, 27, 6, 30, tzinfo=_JST)
    now_utc = datetime(2026, 12, 27, 11, 30, tzinfo=_JST).astimezone(UTC)

    class _FakeDateTime(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> _FakeDateTime:
            dt = now_utc if tz is UTC else now_utc.astimezone(tz)
            return cls.fromtimestamp(dt.timestamp(), tz=dt.tzinfo)

    monkeypatch.setattr(runners, "datetime", _FakeDateTime)
    monkeypatch.setattr(runners, "build_llm_for", lambda *_a, **_k: MagicMock())

    syn_rec = MagicMock()
    monkeypatch.setattr(
        "src.synthesis.generator.generate_synthesis",
        AsyncMock(return_value=MagicMock(record=syn_rec)),
    )
    monkeypatch.setattr(
        "src.synthesis.discord.build_synthesis_message",
        lambda _r: MagicMock(summary="状況総括本文"),
    )
    monkeypatch.setattr("src.synthesis.discord.build_synthesis_compact", lambda _r: "compact")

    seen_lookbacks: dict[str, int] = {}

    async def _fake_focus(*, llm: Any, lookback_hours: int, config: Any) -> list[Any]:
        del llm, config
        seen_lookbacks["pir_focus"] = lookback_hours
        return []

    def _fake_ht(*, lookback_hours: int, limit: int) -> tuple[list[Any], int]:
        del limit
        seen_lookbacks["high_threats"] = lookback_hours
        return [], 0

    def _fake_other(hours: int) -> None:
        seen_lookbacks["other_channels"] = hours

    def _fake_alert(hours: int) -> None:
        seen_lookbacks["alert_digest"] = hours

    monkeypatch.setattr("src.digest.pir_daily_focus.collect_pir_focus_sections", _fake_focus)
    monkeypatch.setattr("src.forecast.burst.detect_daily_bursts", lambda *_a, **_k: [])
    monkeypatch.setattr("src.digest.pir_brief.collect_pir_brief", lambda: None)
    monkeypatch.setattr("src.digest.high_threat_digest.collect_high_threats", _fake_ht)
    monkeypatch.setattr(
        "src.digest.brief_payload.build_brief_payload",
        lambda **_k: {"synthesis": {"headline": "見出し"}},
    )
    monkeypatch.setattr(runners, "_safe_other_channels", _fake_other)
    monkeypatch.setattr(runners, "_safe_alert_digest", _fake_alert)

    await runners._run_daily_brief_default(
        config=_cfg(),
        pipeline=_pipeline("morning-brief"),
        dry_run=True,
        scheduled_for=slot_at,
    )

    assert seen_lookbacks == {
        "pir_focus": 29,
        "high_threats": 29,
        "other_channels": 29,
        "alert_digest": 29,
    }
