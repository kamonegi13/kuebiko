"""くり返す内容の監査: 読み取り表 (sheet.csv) を採点し Wilson 95% 区間と型別件数を出す。

仕様: docs/design/coherence_1227/02_detail/content.md「scripts/content_audit_score.py」。
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ERROR_TYPES: frozenset[str] = frozenset(
    {
        "false_discrepancy",
        "polarity",
        "superseded",
        "merged_events",
        "number_or_id",
        "wrong_entity",
        "speaker",
        "date_role",
        "self_contradiction",
        "unsupported_note",
        "omission",
        "region",
        "provenance",
        "label",
        "garbled",
    }
)

_WILSON_Z_95 = 1.959963984540054


@dataclass(frozen=True)
class GroupScore:
    group: str
    prompt_version: str
    n_items: int
    n_unclear: int
    any_error_count: int
    any_error_rate: float
    any_error_ci: tuple[float, float]
    mid_plus_count: int
    mid_plus_rate: float
    mid_plus_ci: tuple[float, float]
    type_counts: dict[str, int]


def wilson_interval(k: int, n: int, *, z: float = _WILSON_Z_95) -> tuple[float, float]:
    """二項割合 k/n の Wilson スコア信頼区間 (既定 95%)。n==0 は (0.0, 0.0)。"""
    if n <= 0:
        return (0.0, 0.0)
    p = k / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def score_rows(rows: list[dict[str, str]]) -> list[GroupScore]:
    """読み取り表の行から (group, prompt_version) ごとの割合と Wilson 95% 区間を算出する。"""
    # (group, prompt_version, id) -> list of row dicts
    items_by_cell: dict[tuple[str, str], dict[str, list[dict[str, str]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for r in rows:
        grp = (r.get("group") or "").strip()
        pv = (r.get("prompt_version") or "").strip()
        item_id = (r.get("id") or "").strip()
        if not grp or not item_id:
            continue
        items_by_cell[(grp, pv)][item_id].append(r)

    results: list[GroupScore] = []
    for (grp, pv), items in sorted(items_by_cell.items()):
        n_items = 0
        n_unclear = 0
        any_err = 0
        mid_plus = 0
        type_counts: Counter[str] = Counter()

        for item_rows in items.values():
            severities = {(r.get("severity") or "").strip().lower() for r in item_rows}
            # 対象全体が unclear のみの場合は分母から除外する
            non_empty_sev = {s for s in severities if s}
            if non_empty_sev == {"unclear"}:
                n_unclear += 1
                continue

            n_items += 1
            has_any = False
            has_mid_plus = False
            for r in item_rows:
                eno = (r.get("error_no") or "").strip()
                sev = (r.get("severity") or "").strip().lower()
                etype = (r.get("type") or "").strip()
                if eno == "0" or (not sev and not etype):
                    continue
                if sev == "unclear":
                    continue
                if sev in ("major", "mid", "minor"):
                    has_any = True
                if sev in ("major", "mid"):
                    has_mid_plus = True
                if etype:
                    type_counts[etype] += 1

            if has_any:
                any_err += 1
            if has_mid_plus:
                mid_plus += 1

        results.append(
            GroupScore(
                group=grp,
                prompt_version=pv,
                n_items=n_items,
                n_unclear=n_unclear,
                any_error_count=any_err,
                any_error_rate=(any_err / n_items) if n_items else 0.0,
                any_error_ci=wilson_interval(any_err, n_items),
                mid_plus_count=mid_plus,
                mid_plus_rate=(mid_plus / n_items) if n_items else 0.0,
                mid_plus_ci=wilson_interval(mid_plus, n_items),
                type_counts=dict(sorted(type_counts.items())),
            )
        )
    return results


def score_csv(path: Path) -> list[GroupScore]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return score_rows(list(csv.DictReader(f)))


def format_markdown(scores: list[GroupScore]) -> str:
    lines = [
        "| 群 | prompt_version | n (unclear除) | 誤りあり (95% CI) | mid 以上 (95% CI) |",
        "|---|---|---:|---:|---:|",
    ]
    for s in scores:
        any_str = (
            f"{s.any_error_count}/{s.n_items} ({s.any_error_rate * 100:.1f}%, "
            f"[{s.any_error_ci[0] * 100:.1f}–{s.any_error_ci[1] * 100:.1f}%])"
        )
        mid_str = (
            f"{s.mid_plus_count}/{s.n_items} ({s.mid_plus_rate * 100:.1f}%, "
            f"[{s.mid_plus_ci[0] * 100:.1f}–{s.mid_plus_ci[1] * 100:.1f}%])"
        )
        lines.append(
            f"| {s.group} | {s.prompt_version or '-'} | {s.n_items} (u={s.n_unclear}) | "
            f"{any_str} | {mid_str} |"
        )
    return "\n".join(lines)


def to_json_payload(scores: list[GroupScore]) -> list[dict[str, Any]]:
    return [
        {
            "group": s.group,
            "prompt_version": s.prompt_version,
            "n_items": s.n_items,
            "n_unclear": s.n_unclear,
            "any_error_count": s.any_error_count,
            "any_error_rate": round(s.any_error_rate, 4),
            "any_error_ci": [round(s.any_error_ci[0], 4), round(s.any_error_ci[1], 4)],
            "mid_plus_count": s.mid_plus_count,
            "mid_plus_rate": round(s.mid_plus_rate, 4),
            "mid_plus_ci": [round(s.mid_plus_ci[0], 4), round(s.mid_plus_ci[1], 4)],
            "type_counts": s.type_counts,
        }
        for s in scores
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="内容の監査 sheet.csv を採点する")
    parser.add_argument("sheet", type=Path, help="読み取り表 (sheet.csv)")
    parser.add_argument("--json", action="store_true", help="JSON 形式で出力")
    args = parser.parse_args(argv)

    scores = score_csv(args.sheet)
    if args.json:
        print(json.dumps(to_json_payload(scores), ensure_ascii=False, indent=2))
    else:
        print(format_markdown(scores))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
