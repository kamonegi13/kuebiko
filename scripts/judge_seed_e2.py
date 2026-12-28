#!/usr/bin/env python3
"""s27 開設 seed フィルタ (LEDGER_SEED_E2) の標本固定・裁定・採点 (FL-01)。

Usage::
    uv run python scripts/judge_seed_e2.py freeze
    uv run python scripts/judge_seed_e2.py label
    uv run python scripts/judge_seed_e2.py score
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import io
import json
import math
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

OUT_DIR = _REPO / "data" / "eval" / "seed_e2_s27"
ITEMS_PATH = OUT_DIR / "items.jsonl"
LABELS_PATH = OUT_DIR / "labels.json"

TARGET_MODEL = "kuebiko-sft:s27det28c"
SINCE_TS = "2026-12-25T05"
MIN_KEPT_ROWS = 50
MAX_OPUS_CALLS = 300
WILSON_UPPER_LIMIT = 0.25
SAME_EVENT_LOSS_LIMIT = 0.05
_Z_95 = 1.96

_FREEZE_SQL = f"""
WITH e AS (
  SELECT payload_json::jsonb AS p FROM shadow_events
  WHERE event = 'ledger_seed_probe_shadow'
    AND ts >= '{SINCE_TS}'
    AND payload_json::jsonb->>'model' = '{TARGET_MODEL}'
  LIMIT 500
), r AS (
  SELECT
    p->>'situation' AS claim_id,
    NULLIF(p->>'claim', '') AS payload_claim,
    x.aid,
    x.decision,
    (p->'probabilities'->>x.aid)::float AS prob
  FROM e, LATERAL (
    SELECT jsonb_array_elements_text(p->'e2_removed_ids') AS aid, 'removed' AS decision
    UNION ALL
    SELECT jsonb_array_elements_text(p->'e2_kept_ids') AS aid, 'kept' AS decision
  ) x
)
SELECT
  r.claim_id,
  COALESCE(r.payload_claim, b.claim, '') AS claim,
  r.aid,
  r.decision,
  COALESCE(r.prob::text, '') AS prob,
  COALESCE(a.title, '') AS title,
  COALESCE(a.summary, '') AS summary
FROM r
LEFT JOIN detect_bundles b ON b.claim_id = r.claim_id
JOIN LATERAL (
  SELECT title, summary FROM articles WHERE article_id = r.aid ORDER BY id DESC LIMIT 1
) a ON true
ORDER BY r.claim_id, r.aid
LIMIT 1000
""".strip()

_JUDGE_INSTRUCTION = """\
あなたは CTI (サイバー脅威インテリジェンス) の情勢台帳の根拠審査官です。
与えられた情勢の主張 (claim) と 1 本の記事 (題名・要約) の組について、
その記事が claim の根拠としてどの関係にあるかを 3 区分で判定してください。

区分:
- same_event: claim が述べる同一の事象・脆弱性悪用・攻撃キャンペーン・政策動向を直接扱う記事
- downstream_victim: 同じ供給元侵害や同じ脆弱性から波及した別の下流被害組織の報告
- other: 別の事案・無関係な背景・別トピックの記事

判定の規則:
- 与えられた claim・題名・要約だけで判断する (推測で補わない)。
- 迷う場合は boundary=true にする。
- reason は 1〜2 文で根拠を書く。
"""


class SeedE2Label(BaseModel):
    label: Literal["same_event", "downstream_victim", "other"]
    reason: str
    boundary: bool


def wilson_upper(successes: int, total: int, z: float = _Z_95) -> float:
    """95% Wilson スコア信頼区間の上限 (total=0 は 1.0)。"""
    if total <= 0:
        return 1.0
    p = successes / total
    z2 = z * z
    denom = 1.0 + z2 / total
    center = p + z2 / (2.0 * total)
    margin = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)
    return min(1.0, (center + margin) / denom)


def _query_pg_csv(sql: str) -> list[list[str]]:
    res = subprocess.run(
        [
            "docker",
            "exec",
            "postgres",
            "psql",
            "-U",
            "kuebiko",
            "-d",
            "kuebiko",
            "-v",
            "ON_ERROR_STOP=1",
            "-Atc",
            "SET statement_timeout='20s';",
            "-c",
            f"COPY ({sql}) TO STDOUT WITH (FORMAT csv)",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    # 1 行目の "SET" を除いて CSV を読む
    lines = [ln for ln in res.stdout.splitlines() if ln != "SET"]
    return list(csv.reader(io.StringIO("\n".join(lines))))


def item_key(claim_id: str, aid: str) -> str:
    return f"{claim_id}|{aid}"


def cmd_freeze(out_dir: Path = OUT_DIR) -> int:
    rows = _query_pg_csv(_FREEZE_SQL)
    out_dir.mkdir(parents=True, exist_ok=True)
    items_path = out_dir / "items.jsonl"

    kept_total = 0
    removed_total = 0
    skipped_no_claim = 0
    kept_judgeable = 0
    removed_judgeable = 0
    written: list[dict[str, Any]] = []

    for row in rows:
        if len(row) < 7:
            continue
        claim_id, claim, aid, decision, prob_raw, title, summary = row[:7]
        if decision == "kept":
            kept_total += 1
        elif decision == "removed":
            removed_total += 1
        if not claim.strip():
            skipped_no_claim += 1
            continue
        if decision == "kept":
            kept_judgeable += 1
        elif decision == "removed":
            removed_judgeable += 1
        prob = float(prob_raw) if prob_raw else None
        written.append(
            {
                "key": item_key(claim_id, aid),
                "claim_id": claim_id,
                "claim": claim,
                "aid": aid,
                "decision": decision,
                "prob": prob,
                "title": title,
                "summary": summary,
            }
        )

    with items_path.open("w", encoding="utf-8") as fh:
        for rec in written:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    digest = hashlib.sha256(items_path.read_bytes()).hexdigest()
    report = {
        "model": TARGET_MODEL,
        "since": SINCE_TS,
        "total_rows": len(rows),
        "judgeable_rows": len(written),
        "skipped_no_claim": skipped_no_claim,
        "kept_total": kept_total,
        "removed_total": removed_total,
        "kept_judgeable": kept_judgeable,
        "removed_judgeable": removed_judgeable,
        "ready": kept_judgeable >= MIN_KEPT_ROWS,
        "sha256": digest,
        "items_path": str(items_path),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def cmd_label(out_dir: Path = OUT_DIR, max_calls: int = MAX_OPUS_CALLS) -> int:
    from scripts.s26_imp.opus import (
        OpusBudget,
        OpusStopError,
        append_ledger,
        make_opus_judge,
    )

    items_path = out_dir / "items.jsonl"
    labels_path = out_dir / "labels.json"
    if not items_path.exists():
        print(f"items.jsonl が無い。先に freeze を実行する: {items_path}", file=sys.stderr)
        return 1

    items = [json.loads(ln) for ln in items_path.read_text(encoding="utf-8").splitlines() if ln]
    existing: dict[str, list[dict[str, Any]]] = (
        json.loads(labels_path.read_text(encoding="utf-8")) if labels_path.exists() else {}
    )
    budget = OpusBudget("SEED-E2-S27", max_calls)
    judge = make_opus_judge(SeedE2Label, _JUDGE_INSTRUCTION, effort="high", budget=budget)

    async def _run() -> None:
        sem = asyncio.Semaphore(5)

        async def _one(it: dict[str, Any], pass_no: int) -> None:
            key = str(it["key"])
            if len(existing.get(key, [])) >= pass_no:
                return
            # 確率と decision は渡さない (FL-01)
            payload = {
                "claim": it["claim"],
                "title": it["title"],
                "summary": it["summary"],
            }
            prompt = "この記事と claim の関係を 3 区分で判定してください。" + (
                "" if pass_no == 1 else f" [独立判定 {pass_no} 回目]"
            )
            async with sem:
                verdict = await judge(prompt, payload, f"pass{pass_no}")
            if verdict is not None:
                existing.setdefault(key, []).append(verdict.model_dump())

        await asyncio.gather(*[_one(it, n) for it in items for n in (1, 2)])

    try:
        asyncio.run(_run())
    except OpusStopError as exc:
        labels_path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
        append_ledger("SEED-E2-S27", "seed_e2_s27", budget, stopped=str(exc))
        raise

    labels_path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
    append_ledger("SEED-E2-S27", "seed_e2_s27", budget, n=len(existing))
    print(f"labeled {len(existing)}/{len(items)} items -> {labels_path}")
    return 0


def score_records(
    items: list[dict[str, Any]], labels: dict[str, list[dict[str, Any]]]
) -> dict[str, Any]:
    """2 回一致の裁定から FL-01 の合否線を計算する (純関数)。"""
    by_key = {str(it["key"]): it for it in items}
    boundary = 0
    decided = 0
    dist_kept: Counter[str] = Counter()
    dist_removed: Counter[str] = Counter()

    for key, passes in labels.items():
        it = by_key.get(key)
        if it is None:
            continue
        if (
            len(passes) < 2
            or passes[0].get("label") != passes[1].get("label")
            or bool(passes[0].get("boundary"))
            or bool(passes[1].get("boundary"))
        ):
            boundary += 1
            continue
        decided += 1
        lbl = str(passes[0]["label"])
        if it.get("decision") == "kept":
            dist_kept[lbl] += 1
        else:
            dist_removed[lbl] += 1

    kept_n = sum(dist_kept.values())
    kept_other = dist_kept["other"]
    kept_other_rate = kept_other / kept_n if kept_n else 1.0
    kept_other_wu = wilson_upper(kept_other, kept_n)

    same_total = dist_kept["same_event"] + dist_removed["same_event"]
    same_removed = dist_removed["same_event"]
    same_loss = same_removed / same_total if same_total else 0.0

    passed = (
        kept_n > 0 and kept_other_wu <= WILSON_UPPER_LIMIT and same_loss <= SAME_EVENT_LOSS_LIMIT
    )
    return {
        "n_items": len(items),
        "n_labeled": len(labels),
        "boundary": boundary,
        "decided": decided,
        "kept_decided": kept_n,
        "kept_dist": dict(dist_kept),
        "removed_dist": dict(dist_removed),
        "kept_other_rate": round(kept_other_rate, 4),
        "kept_other_wilson_upper": round(kept_other_wu, 4),
        "same_event_total": same_total,
        "same_event_removed": same_removed,
        "same_event_loss_rate": round(same_loss, 4),
        "downstream_victim_kept": dist_kept["downstream_victim"],
        "downstream_victim_removed": dist_removed["downstream_victim"],
        "verdict": "pass" if passed else "fail",
    }


def cmd_score(out_dir: Path = OUT_DIR) -> int:
    items_path = out_dir / "items.jsonl"
    labels_path = out_dir / "labels.json"
    if not items_path.exists() or not labels_path.exists():
        print(
            f"items.jsonl または labels.json が無い: {items_path} / {labels_path}",
            file=sys.stderr,
        )
        return 1
    items = [json.loads(ln) for ln in items_path.read_text(encoding="utf-8").splitlines() if ln]
    labels = json.loads(labels_path.read_text(encoding="utf-8"))
    summary = score_records(items, labels)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FL-01 s27 LEDGER_SEED_E2 評価 CLI")
    parser.add_argument("command", choices=("freeze", "label", "score"))
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    parser.add_argument("--max-calls", type=int, default=MAX_OPUS_CALLS)
    args = parser.parse_args(argv)
    if args.command == "freeze":
        return cmd_freeze(args.out_dir)
    if args.command == "label":
        return cmd_label(args.out_dir, args.max_calls)
    return cmd_score(args.out_dir)


if __name__ == "__main__":
    raise SystemExit(main())
