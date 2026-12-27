"""既存の事象ニュース現行版へ生成時の出典順 (source_ids) を埋める (CT-16)。

既定は dry-run (DB を書かない)。`--apply` を付けたときだけ 500 件ずつ
`WHERE source_ids IS NULL` で更新する。

解決の優先順:
1. ``generation_inputs`` (``product_kind='eventnews'``、``product_id='<item_id>:v<version>'``)
   の ``input_json.members`` (``n`` 順の ``article_id``)。
2. ``prompt_text`` の ``[N] **<title>** (<feed_title>, ...)`` と構成記事の題の一意照合。
   1 つでも決まらない番号がある版は埋めず、件数だけを報告する。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.storage.run_history import RunHistoryRepository  # noqa: E402

_PROMPT_MEMBERS_END = "\n## 識別子カタログ"
_PROMPT_HEAD_FULL = re.compile(r"^\[(\d+)\]\s+\*\*(.+?)\*\*\s+\((.+),\s+([^,()]+)\)\s*$", re.M)
_PROMPT_HEAD_TITLE = re.compile(r"^\[(\d+)\]\s+\*\*(.+?)\*\*", re.M)
_MEMBER_FIELD_CHAR_CAP = 1400
_BATCH_SIZE = 500


@dataclass(frozen=True)
class PromptHeader:
    index: int
    title: str
    feed_title: str | None


def parse_prompt_headers(prompt_text: str) -> list[PromptHeader]:
    """``prompt_text`` の対象記事節から ``[N] **title**`` を抽出する。"""
    if not prompt_text:
        return []
    body = prompt_text.split(_PROMPT_MEMBERS_END, 1)[0]
    headers: list[PromptHeader] = []
    for line in body.splitlines():
        m = _PROMPT_HEAD_FULL.match(line)
        if m:
            headers.append(
                PromptHeader(
                    index=int(m.group(1)),
                    title=m.group(2),
                    feed_title=m.group(3),
                )
            )
            continue
        m2 = _PROMPT_HEAD_TITLE.match(line)
        if m2:
            headers.append(
                PromptHeader(
                    index=int(m2.group(1)),
                    title=m2.group(2),
                    feed_title=None,
                )
            )
    return headers


def resolve_from_generation_input(input_json: str) -> list[str] | None:
    """``generation_inputs.input_json`` から 1..K の ``article_id`` 列を取り出す。"""
    if not input_json:
        return None
    try:
        data = json.loads(input_json)
    except ValueError:
        return None
    members = data.get("members") if isinstance(data, dict) else None
    if not isinstance(members, list) or not members:
        return None
    indexed: dict[int, str] = {}
    for entry in members:
        if not isinstance(entry, dict):
            return None
        n = entry.get("n")
        aid = entry.get("article_id")
        if not isinstance(n, int) or n < 1 or not isinstance(aid, str) or not aid:
            return None
        if n in indexed:
            return None
        indexed[n] = aid
    expected = list(range(1, len(indexed) + 1))
    if sorted(indexed) != expected:
        return None
    ordered = [indexed[i] for i in expected]
    if len(set(ordered)) != len(ordered):
        return None
    return ordered


def resolve_from_prompt(
    prompt_text: str,
    member_articles: Sequence[tuple[str, str, str]],
) -> tuple[list[str] | None, str]:
    """``prompt_text`` の見出し行と構成記事 ``(article_id, title, feed_title)`` を一意照合する。"""
    headers = parse_prompt_headers(prompt_text)
    if not headers:
        return None, "no_prompt_headers"
    by_index: dict[int, PromptHeader] = {}
    for h in headers:
        if h.index in by_index:
            return None, "duplicate_prompt_index"
        by_index[h.index] = h
    expected = list(range(1, len(by_index) + 1))
    if sorted(by_index) != expected:
        return None, "non_contiguous_indices"

    resolved: list[str] = []
    for i in expected:
        h = by_index[i]
        title_matches = [
            (aid, ft)
            for aid, title, ft in member_articles
            if title == h.title or title[:_MEMBER_FIELD_CHAR_CAP] == h.title
        ]
        if not title_matches:
            return None, "unmatched_title"
        if len(title_matches) > 1 and h.feed_title is not None:
            narrowed = [
                (aid, ft)
                for aid, ft in title_matches
                if ft == h.feed_title or ft[:_MEMBER_FIELD_CHAR_CAP] == h.feed_title
            ]
            if len(narrowed) == 1:
                title_matches = narrowed
        if len(title_matches) != 1:
            return None, "ambiguous_title"
        resolved.append(title_matches[0][0])
    if len(set(resolved)) != len(resolved):
        return None, "duplicate_article_id"
    return resolved, ""


def _cited_indices(body_json: str) -> list[int]:
    if not body_json:
        return []
    try:
        body = json.loads(body_json)
    except ValueError:
        return []
    if not isinstance(body, dict):
        return []
    indices: list[int] = []
    for key in ("facts", "discrepancies", "caveats"):
        rows = body.get(key)
        if not isinstance(rows, list):
            continue
        for r in rows:
            if isinstance(r, dict):
                idx = r.get("source_index")
                if isinstance(idx, int) and idx > 0:
                    indices.append(idx)
    return indices


def _load_generation_inputs(
    repo: RunHistoryRepository, product_ids: Sequence[str]
) -> dict[str, str]:
    """対象 ``product_id`` (``<item_id>:v<version>``) の最新 ``input_json`` を一括取得する。"""
    if not product_ids:
        return {}
    out: dict[str, str] = {}
    with repo._connect() as conn:  # noqa: SLF001
        for start in range(0, len(product_ids), _BATCH_SIZE):
            chunk = list(product_ids[start : start + _BATCH_SIZE])
            ph = ",".join("?" for _ in chunk)
            rows = conn.execute(
                "SELECT product_id, input_json FROM generation_inputs"  # noqa: S608
                f" WHERE product_kind = 'eventnews' AND product_id IN ({ph})"
                " AND input_json IS NOT NULL"
                " ORDER BY id ASC",
                chunk,
            ).fetchall()
            for r in rows:
                out[str(r["product_id"])] = str(r["input_json"])
    return out


def _load_member_articles(
    repo: RunHistoryRepository, item_ids: Sequence[str]
) -> dict[str, list[tuple[str, str, str]]]:
    """事象ごとの構成記事 ``(article_id, title, feed_title)`` を参加順で一括取得する。"""
    if not item_ids:
        return {}
    members_by_item: dict[str, list[str]] = {}
    all_aids: set[str] = set()
    with repo._connect() as conn:  # noqa: SLF001
        for start in range(0, len(item_ids), _BATCH_SIZE):
            chunk = list(item_ids[start : start + _BATCH_SIZE])
            ph = ",".join("?" for _ in chunk)
            rows = conn.execute(
                "SELECT item_id, article_id FROM event_item_members"  # noqa: S608
                f" WHERE item_id IN ({ph}) ORDER BY joined_at ASC",
                chunk,
            ).fetchall()
            for r in rows:
                iid = str(r["item_id"])
                aid = str(r["article_id"])
                members_by_item.setdefault(iid, []).append(aid)
                all_aids.add(aid)

    articles: Mapping[str, Any] = (
        repo.get_articles_by_ids(list(all_aids), prefer_delivered=True) if all_aids else {}
    )
    out: dict[str, list[tuple[str, str, str]]] = {}
    for iid, aids in members_by_item.items():
        out[iid] = [
            (
                aid,
                str(getattr(articles.get(aid), "title", "") or ""),
                str(getattr(articles.get(aid), "feed_title", "") or ""),
            )
            for aid in aids
        ]
    return out


def run_backfill(
    repo: RunHistoryRepository,
    *,
    apply: bool = False,
    out_jsonl: Path | None = None,
    batch_size: int = _BATCH_SIZE,
) -> dict[str, Any]:
    """現行版の未設定 ``source_ids`` を解決し、``apply=True`` ならバッチ更新する。"""
    with repo._connect() as conn:  # noqa: SLF001
        rows = conn.execute(
            "SELECT i.id AS item_id, v.version AS version,"
            " v.prompt_text AS prompt_text, v.body_json AS body_json"
            " FROM event_items i"
            " JOIN event_item_versions v"
            "   ON v.item_id = i.id AND v.version = i.current_version"
            " WHERE i.current_version > 0 AND v.source_ids IS NULL"
            " ORDER BY i.id ASC"
        ).fetchall()

    targets = [
        (
            str(r["item_id"]),
            int(r["version"]),
            str(r["prompt_text"] or ""),
            str(r["body_json"] or ""),
        )
        for r in rows
    ]
    product_ids = [f"{iid}:v{ver}" for iid, ver, _, _ in targets]
    gi_map = _load_generation_inputs(repo, product_ids)
    members_map = _load_member_articles(repo, [iid for iid, _, _, _ in targets])

    updates: list[tuple[str, str, int]] = []
    jsonl_records: list[dict[str, Any]] = []
    filled_gi = 0
    filled_prompt = 0
    skipped_by_reason: dict[str, int] = {}

    for iid, ver, prompt_text, body_json in targets:
        pid = f"{iid}:v{ver}"
        member_tuples = members_map.get(iid, [])
        member_ids = [aid for aid, _, _ in member_tuples]
        cited = _cited_indices(body_json)

        gi_ids = resolve_from_generation_input(gi_map.get(pid, ""))
        if gi_ids is not None:
            filled_gi += 1
            updates.append((json.dumps(gi_ids), iid, ver))
            jsonl_records.append(
                {
                    "item_id": iid,
                    "version": ver,
                    "status": "resolved",
                    "source": "generation_inputs",
                    "source_ids": gi_ids,
                    "expected_source_ids": gi_ids,
                    "member_ids": member_ids,
                    "cited_indices": cited,
                }
            )
            continue

        if not prompt_text:
            reason = "no_source"
            skipped_by_reason[reason] = skipped_by_reason.get(reason, 0) + 1
            jsonl_records.append(
                {
                    "item_id": iid,
                    "version": ver,
                    "status": "skipped",
                    "skip_reason": reason,
                    "member_ids": member_ids,
                    "cited_indices": cited,
                }
            )
            continue

        prompt_ids, reason = resolve_from_prompt(prompt_text, member_tuples)
        if prompt_ids is not None:
            filled_prompt += 1
            updates.append((json.dumps(prompt_ids), iid, ver))
            jsonl_records.append(
                {
                    "item_id": iid,
                    "version": ver,
                    "status": "resolved",
                    "source": "prompt_text",
                    "source_ids": prompt_ids,
                    "expected_source_ids": prompt_ids,
                    "member_ids": member_ids,
                    "cited_indices": cited,
                }
            )
        else:
            skipped_by_reason[reason] = skipped_by_reason.get(reason, 0) + 1
            jsonl_records.append(
                {
                    "item_id": iid,
                    "version": ver,
                    "status": "skipped",
                    "skip_reason": reason,
                    "member_ids": member_ids,
                    "cited_indices": cited,
                }
            )

    if out_jsonl is not None:
        out_jsonl.parent.mkdir(parents=True, exist_ok=True)
        with out_jsonl.open("w", encoding="utf-8") as fh:
            for rec in jsonl_records:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    applied = 0
    if apply and updates:
        for start in range(0, len(updates), batch_size):
            batch = updates[start : start + batch_size]
            with repo._connect() as conn:  # noqa: SLF001
                for src_json, iid, ver in batch:
                    cur = conn.execute(
                        "UPDATE event_item_versions SET source_ids = ?"
                        " WHERE item_id = ? AND version = ? AND source_ids IS NULL",
                        (src_json, iid, ver),
                    )
                    applied += int(cur.rowcount or 0)

    return {
        "dry_run": not apply,
        "scanned": len(targets),
        "filled_total": len(updates),
        "filled_gi": filled_gi,
        "filled_prompt": filled_prompt,
        "skipped_total": sum(skipped_by_reason.values()),
        "skipped_by_reason": skipped_by_reason,
        "applied": applied,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Backfill event_item_versions.source_ids for existing current versions (CT-16)."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write resolved source_ids to DB in batches of 500 (default is dry-run).",
    )
    parser.add_argument(
        "--out-jsonl",
        type=Path,
        default=None,
        help="Optional path to dump per-version resolution records for V21 verification.",
    )
    parser.add_argument("--batch-size", type=int, default=_BATCH_SIZE)
    args = parser.parse_args(argv)

    repo = RunHistoryRepository()
    summary = run_backfill(
        repo,
        apply=args.apply,
        out_jsonl=args.out_jsonl,
        batch_size=max(1, args.batch_size),
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
