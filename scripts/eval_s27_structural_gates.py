#!/usr/bin/env python3
"""P1-10: s27_structural_gates 4 旗の 12 月ホールドアウト反転差分抽出スクリプト ($0)。

対象 4 旗:
1. IMPORTANCE_RECOVERY_SUMMARY_V2
2. DETECT_NONCLAIM_GATE
3. VULN_SUBJECT_SCOPE_V2 (+ vuln_notability 12 月集計)
4. CI_POSTURE_SIGNAL_V2

本番 PG へ read-only クエリを投げ、各旗で legacy != v2 となる全反転候補件数・標本を抽出する。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.cti.importance_v2 import is_recovery_only  # noqa: E402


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


def eval_recovery_summary_v2() -> dict[str, Any]:
    rows = _psql_json(
        """
        WITH dedup AS (
          SELECT DISTINCT ON (a.article_id)
            a.article_id, a.title, COALESCE(a.summary, '') AS summary,
            COALESCE(a.importance, '') AS importance,
            COALESCE(ax.confirmation, '') AS confirmation,
            COALESCE(ax.impact, '') AS impact
          FROM articles a
          LEFT JOIN article_severity_axes ax ON ax.article_id = a.article_id
          WHERE COALESCE(a.published_at, a.created_at) >= TIMESTAMPTZ '2026-12-01 00:00:00+09'
            AND COALESCE(a.published_at, a.created_at) < TIMESTAMPTZ '2026-12-31 00:00:00+09'
            AND a.status != 'rejected'
          ORDER BY a.article_id, a.id DESC
        )
        SELECT * FROM dedup
        """
    )
    flips: list[dict[str, Any]] = []
    legacy_true = 0
    v2_true = 0
    for r in rows:
        title = str(r["title"])
        summary = str(r["summary"])
        axes = {"confirmation": r["confirmation"], "impact": r["impact"]}
        leg = is_recovery_only(title)
        v2 = is_recovery_only(title, summary=summary, axes=axes)
        if leg:
            legacy_true += 1
        if v2:
            v2_true += 1
        if leg != v2:
            flips.append(
                {
                    "article_id": r["article_id"],
                    "title": title[:110],
                    "summary": summary[:160],
                    "importance": r["importance"],
                    "confirmation": r["confirmation"],
                    "impact": r["impact"],
                    "legacy": leg,
                    "v2": v2,
                }
            )
    return {
        "n_articles_dec": len(rows),
        "legacy_recovery_only": legacy_true,
        "v2_recovery_only": v2_true,
        "flip_count": len(flips),
        "flips": flips,
    }


def eval_detect_nonclaim_gate() -> dict[str, Any]:
    rows = _psql_json(
        """
        WITH scopes AS (
          SELECT DISTINCT ON (subject_id) subject_id AS article_id, label AS scope
          FROM semantic_gate_decisions
          WHERE gate = 'article_scope'
          ORDER BY subject_id, decided_at DESC
        )
        SELECT
          ei.id AS event_id,
          COALESCE(ei.origin, '') AS origin,
          COALESCE(ei.importance, '') AS importance,
          MIN(a.title) AS sample_title,
          COUNT(m.article_id) AS n_members,
          COUNT(sc.article_id) FILTER (WHERE sc.scope IN ('none', 'なし')) AS n_scope_none,
          COUNT(sc.article_id) FILTER (WHERE sc.scope IS NOT NULL) AS n_scope_present
        FROM event_items ei
        JOIN event_item_members m ON m.item_id = ei.id
        LEFT JOIN articles a ON a.article_id = m.article_id
        LEFT JOIN scopes sc ON sc.article_id = m.article_id
        WHERE COALESCE(ei.first_reported_at, ei.created_at) >= '2026-12-01'
          AND COALESCE(ei.first_reported_at, ei.created_at) < '2026-12-31'
          AND ei.merged_into IS NULL
        GROUP BY ei.id, ei.origin, ei.importance
        """
    )
    all_none = [
        r for r in rows if int(r["n_members"]) > 0 and int(r["n_scope_none"]) == int(r["n_members"])
    ]
    return {
        "n_events_dec": len(rows),
        "all_scope_none_events": len(all_none),
        "sample_all_none": all_none[:25],
    }


def eval_vuln_subject_scope_v2() -> dict[str, Any]:
    rows = _psql_json(
        """
        WITH scopes AS (
          SELECT DISTINCT ON (subject_id) subject_id AS article_id, label AS scope
          FROM semantic_gate_decisions
          WHERE gate = 'article_scope'
          ORDER BY subject_id, decided_at DESC
        )
        SELECT
          ae.value AS cve,
          a.article_id,
          a.title,
          COALESCE(sc.scope, '') AS scope,
          COALESCE(k.kind, '') AS kind,
          COALESCE(v.severity, '') AS severity,
          COALESCE(v.severity_basis, '') AS basis
        FROM article_entities ae
        JOIN articles a ON a.article_id = ae.article_id
        LEFT JOIN scopes sc ON sc.article_id = a.article_id
        LEFT JOIN article_kinds k ON k.article_id = a.article_id
        LEFT JOIN article_importance_v2 v ON v.article_id = a.article_id
        WHERE ae.entity_type = 'cve'
          AND a.status = 'posted'
          AND COALESCE(a.published_at, a.created_at) >= TIMESTAMPTZ '2026-12-01 00:00:00+09'
          AND COALESCE(a.published_at, a.created_at) < TIMESTAMPTZ '2026-12-31 00:00:00+09'
        """
    )
    scope_counts: dict[str, int] = {}
    non_subject = []
    for r in rows:
        sc = str(r["scope"] or "<missing>")
        scope_counts[sc] = scope_counts.get(sc, 0) + 1
        if sc in ("none", "multi", "bulletin", "なし", "複数", "一括"):
            non_subject.append(
                {
                    "cve": r["cve"],
                    "article_id": r["article_id"],
                    "title": str(r["title"])[:100],
                    "scope": sc,
                    "kind": r["kind"],
                    "severity": r["severity"],
                }
            )
    return {
        "n_cve_article_rows_dec": len(rows),
        "scope_distribution": scope_counts,
        "non_subject_rows": len(non_subject),
        "sample_non_subject": non_subject[:25],
    }


def eval_ci_posture_signal_v2() -> dict[str, Any]:
    rows = _psql_json(
        """
        WITH scopes AS (
          SELECT DISTINCT ON (subject_id) subject_id AS article_id, label AS scope
          FROM semantic_gate_decisions
          WHERE gate = 'article_scope'
          ORDER BY subject_id, decided_at DESC
        ),
        dedup AS (
          SELECT DISTINCT ON (a.article_id)
            a.article_id, a.title, a.victim_sector_canonical AS sector,
            a.victim_country_iso AS country, a.category,
            COALESCE(sc.scope, '') AS scope,
            COALESCE(k.kind, '') AS event_kind,
            COALESCE(ax.actor, '') AS actor,
            COALESCE(ax.impact, '') AS impact
          FROM articles a
          LEFT JOIN scopes sc ON sc.article_id = a.article_id
          LEFT JOIN article_kinds k ON k.article_id = a.article_id
          LEFT JOIN article_severity_axes ax ON ax.article_id = a.article_id
          WHERE COALESCE(a.published_at, a.created_at) >= TIMESTAMPTZ '2026-12-01 00:00:00+09'
            AND COALESCE(a.published_at, a.created_at) < TIMESTAMPTZ '2026-12-31 00:00:00+09'
            AND a.status = 'posted'
            AND a.victim_sector_canonical IN (
              'energy', 'telecom', 'financial', 'healthcare', 'transport',
              'water', 'critical_infra', 'government', 'defense'
            )
          ORDER BY a.article_id, a.id DESC
        )
        SELECT * FROM dedup
        """
    )
    non_incident_kinds = [
        r
        for r in rows
        if r["scope"] in ("none", "なし") or r["event_kind"] in ("roundup", "stats", "opinion")
    ]
    return {
        "n_ci_articles_dec": len(rows),
        "scope_none_or_roundup_stats": len(non_incident_kinds),
        "sample_filtered": non_incident_kinds[:25],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="P1-10 s27 structural gates flip report")
    ap.add_argument(
        "--out",
        type=Path,
        default=Path("data/eval/s27_structural_gates/dec_flip_report.json"),
    )
    args = ap.parse_args()

    report = {
        "IMPORTANCE_RECOVERY_SUMMARY_V2": eval_recovery_summary_v2(),
        "DETECT_NONCLAIM_GATE": eval_detect_nonclaim_gate(),
        "VULN_SUBJECT_SCOPE_V2": eval_vuln_subject_scope_v2(),
        "CI_POSTURE_SIGNAL_V2": eval_ci_posture_signal_v2(),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {
        k: {kk: vv for kk, vv in v.items() if not isinstance(vv, list)} for k, v in report.items()
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
