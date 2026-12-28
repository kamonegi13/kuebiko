"""くり返す内容の監査: 決定論の見本抽出 (ID と空の読み取り表だけを書く)。

仕様: docs/design/coherence_1227/02_detail/content.md「くり返す内容の監査」。
DB は読むだけ (PostgreSQL は SET statement_timeout='20s' と read-only 取引)。
乱数を使わず MD5 順で選ぶため、同じ引数なら常に同じ見本になる。
記事の本文や見出しは書き出さない (ID と層・版・モデル名のみ)。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SAMPLE_COLUMNS: tuple[str, ...] = ("group", "id", "stratum", "prompt_version", "model")
SHEET_COLUMNS: tuple[str, ...] = (
    "group",
    "id",
    "model",
    "prompt_version",
    "error_no",
    "severity",
    "type",
    "field",
    "description",
    "source_ref",
    "reader",
    "note",
)


@dataclass(frozen=True)
class SampleRow:
    group: str
    item_id: str
    stratum: str = ""
    prompt_version: str = ""
    model: str = ""


def _md5_key(value: str) -> str:
    return hashlib.md5(value.encode("utf-8"), usedforsecurity=False).hexdigest()


def _detect_lang(text: str) -> str:
    for ch in text[:200]:
        if "\u3040" <= ch <= "\u30ff" or "\u4e00" <= ch <= "\u9fff":
            return "ja"
    return "en"


def select_stratified_group_a(
    rows: list[dict[str, Any]],
    *,
    since_iso: str,
    until_iso: str,
    limit: int = 30,
) -> list[SampleRow]:
    """群 A (記事の要約): 期間前半/後半 × ja/en × high/medium の 8 層で均等抽出。"""
    if not rows:
        return []
    t_since = datetime.fromisoformat(since_iso.replace("Z", "+00:00"))
    t_until = datetime.fromisoformat(until_iso.replace("Z", "+00:00"))
    mid = t_since + (t_until - t_since) / 2

    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        ts_raw = str(r.get("created_at") or "")
        try:
            ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=UTC)
        except ValueError:
            ts = t_since
        half = "h1" if ts < mid else "h2"
        lang = str(r.get("lang") or _detect_lang(str(r.get("title") or "")))
        imp = str(r.get("importance") or "medium").lower()
        stratum = f"{half}_{lang}_{imp}"
        buckets[stratum].append(r)

    for items in buckets.values():
        items.sort(key=lambda x: _md5_key(str(x["id"])))

    strata = sorted(buckets.keys())
    taken: dict[str, int] = dict.fromkeys(strata, 0)
    picked: list[SampleRow] = []

    # ラウンドロビンで均等に引き、足りない層の残りは大きい層へ回す
    while len(picked) < limit:
        progressed = False
        order = sorted(
            strata,
            key=lambda s: (taken[s], -(len(buckets[s]) - taken[s]), s),
        )
        for s in order:
            if len(picked) >= limit:
                break
            idx = taken[s]
            if idx < len(buckets[s]):
                row = buckets[s][idx]
                taken[s] += 1
                picked.append(
                    SampleRow(
                        group="A",
                        item_id=str(row["id"]),
                        stratum=s,
                        prompt_version=str(row.get("prompt_version") or ""),
                        model=str(row.get("model") or ""),
                    )
                )
                progressed = True
        if not progressed:
            break

    picked.sort(key=lambda x: (x.stratum, _md5_key(x.item_id)))
    return picked


def select_by_md5_per_key(
    rows: list[dict[str, Any]],
    *,
    group: str,
    key_field: str,
    per_key_limit: int,
    id_field: str = "id",
) -> list[SampleRow]:
    """key_field ごとに md5(id) 順で上限件数ずつ選ぶ。"""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        grouped[str(r.get(key_field) or "")].append(r)

    out: list[SampleRow] = []
    for k in sorted(grouped.keys()):
        items = sorted(grouped[k], key=lambda x: _md5_key(str(x[id_field])))
        for row in items[:per_key_limit]:
            out.append(
                SampleRow(
                    group=group,
                    item_id=str(row[id_field]),
                    stratum=k,
                    prompt_version=str(row.get("prompt_version") or ""),
                    model=str(row.get("model") or ""),
                )
            )
    return out


def _fetchall_dicts(cur: Any, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
    cur.execute(sql, params)
    cols = [d[0] for d in (cur.description or ())]
    return [dict(zip(cols, row, strict=False)) for row in cur.fetchall()]


def _adapt_sql(sql: str, is_pg: bool) -> str:
    return sql.replace("?", "%s") if is_pg else sql


def collect_samples(
    conn: Any,
    *,
    since_iso: str,
    until_iso: str,
    model_label: str = "",
    is_pg: bool = False,
) -> list[SampleRow]:
    """DB 接続 (read-only 想定) から A〜E の全群を決定論的に抽出する。"""
    cur = conn.cursor()
    if is_pg:
        cur.execute("SET statement_timeout = '20s'")

    out: list[SampleRow] = []

    def q(sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        try:
            return _fetchall_dicts(cur, _adapt_sql(sql, is_pg), params)
        except Exception:
            if is_pg:
                conn.rollback()
                cur.execute("SET statement_timeout = '20s'")
            return []

    # A: 記事の要約 (30)
    a_rows = q(
        """
        SELECT id, title, importance, created_at, '' AS prompt_version, '' AS model
        FROM articles
        WHERE status = 'posted'
          AND duplicate_of IS NULL
          AND length(COALESCE(body, '')) >= 800
          AND importance IN ('high', 'medium')
          AND created_at >= ? AND created_at <= ?
        """,
        (since_iso, until_iso),
    )
    out.extend(
        select_stratified_group_a(a_rows, since_iso=since_iso, until_iso=until_iso, limit=30)
    )

    # B: 事象ニュース (prompt_version ごと各 20)
    b_rows = q(
        """
        SELECT ei.id AS id,
               COALESCE(v.prompt_version, '') AS prompt_version,
               COALESCE(v.model, '') AS model
        FROM event_items ei
        JOIN event_item_versions v
          ON v.item_id = ei.id AND v.version = ei.current_version
        WHERE ei.merged_into IS NULL
          AND ei.member_count >= 2
          AND v.generated_at >= ? AND v.generated_at <= ?
        """,
        (since_iso, until_iso),
    )
    out.extend(
        select_by_md5_per_key(b_rows, group="B", key_field="prompt_version", per_key_limit=20)
    )

    # C: 台帳 (20)
    c_rows = q(
        """
        SELECT DISTINCT s.situation_id AS id, '' AS prompt_version, '' AS model
        FROM situations s
        JOIN situation_revisions r ON r.situation_id = s.situation_id
        WHERE s.merged_into IS NULL
          AND r.created_at >= ? AND r.created_at <= ?
        """,
        (since_iso, until_iso),
    )
    for row in sorted(c_rows, key=lambda x: _md5_key(str(x["id"])))[:20]:
        out.append(SampleRow(group="C", item_id=str(row["id"])))

    # D1 / D2: 日次 (5)・週次 (1) の総括
    for grp, ptype, lim in (("D1", "daily", 5), ("D2", "weekly", 1)):
        d_rows = q(
            """
            SELECT id, COALESCE(llm_model, '') AS model
            FROM status_synthesis
            WHERE period_type = ?
              AND generated_at >= ? AND generated_at <= ?
            ORDER BY generated_at DESC
            LIMIT ?
            """,
            (ptype, since_iso, until_iso, lim),
        )
        for row in d_rows:
            out.append(SampleRow(group=grp, item_id=str(row["id"]), model=str(row["model"])))

    # D3: Spotlight (llm_model ごと各 5)
    d3_rows = q(
        """
        SELECT id, COALESCE(llm_model, '') AS model, '' AS prompt_version
        FROM pir_spotlight
        WHERE generated_at >= ? AND generated_at <= ?
        """,
        (since_iso, until_iso),
    )
    out.extend(select_by_md5_per_key(d3_rows, group="D3", key_field="model", per_key_limit=5))

    # D4: PIR の要点 (generation_inputs step='pir_daily_focus', model ごと各 5)
    d4_rows = q(
        """
        SELECT id, COALESCE(model, '') AS model, '' AS prompt_version
        FROM generation_inputs
        WHERE step = 'pir_daily_focus'
          AND recorded_at >= ? AND recorded_at <= ?
        """,
        (since_iso, until_iso),
    )
    out.extend(select_by_md5_per_key(d4_rows, group="D4", key_field="model", per_key_limit=5))

    # D5: 朝のブリーフ (3)
    d5_rows = q(
        """
        SELECT id
        FROM daily_briefs
        WHERE slot = 'morning'
          AND generated_at >= ? AND generated_at <= ?
        ORDER BY generated_at DESC
        LIMIT 3
        """,
        (since_iso, until_iso),
    )
    for row in d5_rows:
        out.append(SampleRow(group="D5", item_id=str(row["id"])))

    # E: 本文の翻訳 (15)
    e_rows = q(
        """
        SELECT id
        FROM articles
        WHERE COALESCE(body_ja, '') <> ''
          AND created_at >= ? AND created_at <= ?
        """,
        (since_iso, until_iso),
    )
    for row in sorted(e_rows, key=lambda x: _md5_key(str(x["id"])))[:15]:
        out.append(SampleRow(group="E", item_id=str(row["id"])))

    if model_label:
        out = [
            SampleRow(
                group=r.group,
                item_id=r.item_id,
                stratum=r.stratum,
                prompt_version=r.prompt_version,
                model=r.model or model_label,
            )
            for r in out
        ]
    return out


def write_outputs(out_dir: Path, samples: list[SampleRow]) -> tuple[Path, Path]:
    """sample.csv と空の読み取り表 sheet.csv を書き出す (本文・題は含めない)。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    sample_path = out_dir / "sample.csv"
    sheet_path = out_dir / "sheet.csv"

    with sample_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(SAMPLE_COLUMNS)
        for s in samples:
            w.writerow([s.group, s.item_id, s.stratum, s.prompt_version, s.model])

    with sheet_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(SHEET_COLUMNS)
        for s in samples:
            w.writerow(
                [s.group, s.item_id, s.model, s.prompt_version, "", "", "", "", "", "", "", ""]
            )

    return sample_path, sheet_path


def _open_connection(db_path: Path | None) -> tuple[Any, bool]:
    if db_path is not None:
        return sqlite3.connect(str(db_path)), False
    from src.storage import db_backend

    conn = db_backend.connect()
    return conn, db_backend.is_pg_enabled()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="内容の監査の見本を ID だけで決定論的に抽出する")
    parser.add_argument("--since", required=True, help="開始時刻 (ISO-8601)")
    parser.add_argument(
        "--until",
        default=datetime.now(UTC).isoformat(),
        help="終了時刻 (ISO-8601、既定は今)",
    )
    parser.add_argument(
        "--out",
        default=f"data/eval/content_audit_{datetime.now(UTC).strftime('%Y%m%d')}",
        help="出力ディレクトリ",
    )
    parser.add_argument("--model-label", default="", help="モデル欄が空の行に埋める任意ラベル")
    parser.add_argument("--db", default="", help="テスト用の SQLite パス (省略時は既定の DB)")
    args = parser.parse_args(argv)

    conn, is_pg = _open_connection(Path(args.db) if args.db else None)
    try:
        samples = collect_samples(
            conn,
            since_iso=args.since,
            until_iso=args.until,
            model_label=args.model_label,
            is_pg=is_pg,
        )
    finally:
        conn.close()

    sample_path, sheet_path = write_outputs(Path(args.out), samples)
    print(f"wrote {len(samples)} samples -> {sample_path}, {sheet_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
