"""event_date 年欠落汚染 16 行の安全修復スクリプト (Phase 2 Commit 1)。

使い方:
  # 既定: dry-run (DB 書込なし。全 20 行の関数判定 + 追加汚染 300 日差検査を表示)
  uv run python scripts/repair_event_date_year_off_by_1.py

  # 適用 (固定 16 行許可リストと DB 実値が全件完全一致したときのみ単一トランザクション適用)
  uv run python scripts/repair_event_date_year_off_by_1.py --apply

  # 復元 (適用前バックアップ CSV から厳密条件付きで戻す)
  uv run python scripts/repair_event_date_year_off_by_1.py --restore data/backups/<file>.csv
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from src.pipeline.event_date_year import resolve_missing_year_event_date  # noqa: E402
from src.storage.db_backend import atomic, connect  # noqa: E402


@dataclass(frozen=True)
class RepairSpec:
    """目視正解付け済みの単一行修復仕様。"""

    row_id: int
    expected_old: str
    expected_new: str


#: 目視検証済み 17 行修復許可リスト (2025-12 の 16 行 + S1 走査で確定した 69672)
REPAIR_ALLOWLIST: tuple[RepairSpec, ...] = (
    RepairSpec(69010, "2025-12-24", "2026-12-24"),
    RepairSpec(69343, "2025-12-27", "2026-12-27"),
    RepairSpec(69456, "2025-12-24", "2026-12-24"),
    RepairSpec(69457, "2025-12-24", "2026-12-24"),
    RepairSpec(69553, "2025-12-24", "2026-12-24"),
    RepairSpec(69649, "2025-12-24", "2026-12-24"),
    RepairSpec(69672, "2025-11-09", "2026-11-09"),
    RepairSpec(69763, "2025-12-23", "2026-12-23"),
    RepairSpec(70000, "2025-12-07", "2026-12-07"),
    RepairSpec(70016, "2025-12-24", "2026-12-24"),
    RepairSpec(70048, "2025-12-24", "2026-12-24"),
    RepairSpec(70051, "2025-12-24", "2026-12-24"),
    RepairSpec(70094, "2025-12-24", "2026-12-24"),
    RepairSpec(70112, "2025-12-24", "2026-12-24"),
    RepairSpec(70250, "2025-12-29", "2026-12-29"),
    RepairSpec(70502, "2025-12-27", "2026-12-27"),
    RepairSpec(70714, "2025-12-30", "2026-12-30"),
)

#: 厳密保護すべき正当な 2025-12 歴史記事 4 行 (id -> 保持すべき event_date)
PROTECTED_HISTORICAL: dict[int, str] = {
    67671: "2025-12-01",
    67848: "2025-12-17",
    68756: "2025-12-16",
    68913: "2025-12-18",
}

DEFAULT_BACKUP_DIR = Path("data/backups")


def _parse_dt(val: Any) -> datetime | None:
    if isinstance(val, datetime):
        return val if val.tzinfo is not None else val.replace(tzinfo=UTC)
    if not val:
        return None
    text = str(val).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _fetch_rows_by_ids(conn: Any, ids: Sequence[int]) -> dict[int, dict[str, Any]]:
    if not ids:
        return {}
    ph = ",".join("?" for _ in ids)
    rows = conn.execute(
        "SELECT id, article_id, published_at, published_at_source,"  # noqa: S608
        f" event_date, event_date_precision, body FROM articles WHERE id IN ({ph})",
        list(ids),
    ).fetchall()
    return {int(r["id"]): dict(r) for r in rows}


def run_dry_run(
    conn: Any,
    *,
    allowlist: Sequence[RepairSpec] = REPAIR_ALLOWLIST,
    protected: dict[int, str] | None = None,
) -> tuple[int, int]:
    """全 20 行の関数判定結果と追加汚染候補 (>=300 日差) を表示。(一致件数, 追加候補数)。"""
    prot = PROTECTED_HISTORICAL if protected is None else protected
    all_ids = sorted({*[s.row_id for s in allowlist], *prot.keys()})
    rows = _fetch_rows_by_ids(conn, all_ids)
    allow_map = {s.row_id: s for s in allowlist}

    matched = 0
    print("=== 20-Row Ground-Truth vs Runtime Function Check ===")
    for rid in all_ids:
        r = rows.get(rid)
        if r is None:
            print(f"  MISSING id={rid}")
            continue
        pub_dt = _parse_dt(r["published_at"])
        resolved, changed = resolve_missing_year_event_date(
            r["event_date"],
            str(r["event_date_precision"] or ""),
            body=str(r["body"] or ""),
            published_at=pub_dt,
            published_source=str(r["published_at_source"] or ""),
        )
        if rid in allow_map:
            spec = allow_map[rid]
            db_ok = str(r["event_date"]) == spec.expected_old
            if db_ok:
                matched += 1
            print(
                f"  REPAIR  id={rid} src={r['published_at_source']} "
                f"db={r['event_date']} expected={spec.expected_old}->{spec.expected_new} "
                f"fn={resolved} (changed={changed}) db_match={db_ok}"
            )
        else:
            exp = prot[rid]
            print(
                f"  PROTECT id={rid} src={r['published_at_source']} "
                f"db={r['event_date']} expected={exp} fn={resolved} (changed={changed})"
            )

    # S1: 2026-12-01 以降作成かつ公開日と event_date の差 >= 300 日の追加候補を走査
    extra_rows = conn.execute(
        "SELECT id, article_id, published_at, published_at_source,"
        " event_date, event_date_precision, body"
        " FROM articles"
        " WHERE event_date IS NOT NULL AND published_at IS NOT NULL"
        "   AND created_at >= '2026-12-01T00:00:00Z'"
        " ORDER BY id ASC"
    ).fetchall()
    known = set(all_ids)
    extras = 0
    print("\n=== Extra >=300d Off-by-1 Candidates Outside 20-Row Set ===")
    for r in extra_rows:
        rid = int(r["id"])
        if rid in known:
            continue
        pub_dt = _parse_dt(r["published_at"])
        if pub_dt is None:
            continue
        ev_str = str(r["event_date"] or "")
        try:
            ev_dt = datetime.strptime(ev_str[:10], "%Y-%m-%d").replace(tzinfo=UTC)
        except ValueError:
            continue
        if abs((pub_dt.date() - ev_dt.date()).days) < 300:
            continue
        resolved, changed = resolve_missing_year_event_date(
            ev_str,
            str(r["event_date_precision"] or ""),
            body=str(r["body"] or ""),
            published_at=pub_dt,
            published_source=str(r["published_at_source"] or ""),
        )
        if changed:
            extras += 1
            print(
                f"  EXTRA   id={rid} pub={pub_dt.date()} src={r['published_at_source']} "
                f"db={ev_str} -> fn={resolved}"
            )
    if extras == 0:
        print("  (none)")
    return matched, extras


def apply_repairs(
    conn: Any,
    *,
    backup_path: Path,
    allowlist: Sequence[RepairSpec] = REPAIR_ALLOWLIST,
    protected: dict[int, str] | None = None,
) -> int:
    """許可リスト全件が DB 実値と一致する場合のみ単一トランザクションで更新し事前検証する。"""
    prot = PROTECTED_HISTORICAL if protected is None else protected
    all_ids = sorted({*[s.row_id for s in allowlist], *prot.keys()})
    rows = _fetch_rows_by_ids(conn, all_ids)

    # 1. 事前完全一致検証
    mismatches: list[str] = []
    for spec in allowlist:
        r = rows.get(spec.row_id)
        if r is None:
            mismatches.append(f"missing allowlist id={spec.row_id}")
        elif str(r["event_date"]) != spec.expected_old:
            mismatches.append(
                f"id={spec.row_id}: expected {spec.expected_old}, got {r['event_date']}"
            )
    for pid, exp in prot.items():
        r = rows.get(pid)
        if r is None:
            mismatches.append(f"missing protected id={pid}")
        elif str(r["event_date"]) != exp:
            mismatches.append(f"protected id={pid}: expected {exp}, got {r['event_date']}")
    if mismatches:
        raise RuntimeError("Pre-apply mismatch (aborted):\n  " + "\n  ".join(mismatches))

    # 2. バックアップ CSV 書き出し
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    with backup_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "article_id", "old_event_date", "new_event_date"])
        for spec in allowlist:
            r = rows[spec.row_id]
            writer.writerow(
                [spec.row_id, str(r["article_id"]), spec.expected_old, spec.expected_new]
            )

    # 3. 単一トランザクションで更新 + COMMIT 前事後検証
    with atomic(conn):
        updated = 0
        for spec in allowlist:
            cur = conn.execute(
                "UPDATE articles SET event_date = ? WHERE id = ? AND event_date = ?",
                (spec.expected_new, spec.row_id, spec.expected_old),
            )
            if int(cur.rowcount or 0) != 1:
                raise RuntimeError(f"Expected rowcount=1 for id={spec.row_id}, got {cur.rowcount}")
            updated += 1

        # COMMIT 前検証 (例外時は atomic() が自動 ROLLBACK)
        post_rows = _fetch_rows_by_ids(conn, all_ids)
        for spec in allowlist:
            if str(post_rows[spec.row_id]["event_date"]) != spec.expected_new:
                raise RuntimeError(f"Post-check failed for allowlist id={spec.row_id}")
        for pid, exp in prot.items():
            if str(post_rows[pid]["event_date"]) != exp:
                raise RuntimeError(f"Post-check failed for protected id={pid}")
    return updated


def restore_from_csv(conn: Any, backup_path: Path) -> int:
    """バックアップ CSV から条件付き UPDATE で元の event_date へ復元する (M1)。"""
    with backup_path.open("r", newline="", encoding="utf-8") as fh:
        entries = list(csv.DictReader(fh))
    if not entries:
        raise RuntimeError(f"Backup CSV is empty: {backup_path}")
    with atomic(conn):
        restored = 0
        for row in entries:
            rid = int(row["id"])
            old_ev = row["old_event_date"]
            new_ev = row["new_event_date"]
            cur = conn.execute(
                "UPDATE articles SET event_date = ? WHERE id = ? AND event_date = ?",
                (old_ev, rid, new_ev),
            )
            if int(cur.rowcount or 0) != 1:
                raise RuntimeError(
                    f"Restore precondition failed for id={rid} (expected current={new_ev})"
                )
            restored += 1
    return restored


def _open_db(args: argparse.Namespace) -> Any:
    if args.database_url:
        os.environ["DATABASE_URL"] = args.database_url
    elif not os.environ.get("DATABASE_URL") and args.sqlite_path == "data/run_history.db":
        os.environ["DATABASE_URL"] = "postgresql://kuebiko:kuebiko@127.0.0.1:5433/kuebiko"
    return connect(Path(args.sqlite_path))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Safe repair for off-by-1 year event_date rows.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", default=True, help="Inspect only (default)")
    mode.add_argument("--apply", action="store_true", help="Apply 16-row allowlist with backup")
    mode.add_argument("--restore", type=Path, help="Restore from backup CSV")
    parser.add_argument("--database-url", default="", help="Override DATABASE_URL")
    parser.add_argument("--sqlite-path", default="data/run_history.db", help="Fallback SQLite path")
    parser.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR)
    args = parser.parse_args(argv)

    conn = _open_db(args)
    try:
        if args.restore is not None:
            n = restore_from_csv(conn, args.restore)
            print(f"Restored {n} rows from {args.restore}")
            return 0
        if args.apply:
            ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
            bpath = args.backup_dir / f"repair_event_date_{ts}.csv"
            n = apply_repairs(conn, backup_path=bpath)
            print(f"Applied {n} repairs cleanly. Backup saved to {bpath}")
            return 0
        matched, extras = run_dry_run(conn)
        print(
            f"\nSummary: allowlist_db_matched={matched}/{len(REPAIR_ALLOWLIST)}, "
            f"extra_candidates={extras}"
        )
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
