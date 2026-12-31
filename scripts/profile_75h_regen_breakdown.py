#!/usr/bin/env python3
"""P2-01: 30 日実測 `llm_usage` から工程別 GPU 時間・VRAM 入替 (load_ms)・75h 再生成内訳を算出。"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any

SQL = """
SELECT
  COALESCE(step, '<unknown>') AS step,
  COALESCE(provider, '') AS provider,
  COALESCE(model, '') AS model,
  COUNT(*) AS calls,
  ROUND(SUM(duration_ms)::numeric / 3600000.0, 3) AS total_hours,
  ROUND(SUM(COALESCE(load_ms, 0))::numeric / 3600000.0, 3) AS load_hours,
  ROUND(SUM(COALESCE(prompt_eval_ms, 0))::numeric / 3600000.0, 3) AS prompt_eval_hours,
  ROUND(SUM(COALESCE(eval_ms, 0))::numeric / 3600000.0, 3) AS eval_hours,
  ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY duration_ms)::numeric, 1) AS p50_ms,
  ROUND(PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY duration_ms)::numeric, 1) AS p95_ms
FROM llm_usage
WHERE ts >= '2026-12-01' AND ts < '2026-12-31'
  AND provider = 'ollama'
GROUP BY 1, 2, 3
ORDER BY total_hours DESC
"""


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


def main() -> int:
    ap = argparse.ArgumentParser(description="P2-01 GPU time breakdown profiler")
    ap.add_argument("--out", type=Path, default=Path("data/eval/phase2/75h_breakdown.json"))
    args = ap.parse_args()

    rows = _psql_json(SQL)
    total_h = sum(float(r["total_hours"] or 0.0) for r in rows)
    total_load_h = sum(float(r["load_hours"] or 0.0) for r in rows)
    by_step: dict[str, float] = {}
    by_model: dict[str, float] = {}
    for r in rows:
        st = str(r["step"])
        md = str(r["model"])
        h = float(r["total_hours"] or 0.0)
        by_step[st] = round(by_step.get(st, 0.0) + h, 3)
        by_model[md] = round(by_model.get(md, 0.0) + h, 3)

    s_feature_steps = {
        "severity_axes",
        "judgment_classify",
        "event_kind",
        "article_scope",
        "pair_judge",
        "org_identity_judge",
        "geo_rescue_judge",
        "thin_body_judge",
        "subject_harm_judge",
        "pir_llm_judge",
    }
    s_regen_h = round(sum(h for st, h in by_step.items() if st in s_feature_steps), 3)

    report = {
        "window": "2026-12-01..2026-12-30 (30d, ollama)",
        "total_ollama_hours_30d": round(total_h, 3),
        "total_load_swap_hours_30d": round(total_load_h, 3),
        "s_feature_steps_hours_30d": s_regen_h,
        "by_model_hours": dict(sorted(by_model.items(), key=lambda kv: -kv[1])),
        "top_15_steps_hours": dict(sorted(by_step.items(), key=lambda kv: -kv[1])[:15]),
        "rows": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {k: v for k, v in report.items() if k != "rows"}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
