"""公開面の書き出しの鮮度の見張り (2026-11-28)。"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.ui.services.site_freshness_watch import build_site_freshness_line

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def _meta(root: Path, rel: str, age_hours: float) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = (NOW - timedelta(hours=age_hours)).isoformat()
    path.write_text(json.dumps({"generated_at": stamp}), encoding="utf-8")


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
