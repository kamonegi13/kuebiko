"""NVD CPE KB 投入 (src/kb/nvd_ingest.py / KB-1-03) の単体テスト。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from src.kb.nvd_ingest import apply_nvd_rows, build_nvd_bundle, sync_nvd_kb_safely
from src.storage.kb_schema import ensure_kb_schema


def test_nvd_bundle_filters_noise_and_non_actors() -> None:
    """H7: n/a / unknown / 短語 / non_actor_orgs を除外し統一 vendor:/prod: ID を生成。"""
    cache = {
        "CVE-2026-0001": {"vendors": ["cisco"], "products": ["ios_xe", "asa"]},
        "CVE-2026-0002": {"vendors": ["n/a", "unknown", "ab", "pentagon"], "products": ["foo"]},
        "CVE-2026-0003": {"vendors": ["ivanti"], "products": ["connect_secure"]},
        "CVE-2026-0004": {"vendors": ["cisco", "ivanti"], "products": ["ambiguous_prod"]},
    }
    bundle = build_nvd_bundle(cache)
    ids = {e["entity_id"] for e in bundle.entities}
    assert "vendor:cisco" in ids
    assert "vendor:ivanti" in ids
    assert "prod:cisco:iosxe" in ids
    assert "prod:ivanti:connectsecure" in ids
    # ノイズと非アクターは除外
    assert all("pentagon" not in eid for eid in ids)
    assert all("unknown" not in eid for eid in ids)
    # 複数ベンダ CVE の製品は曖昧なので product_of にしない
    assert all("ambiguousprod" not in eid for eid in ids)
    rel_keys = {(r[0], r[1], r[2]) for r in bundle.relations}
    assert ("prod:ivanti:connectsecure", "product_of", "vendor:ivanti") in rel_keys


def test_apply_nvd_rows_preserves_reconciled_cluster_id() -> None:
    """C-A: 週次 NVD 再投入で既存の same_as 統合済み cluster_id を破壊しないこと。"""
    con = sqlite3.connect(":memory:")
    ensure_kb_schema(con, dialect="sqlite")
    cache = {"CVE-2026-0001": {"vendors": ["cisco"], "products": ["ios_xe"]}}
    b1 = build_nvd_bundle(cache)
    apply_nvd_rows(con, b1, version_tag="20261229")

    # reconcile_clusters が vendor:cisco -> wd:Q173395 へ統合した状態を模擬
    con.execute("UPDATE kb_entities SET cluster_id = 'wd:Q173395' WHERE entity_id = 'vendor:cisco'")
    con.commit()

    # 週次再投入後も cluster_id='wd:Q173395' が維持される
    b2 = build_nvd_bundle(
        {
            "CVE-2026-0001": {"vendors": ["cisco"], "products": ["ios_xe"]},
            "CVE-2026-0002": {"vendors": ["cisco"], "products": ["nx_os"]},
        }
    )
    apply_nvd_rows(con, b2, version_tag="20261230")
    row = con.execute(
        "SELECT cluster_id, cve_count FROM kb_entities WHERE entity_id = 'vendor:cisco'"
    ).fetchone()
    assert row == ("wd:Q173395", 2)


def test_sync_nvd_kb_safely_never_raises(tmp_path: Path) -> None:
    """M-c: 不正 JSON や不在ファイルでも例外を投げず None を返す。"""
    assert sync_nvd_kb_safely(cache_path=tmp_path / "missing.json") is None
    bad = tmp_path / "bad.json"
    bad.write_text("{broken json", encoding="utf-8")
    assert sync_nvd_kb_safely(cache_path=bad) is None

    good = tmp_path / "good.json"
    good.write_text(
        json.dumps({"CVE-2026-9999": {"vendors": ["fortinet"], "products": ["fortios"]}}),
        encoding="utf-8",
    )
    con = sqlite3.connect(":memory:")
    ensure_kb_schema(con, dialect="sqlite")
    stats = sync_nvd_kb_safely(cache_path=good, con=con)
    assert stats is not None and stats["vendors"] == 1 and stats["products"] == 1
