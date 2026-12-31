"""Phase 0-05a: 過去 30 日スナップショットからの定量ベースライン測定 (読み取り専用・LLM 不使用)。

O1〜O5 のうち外部/盲検なしで機械確定できる全定量指標を算出し、
``data/eval/phase0_baseline/quant_baseline.json`` へ保存する。

Usage:
    PYTHONPATH=. uv run python scripts/measure_phase0_baseline_quant.py
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SNAP_DIR = ROOT / "data/eval/phase0_baseline/snapshot_20261231"
OUT_PATH = ROOT / "data/eval/phase0_baseline/quant_baseline.json"


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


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


def _pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int((len(s) - 1) * p)))
    return round(s[idx], 2)


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Compute Phase 0-05a quantitative baseline metrics")
    ap.add_argument("--snap-dir", type=Path, default=SNAP_DIR)
    ap.add_argument("--out", type=Path, default=OUT_PATH)
    args = ap.parse_args()

    manifest = json.loads((args.snap_dir / "manifest.json").read_text(encoding="utf-8"))
    w_start = manifest["window_start"]
    w_end = manifest["window_end"]
    articles = _load_jsonl(args.snap_dir / "articles_meta.jsonl")
    ev_items = _load_jsonl(args.snap_dir / "event_items.jsonl")
    ev_vers = _load_jsonl(args.snap_dir / "event_item_versions.jsonl")
    ev_members = _load_jsonl(args.snap_dir / "event_item_members.jsonl")
    kevs = _load_jsonl(args.snap_dir / "kev_observations.jsonl")
    llm_rows = _load_jsonl(args.snap_dir / "llm_usage_summary.jsonl")

    # 1. O1-6: Latency (publish -> acquire/create, and run start -> article create proxy)
    runs_by_id = {int(r["id"]): r for r in _load_jsonl(args.snap_dir / "runs.jsonl")}
    pub_to_acq_min: list[float] = []
    run_to_post_min: list[float] = []
    alert_articles = [a for a in articles if a.get("posted_channel") in ("alert", "japan_watch")]
    for a in alert_articles:
        c_dt = _parse_iso(a.get("created_at"))
        p_dt = _parse_iso(a.get("published_at"))
        if c_dt and p_dt:
            diff_m = (c_dt - p_dt).total_seconds() / 60.0
            if 0.0 <= diff_m <= 60.0 * 72:
                pub_to_acq_min.append(diff_m)
        run = runs_by_id.get(int(a["run_id"])) if a.get("run_id") else None
        if run and c_dt:
            s_dt = _parse_iso(run.get("started_at"))
            if s_dt:
                d = (c_dt - s_dt).total_seconds() / 60.0
                if 0.0 <= d <= 120.0:
                    run_to_post_min.append(d)

    # 2. O1-5: Same-event duplicate alert proxy (overall + per-channel alert / japan_watch / vuln)
    aid_to_item: dict[str, str] = {}
    for m in ev_members:
        aid_to_item[str(m["article_id"])] = str(m["item_id"])
    item_alert_counts: Counter[str] = Counter()
    ch_item_counts: dict[str, Counter[str]] = defaultdict(Counter)
    ch_post_totals: Counter[str] = Counter()
    for a in articles:
        ch = str(a.get("posted_channel") or "")
        if ch in ("alert", "japan_watch", "vuln"):
            ch_post_totals[ch] += 1
            iid = aid_to_item.get(str(a["article_id"]))
            if iid:
                ch_item_counts[ch][iid] += 1
                if ch in ("alert", "japan_watch"):
                    item_alert_counts[iid] += 1
    dup_alerts = sum(c - 1 for c in item_alert_counts.values() if c > 1)
    dup_alert_rate = round(100.0 * dup_alerts / max(1, len(alert_articles)), 2)
    dup_by_channel = {
        ch: {
            "posts": ch_post_totals[ch],
            "distinct_events": len(ch_item_counts[ch]),
            "dup_posts": sum(c - 1 for c in ch_item_counts[ch].values() if c > 1),
            "dup_rate_pct": round(
                100.0
                * sum(c - 1 for c in ch_item_counts[ch].values() if c > 1)
                / max(1, ch_post_totals[ch]),
                2,
            ),
        }
        for ch in ("alert", "japan_watch", "vuln")
    }

    # 3. O1-1: KEV capture rate (observed KEV CVEs present in articles & delivered w/ and w/o vuln)
    kev_cves = sorted({str(k["cve"]).upper() for k in kevs if k.get("cve")})
    kev_first_obs: dict[str, datetime] = {}
    for k in kevs:
        cve = str(k.get("cve") or "").upper()
        dt = _parse_iso(k.get("observed_at"))
        if cve and dt and (cve not in kev_first_obs or dt < kev_first_obs[cve]):
            kev_first_obs[cve] = dt
    kev_matched_rows = _psql_json(
        f"""
        SELECT UPPER(e.value) AS cve,
               COUNT(DISTINCT a.article_id)::int AS art_cnt,
               SUM(
                   CASE WHEN a.posted_channel IN ('alert','japan_watch','brief')
                   THEN 1 ELSE 0 END
               )::int AS delivered_ajb_cnt,
               SUM(
                   CASE WHEN a.posted_channel IN ('alert','japan_watch','brief','vuln')
                   THEN 1 ELSE 0 END
               )::int AS delivered_all_cnt,
               SUM(
                   CASE WHEN a.posted_channel = 'vuln' THEN 1 ELSE 0 END
               )::int AS delivered_vuln_cnt,
               MIN(
                   CASE WHEN a.posted_channel IN ('alert','japan_watch','brief','vuln')
                   THEN a.created_at END
               ) AS first_delivered_at
        FROM article_entities e
        JOIN articles a ON a.article_id = e.article_id
        WHERE e.entity_type = 'cve'
          AND UPPER(e.value) IN (
              SELECT DISTINCT UPPER(cve)
              FROM kev_observations
              WHERE observed_at >= '{w_start}' AND observed_at < '{w_end}'
          )
        GROUP BY UPPER(e.value)
        """
    )
    kev_map = {str(r["cve"]): r for r in kev_matched_rows}
    kev_collected = sum(1 for c in kev_cves if c in kev_map)
    kev_delivered_ajb = sum(
        1 for c in kev_cves if c in kev_map and int(kev_map[c]["delivered_ajb_cnt"]) > 0
    )
    kev_delivered_all = sum(
        1 for c in kev_cves if c in kev_map and int(kev_map[c]["delivered_all_cnt"]) > 0
    )
    kev_delivered_vuln = sum(
        1 for c in kev_cves if c in kev_map and int(kev_map[c]["delivered_vuln_cnt"]) > 0
    )
    kev_lag_hrs: list[float] = []
    for c in kev_cves:
        row = kev_map.get(c)
        obs_dt = kev_first_obs.get(c)
        post_dt = _parse_iso(row.get("first_delivered_at")) if row else None
        if obs_dt and post_dt:
            kev_lag_hrs.append((post_dt - obs_dt).total_seconds() / 3600.0)

    # 4. O3-3: event_news efficiency (calls vs saved versions)
    ev_calls = sum(
        int(r["calls"]) for r in llm_rows if r["provider"] == "ollama" and r["step"] == "event_news"
    )
    ev_hrs = round(
        sum(
            int(r["total_ms"] or 0)
            for r in llm_rows
            if r["provider"] == "ollama" and r["step"] == "event_news"
        )
        / 3_600_000.0,
        2,
    )
    ev_calls_per_ver = round(ev_calls / max(1, len(ev_vers)), 2)

    # 5. GPU total breakdown
    ollama_hrs = round(
        sum(int(r["total_ms"] or 0) for r in llm_rows if r["provider"] == "ollama") / 3_600_000.0, 2
    )
    probe_hrs = round(
        sum(int(r["total_ms"] or 0) for r in llm_rows if r["provider"] == "ollama-probe")
        / 3_600_000.0,
        2,
    )
    trans_hrs = round(
        sum(
            int(r["total_ms"] or 0)
            for r in llm_rows
            if r["provider"] == "ollama" and r["step"] == "article_translate"
        )
        / 3_600_000.0,
        2,
    )
    spotlight_hrs = round(
        sum(
            int(r["total_ms"] or 0)
            for r in llm_rows
            if r["provider"] == "ollama" and r["step"] == "pir_spotlight"
        )
        / 3_600_000.0,
        2,
    )

    # 6. O5-2: Assistant chat latency & errors
    chat_rows = _psql_json(
        f"""
        SELECT duration_ms, error_class
        FROM llm_usage
        WHERE step = 'assistant_chat'
          AND ts >= '{w_start}' AND ts < '{w_end}'
        """
    )
    chat_secs = [
        float(r["duration_ms"]) / 1000.0 for r in chat_rows if r.get("duration_ms") is not None
    ]
    chat_errors = sum(1 for r in chat_rows if r.get("error_class"))

    # 7. Cluster size distribution
    mem_by_item: dict[str, int] = defaultdict(int)
    for m in ev_members:
        mem_by_item[str(m["item_id"])] += 1
    active_items = [e for e in ev_items if not e.get("merged_into")]
    multi_clusters = sum(1 for e in active_items if mem_by_item.get(str(e["id"]), 0) >= 2)

    result = {
        "window": {"start": w_start, "end": w_end, "run_logs_bounds": manifest["run_logs_bounds"]},
        "O1_quant": {
            "kev_30d_total": len(kev_cves),
            "kev_collected": kev_collected,
            "kev_collected_pct": round(100.0 * kev_collected / max(1, len(kev_cves)), 2),
            "kev_delivered_ajb_pct": round(100.0 * kev_delivered_ajb / max(1, len(kev_cves)), 2),
            "kev_delivered_vuln_pct": round(100.0 * kev_delivered_vuln / max(1, len(kev_cves)), 2),
            "kev_delivered_including_vuln_pct": round(
                100.0 * kev_delivered_all / max(1, len(kev_cves)), 2
            ),
            "kev_obs_to_first_post_p50_hrs": round(statistics.median(kev_lag_hrs), 2)
            if kev_lag_hrs
            else 0.0,
            "kev_obs_to_first_post_p95_hrs": _pct(kev_lag_hrs, 0.95),
            "alert_plus_jpw_count": len(alert_articles),
            "same_event_dup_alerts": dup_alerts,
            "same_event_dup_rate_pct": dup_alert_rate,
            "same_event_dup_by_channel": dup_by_channel,
            "run_to_post_p50_min": round(statistics.median(run_to_post_min), 2)
            if run_to_post_min
            else 0.0,
            "run_to_post_p95_min": _pct(run_to_post_min, 0.95),
            "pub_to_acq_p50_min": round(statistics.median(pub_to_acq_min), 2)
            if pub_to_acq_min
            else 0.0,
            "pub_to_acq_p95_min": _pct(pub_to_acq_min, 0.95),
        },
        "O3_quant": {
            "active_event_items_30d": len(active_items),
            "multi_article_clusters_30d": multi_clusters,
            "event_item_versions_30d": len(ev_vers),
            "event_news_llm_calls_30d": ev_calls,
            "event_news_calls_per_saved_version": ev_calls_per_ver,
            "event_news_gpu_hrs_30d": ev_hrs,
        },
        "O4_quant": {
            "theatre_change_reflection": "N/A (Phase 1 Canary 確定)",
            "pir_spotlight_gpu_hrs_30d": spotlight_hrs,
        },
        "O5_quant": {
            "ondemand_translate_p95_sec": "N/A (Phase 1 Canary 確定)",
            "theatre_recall": "N/A (Phase 1 Canary 確定)",
            "assistant_chat_calls_30d": len(chat_rows),
            "assistant_chat_p50_sec": round(statistics.median(chat_secs), 2) if chat_secs else 0.0,
            "assistant_chat_p95_sec": _pct(chat_secs, 0.95),
            "assistant_chat_errors": chat_errors,
        },
        "gpu_30d_baseline": {
            "ollama_gen_hrs": ollama_hrs,
            "ollama_probe_hrs": probe_hrs,
            "grand_total_hrs": round(ollama_hrs + probe_hrs, 2),
            "article_translate_hrs": trans_hrs,
            "event_news_hrs": ev_hrs,
            "pir_spotlight_hrs": spotlight_hrs,
        },
    }
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
