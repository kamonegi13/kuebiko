"""Phase 0-04: 過去 30 日記事へのオフライン レーン A1-A4/B & 10 戦域付与 (読み取り専用)。

本番 DB へは一切書き込まず、P0-01 スナップショットと ``config/cti/lanes_and_theatres.yaml`` から
全記事のレーン・戦域・日次件数分布・先行翻訳対象比率・真のゼロ貢献フィードを実測する。

Usage:
    PYTHONPATH=. uv run python scripts/offline_lane_theatre_tag.py
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
SNAP_DIR = ROOT / "data/eval/phase0_baseline/snapshot_20261231"
OUT_JSONL = ROOT / "data/eval/phase0_baseline/lane_theatre_30d.jsonl"
OUT_SUMMARY = ROOT / "data/eval/phase0_baseline/lane_theatre_summary.json"
LANES_YAML = ROOT / "config/cti/lanes_and_theatres.yaml"


def _psql_rows(sql: str) -> list[dict[str, Any]]:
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


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _percentile(vals: list[int], pct: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int((len(s) - 1) * pct)))
    return float(s[idx])


def classify_theatre(
    title: str, summary: str, countries: set[str], theatres_cfg: list[dict[str, Any]]
) -> str:
    hay = f"{title} {summary}".casefold()
    # Keyword match first (most specific theatre wins)
    best_id = "none"
    best_hits = 0
    for t in theatres_cfg:
        tid = str(t["id"])
        if tid == "none":
            continue
        kws = [str(k).casefold() for k in t.get("keywords", ())]
        hits = sum(1 for kw in kws if kw and kw in hay)
        if hits > best_hits:
            best_hits = hits
            best_id = tid
    if best_hits > 0:
        return best_id
    # Country fallback
    for t in theatres_cfg:
        tid = str(t["id"])
        if tid in ("none", "global_transregional"):
            continue
        t_countries = {str(c).upper() for c in t.get("countries", ())}
        if countries & t_countries:
            return tid
    return "none"


def main() -> int:
    ap = argparse.ArgumentParser(description="Offline Phase 0-04 lane & theatre tagging")
    ap.add_argument("--snap-dir", type=Path, default=SNAP_DIR)
    ap.add_argument("--out-jsonl", type=Path, default=OUT_JSONL)
    ap.add_argument("--out-summary", type=Path, default=OUT_SUMMARY)
    args = ap.parse_args()

    cfg = yaml.safe_load(LANES_YAML.read_text(encoding="utf-8"))
    theatres_cfg: list[dict[str, Any]] = cfg["theatres"]
    caps: dict[str, int] = {k: int(v["daily_ui_cap"]) for k, v in cfg["lanes"].items()}

    articles = _load_jsonl(args.snap_dir / "articles_meta.jsonl")
    manifest = json.loads((args.snap_dir / "manifest.json").read_text(encoding="utf-8"))
    w_start = manifest["window_start"]
    w_end = manifest["window_end"]

    # Fetch read-only entity/axes/KEV enrichment for the exact 30d window
    kev_cves = {
        str(r["cve"]).upper()
        for r in _psql_rows("SELECT DISTINCT cve FROM kev_observations")
        if r.get("cve")
    }
    ent_rows = _psql_rows(
        f"""
        SELECT e.article_id, e.entity_type, e.value
        FROM article_entities e
        JOIN articles a ON a.article_id = e.article_id
        WHERE a.created_at >= '{w_start}'::timestamptz
          AND a.created_at <  '{w_end}'::timestamptz
          AND e.entity_type IN ('pir', 'cve', 'involved_country')
        """
    )
    pir_by_aid: dict[str, list[str]] = defaultdict(list)
    cve_by_aid: dict[str, set[str]] = defaultdict(set)
    ctry_by_aid: dict[str, set[str]] = defaultdict(set)
    for r in ent_rows:
        aid = str(r["article_id"])
        et = str(r["entity_type"])
        ev = str(r["value"] or "")
        if et == "pir" and ev:
            pir_by_aid[aid].append(ev)
        elif et == "cve" and ev:
            cve_by_aid[aid].add(ev.upper())
        elif et == "involved_country" and ev:
            ctry_by_aid[aid].add(ev.upper())

    axes_rows = _psql_rows(
        f"""
        SELECT ax.article_id, ax.exploitation, ax.impact
        FROM article_severity_axes ax
        JOIN articles a ON a.article_id = ax.article_id
        WHERE a.created_at >= '{w_start}'::timestamptz
          AND a.created_at <  '{w_end}'::timestamptz
        """
    )
    axes_by_aid = {str(r["article_id"]): r for r in axes_rows}

    from src.pipeline.geo_rescue_cues import geo_cue_reasons

    daily_lane_counts: dict[str, Counter[str]] = defaultdict(Counter)
    lane_totals: Counter[str] = Counter()
    theatre_totals: Counter[str] = Counter()
    feed_total: Counter[str] = Counter()
    feed_useful: Counter[str] = Counter()

    union_ab = 0
    union_ab_or_map = 0
    union_a_only = 0
    union_b_only = 0

    args.out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with args.out_jsonl.open("w", encoding="utf-8") as fh:
        for a in articles:
            aid = str(a["article_id"])
            day = str(a["created_at"])[:10]
            title = str(a.get("title") or "")
            summary = str(a.get("summary") or "")
            feed = str(a.get("feed_title") or "(none)")
            ch = str(a.get("posted_channel") or "")
            cat = str(a.get("category") or "")
            imp = str(a.get("importance") or "")
            r_sev = str(a.get("routing_severity") or "")
            r_jp = str(a.get("routing_jp") or "")
            v_iso = str(a.get("victim_country_iso") or "").upper()
            ax = axes_by_aid.get(aid, {})
            cves = cve_by_aid.get(aid, set())
            pirs = pir_by_aid.get(aid, [])
            countries = set(ctry_by_aid.get(aid, set()))
            if v_iso:
                countries.add(v_iso)

            lanes: list[str] = []
            # A1: Japan direct/supply-chain harm or ransomware.live JP
            is_jp_victim = v_iso == "JP" or r_jp == "affected" or ch == "japan_watch"
            if is_jp_victim:
                lanes.append("A1")
            # A2: Active exploitation / KEV / JPCERT
            is_kev = bool(cves & kev_cves)
            is_jpcert = "jpcert" in feed.casefold()
            is_itw = str(ax.get("exploitation") or "") == "in_the_wild"
            if is_kev or is_jpcert or is_itw:
                lanes.append("A2")
            # A3: Foreign military / geopolitical / cyber-geo nexus
            is_geo_mil = (
                bool(a.get("pmesii_m"))
                or cat in ("geopolitical", "policy")
                or bool(geo_cue_reasons(title, summary[:400]))
            )
            if (
                is_geo_mil
                and cat
                in ("geopolitical", "policy", "threat_actor", "apt", "espionage", "military")
                or bool(a.get("pmesii_m"))
            ):
                lanes.append("A3")
            # A4: Global S3 / critical
            if imp == "critical" or r_sev == "S3":
                lanes.append("A4")
            # B: PIR match
            if pirs:
                lanes.append("B")

            theatre = classify_theatre(title, summary[:500], countries, theatres_cfg)
            theatre_totals[theatre] += 1

            for ln in lanes:
                lane_totals[ln] += 1
                daily_lane_counts[ln][day] += 1

            has_a = any(ln.startswith("A") for ln in lanes)
            has_b = "B" in lanes
            if has_a or has_b:
                union_ab += 1
                daily_lane_counts["A_OR_B"][day] += 1
            if has_a and not has_b:
                union_a_only += 1
            if has_b and not has_a:
                union_b_only += 1

            is_map_or_delivery = (
                has_a
                or has_b
                or ch in ("alert", "japan_watch", "brief")
                or "ransomware" in feed.casefold()
                or bool(a.get("is_ransomware"))
            )
            if is_map_or_delivery:
                union_ab_or_map += 1

            feed_total[feed] += 1
            if is_map_or_delivery:
                feed_useful[feed] += 1

            fh.write(
                json.dumps(
                    {
                        "article_id": aid,
                        "day": day,
                        "feed_title": feed,
                        "posted_channel": ch,
                        "importance": imp,
                        "lanes": lanes,
                        "theatre": theatre,
                        "pir_count": len(pirs),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )

    all_days = sorted({str(a["created_at"])[:10] for a in articles})
    lane_stats: dict[str, Any] = {}
    for ln in ("A1", "A2", "A3", "A4", "B", "A_OR_B"):
        day_vals = [daily_lane_counts[ln].get(d, 0) for d in all_days]
        cap = caps.get(ln)
        overflow_days = sum(1 for v in day_vals if cap is not None and v > cap)
        lane_stats[ln] = {
            "total_30d": sum(day_vals),
            "pct_of_articles": round(100.0 * sum(day_vals) / max(1, len(articles)), 2),
            "daily_median": round(statistics.median(day_vals), 1) if day_vals else 0.0,
            "daily_p95": round(_percentile(day_vals, 0.95), 1),
            "daily_max": max(day_vals) if day_vals else 0,
            "daily_cap": cap,
            "overflow_days": overflow_days if cap is not None else None,
        }

    true_zero_feeds = [
        {"feed_title": f, "total_30d": cnt}
        for f, cnt in feed_total.most_common()
        if cnt >= 20 and feed_useful[f] == 0
    ]

    summary = {
        "total_articles_30d": len(articles),
        "days_covered": len(all_days),
        "union_a_or_b": union_ab,
        "union_a_or_b_pct": round(100.0 * union_ab / max(1, len(articles)), 2),
        "union_a_only": union_a_only,
        "union_b_only": union_b_only,
        "union_ab_or_map": union_ab_or_map,
        "lane_stats": lane_stats,
        "theatre_totals": dict(theatre_totals.most_common()),
        "true_zero_contrib_feeds_ge20": {
            "feed_count": len(true_zero_feeds),
            "article_count": sum(x["total_30d"] for x in true_zero_feeds),
            "feeds": true_zero_feeds,
        },
    }
    args.out_summary.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
