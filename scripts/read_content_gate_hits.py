"""M13 内容の関門の影記録 (content_gate_hit) から判定用 CSV 表を作る。

使い方:
    uv run python scripts/read_content_gate_hits.py --check event_count_supersede --limit 40
    uv run python scripts/read_content_gate_hits.py --check summary_event_weekday \\
        --since 2026-12-28T00:00:00Z
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.content_gates.record import EVENT
from src.storage.run_history import RunHistoryRepository

CSV_COLUMNS: tuple[str, ...] = (
    "item_ref",
    "field_name",
    "rule",
    "detail",
    "対象の文",
    "材料の該当箇所",
    "判定 (right/wrong/unclear)",
    "直した後が悪いか (yes/no)",
    "メモ",
)
DEFAULT_LIMIT = 40
_EXCERPT_CHARS = 500


def _order_key(item_ref: str, detail_hash: str) -> str:
    return hashlib.md5(f"{item_ref}{detail_hash}".encode(), usedforsecurity=False).hexdigest()


def _lookup_article(conn: Any, item_ref: str, field_name: str) -> tuple[str, str]:
    row = conn.execute(
        "SELECT title, summary, analyst_note, body FROM articles"
        " WHERE article_id = ? ORDER BY id DESC LIMIT 1",
        (item_ref,),
    ).fetchone()
    if row is None:
        return "", ""
    title = str(row["title"] or "")
    summary = str(row["summary"] or "")
    note = str(row["analyst_note"] or "")
    body = str(row["body"] or "")
    if "title" in field_name:
        target = title
    elif "analyst_note" in field_name:
        target = note
    else:
        target = summary
    return target, body[:_EXCERPT_CHARS]


def _lookup_eventnews(conn: Any, item_ref: str, field_name: str) -> tuple[str, str]:
    ver = conn.execute(
        "SELECT headline, bluf, key_points_json, caveats_json FROM event_item_versions"
        " WHERE item_id = ? ORDER BY version DESC LIMIT 1",
        (item_ref,),
    ).fetchone()
    target = ""
    if ver is not None:
        if "headline" in field_name:
            target = str(ver["headline"] or "")
        elif "bluf" in field_name:
            target = str(ver["bluf"] or "")
        elif "caveat" in field_name:
            target = str(ver["caveats_json"] or "")[:_EXCERPT_CHARS]
        else:
            target = str(ver["key_points_json"] or "")[:_EXCERPT_CHARS]
    members = conn.execute(
        "SELECT a.title, a.summary FROM event_item_members m"
        " JOIN articles a ON a.article_id = m.article_id"
        " WHERE m.item_id = ? ORDER BY a.id DESC LIMIT 5",
        (item_ref,),
    ).fetchall()
    src = " / ".join(f"{str(r['title'] or '')}: {str(r['summary'] or '')[:120]}" for r in members)[
        :_EXCERPT_CHARS
    ]
    return target, src


def _lookup_situation(conn: Any, item_ref: str, field_name: str) -> tuple[str, str]:
    rev = conn.execute(
        "SELECT claim, implication, delta_type FROM situation_revisions"
        " WHERE situation_id = ? ORDER BY version DESC LIMIT 1",
        (item_ref,),
    ).fetchone()
    target = ""
    if rev is not None:
        if "implication" in field_name:
            target = str(rev["implication"] or "")
        elif "delta" in field_name:
            target = f"{rev['delta_type']}: {rev['claim']}"
        else:
            target = str(rev["claim"] or "")
    ev_rows = conn.execute(
        "SELECT polarity, excerpt FROM situation_evidence"
        " WHERE situation_id = ? ORDER BY added_at DESC LIMIT 5",
        (item_ref,),
    ).fetchall()
    src = " / ".join(f"[{r['polarity']}] {str(r['excerpt'] or '')[:120]}" for r in ev_rows)[
        :_EXCERPT_CHARS
    ]
    return target, src


def _lookup_target_and_source(
    conn: Any, product: str, item_ref: str, field_name: str
) -> tuple[str, str]:
    if not item_ref:
        return "", ""
    if product == "article_summary":
        return _lookup_article(conn, item_ref, field_name)
    if product == "event_news":
        return _lookup_eventnews(conn, item_ref, field_name)
    if product == "synthesis_analysis":
        return _lookup_situation(conn, item_ref, field_name)
    return "", ""


def export_hits_csv(
    repo: RunHistoryRepository,
    *,
    check_name: str,
    output_path: Path,
    limit: int = DEFAULT_LIMIT,
    since: str | None = None,
) -> int:
    """指定 check の shadow_events を md5(item_ref||detail_hash) 順で CSV に書き出す。"""
    with repo._connect() as conn:  # noqa: SLF001
        if since:
            raw_rows = conn.execute(
                "SELECT ts, payload_json FROM shadow_events WHERE event = ? AND ts >= ?",
                (EVENT, since),
            ).fetchall()
        else:
            raw_rows = conn.execute(
                "SELECT ts, payload_json FROM shadow_events WHERE event = ?",
                (EVENT,),
            ).fetchall()

        matched: list[dict[str, Any]] = []
        for r in raw_rows:
            try:
                payload = json.loads(str(r["payload_json"] or "{}"))
            except ValueError:
                continue
            if not isinstance(payload, dict) or payload.get("check") != check_name:
                continue
            matched.append(payload)

        matched.sort(
            key=lambda p: _order_key(str(p.get("item_ref") or ""), str(p.get("detail_hash") or ""))
        )
        selected = matched[: max(limit, 0)]

        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", encoding="utf-8", newline="") as fp:
            writer = csv.writer(fp)
            writer.writerow(CSV_COLUMNS)
            for p in selected:
                item_ref = str(p.get("item_ref") or "")
                field_name = str(p.get("field_name") or "")
                product = str(p.get("product") or "")
                target, source = _lookup_target_and_source(conn, product, item_ref, field_name)
                writer.writerow(
                    [
                        item_ref,
                        field_name,
                        str(p.get("rule") or ""),
                        str(p.get("detail") or ""),
                        target,
                        source,
                        "",
                        "",
                        "",
                    ]
                )
    return len(selected)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="M13 content_gate_hit の判定用 CSV を出力する")
    parser.add_argument("--check", required=True, help="CheckSpec.name (例: event_count_supersede)")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="最大出力件数 (既定 40)")
    parser.add_argument("--since", default=None, help="開始時刻 (ISO 8601)")
    parser.add_argument("--output", default=None, help="出力先 CSV パス (省略時は data/eval/...)")
    parser.add_argument("--db-path", default=None, help="SQLite DB パス (テスト/ローカル用)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    repo = (
        RunHistoryRepository(db_path=Path(args.db_path)) if args.db_path else RunHistoryRepository()
    )
    today = datetime.now(UTC).strftime("%Y%m%d")
    out = (
        Path(args.output)
        if args.output
        else Path("data/eval") / f"content_gate_{args.check}_{today}.csv"
    )
    count = export_hits_csv(
        repo,
        check_name=args.check,
        output_path=out,
        limit=args.limit,
        since=args.since,
    )
    print(f"wrote {count} rows -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
