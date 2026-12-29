#!/usr/bin/env python3
"""Wikidata 拡張エンティティの分割 WDQS 取得・ライブ QID 検証・投入 CLI (KB-1-02)。

特徴:
- 実行時 Egress ゼロのオフライン一括構築 (個別被害名は一切送信しない)。
- 本取得の前に `kb_wikidata_sector_map.yaml` 全 QID のライブ英語ラベルを検証 (C1)。
- JOIN 爆発防止のため属性別 (基本/ラベル/P17/P452/P749/P856/P1366)
  および型バッチ単位に分割して取得し、`--cache-dir` へ中間保存 (途中再開可)。

使い方:
    uv run python scripts/kb/ingest_wikidata.py --verify-only      # QID ライブ検証のみ
    uv run python scripts/kb/ingest_wikidata.py                    # 取得 + dry-run 検証
    uv run python scripts/kb/ingest_wikidata.py --apply            # PG kb_* へ原子投入
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.kb.wikidata_ingest import (  # noqa: E402
    DEFAULT_SECTOR_MAP_PATH,
    WikidataSectorMap,
    apply_wikidata_rows,
    assert_live_qid_labels,
    build_wikidata_bundle,
    check_group_count_guards,
    extract_qid,
    load_sector_map,
    load_valid_country_isos,
)
from src.storage.db_backend import connect  # noqa: E402
from src.storage.kb_schema import ensure_kb_schema  # noqa: E402
from src.tools.user_agent import bot_user_agent  # noqa: E402

_WDQS_ENDPOINT = "https://query.wikidata.org/sparql"
_DEFAULT_CACHE_DIR = Path("data/kb/wdqs_cache")
_PACE_SECONDS = 5.0


def _wdqs_query(
    client: httpx.Client,
    sparql: str,
    *,
    retries: int = 4,
) -> list[dict[str, Any]]:
    for attempt in range(retries):
        resp = client.post(
            _WDQS_ENDPOINT,
            data={"query": sparql},
            headers={"Accept": "application/sparql-results+json"},
            timeout=180.0,
        )
        if resp.status_code == 200:
            data = resp.json()
            return list(data.get("results", {}).get("bindings", []))
        if resp.status_code in (429, 502, 503, 504) and attempt < retries - 1:
            wait = 65.0 if resp.status_code == 429 else 15.0 * (attempt + 1)
            print(f"  [HTTP {resp.status_code}] retry in {wait:.0f}s...", file=sys.stderr)
            time.sleep(wait)
            continue
        resp.raise_for_status()
    return []


def fetch_live_qid_labels(client: httpx.Client, qids: list[str]) -> dict[str, str]:
    values = " ".join(f"wd:{q}" for q in sorted(set(qids)))
    sparql = f"""
SELECT ?item ?label WHERE {{
  VALUES ?item {{ {values} }}
  ?item rdfs:label ?label .
  FILTER(LANG(?label) = "en")
}}
"""
    rows = _wdqs_query(client, sparql)
    out: dict[str, str] = {}
    for r in rows:
        q = extract_qid(str(r.get("item", {}).get("value", "")))
        lbl = str(r.get("label", {}).get("value", "")).strip()
        if q and lbl:
            out[q] = lbl
    return out


def _cached_fetch(
    cache_path: Path,
    fetcher: Any,
    *,
    refresh: bool,
) -> list[dict[str, Any]]:
    if cache_path.exists() and not refresh:
        return list(json.loads(cache_path.read_text(encoding="utf-8")))
    rows = list(fetcher())
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    time.sleep(_PACE_SECONDS)
    return rows


def _type_values(sector_map: WikidataSectorMap) -> list[list[str]]:
    """WDQS タイムアウト回避のため、大型タイプは単独、小中タイプは束ねてクエリ分割する。"""
    large = {"Q4830453", "Q891723", "Q163740", "Q3918", "Q16917", "Q327333"}
    batches: list[list[str]] = []
    small: list[str] = []
    for t in sector_map.entity_types:
        if t.qid in large:
            batches.append([t.qid])
        else:
            small.append(t.qid)
    if small:
        batches.append(small)
    return batches


def fetch_all_split_tables(
    client: httpx.Client,
    sector_map: WikidataSectorMap,
    cache_dir: Path,
    *,
    refresh: bool = False,
) -> dict[str, list[dict[str, Any]]]:
    """型バッチ × 属性別の分割取得。"""
    batches = _type_values(sector_map)
    tables: dict[str, list[dict[str, Any]]] = {
        "base": [],
        "labels": [],
        "countries": [],
        "industries": [],
        "parents": [],
        "websites": [],
        "replaced": [],
    }
    for idx, qids in enumerate(batches):
        tag = f"b{idx:02d}_{'_'.join(qids[:2])}"
        vals = " ".join(f"wd:{q}" for q in qids)
        # 基本集合: P17 (国) / P159 (本社) / P856 (公式URL) のいずれかを持つ著名組織に限定
        print(f"[wdqs] batch {idx + 1}/{len(batches)} ({', '.join(qids)})...")

        def _q_base(v: str = vals) -> list[dict[str, Any]]:
            q = f"""
SELECT ?org ?type ?lat ?lon ?corp ?dissolved WHERE {{
  VALUES ?type {{ {v} }}
  ?org wdt:P31 ?type .
  FILTER(
    EXISTS {{ ?org wdt:P17 ?c }} ||
    EXISTS {{ ?org wdt:P159 ?h }} ||
    EXISTS {{ ?org wdt:P856 ?u }}
  )
  OPTIONAL {{ ?org wdt:P159 ?hq . ?hq wdt:P625 ?coord .
              BIND(geof:latitude(?coord) AS ?lat) BIND(geof:longitude(?coord) AS ?lon) }}
  OPTIONAL {{ ?org wdt:P3225 ?corp . }}
  OPTIONAL {{ ?org wdt:P576 ?dissolved . }}
}}
"""
            return [
                {
                    "qid": r["org"]["value"],
                    "type_qid": r["type"]["value"],
                    "lat": r.get("lat", {}).get("value"),
                    "lon": r.get("lon", {}).get("value"),
                    "nta_corp_number": r.get("corp", {}).get("value"),
                    "dissolved": bool(r.get("dissolved")),
                }
                for r in _wdqs_query(client, q)
            ]

        def _q_labels(v: str = vals) -> list[dict[str, Any]]:
            q = f"""
SELECT ?org ?val ?kind WHERE {{
  VALUES ?type {{ {v} }}
  ?org wdt:P31 ?type .
  FILTER(
    EXISTS {{ ?org wdt:P17 ?c }} ||
    EXISTS {{ ?org wdt:P159 ?h }} ||
    EXISTS {{ ?org wdt:P856 ?u }}
  )
  {{
    ?org rdfs:label ?val . FILTER(LANG(?val) IN ("en", "ja"))
    BIND("label" AS ?kind)
  }} UNION {{
    ?org skos:altLabel ?val . FILTER(LANG(?val) IN ("en", "ja"))
    BIND("alt" AS ?kind)
  }}
}}
"""
            return [
                {
                    "qid": r["org"]["value"],
                    "value": r["val"]["value"],
                    "lang": r["val"].get("xml:lang", ""),
                    "kind": r["kind"]["value"],
                }
                for r in _wdqs_query(client, q)
            ]

        def _q_countries(v: str = vals) -> list[dict[str, Any]]:
            q = f"""
SELECT ?org ?iso ?end WHERE {{
  VALUES ?type {{ {v} }}
  ?org wdt:P31 ?type ; p:P17 ?stmt .
  ?stmt ps:P17 ?country .
  ?country wdt:P297 ?iso .
  OPTIONAL {{ ?stmt pq:P582 ?end . }}
}}
"""
            return [
                {
                    "qid": r["org"]["value"],
                    "iso": r["iso"]["value"],
                    "ended": bool(r.get("end")),
                }
                for r in _wdqs_query(client, q)
            ]

        def _q_industries(v: str = vals) -> list[dict[str, Any]]:
            q = f"""
SELECT ?org ?ind WHERE {{
  VALUES ?type {{ {v} }}
  ?org wdt:P31 ?type ; wdt:P452 ?ind .
}}
"""
            return [
                {"qid": r["org"]["value"], "industry_qid": r["ind"]["value"]}
                for r in _wdqs_query(client, q)
            ]

        def _q_parents(v: str = vals) -> list[dict[str, Any]]:
            q = f"""
SELECT ?org ?parent ?end WHERE {{
  VALUES ?type {{ {v} }}
  ?org wdt:P31 ?type ; p:P749 ?stmt .
  ?stmt ps:P749 ?parent .
  OPTIONAL {{ ?stmt pq:P582 ?end . }}
}}
"""
            return [
                {
                    "qid": r["org"]["value"],
                    "parent_qid": r["parent"]["value"],
                    "ended": bool(r.get("end")),
                }
                for r in _wdqs_query(client, q)
            ]

        def _q_websites(v: str = vals) -> list[dict[str, Any]]:
            q = f"""
SELECT ?org ?url WHERE {{
  VALUES ?type {{ {v} }}
  ?org wdt:P31 ?type ; wdt:P856 ?url .
}}
"""
            return [
                {"qid": r["org"]["value"], "url": r["url"]["value"]} for r in _wdqs_query(client, q)
            ]

        def _q_replaced(v: str = vals) -> list[dict[str, Any]]:
            q = f"""
SELECT ?org ?next WHERE {{
  VALUES ?type {{ {v} }}
  ?org wdt:P31 ?type ; wdt:P576 ?dissolved ; wdt:P1366 ?next .
}}
"""
            return [
                {"qid": r["org"]["value"], "replaced_by_qid": r["next"]["value"]}
                for r in _wdqs_query(client, q)
            ]

        for name, fn in (
            ("base", _q_base),
            ("labels", _q_labels),
            ("countries", _q_countries),
            ("industries", _q_industries),
            ("parents", _q_parents),
            ("websites", _q_websites),
            ("replaced", _q_replaced),
        ):
            rows = _cached_fetch(cache_dir / f"{tag}_{name}.json", fn, refresh=refresh)
            tables[name].extend(rows)
            print(f"    {name:11s}: +{len(rows)} rows")
    return tables


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Wikidata KB 分割取込 CLI")
    p.add_argument("--sector-map", type=Path, default=DEFAULT_SECTOR_MAP_PATH)
    p.add_argument("--cache-dir", type=Path, default=_DEFAULT_CACHE_DIR)
    p.add_argument("--verify-only", action="store_true", help="QID ライブ英語ラベル検証のみ")
    p.add_argument("--refresh", action="store_true", help="キャッシュを無視して再取得")
    p.add_argument("--skip-min-rows", action="store_true", help="初回少数検証時に min_rows 緩和")
    p.add_argument("--apply", action="store_true", help="本番 PG kb_* へ原子投入")
    args = p.parse_args(argv)

    sector_map = load_sector_map(args.sector_map)
    expected = sector_map.all_expected_labels()
    ua = bot_user_agent("kuebiko-kb-wikidata")
    with httpx.Client(headers={"User-Agent": ua}, follow_redirects=True) as client:
        print(f"=== [C1] Verifying {len(expected)} Wikidata QID live English labels ===")
        actual = fetch_live_qid_labels(client, list(expected))
        assert_live_qid_labels(expected, actual)
        print(f"OK: all {len(expected)} QID labels verified against live WDQS!")
        if args.verify_only:
            return 0
        tables = fetch_all_split_tables(client, sector_map, args.cache_dir, refresh=args.refresh)

    valid_isos = load_valid_country_isos()
    bundle = build_wikidata_bundle(
        sector_map=sector_map,
        valid_isos=valid_isos,
        base_rows=tables["base"],
        label_rows=tables["labels"],
        country_rows=tables["countries"],
        industry_rows=tables["industries"],
        parent_rows=tables["parents"],
        website_rows=tables["websites"],
        replaced_rows=tables["replaced"],
    )
    print(
        f"=== Bundle built: entities={len(bundle.entities)} aliases={len(bundle.aliases)} "
        f"domains={len(bundle.domains)} relations={len(bundle.relations)} ==="
    )
    prev_counts: dict[str, int] | None = None
    if args.apply:
        con = connect()
        dialect = "postgres" if hasattr(con, "_conn") or "Pg" in type(con).__name__ else "sqlite"
        ensure_kb_schema(con, dialect=dialect)
        row = con.execute(
            "SELECT group_counts_json FROM kb_meta WHERE source = 'wikidata'"
        ).fetchone()
        if row is not None:
            prev_counts = json.loads(str(row["group_counts_json"] or "{}"))
        check_group_count_guards(
            sector_map,
            bundle.group_counts,
            prev_counts,
            enforce_min_rows=not args.skip_min_rows,
        )
        version_tag = datetime.now(UTC).strftime("%Y%m%d")
        stats = apply_wikidata_rows(con, bundle, version_tag=version_tag)
        print(f"APPLIED wikidata ({version_tag}): {stats}")
    else:
        check_group_count_guards(
            sector_map,
            bundle.group_counts,
            None,
            enforce_min_rows=not args.skip_min_rows,
        )
        print("[dry-run] validation passed. Pass --apply to write to kb_*.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
