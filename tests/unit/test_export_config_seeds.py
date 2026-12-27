"""DB 設定の seed 書き出し・差分検査・monitor (FL-12 / W-2-1-12) の単体テスト。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import yaml

from src.cti.routing_rules import load_seed_from_yaml as load_routing_seed
from src.ops.monitors.config_seeds import check_config_seeds
from src.pir.loader import load_pir_config
from src.prompts.rubric_store import load_seed_rubric
from src.sources.source_store import load_entries
from src.storage.config_store import save_config
from src.storage.run_history import RunHistoryRepository
from src.storage.seed_export import compare_db_and_seeds, export_seeds


def _valid_rubric() -> dict[str, object]:
    return {
        "schema_version": 1,
        "intro": "",
        "sections": [
            {"field_id": "importance", "kind": "rubric", "title": "重要度", "body": "指示本文"},
        ],
        "examples": [],
    }


def _valid_routing() -> list[dict[str, object]]:
    return [
        {
            "id": "R1.fallback",
            "label": "既定",
            "channel": "watch",
            "when": {"always": True},
        }
    ]


def _valid_pir() -> dict[str, object]:
    return {
        "version": 1,
        "priorities": [
            {
                "id": "pir_test",
                "title": "テスト PIR",
                "description": "テスト用途",
                "enabled": True,
                "strong_signals": {"keywords": ["ransomware"]},
            }
        ],
    }


def test_roundtrip_loads_back_equal(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "run_history.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)

    feeds = [{"name": "Test Feed", "url": "https://example.invalid/rss.xml", "enabled": True}]
    routing = _valid_routing()
    pir = _valid_pir()
    rubric = _valid_rubric()

    save_config("feeds", feeds, note="t", db_path=db_path)
    save_config("routing_rules", routing, note="t", db_path=db_path)
    save_config("pir", pir, note="t", db_path=db_path)
    save_config("summarizer_rubric", rubric, note="t", db_path=db_path)

    only = ("feeds", "routing_rules", "pir", "summarizer_rubric")
    report = export_seeds(tmp_path, db_path=db_path, only=only)
    assert report.errors == {}
    assert set(report.written) == set(only)

    # export 直後は --check 相当の差分が 0
    diffs = compare_db_and_seeds(tmp_path, db_path=db_path, only=only)
    assert all(d.status == "ok" and d.diff_count == 0 for d in diffs)

    # 各 loader で読み戻して一致する
    assert load_entries("rss", path=tmp_path / "config/sources/feeds.yaml") == feeds
    loaded_rules = load_routing_seed(tmp_path / "config/delivery/routing_rules.yaml")
    assert loaded_rules == routing
    loaded_pir = load_pir_config(tmp_path / "config/delivery/pir.yaml")
    assert [p.id for p in loaded_pir.priorities] == ["pir_test"]
    loaded_rubric = load_seed_rubric(tmp_path / "config/prompts/summarizer_rubric.yaml")
    assert loaded_rubric is not None
    assert [s.field_id for s in loaded_rubric.sections] == ["importance"]


def test_invalid_value_is_not_written(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "run_history.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)

    # 壊れた routing_rules (未知 channel) と壊れた rubric (sections 欠如)
    save_config(
        "routing_rules",
        [{"id": "bad", "channel": "no_such_channel", "when": {"always": True}}],
        db_path=db_path,
    )
    save_config("summarizer_rubric", {"broken": True}, db_path=db_path)

    seed_routing = tmp_path / "config/delivery/routing_rules.yaml"
    seed_routing.parent.mkdir(parents=True, exist_ok=True)
    seed_routing.write_text("version: 2\nrules: []\n", encoding="utf-8")

    report = export_seeds(tmp_path, db_path=db_path, only=("routing_rules", "summarizer_rubric"))
    assert "routing_rules" in report.errors
    assert "summarizer_rubric" in report.errors
    assert report.written == ()
    # 既存ファイルは書き換わらない & 新規ファイルも作られない
    assert yaml.safe_load(seed_routing.read_text(encoding="utf-8")) == {"version": 2, "rules": []}
    assert not (tmp_path / "config/prompts/summarizer_rubric.yaml").exists()


def test_config_seeds_monitor_emits_stale_finding(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "run_history.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    repo = RunHistoryRepository(db_path=db_path)

    save_config("routing_rules", _valid_routing(), db_path=db_path)
    findings = check_config_seeds(repo, datetime.now(UTC), project_root=tmp_path)
    assert len(findings) == 1
    assert findings[0].key == "config.seed_stale"
    assert findings[0].severity == "info"
    assert "routing_rules" in str(findings[0].detail["keys"])

    # export 後は所見が消える
    report = export_seeds(tmp_path, db_path=db_path, only=("routing_rules",))
    assert report.errors == {}
    assert check_config_seeds(repo, datetime.now(UTC), project_root=tmp_path) == []
