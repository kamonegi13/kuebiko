"""Phase 0-03: lanes_and_theatres.yaml のスキーマ・一意性・必須項目検証。"""

from __future__ import annotations

from pathlib import Path

import yaml

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config/cti/lanes_and_theatres.yaml"


def test_lanes_and_theatres_yaml_structure() -> None:
    data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    assert data["schema_version"] == 1

    lanes = data["lanes"]
    assert set(lanes.keys()) == {"A1", "A2", "A3", "A4", "B"}

    for lid in ("A1", "A2", "A3", "A4"):
        assert lanes[lid]["group"] == "lane_a"
        assert lanes[lid]["pir_independent"] is True
        assert lanes[lid]["daily_ui_cap"] > 0
        assert lanes[lid]["owner_steps"]
        assert lanes[lid]["criteria"]

    assert lanes["A1"]["immediate_push"]["forbid_claimed_only_on_alert"] is True
    assert "alert" not in lanes["A1"]["immediate_push"]["claimed_only_channels"]
    assert "japan_watch" in lanes["A1"]["immediate_push"]["claimed_only_channels"]

    assert lanes["B"]["group"] == "lane_b"
    assert lanes["B"]["pir_independent"] is False
    assert lanes["B"]["daily_ui_cap"] > 0

    theatres = data["theatres"]
    ids = [t["id"] for t in theatres]
    assert len(ids) == 10
    assert len(set(ids)) == 10
    assert "none" in ids
    assert "taiwan_strait" in ids
    assert "east_china_sea" in ids
    assert "black_sea_ukraine" in ids
    assert "red_sea_middle_east" in ids
