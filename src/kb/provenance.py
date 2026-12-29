"""KB 書き込み由来 (`article_kb_provenance`) の記録・前値読出・巻戻し (KB-1-05 / H-E・H-G)。

設計契約:
- `article_kb_provenance` は永続保持 (`purge: none`)。
- `revert_consumer_rows()` は **楽観ロック (`WHERE <field> = provenance.new_value`)** 付きで
  `prev_value` へ復元し、`reverted_at` を打刻する (後から人手編集・再処理された行は触らず報告)。
- `get_prev_values()` は未検証 S/N プロンプトへ KB 適用前の値を渡す隔離契約 (H-G) に使用する。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

#: 書き戻しを許可する `articles` 列ホワイトリスト (SQL インジェクション防止)。
ALLOWED_PROVENANCE_FIELDS: frozenset[str] = frozenset(
    {"victim_country_iso", "victim_sector_canonical"}
)


@dataclass(frozen=True)
class RevertSummary:
    consumer: str
    candidates: int
    reverted: int
    skipped_modified: int
    dry_run: bool


def record_provenance(
    con: Any,
    *,
    article_id: str,
    consumer: str,
    field: str,
    prev_value: str | None,
    new_value: str,
    value_source: str,
    kb_rule: str,
    snapshot_id: str,
    applied_at: str | None = None,
) -> None:
    """KB による `articles` 列補完の前後値と由来を永続記録する (local_override は禁止、M-a)。"""
    if field not in ALLOWED_PROVENANCE_FIELDS:
        raise ValueError(f"unsupported provenance field: {field!r}")
    if value_source.startswith("local"):
        raise ValueError("local_override provenance must not be written to articles")
    ts = applied_at or datetime.now(UTC).isoformat()
    con.execute(
        "INSERT INTO article_kb_provenance "
        "(article_id, consumer, field, prev_value, new_value, value_source, kb_rule, "
        "snapshot_id, applied_at, reverted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
        (
            article_id,
            consumer,
            field,
            prev_value,
            new_value,
            value_source,
            kb_rule,
            snapshot_id,
            ts,
        ),
    )


def get_prev_values(
    con: Any,
    article_ids: Sequence[str],
    field: str,
) -> dict[str, str | None]:
    """指定記事群のうち未巻戻し KB 補完行の ``prev_value`` を返す (S/N 前値隔離用、H-G)。"""
    if field not in ALLOWED_PROVENANCE_FIELDS or not article_ids:
        return {}
    ids = list(dict.fromkeys(article_ids))
    ph = ",".join("?" for _ in ids)
    try:
        rows = con.execute(
            f"SELECT article_id, prev_value FROM article_kb_provenance "  # noqa: S608 — ph は ? プレースホルダのみ
            f"WHERE field = ? AND reverted_at IS NULL AND article_id IN ({ph}) "
            "ORDER BY id ASC",
            [field, *ids],
        ).fetchall()
    except Exception:  # noqa: BLE001 — 表不在テスト DB でもフェイルオープン (H11)
        return {}
    # 最初の適用行の prev_value が「KB 介入前の元の値」
    out: dict[str, str | None] = {}
    for row in rows:
        aid = str(row[0] if not hasattr(row, "keys") else row["article_id"])
        pval = row[1] if not hasattr(row, "keys") else row["prev_value"]
        if aid not in out:
            out[aid] = None if pval is None else str(pval)
    return out


def revert_consumer_rows(
    con: Any,
    *,
    consumer: str,
    since_iso: str,
    apply: bool = False,
    now_iso: str | None = None,
) -> RevertSummary:
    """指定消費者・時刻以降の未巻戻し KB 補完行を楽観ロック付きで復元する (H-E)。"""
    ts = now_iso or datetime.now(UTC).isoformat()
    rows = con.execute(
        "SELECT id, article_id, field, prev_value, new_value FROM article_kb_provenance "
        "WHERE consumer = ? AND applied_at >= ? AND reverted_at IS NULL ORDER BY id DESC",
        (consumer, since_iso),
    ).fetchall()

    reverted = 0
    skipped_modified = 0
    for row in rows:
        pid = int(row[0] if not hasattr(row, "keys") else row["id"])
        aid = str(row[1] if not hasattr(row, "keys") else row["article_id"])
        field = str(row[2] if not hasattr(row, "keys") else row["field"])
        prev_val = row[3] if not hasattr(row, "keys") else row["prev_value"]
        new_val = str(row[4] if not hasattr(row, "keys") else row["new_value"])
        if field not in ALLOWED_PROVENANCE_FIELDS:
            continue
        cur_row = con.execute(
            f"SELECT {field} FROM articles WHERE article_id = ?",  # noqa: S608 — ホワイトリスト検証済
            (aid,),
        ).fetchone()
        if cur_row is None:
            skipped_modified += 1
            continue
        cur_val = cur_row[0] if not hasattr(cur_row, "keys") else cur_row[field]
        if str(cur_val or "") != new_val:
            # 後から人手編集または再処理で変更された行は上書きせずスキップ
            skipped_modified += 1
            continue
        reverted += 1
        if apply:
            con.execute(
                f"UPDATE articles SET {field} = ? "  # noqa: S608 — ホワイトリスト検証済
                f"WHERE article_id = ? AND {field} = ?",
                (prev_val, aid, new_val),
            )
            con.execute(
                "UPDATE article_kb_provenance SET reverted_at = ? WHERE id = ?",
                (ts, pid),
            )
    if apply:
        con.commit()
    return RevertSummary(
        consumer=consumer,
        candidates=len(rows),
        reverted=reverted,
        skipped_modified=skipped_modified,
        dry_run=not apply,
    )
