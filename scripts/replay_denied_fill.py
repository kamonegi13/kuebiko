"""JB-10: 遮断記事 (host_blocked / access_denied) の決定論の被害国補完を再生・適用する。

既定は読み取り専用の dry-run。``--apply`` 指定時のみ、更新対象になりうる行を
``data/eval/denied_fill_backup.csv`` に退避したうえで、``DENIED_SAFE_RULES`` に
一致した空の ``victim_country_iso`` 行だけを更新する。
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.cti.victim_country_fill import INFERRED_RAW_PREFIX, infer_victim_country
from src.pipeline.denied_body_grounding import DENIED_SAFE_RULES
from src.storage.db_backend import connect

_SELECT_DENIED_SQL = """
SELECT a.article_id,
       COALESCE(a.title, '') AS title,
       COALESCE(a.body, '') AS body,
       COALESCE(a.article_type, 'breaking') AS article_type,
       COALESCE(a.category, '') AS category,
       COALESCE(a.victim_country_iso, '') AS victim_country_iso,
       COALESCE(a.victim_country_raw, '') AS victim_country_raw
FROM articles a
WHERE a.status = 'posted'
  AND a.extraction_failure_reason IN ('host_blocked', 'access_denied')
ORDER BY a.id DESC
"""

_SELECT_ORGS_SQL = """
SELECT article_id, value
FROM article_entities
WHERE entity_type = 'victim_org'
  AND article_id = ANY(%s)
"""

_BACKUP_SQL = """
SELECT article_id, victim_country_iso, victim_country_raw
FROM articles
WHERE extraction_failure_reason IN ('host_blocked', 'access_denied')
  AND COALESCE(victim_country_iso, '') = ''
ORDER BY id
"""

_UPDATE_SQL = """
UPDATE articles
SET victim_country_iso = ?, victim_country_raw = ?
WHERE article_id = ?
  AND COALESCE(victim_country_iso, '') = ''
"""


def _load_orgs(conn: object, article_ids: list[str]) -> dict[str, list[str]]:
    if not article_ids:
        return {}
    cur = conn.cursor()  # type: ignore[attr-defined]
    out: dict[str, list[str]] = {}
    placeholders = ",".join("?" for _ in article_ids)
    cur.execute(
        f"SELECT article_id, value FROM article_entities "  # noqa: S608
        f"WHERE entity_type = 'victim_org' AND article_id IN ({placeholders})",
        tuple(article_ids),
    )
    for row in cur.fetchall():
        out.setdefault(str(row["article_id"]), []).append(str(row["value"]))
    return out


def run(*, apply: bool = False, backup_csv: Path = Path("data/eval/denied_fill_backup.csv")) -> int:
    conn = connect()
    try:
        cur = conn.cursor()
        cur.execute(_SELECT_DENIED_SQL)
        rows = list(cur.fetchall())
        ids = [str(r["article_id"]) for r in rows]
        orgs_by_id = _load_orgs(conn, ids)

        hits: list[tuple[str, str, str, bool, bool]] = []
        rule_counts: Counter[str] = Counter()
        for r in rows:
            aid = str(r["article_id"])
            fill = infer_victim_country(
                article_type=str(r["article_type"] or "breaking"),
                category=str(r["category"] or ""),
                victim_orgs=orgs_by_id.get(aid, []),
                title=str(r["title"] or ""),
                summary=str(r["body"] or ""),
                org_history=None,
            )
            if fill is None:
                continue
            safe = fill.rule in DENIED_SAFE_RULES
            empty_iso = not str(r["victim_country_iso"] or "").strip()
            hits.append((aid, fill.rule, fill.iso, safe, empty_iso))
            rule_counts[fill.rule] += 1

        print(f"scanned={len(rows)} hits={len(hits)} rules={dict(rule_counts)}")
        for aid, rule, iso, safe, empty_iso in hits:
            print(f"  {aid}\trule={rule}\tiso={iso}\tsafe={safe}\tempty_iso={empty_iso}")

        if not apply:
            return 0

        to_update = [(aid, rule, iso) for aid, rule, iso, safe, empty in hits if safe and empty]
        backup_csv.parent.mkdir(parents=True, exist_ok=True)
        cur.execute(_BACKUP_SQL)
        backup_rows = list(cur.fetchall())
        with backup_csv.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["article_id", "victim_country_iso", "victim_country_raw"])
            for br in backup_rows:
                writer.writerow(
                    [br["article_id"], br["victim_country_iso"], br["victim_country_raw"]]
                )
        for aid, rule, iso in to_update:
            cur.execute(_UPDATE_SQL, (iso, f"{INFERRED_RAW_PREFIX}{rule}", aid))
        conn.commit()
        print(f"backup_rows={len(backup_rows)} backup_csv={backup_csv} updated={len(to_update)}")
        return 0
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="JB-10 denied victim country replay/backfill")
    parser.add_argument("--apply", action="store_true", help="Apply safe-rule fills to empty rows")
    parser.add_argument(
        "--backup-csv",
        type=Path,
        default=Path("data/eval/denied_fill_backup.csv"),
        help="Backup CSV path used before --apply",
    )
    args = parser.parse_args(argv)
    return run(apply=args.apply, backup_csv=args.backup_csv)


if __name__ == "__main__":
    raise SystemExit(main())
