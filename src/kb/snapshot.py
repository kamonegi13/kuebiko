"""不変 KB スナップショット (`kb_snapshots`) と凍結アーカイブ生成 (KB-1-05 / H14・H-E)。

設計契約:
- `combined_sha256` は全 Tier B `kb_meta` + `NORM_VERSION` + Tier A 公開 YAML +
  **DB `jp_ci_operators` (UI 編集可能名簿の現行内容)** をすべて包含する。
- 凍結アーカイブ (`data/kb/snapshots/<snapshot_id>.sqlite.gz`) に Tier B テーブル全行と
  `snapshot_tier_a (jp_ci_operators)` を格納し、`SnapshotKBStore` で完全再生可能にする。
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.cti.ci_operator_roster import load_operators
from src.kb.normalize import NORM_VERSION
from src.storage.kb_schema import ensure_kb_schema

DEFAULT_SNAPSHOT_DIR = Path("data/kb/snapshots")
_TIER_A_YAML_PATHS: tuple[Path, ...] = (
    Path("config/cti/vendors.yaml"),
    Path("config/cti/kb_wikidata_sector_map.yaml"),
    Path("config/cti/kb_homonym_risk.yaml"),
    Path("config/cti/kb_curated_links.yaml"),
    Path("config/cti/countries.yaml"),
    Path("config/cti/victim_sectors.yaml"),
)


@dataclass(frozen=True)
class SnapshotResult:
    snapshot_id: str
    combined_sha256: str
    archive_path: str
    sources: dict[str, Any]


def _row_get(row: Any, idx: int, key: str) -> Any:
    return row[key] if hasattr(row, "keys") else row[idx]


def create_kb_snapshot(
    con: Any,
    *,
    snapshot_dir: Path = DEFAULT_SNAPSHOT_DIR,
    write_archive: bool = True,
    now_iso: str | None = None,
) -> SnapshotResult:
    """現行 Tier B + Tier A (DB `jp_ci_operators` 含む) の不変スナップショットを記録・凍結する。"""
    ts = now_iso or datetime.now(UTC).isoformat()
    date_tag = ts[:10].replace("-", "")

    meta_rows = con.execute(
        "SELECT source, version_tag, norm_version, row_count, ingested_at "
        "FROM kb_meta ORDER BY source"
    ).fetchall()
    sources: dict[str, Any] = {}
    for r in meta_rows:
        sources[str(_row_get(r, 0, "source"))] = {
            "version_tag": str(_row_get(r, 1, "version_tag")),
            "norm_version": str(_row_get(r, 2, "norm_version")),
            "row_count": int(_row_get(r, 3, "row_count")),
            "ingested_at": str(_row_get(r, 4, "ingested_at")),
        }

    # Tier A 公開 YAML ハッシュ
    yaml_hashes: dict[str, str] = {}
    repo_root = Path(__file__).resolve().parents[2]
    for rel in _TIER_A_YAML_PATHS:
        p = repo_root / rel
        if p.exists():
            yaml_hashes[rel.as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
    sources["tier_a_yamls"] = yaml_hashes

    # H-E: UI 編集可能な DB jp_ci_operators もスナップショットハッシュと凍結アーカイブに含める
    ops_payload = [op.as_dict() for op in load_operators()]
    ops_json = json.dumps(ops_payload, ensure_ascii=False, sort_keys=True)
    sources["jp_ci_operators"] = {
        "row_count": len(ops_payload),
        "sha256": hashlib.sha256(ops_json.encode("utf-8")).hexdigest()[:16],
    }

    hash_input = json.dumps(
        {"norm_version": NORM_VERSION, "sources": sources},
        ensure_ascii=False,
        sort_keys=True,
    )
    combined_sha = hashlib.sha256(hash_input.encode("utf-8")).hexdigest()
    snapshot_id = f"kb-{date_tag}-{combined_sha[:12]}"

    archive_rel = ""
    if write_archive:
        snapshot_dir.mkdir(parents=True, exist_ok=True)
        archive_path = snapshot_dir / f"{snapshot_id}.sqlite.gz"
        _export_frozen_sqlite_gz(
            con,
            archive_path,
            ops_json=ops_json,
            snapshot_id=snapshot_id,
            combined_sha=combined_sha,
            sources_json=json.dumps(sources, ensure_ascii=False, sort_keys=True),
            ts=ts,
        )
        archive_rel = archive_path.as_posix()

    con.execute(
        "INSERT INTO kb_snapshots "
        "(snapshot_id, combined_sha256, norm_version, sources_json, archive_path, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (snapshot_id) DO UPDATE SET "
        "archive_path=excluded.archive_path, created_at=excluded.created_at",
        (
            snapshot_id,
            combined_sha,
            NORM_VERSION,
            json.dumps(sources, ensure_ascii=False, sort_keys=True),
            archive_rel,
            ts,
        ),
    )
    con.commit()
    return SnapshotResult(
        snapshot_id=snapshot_id,
        combined_sha256=combined_sha,
        archive_path=archive_rel,
        sources=sources,
    )


def _export_frozen_sqlite_gz(
    src_con: Any,
    out_gz: Path,
    *,
    ops_json: str,
    snapshot_id: str,
    combined_sha: str,
    sources_json: str,
    ts: str,
) -> None:
    with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as tmp_db:
        tmp_db_path = Path(tmp_db.name)
    dst = sqlite3.connect(str(tmp_db_path))
    try:
        ensure_kb_schema(dst, dialect="sqlite")
        dst.execute(
            "CREATE TABLE IF NOT EXISTS snapshot_tier_a (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        dst.execute("INSERT INTO snapshot_tier_a VALUES ('jp_ci_operators', ?)", (ops_json,))
        tables = (
            ("kb_entities", 16),
            ("kb_aliases", 6),
            ("kb_entity_domains", 5),
            ("kb_relations", 5),
            ("kb_meta", 8),
        )
        for tbl, ncols in tables:
            rows = src_con.execute(f"SELECT * FROM {tbl}").fetchall()  # noqa: S608 — 固定タプル
            if rows:
                ph = ",".join("?" for _ in range(ncols))
                dst.executemany(
                    f"INSERT INTO {tbl} VALUES ({ph})",  # noqa: S608
                    [tuple(r[i] for i in range(ncols)) for r in rows],
                )
        dst.execute(
            "INSERT INTO kb_snapshots VALUES (?, ?, ?, ?, ?, ?)",
            (snapshot_id, combined_sha, NORM_VERSION, sources_json, out_gz.as_posix(), ts),
        )
        dst.commit()
    finally:
        dst.close()

    tmp_gz = out_gz.with_suffix(".gz.tmp")
    with tmp_db_path.open("rb") as src_f, gzip.open(tmp_gz, "wb", compresslevel=6) as dst_f:
        while chunk := src_f.read(1 << 20):
            dst_f.write(chunk)
    os.replace(tmp_gz, out_gz)
    tmp_db_path.unlink(missing_ok=True)
