"""Phase 0-01: 過去 30 日ベースライン入力のスナップショット保全 (読み取り専用)。

``run_logs`` の保持期間は 30 日 (``RUN_LOGS_RETENTION_DAYS=30``) であり、
遡及測定中に日次 purge で先頭日が消えるのを防ぐため、最優先で固定窓メタを保全する。
記事生本文・認証情報・シークレットは一切出力しない (AGENTS.md §4)。

Usage:
    PYTHONPATH=. uv run python scripts/snapshot_phase0_baseline_inputs.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT_DIR = ROOT / "data/eval/phase0_baseline/snapshot_20261231"
DEFAULT_WINDOW_END = "2026-12-31T00:00:00+00:00"
DEFAULT_WINDOW_DAYS = 30
_PG_CONTAINER = "postgres"
_PG_USER = "kuebiko"
_PG_DB = "kuebiko"


def _psql_jsonl(sql: str) -> list[dict[str, Any]]:
    """Run read-only SQL in postgres container and return parsed JSON rows."""
    wrapped = f"SELECT row_to_json(t) FROM ({sql.strip().rstrip(';')}) t"
    proc = subprocess.run(
        [
            "docker",
            "exec",
            _PG_CONTAINER,
            "psql",
            "-U",
            _PG_USER,
            "-d",
            _PG_DB,
            "-tA",
            "-c",
            wrapped,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    rows: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        s = line.strip()
        if s:
            rows.append(json.loads(s))
    return rows


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> tuple[int, str]:
    path.parent.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    with path.open("w", encoding="utf-8") as fh:
        for r in rows:
            line = json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n"
            fh.write(line)
            h.update(line.encode("utf-8"))
    return len(rows), h.hexdigest()


def build_snapshot(out_dir: Path, *, window_end_iso: str, window_days: int) -> dict[str, Any]:
    end_dt = datetime.fromisoformat(window_end_iso)
    if end_dt.tzinfo is None:
        end_dt = end_dt.replace(tzinfo=UTC)
    start_dt = end_dt - timedelta(days=window_days)
    start_iso = start_dt.isoformat()
    end_iso = end_dt.isoformat()

    queries: dict[str, str] = {
        "run_logs_bounds": """
            SELECT MIN(ts)::text AS actual_min_ts,
                   MAX(ts)::text AS actual_max_ts,
                   COUNT(*)::bigint AS total_rows
            FROM run_logs
        """,
        "runs": f"""
            SELECT id, pipeline, dry_run, triggered_by, status,
                   started_at::text AS started_at,
                   finished_at::text AS finished_at,
                   total_fetched, summarized, posted, error_count,
                   log_line_count, log_truncated, triage_error_count
            FROM runs
            WHERE started_at >= '{start_iso}'::timestamptz
              AND started_at <  '{end_iso}'::timestamptz
            ORDER BY started_at
        """,
        "job_run_log": f"""
            SELECT id, job_id, ran_at, status, outcome, reason, counts_json
            FROM job_run_log
            WHERE ran_at >= '{start_iso}'
              AND ran_at <  '{end_iso}'
            ORDER BY ran_at
        """,
        "articles_meta": f"""
            SELECT article_id, run_id, title, original_title, url, feed_title,
                   importance, importance_tier, category, status, posted_channel,
                   created_at::text AS created_at,
                   published_at::text AS published_at,
                   event_date, event_date_basis,
                   victim_country_iso, victim_sector_canonical,
                   socio_political_intent, article_type,
                   is_ransomware, analysis_only,
                   routing_rule_id, routing_severity, routing_jp, routing_relevant,
                   pmesii_p, pmesii_m, pmesii_e, pmesii_s, pmesii_i_infra, pmesii_i_cyber,
                   (body IS NOT NULL AND body <> '') AS has_body,
                   (body_ja IS NOT NULL AND body_ja <> '') AS has_body_ja,
                   summary
            FROM articles
            WHERE created_at >= '{start_iso}'::timestamptz
              AND created_at <  '{end_iso}'::timestamptz
            ORDER BY created_at
        """,
        "triage_rejections": f"""
            SELECT id, article_id, url, title, feed_title, importance, reason, ts
            FROM triage_rejections
            WHERE ts >= '{start_iso}'
              AND ts <  '{end_iso}'
            ORDER BY ts
        """,
        "event_items": f"""
            SELECT id, origin, first_reported_at, last_reported_at, status,
                   change_kind, current_version, merged_into, importance,
                   independent_sources, created_at, updated_at
            FROM event_items
            WHERE first_reported_at >= '{start_iso}'
              AND first_reported_at <  '{end_iso}'
            ORDER BY first_reported_at
        """,
        "event_item_versions": f"""
            SELECT item_id, version, generated_at, model, prompt_version,
                   headline, invalidated_at
            FROM event_item_versions
            WHERE generated_at >= '{start_iso}'
              AND generated_at <  '{end_iso}'
            ORDER BY generated_at
        """,
        "event_item_members": f"""
            SELECT m.item_id, m.article_id, m.joined_at,
                   m.contributed_new_facts, m.join_signal
            FROM event_item_members m
            JOIN event_items e ON e.id = m.item_id
            WHERE e.first_reported_at >= '{start_iso}'
              AND e.first_reported_at <  '{end_iso}'
        """,
        "pir_llm_judgments": f"""
            SELECT article_id, pir_id, matched, pir_rev, judged_at
            FROM pir_llm_judgments
            WHERE judged_at >= '{start_iso}'
              AND judged_at <  '{end_iso}'
        """,
        "kev_observations": f"""
            SELECT cve, kev_added, observed_at
            FROM kev_observations
            WHERE observed_at >= '{start_iso}'
              AND observed_at <  '{end_iso}'
            ORDER BY observed_at
        """,
        "llm_usage_summary": f"""
            SELECT provider, COALESCE(step, '(null)') AS step, model,
                   COUNT(*)::bigint AS calls,
                   ROUND(AVG(duration_ms))::bigint AS avg_ms,
                   SUM(duration_ms)::bigint AS total_ms,
                   SUM(input_tokens)::bigint AS total_in_tok,
                   SUM(output_tokens)::bigint AS total_out_tok
            FROM llm_usage
            WHERE ts >= '{start_iso}'
              AND ts <  '{end_iso}'
            GROUP BY provider, step, model
            ORDER BY total_ms DESC NULLS LAST
        """,
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    files_meta: dict[str, dict[str, Any]] = {}
    run_logs_bounds: dict[str, Any] = {}

    for name, sql in queries.items():
        rows = _psql_jsonl(sql)
        if name == "run_logs_bounds":
            run_logs_bounds = rows[0] if rows else {}
            continue
        fp = out_dir / f"{name}.jsonl"
        count, digest = _write_jsonl(fp, rows)
        files_meta[name] = {"file": fp.name, "rows": count, "sha256": digest}

    manifest: dict[str, Any] = {
        "created_at": datetime.now(UTC).isoformat(),
        "window_start": start_iso,
        "window_end": end_iso,
        "window_days": window_days,
        "run_logs_bounds": run_logs_bounds,
        "files": files_meta,
    }
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Preserve Phase 0 30-day baseline snapshot (read-only)"
    )
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    ap.add_argument("--window-end", default=DEFAULT_WINDOW_END)
    ap.add_argument("--window-days", type=int, default=DEFAULT_WINDOW_DAYS)
    args = ap.parse_args()

    manifest = build_snapshot(
        args.out_dir, window_end_iso=args.window_end, window_days=args.window_days
    )
    print(f"Snapshot written to {args.out_dir}")
    print("run_logs_bounds:", json.dumps(manifest["run_logs_bounds"], ensure_ascii=False))
    for k, v in manifest["files"].items():
        print(f"  {k:22s}: {v['rows']:6d} rows  sha256={v['sha256'][:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
