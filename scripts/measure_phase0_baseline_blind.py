"""Phase 0-05b: Opus 盲検ベースライン測定 (ホスト Claude Bridge 専用・途中再開対応)。

凍結済み 30 日スナップショット (``data/eval/phase0_baseline/snapshot_20261231/``) から
6 層の固定標本 (seed=20261231) を抽出し、ホスト Claude Bridge (``http://127.0.0.1:8010``)
の Opus で盲検採点して ``data/eval/phase0_baseline/baseline_metrics.json`` を確定する。

規約 (AGENTS.md §14):
- ``CLAUDECODE_USAGE_TAG=phase0_baseline_blind`` を設定。
- 費用上限 (``--max-cost-usd``) とチェックポイント (``blind_checkpoint.jsonl``) を保持。
- bridge 拒否・エラー時は再送せず件数を報告して停止する。

Usage:
    PYTHONPATH=. uv run python scripts/measure_phase0_baseline_blind.py --dry-run
    CLAUDECODE_USAGE_TAG=phase0_baseline_blind PYTHONPATH=. uv run python \
        scripts/measure_phase0_baseline_blind.py --apply --max-cost-usd 25.0
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
SNAP_DIR = ROOT / "data/eval/phase0_baseline/snapshot_20261231"
QUANT_PATH = ROOT / "data/eval/phase0_baseline/quant_baseline.json"
CHECKPOINT_PATH = ROOT / "data/eval/phase0_baseline/blind_checkpoint.jsonl"
OUT_PATH = ROOT / "data/eval/phase0_baseline/baseline_metrics.json"
BRIDGE_URL = "http://127.0.0.1:8010"
SEED = 20261231


class ItemVerdict(BaseModel):
    item_id: str
    positive: bool
    reason: str


class BatchVerdicts(BaseModel):
    verdicts: list[ItemVerdict]


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _psql_json(sql: str) -> list[dict[str, Any]]:
    wrapped = f"SELECT row_to_json(t) FROM ({sql.strip().rstrip(';')}) t"
    proc = subprocess.run(
        [
            "docker",
            "exec",
            "postgres",
            "psql",
            "-U",
            "kuebiko",
            "-d",
            "kuebiko",
            "-tA",
            "-c",
            wrapped,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


def _sample(rows: list[dict[str, Any]], n: int, rng: random.Random) -> list[dict[str, Any]]:
    if len(rows) <= n:
        return list(rows)
    return rng.sample(rows, n)


def build_strata(snap_dir: Path) -> dict[str, list[dict[str, Any]]]:
    """6 層の決定論的盲検標本を構築する。"""
    rng = random.Random(SEED)
    manifest = json.loads((snap_dir / "manifest.json").read_text(encoding="utf-8"))
    w_start = manifest["window_start"]
    w_end = manifest["window_end"]

    rejections = _load_jsonl(snap_dir / "triage_rejections.jsonl")
    articles = _load_jsonl(snap_dir / "articles_meta.jsonl")
    ev_items = _load_jsonl(snap_dir / "event_items.jsonl")
    ev_members = _load_jsonl(snap_dir / "event_item_members.jsonl")

    from src.pipeline.geo_rescue_cues import geo_cue_reasons

    # 1 & 2: reject_general (n=150) & reject_geo_cue (n=150)
    rej_geo: list[dict[str, Any]] = []
    rej_gen: list[dict[str, Any]] = []
    for r in rejections:
        title = str(r.get("title") or "")
        feed = str(r.get("feed_title") or "")
        entry = {
            "item_id": f"rej:{r.get('id') or r.get('article_id') or len(rej_geo) + len(rej_gen)}",
            "title": title[:220],
            "feed": feed[:80],
            "reason": str(r.get("reason") or "")[:100],
        }
        if geo_cue_reasons(title, ""):
            rej_geo.append(entry)
        else:
            rej_gen.append(entry)

    # 3: alert_fp (n=110) from alert/japan_watch
    alert_pool = [
        {
            "item_id": f"alert:{a['article_id']}",
            "channel": str(a.get("posted_channel") or ""),
            "title": str(a.get("title") or "")[:220],
            "summary": str(a.get("summary") or "")[:300],
            "importance": str(a.get("importance") or ""),
            "victim_country": str(a.get("victim_country_iso") or ""),
        }
        for a in articles
        if a.get("posted_channel") in ("alert", "japan_watch")
    ]

    # 4: merge_fp (n=60) from multi-article active clusters
    art_by_id = {str(a["article_id"]): a for a in articles}
    mems_by_item: dict[str, list[str]] = defaultdict(list)
    for m in ev_members:
        mems_by_item[str(m["item_id"])].append(str(m["article_id"]))

    merge_pool: list[dict[str, Any]] = []
    for e in ev_items:
        if e.get("merged_into"):
            continue
        iid = str(e["id"])
        mids = mems_by_item.get(iid, [])
        if len(mids) >= 2:
            titles = [str(art_by_id[m]["title"])[:140] for m in mids[:4] if m in art_by_id]
            if len(titles) >= 2:
                merge_pool.append({"item_id": f"merge:{iid}", "titles": titles})

    # 5: split_fn (n=60) near-neighbor active items sharing day & category/country
    by_bucket: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for e in ev_items:
        if e.get("merged_into"):
            continue
        iid = str(e["id"])
        mids = mems_by_item.get(iid, [])
        rep = art_by_id.get(mids[0]) if mids else None
        if not rep:
            continue
        day = str(rep.get("created_at") or "")[:10]
        cat = str(rep.get("category") or "")
        if day and cat:
            by_bucket[(day, cat)].append(
                {
                    "id": iid,
                    "title": str(rep.get("title") or "")[:160],
                    "summary": str(rep.get("summary") or "")[:180],
                }
            )
    split_pool: list[dict[str, Any]] = []
    for items in by_bucket.values():
        if len(items) < 2:
            continue
        # Pair items with overlapping non-trivial title tokens
        for i in range(min(len(items), 15)):
            t1 = {w.lower() for w in items[i]["title"].split() if len(w) >= 5}
            for j in range(i + 1, min(len(items), 15)):
                t2 = {w.lower() for w in items[j]["title"].split() if len(w) >= 5}
                if len(t1 & t2) >= 2:
                    split_pool.append(
                        {
                            "item_id": f"split:{items[i]['id']}__{items[j]['id']}",
                            "a_title": items[i]["title"],
                            "b_title": items[j]["title"],
                        }
                    )

    # 6: ioc_audit (n=50) from articles with extracted IOC entities
    ioc_rows = _psql_json(
        f"""
        SELECT a.article_id, a.title, LEFT(COALESCE(a.summary, ''), 300) AS summary,
               STRING_AGG(e.entity_type || '=' || e.value, ', ') AS iocs
        FROM article_entities e
        JOIN articles a ON a.article_id = e.article_id
        WHERE a.created_at >= '{w_start}'::timestamptz
          AND a.created_at <  '{w_end}'::timestamptz
          AND e.entity_type LIKE 'ioc_%'
        GROUP BY a.article_id, a.title, a.summary
        LIMIT 300
        """
    )
    ioc_pool = [
        {
            "item_id": f"ioc:{r['article_id']}",
            "title": str(r["title"] or "")[:200],
            "summary": str(r["summary"] or "")[:300],
            "iocs": str(r["iocs"] or "")[:300],
        }
        for r in ioc_rows
    ]

    return {
        "reject_general": _sample(rej_gen, 150, rng),
        "reject_geo_cue": _sample(rej_geo, 150, rng),
        "alert_fp": _sample(alert_pool, 110, rng),
        "merge_fp": _sample(merge_pool, 60, rng),
        "split_fn": _sample(split_pool, 60, rng),
        "ioc_audit": _sample(ioc_pool, 50, rng),
    }


_STRATUM_PROMPTS: dict[str, str] = {
    "reject_general": (
        "あなたは日本の CTI 分析官です。以下の棄却記事リストそれぞれについて、"
        "「日本の CTI 実務上、棄却すべきでなかった重大見逃し（国内実害・悪用中/KEV 脆弱性・"
        "大規模侵害・重要 TTP）」であれば positive=true、適切に棄却（一般ニュース/宣伝/低重要度）"
        "であれば positive=false を返してください。"
    ),
    "reject_geo_cue": (
        "あなたは日本の CTI・安全保障分析官です。以下の棄却記事リストそれぞれについて、"
        "「中露朝イラン等の軍事行動/配備/演習、同盟国の抑止対応、または国家サイバー戦略・"
        "ハイブリッド破壊工作として日本周辺・CTI 関連で拾うべき見逃し」なら positive=true、"
        "単なる一般政治/経済/雑報で棄却が妥当なら positive=false を返してください。"
    ),
    "alert_fp": (
        "あなたは日本の CTI 分析官です。以下の速報通知済み記事それぞれについて、"
        "「即時速報としては誤報・過剰通知（一般論・解説・法執行逮捕のみ・日本無関係かつ低深刻度・"
        "未確認主張の不適切速報）」なら positive=true、妥当な通知なら positive=false を返す。"
    ),
    "merge_fp": (
        "以下の各クラスタには同一事象として統合された複数記事の見出しが並んでいます。"
        "「明らかに別の事案を誤統合している（誤統合 FP）」場合は positive=true、"
        "同一事象または密接な続報であれば positive=false を返してください。"
    ),
    "split_fn": (
        "以下の各ペアは別事象として分離保存された 2 件の見出しです。"
        "「本来は同一事象であり過剰分裂（FN）している」場合は positive=true、"
        "別事象として分離が妥当であれば positive=false を返してください。"
    ),
    "ioc_audit": (
        "以下の各記事と抽出された IOC 一覧について、"
        "「明らかに記事の攻撃者インフラではない誤抽出 IOC（報道媒体ドメイン・ベンダ公式 URL・"
        "無関係 IP 等のノイズ）が含まれる」場合は positive=true、妥当なら positive=false を返す。"
    ),
}


async def run_blind(
    strata: dict[str, list[dict[str, Any]]],
    *,
    batch_size: int,
    max_cost_usd: float,
    checkpoint_path: Path,
) -> dict[str, dict[str, Any]]:
    from src.tools.claude_code_client import ClaudeCodeClient

    os.environ.setdefault("CLAUDECODE_USAGE_TAG", "phase0_baseline_blind")
    done: dict[str, dict[str, Any]] = {}
    for row in _load_jsonl(checkpoint_path):
        done[f"{row['stratum']}::{row['item_id']}"] = row

    client = ClaudeCodeClient(model="opus", bridge_url=BRIDGE_URL, timeout_seconds=180.0)
    est_cost = 0.0
    calls_made = 0
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        for stratum, items in strata.items():
            pending = [it for it in items if f"{stratum}::{it['item_id']}" not in done]
            for idx in range(0, len(pending), batch_size):
                if est_cost >= max_cost_usd:
                    print(
                        f"[STOP] reached max_cost_usd={max_cost_usd} after {calls_made} calls",
                        file=sys.stderr,
                    )
                    return _summarize(strata, done, stopped_reason="budget_cap")
                batch = pending[idx : idx + batch_size]
                prompt = (
                    f"{_STRATUM_PROMPTS[stratum]}\n\n"
                    "全項目について item_id を完全一致させ、"
                    "reason は 25 文字以内で簡潔に記載すること。\n\n"
                    f"対象データ:\n{json.dumps(batch, ensure_ascii=False, indent=2)}"
                )
                try:
                    res = await client.generate_structured(prompt, BatchVerdicts, max_attempts=1)
                except Exception as exc:  # noqa: BLE001 — 拒否・エラー時は再送せず停止 (AGENTS.md §14)
                    print(
                        f"[STOP] bridge error on {stratum} batch {idx}: "
                        f"{type(exc).__name__}: {exc} "
                        f"(completed_calls={calls_made}, completed_items={len(done)})",
                        file=sys.stderr,
                    )
                    return _summarize(strata, done, stopped_reason=f"error:{type(exc).__name__}")
                calls_made += 1
                est_cost += 0.12  # conservative upper bound per 10-item batch call
                with checkpoint_path.open("a", encoding="utf-8") as fh:
                    for v in res.verdicts:
                        rec = {
                            "stratum": stratum,
                            "item_id": v.item_id,
                            "positive": bool(v.positive),
                            "reason": v.reason[:120],
                        }
                        done[f"{stratum}::{v.item_id}"] = rec
                        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                print(
                    f"[{stratum}] +{len(res.verdicts)} judged "
                    f"(calls={calls_made}, total_done={len(done)})",
                    flush=True,
                )
    finally:
        aclose = getattr(client, "aclose", None)
        if callable(aclose):
            await aclose()

    return _summarize(strata, done, stopped_reason=None)


def _summarize(
    strata: dict[str, list[dict[str, Any]]],
    done: dict[str, dict[str, Any]],
    *,
    stopped_reason: str | None,
) -> dict[str, Any]:
    out: dict[str, Any] = {"stopped_reason": stopped_reason, "strata": {}}
    for stratum, items in strata.items():
        judged = [
            done[f"{stratum}::{it['item_id']}"]
            for it in items
            if f"{stratum}::{it['item_id']}" in done
        ]
        pos = sum(1 for r in judged if r["positive"])
        out["strata"][stratum] = {
            "sampled": len(items),
            "judged": len(judged),
            "positive": pos,
            "rate_pct": round(100.0 * pos / max(1, len(judged)), 2),
        }
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Phase 0-05b Opus blind baseline evaluator")
    ap.add_argument("--snap-dir", type=Path, default=SNAP_DIR)
    ap.add_argument("--checkpoint", type=Path, default=CHECKPOINT_PATH)
    ap.add_argument("--out", type=Path, default=OUT_PATH)
    ap.add_argument("--batch-size", type=int, default=10)
    ap.add_argument("--max-cost-usd", type=float, default=25.0)
    ap.add_argument("--apply", action="store_true", help="Actually invoke host Claude Bridge")
    args = ap.parse_args()

    strata = build_strata(args.snap_dir)
    counts = {k: len(v) for k, v in strata.items()}
    total_items = sum(counts.values())
    est_calls = sum((c + args.batch_size - 1) // args.batch_size for c in counts.values())
    print(f"Strata sampled (seed={SEED}): {counts} total={total_items} est_calls={est_calls}")
    if not args.apply:
        return 0

    blind_summary = asyncio.run(
        run_blind(
            strata,
            batch_size=args.batch_size,
            max_cost_usd=args.max_cost_usd,
            checkpoint_path=args.checkpoint,
        )
    )
    quant = json.loads(QUANT_PATH.read_text(encoding="utf-8")) if QUANT_PATH.exists() else {}
    combined = {"quant": quant, "blind_opus": blind_summary}
    args.out.write_text(json.dumps(combined, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(blind_summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
