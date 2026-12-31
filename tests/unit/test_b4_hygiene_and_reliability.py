"""Step B4 (3A〜3C + 2D-Local: DB衛生・/assets/* 404・host_checks・Dockerfile) の単体テスト。"""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

from src.storage import config_store
from src.storage.north_star_schema import NORTH_STAR_PG_SCHEMA_SQL
from src.storage.run_history import RunHistoryRepository

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import host_checks as hc  # noqa: E402


def test_compact_all_config_versions_trims_all_keys(tmp_path: Path) -> None:
    db = tmp_path / "cfg.db"
    for i in range(25):
        config_store.save_config("feeds", [{"v": i}], note="auto", db_path=db)
        config_store.save_config("pir", [{"v": i}], note="auto", db_path=db)
    # v1 は自動保護、最新 20 版も残るため各キー 4 件ずつ圧縮される
    deleted = config_store.compact_all_config_versions(keep_latest=20, db_path=db)
    assert deleted == {"feeds": 4, "pir": 4}
    assert len(config_store.list_history("feeds", limit=100, db_path=db)) == 21
    assert len(config_store.list_history("pir", limit=100, db_path=db)) == 21


def test_five_curated_indexes_exist_in_pg_and_sqlite_schemas(tmp_path: Path) -> None:
    expected = (
        "idx_summary_embeddings_created_at",
        "idx_job_run_log_ran_at",
        "idx_shadow_events_ts",
        "idx_event_draft_rejects_created_at",
        "idx_article_victims_country_conf",
    )
    for idx in expected:
        assert idx in NORTH_STAR_PG_SCHEMA_SQL
    repo = RunHistoryRepository(tmp_path / "idx.db")
    with repo._connect() as conn:  # noqa: SLF001
        actual = {
            str(r["name"])
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")
        }
    for idx in expected:
        assert idx in actual


def test_spa_assets_missing_returns_404_not_index_html() -> None:
    from src.ui.app import create_app

    app = create_app()
    client = TestClient(app)
    r = client.get("/app/assets/nonexistent-chunk-12345.js")
    assert r.status_code == 404


def test_host_checks_backup_marker_suppression_and_offsite_opt_out(tmp_path: Path) -> None:
    assert "container_backup" in hc._CONTAINER_SUPPRESSED_BY_MARKER
    check_names = {c[0] for c in hc.CHECK_SPEC}
    assert {"container_backup", "container_tunnel", "container_claude_bridge"} <= check_names

    # offsite.conf / offsite_backup_ok.json 両方不在なら対象外として ok (偽 critical を防ぐ)
    repo = tmp_path / "repo"
    (repo / "data").mkdir(parents=True)
    st, det = hc._check_offsite(repo, 1_800_000_000, {})
    assert st == "ok"
    assert det == "offsite_not_configured"

    # OFFSITE_BACKUP_REQUIRED=0 なら明示無効
    st_off, det_off = hc._check_offsite(repo, 1_800_000_000, {"OFFSITE_BACKUP_REQUIRED": "0"})
    assert st_off == "ok"
    assert det_off == "offsite_disabled"

    # OFFSITE_BACKUP_REQUIRED=1 かつ ok.json 不在なら fail
    st_req, _ = hc._check_offsite(repo, 1_800_000_000, {"OFFSITE_BACKUP_REQUIRED": "1"})
    assert st_req == "fail"


def test_dockerfile_uses_npm_ci_and_drops_git() -> None:
    body = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "npm ci --no-audit --no-fund" in body
    assert "package-lock.json" in body
    apt_block = body.split("apt-get install", 1)[1].split("&&", 1)[0]
    assert " git " not in f" {apt_block} " and "\n        git " not in apt_block
