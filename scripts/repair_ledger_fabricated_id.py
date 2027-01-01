"""台帳汚染 1 件 (s-0d1d43d0227c) の一次テキスト検証付き修復スクリプト (Phase 2 Commit 2)。

使い方:
  # 既定: dry-run (DB 書込なし。一次テキスト検証 + rev=9 前提 + 差分を表示)
  uv run python scripts/repair_ledger_fabricated_id.py

  # 適用 (一次テキストに正しい ID があり偽 ID が無いこと + MAX(rev)=9 を確認し、
  #       situations.title 更新 + 訂正 revision rev=10 を単一トランザクションで追記)
  uv run python scripts/repair_ledger_fabricated_id.py --apply

  # 復元 (MAX(rev)=10 のときのみ rev=10 削除 + situations.title 復元。rev>=11 があれば中止)
  uv run python scripts/repair_ledger_fabricated_id.py --restore data/backups/<file>.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from src.content_gates.generation_checks import evaluate_ledger_identifiers  # noqa: E402
from src.storage.db_backend import atomic, connect  # noqa: E402
from src.storage.run_history import RunHistoryRepository  # noqa: E402

TARGET_SITUATION_ID = "s-0d1d43d0227c"
BAD_ID = "CVE-2019-0748"
GOOD_ID = "CVE-2019-0708"
EXPECTED_LATEST_REV = 9
CORRECTION_DELTA_NOTE = f"一次テキスト照合による識別子訂正 ({GOOD_ID})"
DEFAULT_BACKUP_DIR = Path("data/backups")


def _load_target_state(
    conn: Any, repo: RunHistoryRepository, situation_id: str = TARGET_SITUATION_ID
) -> dict[str, Any]:
    sit_row = conn.execute(
        "SELECT situation_id, status, title FROM situations WHERE situation_id = ?",
        (situation_id,),
    ).fetchone()
    if sit_row is None:
        raise RuntimeError(f"Situation not found: {situation_id}")
    rev_row = conn.execute(
        "SELECT * FROM situation_revisions WHERE situation_id = ? ORDER BY rev DESC LIMIT 1",
        (situation_id,),
    ).fetchone()
    if rev_row is None:
        raise RuntimeError(f"No revisions found for {situation_id}")
    ev_rows = conn.execute(
        "SELECT article_id, assigned_by FROM situation_evidence"
        " WHERE situation_id = ? AND weak_at IS NULL",
        (situation_id,),
    ).fetchall()
    ev_ids = [str(r["article_id"]) for r in ev_rows]
    raw_texts = repo.get_article_raw_grounding_texts(ev_ids)
    combined_raw = "\n".join(t.combined() for t in raw_texts.values())
    return {
        "situation": dict(sit_row),
        "latest_rev": dict(rev_row),
        "ev_ids": ev_ids,
        "raw_texts": raw_texts,
        "has_good_id": GOOD_ID in combined_raw,
        "has_bad_id": BAD_ID in combined_raw,
    }


def run_dry_run(
    conn: Any, repo: RunHistoryRepository, *, situation_id: str = TARGET_SITUATION_ID
) -> bool:
    st = _load_target_state(conn, repo, situation_id)
    sit = st["situation"]
    rev = st["latest_rev"]
    new_title = str(sit["title"]).replace(BAD_ID, GOOD_ID)
    new_claim = str(rev["claim"]).replace(BAD_ID, GOOD_ID)
    check_after = evaluate_ledger_identifiers(
        new_claim,
        cited_ids=st["ev_ids"],
        strong_hist_ids=(),
        weak_hist_ids=(),
        raw_texts=st["raw_texts"],
    )
    ok = (
        int(rev["rev"]) == EXPECTED_LATEST_REV
        and st["has_good_id"]
        and not st["has_bad_id"]
        and BAD_ID in str(sit["title"])
        and BAD_ID in str(rev["claim"])
        and check_after.status == "supported"
    )
    print(f"situation_id : {situation_id} (status={sit['status']})")
    print(f"latest_rev   : {rev['rev']} (expected={EXPECTED_LATEST_REV})")
    print(f"primary_raw  : has_{GOOD_ID}={st['has_good_id']} has_{BAD_ID}={st['has_bad_id']}")
    print(f"title_before : {sit['title']}")
    print(f"title_after  : {new_title}")
    print(f"post_check   : status={check_after.status}")
    print(f"ready_to_apply={ok}")
    return ok


def apply_repair(
    conn: Any,
    repo: RunHistoryRepository,
    *,
    backup_path: Path,
    situation_id: str = TARGET_SITUATION_ID,
    expected_rev: int = EXPECTED_LATEST_REV,
) -> int:
    st = _load_target_state(conn, repo, situation_id)
    sit = st["situation"]
    rev = st["latest_rev"]
    cur_rev = int(rev["rev"])
    if cur_rev != expected_rev:
        raise RuntimeError(f"Expected latest rev={expected_rev}, got rev={cur_rev}")
    if not st["has_good_id"] or st["has_bad_id"]:
        raise RuntimeError(
            f"Primary raw evidence precondition failed: has_good={st['has_good_id']}, "
            f"has_bad={st['has_bad_id']}"
        )
    old_title = str(sit["title"])
    old_claim = str(rev["claim"])
    if BAD_ID not in old_title or BAD_ID not in old_claim:
        raise RuntimeError(f"{BAD_ID} not present in both title and latest claim")

    new_title = old_title.replace(BAD_ID, GOOD_ID)
    new_claim = old_claim.replace(BAD_ID, GOOD_ID)
    post_eval = evaluate_ledger_identifiers(
        new_claim,
        cited_ids=st["ev_ids"],
        strong_hist_ids=(),
        weak_hist_ids=(),
        raw_texts=st["raw_texts"],
    )
    if post_eval.status != "supported":
        raise RuntimeError(f"Post-check status is {post_eval.status}, expected supported")

    new_rev = cur_rev + 1
    now_iso = datetime.now(UTC).isoformat()
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    backup_payload = {
        "situation_id": situation_id,
        "old_title": old_title,
        "new_title": new_title,
        "prev_rev": cur_rev,
        "added_rev": new_rev,
        "bad_id_archived": BAD_ID,
        "good_id": GOOD_ID,
        "backed_up_at": now_iso,
    }
    backup_path.write_text(
        json.dumps(backup_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    with atomic(conn):
        cur = conn.execute(
            "UPDATE situations SET title = ? WHERE situation_id = ? AND title = ?",
            (new_title, situation_id, old_title),
        )
        if int(cur.rowcount or 0) != 1:
            raise RuntimeError(f"Title update rowcount={cur.rowcount} (expected 1)")
        conn.execute(
            "INSERT INTO situation_revisions "
            "(situation_id, rev, run_id, claim, claim_type, leading_hypothesis, confidence,"
            " confidence_basis, hypotheses, assumptions, missing, indicators, implication,"
            " delta_type, delta_note, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                situation_id,
                new_rev,
                "",
                new_claim,
                rev["claim_type"],
                rev["leading_hypothesis"],
                rev["confidence"],
                rev["confidence_basis"],
                rev["hypotheses"],
                rev["assumptions"],
                rev["missing"],
                rev["indicators"],
                rev["implication"],
                "claim_revised",
                CORRECTION_DELTA_NOTE,
                now_iso,
            ),
        )
    return new_rev


def restore_from_json(conn: Any, backup_path: Path) -> None:
    """バックアップ JSON から復元する。追加 revision より新しい revision があれば中止 (S4)。"""
    data = json.loads(backup_path.read_text(encoding="utf-8"))
    sid = str(data["situation_id"])
    added_rev = int(data["added_rev"])
    old_title = str(data["old_title"])
    new_title = str(data["new_title"])

    max_row = conn.execute(
        "SELECT MAX(rev) AS max_rev FROM situation_revisions WHERE situation_id = ?",
        (sid,),
    ).fetchone()
    max_rev = int(max_row["max_rev"]) if max_row and max_row["max_rev"] is not None else -1
    if max_rev != added_rev:
        raise RuntimeError(
            f"Restore aborted: expected MAX(rev)={added_rev}, got {max_rev} "
            "(newer revisions exist or repair was not applied)"
        )
    with atomic(conn):
        cur_del = conn.execute(
            "DELETE FROM situation_revisions WHERE situation_id = ? AND rev = ?",
            (sid, added_rev),
        )
        if int(cur_del.rowcount or 0) != 1:
            raise RuntimeError(f"Expected to delete 1 revision, deleted {cur_del.rowcount}")
        cur_upd = conn.execute(
            "UPDATE situations SET title = ? WHERE situation_id = ? AND title = ?",
            (old_title, sid, new_title),
        )
        if int(cur_upd.rowcount or 0) != 1:
            raise RuntimeError(f"Title restore rowcount={cur_upd.rowcount} (expected 1)")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Repair fabricated CVE in s-0d1d43d0227c.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", default=True)
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--restore", type=Path)
    parser.add_argument("--database-url", default="")
    parser.add_argument("--sqlite-path", default="data/run_history.db")
    parser.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR)
    args = parser.parse_args(argv)

    if args.database_url:
        os.environ["DATABASE_URL"] = args.database_url
    elif not os.environ.get("DATABASE_URL") and args.sqlite_path == "data/run_history.db":
        os.environ["DATABASE_URL"] = "postgresql://kuebiko:kuebiko@127.0.0.1:5433/kuebiko"

    sqlite_path = Path(args.sqlite_path)
    repo = RunHistoryRepository(sqlite_path)
    conn = connect(sqlite_path)
    try:
        if args.restore is not None:
            restore_from_json(conn, args.restore)
            print(f"Restored {TARGET_SITUATION_ID} from {args.restore}")
            return 0
        if args.apply:
            ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
            bpath = args.backup_dir / f"repair_ledger_id_{ts}.json"
            new_rev = apply_repair(conn, repo, backup_path=bpath)
            print(f"Applied repair cleanly: added rev={new_rev}. Backup saved to {bpath}")
            return 0
        ok = run_dry_run(conn, repo)
        return 0 if ok else 1
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
