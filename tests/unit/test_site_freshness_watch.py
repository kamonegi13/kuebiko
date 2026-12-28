"""公開面の書き出し・配信の鮮度の見張り (2026-11-28 / HO-12)。"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.ui.services.site_freshness_watch import (
    build_site_freshness_line,
    check_deploy_stale,
    stamp_age_hours,
)

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def _meta(root: Path, rel: str, age_hours: float) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = (NOW - timedelta(hours=age_hours)).isoformat()
    path.write_text(json.dumps({"generated_at": stamp}), encoding="utf-8")


def _stamp(root: Path, side: str, age_hours: float) -> None:
    path = root / f"deploy_site_last_ok.{side}.json"
    ts_epoch = int((NOW - timedelta(hours=age_hours)).timestamp())
    path.write_text(json.dumps({"ts_epoch": ts_epoch, "side": side}), encoding="utf-8")


def test_fresh_sites_have_no_warning(tmp_path: Path) -> None:
    _meta(tmp_path, "public_site_dist/data/meta.json", 1)
    _meta(tmp_path, "mirror_dist/data/meta.json", 2)

    line = build_site_freshness_line(data_dir=tmp_path, now=NOW)

    assert line is not None and "⚠" not in line


def test_stale_public_site_warns(tmp_path: Path) -> None:
    _meta(tmp_path, "public_site_dist/data/meta.json", 45)
    _meta(tmp_path, "mirror_dist/data/meta.json", 1)

    line = build_site_freshness_line(data_dir=tmp_path, now=NOW)

    assert line is not None and line.startswith("⚠️") and "標準 45h 前 ⚠️" in line


def test_missing_meta_is_not_a_warning(tmp_path: Path) -> None:
    _meta(tmp_path, "public_site_dist/data/meta.json", 1)

    line = build_site_freshness_line(data_dir=tmp_path, now=NOW)

    assert line is not None and "アドバンスド meta なし" in line and "⚠" not in line


def test_old_stamp_warns_even_with_fresh_meta(tmp_path: Path) -> None:
    _meta(tmp_path, "public_site_dist/data/meta.json", 1)
    _meta(tmp_path, "mirror_dist/data/meta.json", 1)
    _stamp(tmp_path, "public", 5)

    line = build_site_freshness_line(data_dir=tmp_path, now=NOW)
    findings = check_deploy_stale(tmp_path, NOW)

    assert line is not None and line.startswith("⚠️") and "配信 public 5h 前 ⚠️" in line
    assert [f.key for f in findings] == ["site.deploy_stale:public"]


def test_stamp_is_checked_per_side(tmp_path: Path) -> None:
    _meta(tmp_path, "public_site_dist/data/meta.json", 1)
    _meta(tmp_path, "mirror_dist/data/meta.json", 1)
    # public は 3h 超で警告、mirror は 7h 超で警告 (5h は OK、9h は警告)
    _stamp(tmp_path, "public", 2)
    _stamp(tmp_path, "mirror", 5)

    assert check_deploy_stale(tmp_path, NOW) == []
    line_ok = build_site_freshness_line(data_dir=tmp_path, now=NOW)
    assert line_ok is not None and "⚠" not in line_ok
    assert "配信 public 2h 前" in line_ok and "配信 mirror 5h 前" in line_ok

    _stamp(tmp_path, "mirror", 9)
    findings = check_deploy_stale(tmp_path, NOW)
    assert [f.key for f in findings] == ["site.deploy_stale:mirror"]
    assert findings[0].severity == "warn"


def test_legacy_single_stamp_returns_none_during_migration(tmp_path: Path) -> None:
    (tmp_path / "deploy_site_last_ok.json").write_text(
        json.dumps({"ts_epoch": int((NOW - timedelta(hours=10)).timestamp())}),
        encoding="utf-8",
    )

    assert stamp_age_hours(tmp_path, "public", NOW) is None
    assert stamp_age_hours(tmp_path, "mirror", NOW) is None
    assert check_deploy_stale(tmp_path, NOW) == []
