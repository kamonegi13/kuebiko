#!/usr/bin/env python3
"""PIR 再編 v3 必須検証 B-5 & B-6 (オフライン決定論検証)。

1. 廃止・縮小候補 PIR に過去 30 日で一致した全 hi/cr 記事（重複排除）を取得し、
   現行 Lane A (`articles.lanes_json`) + 新 13 コア PIR でどれだけ捕捉されるか、
   どこにも拾われない記事（脱落候補）を全件抽出する。
2. Standing Questions (`app_config_versions` + `situations`) 内の全 PIR ID 参照を棚卸しし、
   廃止候補 PIR への参照切れリスクを特定する。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

RETIRED_OR_MERGED_PIRS: frozenset[str] = frozenset(
    {
        "pir_jp_company_breach",
        "pir_emergency_alerts",
        "pir_general_agency_alert",
        "pir_state_ransomware",
        "pir_geo_china",
        "pir_geo_russia",
        "pir_geo_dprk",
        "pir_geo_iran",
        "pir_sw_supply_chain",
        "pir_minor_supply_chain",
        "pir_minor_security_vendor_breach",
        "pir_apt_leak",
        "pir_apt_attribution",
    }
)

# 13 コア PIR へ統合・維持されるマッピング (既存 ID -> 新担当 ID)
KEPT_OR_MAPPED_PIRS: dict[str, str] = {
    "pir_china_apt": "pir_china_apt",
    "pir_dprk_apt": "pir_dprk_apt",
    "pir_russia_apt": "pir_russia_apt",
    "pir_jp_targeted": "pir_jp_targeted",
    "pir_integrated_cyber_ops": "pir_integrated_cyber_ops",
    "pir_critical_infra": "pir_critical_infra",
    "pir_supply_chain_broad": "pir_supply_chain_broad",
    "pir_sw_supply_chain": "pir_supply_chain_broad",
    "pir_minor_supply_chain": "pir_supply_chain_broad",
    "pir_minor_security_vendor_breach": "pir_supply_chain_broad",
    "pir_geopolitical_cyber": "pir_geopolitical_cyber",
    "pir_disinfo": "pir_disinfo",
    "pir_apt_leak": "pir_apt_intel_disclosure",
    "pir_apt_attribution": "pir_apt_intel_disclosure",
    "pir_ally_cyber_event": "pir_ally_cyber_event",
    "pir_new_poc_vuln": "pir_new_poc_vuln",
}

TRUE_RETIRED_PIRS: frozenset[str] = frozenset(
    {
        "pir_jp_company_breach",
        "pir_emergency_alerts",
        "pir_general_agency_alert",
        "pir_state_ransomware",
        "pir_geo_china",
        "pir_geo_russia",
        "pir_geo_dprk",
        "pir_geo_iran",
    }
)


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


def audit_hi_cr_coverage() -> dict[str, Any]:
    rows = _psql_json(
        """
        WITH dedup AS (
          SELECT DISTINCT ON (a.article_id)
            a.article_id, a.title, COALESCE(a.importance, '') AS importance,
            COALESCE(a.category, '') AS category,
            COALESCE(a.victim_sector_canonical, '') AS sector,
            COALESCE(a.victim_country_iso, '') AS country,
            COALESCE(a.posted_channel, '') AS posted_channel,
            COALESCE(a.lanes_json, '[]') AS lanes_json
          FROM articles a
          WHERE COALESCE(a.published_at, a.created_at) >= TIMESTAMPTZ '2026-12-01 00:00:00+09'
            AND COALESCE(a.published_at, a.created_at) < TIMESTAMPTZ '2026-12-31 00:00:00+09'
            AND a.status != 'rejected'
            AND a.importance IN ('high', 'critical')
          ORDER BY a.article_id, a.id DESC
        ),
        pirs AS (
          SELECT article_id, json_agg(DISTINCT value) AS pir_ids
          FROM article_entities
          WHERE entity_type = 'pir'
          GROUP BY article_id
        )
        SELECT d.*, COALESCE(p.pir_ids, '[]'::json) AS pir_ids
        FROM dedup d
        JOIN pirs p ON p.article_id = d.article_id
        """
    )

    retired_hit_articles: list[dict[str, Any]] = []
    uncovered: list[dict[str, Any]] = []
    coverage_reason: Counter[str] = Counter()

    for r in rows:
        pir_list: list[str] = list(r.get("pir_ids") or [])
        hit_retired = [p for p in pir_list if p in TRUE_RETIRED_PIRS]
        if not hit_retired:
            continue
        retired_hit_articles.append(r)
        lanes_obj = json.loads(str(r.get("lanes_json") or "{}"))
        lanes = lanes_obj.get("lanes", []) if isinstance(lanes_obj, dict) else list(lanes_obj)
        has_lane_a = any(str(ln).startswith("A") for ln in lanes)
        mapped_new_pirs = sorted(
            {KEPT_OR_MAPPED_PIRS[p] for p in pir_list if p in KEPT_OR_MAPPED_PIRS}
        )
        is_gov_or_mil = r["sector"] in ("government", "defense", "national_security", "space")

        if has_lane_a and mapped_new_pirs:
            coverage_reason["both_lane_a_and_new13"] += 1
        elif has_lane_a:
            coverage_reason["lane_a_only"] += 1
        elif mapped_new_pirs:
            coverage_reason["new13_pir_only"] += 1
        elif is_gov_or_mil:
            coverage_reason["new_gov_or_mil_pir"] += 1
        else:
            coverage_reason["uncovered_needs_review"] += 1
            uncovered.append(
                {
                    "article_id": r["article_id"],
                    "title": str(r["title"])[:110],
                    "importance": r["importance"],
                    "category": r["category"],
                    "sector": r["sector"],
                    "country": r["country"],
                    "posted_channel": r["posted_channel"],
                    "old_pirs": pir_list,
                    "lanes": lanes,
                }
            )

    return {
        "total_dec_hi_cr_with_any_pir": len(rows),
        "unique_hi_cr_hitting_true_retired_pirs": len(retired_hit_articles),
        "coverage_breakdown": dict(coverage_reason),
        "uncovered_count": len(uncovered),
        "uncovered_articles": uncovered,
    }


def audit_standing_questions_refs() -> dict[str, Any]:
    pir_re = re.compile(r"pir_[a-z0-9_]+")
    sq_rows = _psql_json(
        """
        SELECT config_key, value_json
        FROM app_config_versions
        WHERE config_key = 'standing_questions'
        ORDER BY version DESC LIMIT 1
        """
    )
    sit_rows = _psql_json(
        """
        SELECT situation_id, title, status, kind, COALESCE(pir_ids, '[]') AS pir_ids
        FROM situations
        WHERE status != 'closed'
        """
    )
    refs_in_sq: Counter[str] = Counter()
    if sq_rows:
        for m in pir_re.findall(str(sq_rows[0].get("value_json", ""))):
            refs_in_sq[m] += 1

    sq_situations: list[dict[str, Any]] = []
    sq_pir_counts: Counter[str] = Counter()
    all_active_pir_counts: Counter[str] = Counter()
    for s in sit_rows:
        found = sorted(set(pir_re.findall(str(s.get("pir_ids", "")))))
        for p in found:
            all_active_pir_counts[p] += 1
        if str(s.get("situation_id", "")).startswith("s-standing-") or s.get("kind") == "standing":
            for p in found:
                sq_pir_counts[p] += 1
            sq_situations.append(
                {
                    "situation_id": s["situation_id"],
                    "title": str(s.get("title", ""))[:80],
                    "status": s.get("status"),
                    "pir_ids": found,
                }
            )

    broken_sq_refs = {k: v for k, v in sq_pir_counts.items() if k in TRUE_RETIRED_PIRS}
    remapped_sq_refs = {
        k: KEPT_OR_MAPPED_PIRS[k]
        for k in sq_pir_counts
        if k in KEPT_OR_MAPPED_PIRS and KEPT_OR_MAPPED_PIRS[k] != k
    }
    return {
        "sq_config_pir_refs": dict(refs_in_sq),
        "sq_situations_count": len(sq_situations),
        "sq_situations_pir_counts": dict(sq_pir_counts),
        "sq_broken_if_retired": broken_sq_refs,
        "sq_remapped_in_v3": remapped_sq_refs,
        "sq_situations": sq_situations,
        "all_active_situations_pir_counts": dict(all_active_pir_counts),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="PIR redesign v3 offline gate audit")
    ap.add_argument("--out", type=Path, default=Path("data/eval/pir_audit/pir_v3_gate_audit.json"))
    args = ap.parse_args()

    report = {
        "hi_cr_coverage": audit_hi_cr_coverage(),
        "standing_questions_refs": audit_standing_questions_refs(),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
