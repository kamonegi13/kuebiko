"""scripts/cleanup_stale_actor_entities.py の --actor-id 指定テスト (CT-05)。"""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.storage.run_history import RunHistoryRepository, RunRecord

_SCRIPT_PATH = Path(__file__).resolve().parents[2] / "scripts/cleanup_stale_actor_entities.py"


def _load_script() -> Any:
    spec = importlib.util.spec_from_file_location("cleanup_stale_actor_entities", _SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_actor_id_option_limits_cleanup_scope(tmp_path: Path) -> None:
    """--actor-id を渡すと指定した actor だけが削除候補・削除対象になる。"""
    mod = _load_script()
    repo = RunHistoryRepository(db_path=tmp_path / "cleanup.db")
    now = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)
    repo.start_run(RunRecord(started_at=now, pipeline="p", dry_run=False, triggered_by="manual"))
    with repo._connect() as conn:
        conn.execute(
            "INSERT INTO articles"
            " (run_id, article_id, title, summary, body, url, status, feed_title, created_at)"
            " VALUES (1, 'art-1', 'Electrum wallet phishing', 'Wallet attack', "
            " 'Electrum wallet users targeted.', 'https://example.test/1', 'posted', 'FeedA', ?)",
            (now.isoformat(),),
        )
        conn.execute(
            "INSERT INTO article_entities (article_id, entity_type, value, created_at)"
            " VALUES ('art-1', 'actor', 'sandworm', ?), ('art-1', 'actor', 'lazarus', ?)",
            (now.isoformat(), now.isoformat()),
        )

    # dry-run で sandworm のみ対象
    stats_dry = mod.run_cli(["--actor-id", "sandworm"], repo=repo)
    assert stats_dry.checked == 1
    assert stats_dry.deleted == 0
    assert [v for _, v, _ in stats_dry.delete_candidates] == ["sandworm"]

    # --apply で sandworm のみ消え、lazarus はそのまま残る
    stats_apply = mod.run_cli(["--actor-id", "sandworm", "--apply"], repo=repo)
    assert stats_apply.deleted == 1
    with repo._connect() as conn:
        remaining = [
            str(r["value"])
            for r in conn.execute(
                "SELECT value FROM article_entities"
                " WHERE article_id='art-1' AND entity_type='actor'"
            ).fetchall()
        ]
    assert remaining == ["lazarus"]
