"""Phase 0-12: 非 final 旗の判定支援レポート & final パラメータ 63 本削減棚卸し (読み取り専用)。

Usage:
    PYTHONPATH=. uv run python scripts/flag_decision_report.py [--due YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
FLAGS_YAML = ROOT / "config/runtime_flags.yaml"
OUT_DIR = ROOT / "data/eval/phase0_baseline"


def _shadow_counts() -> dict[str, dict[str, Any]]:
    sql = """
        SELECT row_to_json(t) FROM (
            SELECT event, COUNT(*)::int AS cnt, MIN(ts)::date::text AS min_d, MAX(ts)::date::text AS max_d
            FROM shadow_events GROUP BY event
        ) t
    """
    proc = subprocess.run(
        ["docker", "exec", "postgres", "psql", "-U", "kuebiko", "-d", "kuebiko", "-tA", "-c", sql],
        capture_output=True,
        text=True,
        check=True,
    )
    out: dict[str, dict[str, Any]] = {}
    for line in proc.stdout.splitlines():
        if line.strip():
            r = json.loads(line)
            out[str(r["event"])] = r
    return out


_PARAM_KEEP_PREFIXES = (
    "PIPELINE_TIMEOUT",
    "RUN_LOGS_RETENTION",
    "OLLAMA_",
    "CONTENT_EXTRACTOR_",
    "CLAUDECODE_",
    "DISCORD_",
    "HTTP_",
    "FETCH_",
    "MAX_",
    "MIN_",
    "EVENTNEWS_MERGE_FREQUENT",
    "BODY_PURGE",
)


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Generate Phase 0-12 flag decision & param audit reports"
    )
    ap.add_argument(
        "--due", default=None, help="Filter non-final flags with decide_by <= YYYY-MM-DD"
    )
    args = ap.parse_args()

    data = yaml.safe_load(FLAGS_YAML.read_text(encoding="utf-8"))
    flags: list[dict[str, Any]] = data["flags"]
    ev_counts = _shadow_counts()

    non_final: list[dict[str, Any]] = []
    final_params: list[dict[str, Any]] = []
    for f in flags:
        st = str(f.get("state") or "")
        name = str(f["name"])
        vals = str(f.get("values") or "")
        if st != "final":
            due = f.get("decide_by")
            if args.due and (not due or str(due) > args.due):
                continue
            ev_src = str(f.get("evidence_source") or "")
            ev_info = None
            if ev_src.startswith("shadow_event:"):
                ev_info = ev_counts.get(ev_src.split(":", 1)[1])
            non_final.append(
                {
                    "name": name,
                    "state": st,
                    "decide_by": due,
                    "code_default": f.get("code_default"),
                    "evidence_source": ev_src,
                    "shadow_stats": ev_info,
                    "decision": str(f.get("decision") or "")[:120],
                }
            )
        elif vals not in ("0|1", "0|shadow|1", "off|shadow|1", "shadow|1|0", "v2|v3", "0|1|shadow"):
            keep = any(name.startswith(p) for p in _PARAM_KEEP_PREFIXES)
            final_params.append(
                {
                    "name": name,
                    "values": vals,
                    "code_default": f.get("code_default"),
                    "bucket": "keep_operational" if keep else "review_for_removal",
                }
            )

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report = {
        "non_final_count": len(non_final),
        "non_final": sorted(
            non_final, key=lambda x: (str(x["decide_by"] or "9999"), x["state"], x["name"])
        ),
        "final_param_total": len(final_params),
        "final_param_keep": sum(1 for x in final_params if x["bucket"] == "keep_operational"),
        "final_param_review": sum(1 for x in final_params if x["bucket"] == "review_for_removal"),
        "final_params": final_params,
    }
    out_path = OUT_DIR / "flag_decision_report.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Non-final flags: {report['non_final_count']}")
    print(
        f"Final params: total={report['final_param_total']} "
        f"keep={report['final_param_keep']} review_for_removal={report['final_param_review']}"
    )
    print(f"Written to {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
