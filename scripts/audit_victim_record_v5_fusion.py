#!/usr/bin/env python3
"""P1-12b: 12 月層化 60 記事 (E1 委託先型 20 / 複数被害 20 / 海外単一・CI 20) による
s27det28c victim_record v5.1 x local_kb 行単位解決の C1〜C12 監査スクリプト。

- ``--dry-run`` (既定): LLM 0 呼出で 60 記事の層化標本抽出とプロンプト生成を検証する。
- ``--run``: 承認済み GPU 空き枠または使い捨て Ollama に対し ``s27det28c`` で推論し、
  ``check_record`` 違反率・E1 誤発火・``local_kb`` 空欄救済幅を算出する。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.cti.victim_record import (  # noqa: E402
    VictimRecord,
    build_victim_record_prompt,
    check_record,
    subject_rows,
)
from src.tools.model_tiers import Step  # noqa: E402
from src.tools.task_prefix import prefix_for  # noqa: E402


def _psql_json(sql: str) -> list[dict[str, Any]]:
    wrapped = f"SELECT COALESCE(json_agg(t), '[]'::json) FROM ({sql}) t;"
    proc = subprocess.run(
        ["docker", "exec", "-i", "postgres", "psql", "-U", "kuebiko", "-d", "kuebiko", "-t", "-A"],
        input=wrapped,
        text=True,
        capture_output=True,
        check=True,
    )
    return list(json.loads(proc.stdout.strip() or "[]"))


def sample_60_stratified() -> list[dict[str, Any]]:
    """12 月記事から E1 委託先型 20 / 複数被害 20 / 海外単一・CI 20 の計 60 記事を層化抽出する。"""
    e1_rows = _psql_json(
        """
        WITH dedup AS (
          SELECT DISTINCT ON (article_id)
            article_id, title, COALESCE(feed_title, '') AS feed_title,
            COALESCE(body, summary, '') AS body,
            COALESCE(victim_country_iso, '') AS country,
            COALESCE(victim_sector_canonical, '') AS sector,
            COALESCE(published_at, created_at)::text AS dt
          FROM articles
          WHERE COALESCE(published_at, created_at) >= TIMESTAMPTZ '2026-12-01 00:00:00+09'
            AND COALESCE(published_at, created_at) < TIMESTAMPTZ '2026-12-31 00:00:00+09'
            AND status = 'posted'
            AND category IN ('breach', 'incident', 'ransomware')
            AND LENGTH(COALESCE(body, summary, '')) >= 200
            AND (
              title ~ '(委託先|業務委託|子会社|関連会社|サードパーティ|サプライヤ|取引先|ベンダー)'
              OR title ~* '(third[- ]party|vendor|supplier)'
              OR summary ~ '(委託先|業務委託|サードパーティ|third[- ]party)'
            )
          ORDER BY article_id, id DESC
        )
        SELECT 'e1_vendor' AS stratum, * FROM dedup ORDER BY article_id LIMIT 20
        """
    )
    used_ids = {str(r["article_id"]) for r in e1_rows}

    multi_rows = _psql_json(
        """
        WITH vcounts AS (
          SELECT article_id, COUNT(DISTINCT value) AS nv
          FROM article_entities
          WHERE entity_type = 'victim_org'
          GROUP BY article_id
          HAVING COUNT(DISTINCT value) >= 2
        ),
        dedup AS (
          SELECT DISTINCT ON (a.article_id)
            a.article_id, a.title, COALESCE(a.feed_title, '') AS feed_title,
            COALESCE(a.body, a.summary, '') AS body,
            COALESCE(a.victim_country_iso, '') AS country,
            COALESCE(a.victim_sector_canonical, '') AS sector,
            COALESCE(a.published_at, a.created_at)::text AS dt
          FROM articles a
          JOIN vcounts vc ON vc.article_id = a.article_id
          WHERE COALESCE(a.published_at, a.created_at) >= TIMESTAMPTZ '2026-12-01 00:00:00+09'
            AND COALESCE(a.published_at, a.created_at) < TIMESTAMPTZ '2026-12-31 00:00:00+09'
            AND a.status = 'posted'
            AND a.category IN ('breach', 'incident', 'ransomware')
            AND LENGTH(COALESCE(a.body, a.summary, '')) >= 200
          ORDER BY a.article_id, a.id DESC
        )
        SELECT 'multi_victim' AS stratum, * FROM dedup ORDER BY article_id LIMIT 40
        """
    )
    multi_pick = [r for r in multi_rows if str(r["article_id"]) not in used_ids][:20]
    used_ids.update(str(r["article_id"]) for r in multi_pick)

    overseas_ci_rows = _psql_json(
        """
        WITH dedup AS (
          SELECT DISTINCT ON (article_id)
            article_id, title, COALESCE(feed_title, '') AS feed_title,
            COALESCE(body, summary, '') AS body,
            COALESCE(victim_country_iso, '') AS country,
            COALESCE(victim_sector_canonical, '') AS sector,
            COALESCE(published_at, created_at)::text AS dt
          FROM articles
          WHERE COALESCE(published_at, created_at) >= TIMESTAMPTZ '2026-12-01 00:00:00+09'
            AND COALESCE(published_at, created_at) < TIMESTAMPTZ '2026-12-31 00:00:00+09'
            AND status = 'posted'
            AND category IN ('breach', 'incident', 'ransomware')
            AND COALESCE(victim_country_iso, '') NOT IN ('', 'JP')
            AND victim_sector_canonical IN (
              'energy', 'telecom', 'financial', 'healthcare',
              'government', 'defense', 'critical_infra'
            )
            AND LENGTH(COALESCE(body, summary, '')) >= 200
          ORDER BY article_id, id DESC
        )
        SELECT 'overseas_ci' AS stratum, * FROM dedup ORDER BY article_id LIMIT 60
        """
    )
    ci_pick = [r for r in overseas_ci_rows if str(r["article_id"]) not in used_ids][:20]
    return [*e1_rows, *multi_pick, *ci_pick]


async def run_audit(
    sample: list[dict[str, Any]],
    *,
    model: str,
    ollama_url: str | None,
) -> dict[str, Any]:
    from src.kb.resolver import get_default_resolver
    from src.tools.llm_client import OllamaClient

    resolver = get_default_resolver()

    client = (
        OllamaClient(model=model, base_url=ollama_url) if ollama_url else OllamaClient(model=model)
    )
    prefix = prefix_for(Step.VICTIM_RECORD, model)

    rows_out: list[dict[str, Any]] = []
    violations_articles = 0
    json_ok = 0
    blank_country_or_sector = 0
    kb_rescued = 0

    for item in sample:
        prompt = build_victim_record_prompt(
            str(item["title"]),
            str(item["feed_title"]),
            str(item["dt"])[:10],
            str(item["body"]),
        )
        try:
            rec = await client.generate_structured(
                f"{prefix}{prompt}",
                VictimRecord,
                temperature=0.0,
                think=False,
                max_attempts=1,
            )
            json_ok += 1
        except Exception as exc:  # noqa: BLE001
            rows_out.append(
                {"article_id": item["article_id"], "stratum": item["stratum"], "error": str(exc)}
            )
            violations_articles += 1
            continue

        viols = check_record(rec, str(item["title"]), str(item["body"]))
        if viols:
            violations_articles += 1
        subs = subject_rows(rec)
        for v in subs:
            if not v.country or not v.sector:
                blank_country_or_sector += 1
                res = resolver.resolve_org(v.name)
                if res.effective_country_iso or (res.entity and res.entity.sector):
                    kb_rescued += 1

        rows_out.append(
            {
                "article_id": item["article_id"],
                "stratum": item["stratum"],
                "title": str(item["title"])[:100],
                "n_victims": len(rec.victims),
                "n_subjects": len(subs),
                "violations": [f"{v.kind}:{v.name}" for v in viols],
                "victims": [v.model_dump() for v in rec.victims],
            }
        )

    n = len(sample)
    viol_rate = violations_articles / n if n else 1.0
    kb_rescue_rate = kb_rescued / blank_country_or_sector if blank_country_or_sector else 0.0
    return {
        "mode": "run",
        "model": model,
        "n_articles": n,
        "json_ok": json_ok,
        "violations_articles": violations_articles,
        "violation_rate_pct": round(100.0 * viol_rate, 2),
        "blank_country_or_sector_subjects": blank_country_or_sector,
        "kb_rescued_subjects": kb_rescued,
        "kb_rescue_rate_pct": round(100.0 * kb_rescue_rate, 2),
        "passed_check_record_gate": viol_rate < 0.05,
        "rows": rows_out,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="P1-12b victim_record v5.1 x local_kb 60-article audit"
    )
    ap.add_argument(
        "--run", action="store_true", help="Ollama で 60 件推論を実行する (未指定=dry-run)"
    )
    ap.add_argument("--model", default="kuebiko-sft:s27det28c")
    ap.add_argument("--ollama-url", default=None)
    ap.add_argument(
        "--out",
        type=Path,
        default=Path("data/eval/victim_record_p1_12b/audit_60.json"),
    )
    args = ap.parse_args(argv)

    sample = sample_60_stratified()
    counts: dict[str, int] = {}
    for s in sample:
        st = str(s["stratum"])
        counts[st] = counts.get(st, 0) + 1

    if not args.run:
        # Verify deterministic prompt building on all 60 articles
        prompt_lens = [
            len(
                build_victim_record_prompt(
                    str(r["title"]), str(r["feed_title"]), str(r["dt"])[:10], str(r["body"])
                )
            )
            for r in sample
        ]
        out = {
            "mode": "dry_run",
            "n_articles": len(sample),
            "by_stratum": counts,
            "prompt_chars_min": min(prompt_lens) if prompt_lens else 0,
            "prompt_chars_max": max(prompt_lens) if prompt_lens else 0,
            "sample_titles": [
                {
                    "stratum": r["stratum"],
                    "article_id": r["article_id"],
                    "title": str(r["title"])[:90],
                }
                for r in sample[:9]
            ],
        }
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    result = asyncio.run(run_audit(sample, model=args.model, ollama_url=args.ollama_url))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {k: v for k, v in result.items() if k != "rows"}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
