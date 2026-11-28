"""開設時の seed の絞り込み (LEDGER_SEED_CLUSTER_FILTER) の決定論の当て直し。LLM なし・読むだけ。

事前登録: docs/replay_prereg/ledger_seed_cluster_filter.md。

    uv run python scripts/replay_seed_cluster_filter.py \
        --audit-dir data/eval/output_audit_1128 [--since 2026-10-29 --until 2026-11-28T12]

DB は ``docker exec postgres psql`` (SELECT のみ) で読む。結果は標準出力に JSON。
"""

from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from src.assessment.seed_cluster_filter import filter_seed_ids

_PSQL = ["docker", "exec", "-i", "postgres", "psql", "-U", "kuebiko", "-d", "kuebiko", "-At"]


def _query_json(sql: str) -> list[dict[str, Any]]:
    """``SELECT json_agg(...)`` を 1 行で返す SQL を流す (読むだけ)。"""
    wrapped = f"SELECT COALESCE(json_agg(q_), '[]'::json) FROM ({sql}) q_"
    out = subprocess.run(  # noqa: S603 — 固定の引数リスト、SQL は定数 + 検証済みの日付
        [*_PSQL, "-c", wrapped], capture_output=True, text=True, check=True
    ).stdout
    rows: list[dict[str, Any]] = json.loads(out.strip() or "[]")
    return rows


def _sql_list(ids: list[str]) -> str:
    return ",".join("'" + i.replace("'", "''") + "'" for i in ids)


def _article_meta(ids: list[str]) -> tuple[dict[str, str], dict[str, set[str]]]:
    titles: dict[str, str] = {}
    ents: dict[str, set[str]] = {}
    for i in range(0, len(ids), 500):
        chunk = _sql_list(ids[i : i + 500])
        for r in _query_json(
            "SELECT article_id, MAX(COALESCE(title,'')) AS t, "
            "MAX(COALESCE(original_title,'')) AS o "
            f"FROM articles WHERE article_id IN ({chunk}) GROUP BY article_id"
        ):
            titles[r["article_id"]] = f"{r['t']} {r['o']}".strip()
        for r in _query_json(
            "SELECT DISTINCT article_id, entity_type || ':' || value AS k "
            f"FROM article_entities WHERE article_id IN ({chunk})"
        ):
            ents.setdefault(r["article_id"], set()).add(r["k"])
    return titles, ents


def _openings(since: str, until: str) -> list[dict[str, Any]]:
    return _query_json(
        "SELECT s.situation_id, r.claim, "
        "(SELECT json_agg(e.article_id) FROM situation_evidence e "
        " WHERE e.situation_id=s.situation_id AND e.assigned_by='seed') AS seeds, "
        "(SELECT b.final_article_ids FROM detect_bundles b WHERE b.situation_id=s.situation_id "
        " AND b.outcome='opened' ORDER BY b.id LIMIT 1) AS cluster "
        "FROM situations s JOIN situation_revisions r ON r.situation_id=s.situation_id AND r.rev=1 "
        f"WHERE s.opened_at >= '{since}' AND s.opened_at < '{until}'"
    )


def replay_population(since: str, until: str) -> dict[str, Any]:
    ops = _openings(since, until)
    all_ids = sorted({a for o in ops for a in (o["seeds"] or [])})
    titles, ents = _article_meta(all_ids)
    rows = dropped = fallback = affected = 0
    by_origin: Counter[str] = Counter()
    kept_per_open: list[int] = []
    for o in ops:
        seeds = list(o["seeds"] or [])
        cluster = set(json.loads(o["cluster"] or "[]"))
        res = filter_seed_ids(o["claim"], seeds, titles, ents)
        rows += len(seeds)
        dropped += len(res.dropped)
        fallback += int(res.fallback)
        affected += int(bool(res.dropped))
        kept_per_open.append(len(res.kept))
        for a in seeds:
            origin = "cluster" if a in cluster else "other"
            by_origin[f"{origin}_{'dropped' if a in res.dropped else 'kept'}"] += 1
    return {
        "openings": len(ops),
        "seed_rows": rows,
        "dropped_rows": dropped,
        "openings_with_drop": affected,
        "openings_fallback": fallback,
        "by_origin": dict(by_origin),
        "kept_per_opening": dict(sorted(Counter(kept_per_open).items())),
    }


def replay_audit(audit_dir: Path) -> dict[str, Any]:
    sits = json.loads((audit_dir / "situations.json").read_text())
    verdicts = {}
    for line in (audit_dir / "sit_verdicts.jsonl").read_text().splitlines():
        r = json.loads(line)
        verdicts[r["situation_id"]] = set(r["verdict"].get("offtopic_evidence_ids", []))
    sids = [s["situation_id"] for s in sits]
    rev1 = {
        r["situation_id"]: r["claim"]
        for r in _query_json(
            "SELECT situation_id, claim FROM situation_revisions "
            f"WHERE rev=1 AND situation_id IN ({_sql_list(sids)})"
        )
    }
    ids = sorted({e["article_id"] for s in sits for e in s["evidence"]})
    titles, ents = _article_meta(ids)
    c: Counter[str] = Counter()
    for s in sits:
        seeds = [e for e in s["evidence"] if e["assigned_by"] == "seed"]
        if not seeds:
            continue
        claim = rev1.get(s["situation_id"], s["claim"])
        res = filter_seed_ids(claim, [e["article_id"] for e in seeds], titles, ents)
        off = verdicts.get(s["situation_id"], set())
        for e in seeds:
            side = "dropped" if e["article_id"] in res.dropped else "kept"
            c[f"{side}_{'off' if e['id'] in off else 'on'}"] += 1
        c["fallback"] += int(res.fallback)
    dropped = c["dropped_off"] + c["dropped_on"]
    kept = c["kept_off"] + c["kept_on"]
    base = (c["dropped_off"] + c["kept_off"]) / max(1, dropped + kept)
    line1 = c["dropped_off"] / max(1, dropped)
    line2 = c["kept_off"] / max(1, kept)
    return {
        **dict(c),
        "baseline_off_share": round(base, 3),
        "line1_dropped_off_share": round(line1, 3),
        "line2_kept_off_share": round(line2, 3),
        "line1_pass": line1 >= 0.85,
        "line2_pass": line2 <= base / 2,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audit-dir", type=Path, required=True)
    ap.add_argument("--since", default="2026-10-29")
    ap.add_argument("--until", default="2026-11-28T12")
    args = ap.parse_args()
    for v in (args.since, args.until):
        if not all(ch.isdigit() or ch in "-T:" for ch in v):
            raise SystemExit(f"bad date: {v}")
    out = {
        "population": replay_population(args.since, args.until),
        "audit": replay_audit(args.audit_dir),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
