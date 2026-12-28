"""CLI 引数パーサのテスト (JB-03)。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.main import _build_arg_parser


def test_scheduled_for_parsed() -> None:
    parser = _build_arg_parser()
    args = parser.parse_args(
        ["--pipeline", "evening-brief", "--dry-run", "--scheduled-for", "2026-12-27T19:30:00+09:00"]
    )
    assert args.pipeline == "evening-brief"
    assert args.dry_run is True
    assert args.scheduled_for == datetime(2026, 12, 27, 19, 30, tzinfo=timezone(timedelta(hours=9)))


def test_scheduled_for_defaults_to_none() -> None:
    parser = _build_arg_parser()
    args = parser.parse_args([])
    assert args.scheduled_for is None
