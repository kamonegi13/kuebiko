"""Phase 1-12a: article_victims ストア単体テスト。"""

from __future__ import annotations

from pathlib import Path

from src.export.public_safety_filter import evaluate_public_entry
from src.storage.article_victims_store import (
    ArticleVictimRow,
    list_article_victims,
    to_public_confirmations,
    upsert_article_victims,
)
from src.storage.run_history import RunHistoryRepository


def test_upsert_and_list_article_victims_integrates_with_public_safety(tmp_path: Path) -> None:
    repo = RunHistoryRepository(tmp_path / "victims.db")
    n = upsert_article_victims(
        repo,
        "art-v1",
        [
            ArticleVictimRow(
                article_id="art-v1",
                row_idx=0,
                name="SupplierCo",
                role="supplier",
                impact="disruption",
                confirmation="confirmed",
                country_resolved="JP",
                sector_resolved="technology",
                resolution_source="kb_exact",
            ),
            ArticleVictimRow(
                article_id="art-v1",
                row_idx=1,
                name="UnverifiedClient",
                role="customer",
                impact="possible",
                confirmation="claimed_only",
                resolution_source="article",
            ),
        ],
    )
    assert n == 2
    rows = list_article_victims(repo, "art-v1")
    assert len(rows) == 2
    assert rows[0].role == "supplier"
    assert rows[0].country_resolved == "JP"
    assert rows[1].confirmation == "claimed_only"

    dec = evaluate_public_entry(
        category="breach",
        source_types=["rss"],
        victims=to_public_confirmations(rows),
        text_fields={"headline": "SupplierCo breach impacts UnverifiedClient"},
    )
    assert dec.allowed is True
    assert "SupplierCo" in dec.sanitized_fields["headline"]
    assert "UnverifiedClient" not in dec.sanitized_fields["headline"]
