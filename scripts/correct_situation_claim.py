"""台帳の情勢に訂正の改訂 (claim_revised) を追記する (訂正 1)。

過去の改訂は書き換えず、最新の rev を ``--expected-rev`` で確認したうえで新しい rev を
追記する。既定は dry-run (DB を書かない)。``--apply`` を付けたときだけ書き込む。
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.assessment.situation_store import SituationStore  # noqa: E402
from src.assessment.stateful import title_follows_claim  # noqa: E402


def apply_claim_correction(
    store: SituationStore,
    *,
    situation_id: str,
    new_claim: str,
    expected_rev: int,
    reason: str,
    apply: bool = False,
) -> tuple[int, dict[str, object]]:
    """最新 rev を確認し、訂正改訂の差分を返す (``apply=True`` なら atomic に追記)。"""
    cleaned_claim = new_claim.strip()
    if not cleaned_claim:
        return 2, {"error": "empty_claim", "situation_id": situation_id}

    prev = store.latest_revision(situation_id)
    if prev is None:
        return 2, {"error": "situation_not_found", "situation_id": situation_id}
    if prev.rev != expected_rev:
        return 2, {
            "error": "rev_mismatch",
            "situation_id": situation_id,
            "expected_rev": expected_rev,
            "actual_rev": prev.rev,
        }

    sit = store.get_situation(situation_id)
    will_update_title = bool(sit is not None and title_follows_claim(sit))
    note = f"訂正: {reason.strip()}"

    summary: dict[str, object] = {
        "dry_run": not apply,
        "situation_id": situation_id,
        "expected_rev": expected_rev,
        "old_claim": prev.claim,
        "new_claim": cleaned_claim,
        "delta_type": "claim_revised",
        "delta_note": note,
        "will_update_title": will_update_title,
    }
    if not apply:
        return 0, summary

    now_iso = datetime.now(UTC).isoformat()
    with store._repo.atomic():  # noqa: SLF001
        written = store.add_revision(
            replace(
                prev,
                claim=cleaned_claim,
                delta_type="claim_revised",
                delta_note=note,
                created_at=now_iso,
                run_id="manual-correction",
            )
        )
        if will_update_title:
            store.update_title(situation_id, cleaned_claim)

    summary["new_rev"] = written.rev
    return 0, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Append a claim_revised correction revision to a situation (default: dry-run)."
    )
    parser.add_argument("--situation-id", required=True)
    parser.add_argument("--claim-file", type=Path, required=True)
    parser.add_argument("--expected-rev", type=int, required=True)
    parser.add_argument("--reason", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--db-path", type=Path, default=None)
    args = parser.parse_args(argv)

    new_claim = args.claim_file.read_text(encoding="utf-8").strip()
    store = SituationStore(db_path=args.db_path) if args.db_path else SituationStore()
    code, payload = apply_claim_correction(
        store,
        situation_id=args.situation_id,
        new_claim=new_claim,
        expected_rev=args.expected_rev,
        reason=args.reason,
        apply=args.apply,
    )
    stream = sys.stdout if code == 0 else sys.stderr
    print(json.dumps(payload, ensure_ascii=False, indent=2), file=stream)
    return code


if __name__ == "__main__":
    sys.exit(main())
