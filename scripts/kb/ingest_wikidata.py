#!/usr/bin/env python3
"""Wikidata 拡張エンティティの 2 段階分割 WDQS 取得・ライブ QID 検証・投入 CLI (KB-1-02)。

特徴:
- 実行時 Egress ゼロのオフライン一括構築 (個別被害名は一切送信しない)。
- 本取得の前に `kb_wikidata_sector_map.yaml` 全 QID のライブ英語ラベルを検証 (C1)。
- Blazegraph 60 秒タイムアウトおよび JOIN 爆発を防ぐ 2 段階取得:
  Phase 1: 型ごとに QID 集合のみ高速取得 (`seed_<qid>.json`)
  Phase 2: 重複排除した QID を 800 件チャンクの `VALUES ?org` + `UNION` クエリで
           全属性 (ラベル/別名/P17/P452/P749/P856/P1366/P3225/P576/P159座標) を一括取得
           (`chunk_<NNNN>.json` へ逐次保存、タイムアウト時は自動半分割リトライ・途中再開可)。

使い方:
    uv run python scripts/kb/ingest_wikidata.py --verify-only      # QID ライブ検証のみ
    uv run python scripts/kb/ingest_wikidata.py                    # 取得 + dry-run 検証
    uv run python scripts/kb/ingest_wikidata.py --apply            # PG kb_* へ原子投入
"""

from __future__ import annotations

import argparse
import json
import re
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
_SEED_PACE_SECONDS = 2.0
_CHUNK_PACE_SECONDS = 1.0
_DEFAULT_CHUNK_SIZE = 1000
_POINT_RE = re.compile(r"Point\(\s*([-+]?\d+(?:\.\d+)?)\s+([-+]?\d+(?:\.\d+)?)\s*\)")

# 大型クラスは Wikipedia 記事リンク (sitelinks >= 1) 付きまたは日本法人番号 (P3225) 付きに絞る
_SITELINK_GATED_CLASSES = frozenset({"Q4830453", "Q163740", "Q16917"})


class _WDQSTimeoutError(RuntimeError):
    """WDQS 応答途切れ (HTTP 200 途中 JSON 切断 / 504 / ReadTimeout)。"""


def _wdqs_query(
    client: httpx.Client,
    sparql: str,
    *,
    retries: int = 4,
) -> list[dict[str, Any]]:
    for attempt in range(retries):
        try:
            resp = client.post(
                _WDQS_ENDPOINT,
                data={"query": sparql},
                headers={"Accept": "application/sparql-results+json"},
                timeout=120.0,
            )
        except (httpx.ReadTimeout, httpx.ConnectTimeout, httpx.RemoteProtocolError) as exc:
            if attempt < retries - 1:
                wait = 10.0 * (attempt + 1)
                print(
                    f"  [net {type(exc).__name__}] retry in {wait:.0f}s...",
                    file=sys.stderr,
                    flush=True,
                )
                time.sleep(wait)
                continue
            raise _WDQSTimeoutError(str(exc)) from exc

        if resp.status_code == 200:
            try:
                data = resp.json()
            except ValueError as exc:
                # Blazegraph 60s タイムアウトは HTTP 200 のまま JSON を途中切断する
                if attempt < retries - 1:
                    wait = 10.0 * (attempt + 1)
                    print(
                        f"  [truncated JSON] retry in {wait:.0f}s...",
                        file=sys.stderr,
                        flush=True,
                    )
                    time.sleep(wait)
                    continue
                raise _WDQSTimeoutError("WDQS truncated JSON response") from exc
            return list(data.get("results", {}).get("bindings", []))

        if resp.status_code in (429, 502, 503, 504) and attempt < retries - 1:
            wait = 65.0 if resp.status_code == 429 else 15.0 * (attempt + 1)
            print(
                f"  [HTTP {resp.status_code}] retry in {wait:.0f}s...",
                file=sys.stderr,
                flush=True,
            )
            time.sleep(wait)
            continue
        if resp.status_code == 504:
            raise _WDQSTimeoutError("HTTP 504")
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
    pace: float,
) -> list[Any]:
    if cache_path.exists() and not refresh:
        return list(json.loads(cache_path.read_text(encoding="utf-8")))
    rows = list(fetcher())
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cache_path)
    if pace > 0:
        time.sleep(pace)
    return rows


def _fetch_seed_qids_for_type(
    client: httpx.Client,
    type_qid: str,
    cache_dir: Path,
    *,
    refresh: bool,
) -> list[str]:
    """Phase 1: 指定型 QID に属する著名組織の QID リストを取得する。"""
    if type_qid in _SITELINK_GATED_CLASSES:
        q_sl = f"""
SELECT DISTINCT ?org WHERE {{
  ?org wdt:P31 wd:{type_qid} ; wdt:P17 ?c ; wikibase:sitelinks ?sl .
  FILTER(?sl >= 1)
}}
"""
        sl_rows = _cached_fetch(
            cache_dir / f"seed_{type_qid}_sl.json",
            lambda: [
                q
                for r in _wdqs_query(client, q_sl)
                if (q := extract_qid(str(r["org"]["value"]))) is not None
            ],
            refresh=refresh,
            pace=_SEED_PACE_SECONDS,
        )
        # 日本法人 (P3225 あり) は sitelinks=0 でも網羅する
        q_jp = f"""
SELECT DISTINCT ?org WHERE {{
  ?org wdt:P31 wd:{type_qid} ; wdt:P3225 ?corp .
}}
"""
        jp_rows = _cached_fetch(
            cache_dir / f"seed_{type_qid}_p3225.json",
            lambda: [
                q
                for r in _wdqs_query(client, q_jp)
                if (q := extract_qid(str(r["org"]["value"]))) is not None
            ],
            refresh=refresh,
            pace=_SEED_PACE_SECONDS,
        )
        return sorted(set(sl_rows) | set(jp_rows))

    q_std = f"""
SELECT DISTINCT ?org WHERE {{
  ?org wdt:P31 wd:{type_qid} ; wdt:P17 ?c .
}}
"""
    std_rows = _cached_fetch(
        cache_dir / f"seed_{type_qid}.json",
        lambda: [
            q
            for r in _wdqs_query(client, q_std)
            if (q := extract_qid(str(r["org"]["value"]))) is not None
        ],
        refresh=refresh,
        pace=_SEED_PACE_SECONDS,
    )
    return sorted(set(std_rows))


def _fetch_chunk_union(client: httpx.Client, qids: list[str]) -> list[dict[str, Any]]:
    """Phase 2: VALUES ?org + UNION で 1 チャンクの全属性を取得 (タイムアウト時は自動半分割)。"""
    if not qids:
        return []
    vals = " ".join(f"wd:{q}" for q in qids)
    sparql = f"""
SELECT ?org ?prop ?val ?lang ?flag WHERE {{
  VALUES ?org {{ {vals} }}
  {{
    ?org rdfs:label ?val . FILTER(LANG(?val) IN ("en", "ja"))
    BIND("label" AS ?prop) BIND(LANG(?val) AS ?lang)
  }} UNION {{
    ?org skos:altLabel ?val . FILTER(LANG(?val) IN ("en", "ja"))
    BIND("alt" AS ?prop) BIND(LANG(?val) AS ?lang)
  }} UNION {{
    ?org p:P17 ?s . ?s ps:P17 ?c . ?c wdt:P297 ?val .
    OPTIONAL {{ ?s pq:P582 ?e }}
    BIND("p17" AS ?prop) BIND(IF(BOUND(?e), "1", "0") AS ?flag)
  }} UNION {{
    ?org wdt:P452 ?val . BIND("p452" AS ?prop)
  }} UNION {{
    ?org p:P749 ?s . ?s ps:P749 ?val .
    OPTIONAL {{ ?s pq:P582 ?e }}
    BIND("p749" AS ?prop) BIND(IF(BOUND(?e), "1", "0") AS ?flag)
  }} UNION {{
    ?org wdt:P856 ?val . BIND("p856" AS ?prop)
  }} UNION {{
    ?org wdt:P576 ?d . ?org wdt:P1366 ?val . BIND("p1366" AS ?prop)
  }} UNION {{
    ?org wdt:P3225 ?val . BIND("p3225" AS ?prop)
  }} UNION {{
    ?org wdt:P576 ?val . BIND("p576" AS ?prop)
  }} UNION {{
    ?org wdt:P159 ?hq . ?hq wdt:P625 ?val . BIND("coord" AS ?prop)
  }}
}}
"""
    try:
        raw = _wdqs_query(client, sparql, retries=3)
    except _WDQSTimeoutError:
        if len(qids) <= 50:
            raise
        mid = len(qids) // 2
        print(
            f"  [split chunk] {len(qids)} -> {mid} + {len(qids) - mid}",
            file=sys.stderr,
            flush=True,
        )
        left = _fetch_chunk_union(client, qids[:mid])
        time.sleep(_CHUNK_PACE_SECONDS)
        right = _fetch_chunk_union(client, qids[mid:])
        return left + right

    compact: list[dict[str, Any]] = []
    for r in raw:
        q = extract_qid(str(r.get("org", {}).get("value", "")))
        if not q:
            continue
        rec: dict[str, Any] = {
            "q": q,
            "p": str(r.get("prop", {}).get("value", "")),
            "v": str(r.get("val", {}).get("value", "")),
        }
        if "lang" in r:
            rec["l"] = str(r["lang"].get("value", ""))
        if "flag" in r:
            rec["f"] = str(r["flag"].get("value", ""))
        compact.append(rec)
    return compact


def fetch_all_split_tables(
    client: httpx.Client,
    sector_map: WikidataSectorMap,
    cache_dir: Path,
    *,
    refresh: bool = False,
    chunk_size: int = _DEFAULT_CHUNK_SIZE,
) -> dict[str, list[dict[str, Any]]]:
    """2 段階分割取得 (Phase 1: 型シード QID → Phase 2: VALUES+UNION チャンク属性)。"""
    # Phase 1: 型ごとの QID 集合
    org_types: dict[str, list[str]] = {}
    for idx, t in enumerate(sector_map.entity_types, 1):
        qids = _fetch_seed_qids_for_type(client, t.qid, cache_dir, refresh=refresh)
        for q in qids:
            org_types.setdefault(q, []).append(t.qid)
        print(
            f"[seed {idx:2d}/{len(sector_map.entity_types)}] {t.qid} ({t.expected_label_en}): "
            f"{len(qids)} orgs",
            flush=True,
        )

    all_qids = sorted(org_types.keys())
    total_chunks = (len(all_qids) + chunk_size - 1) // chunk_size
    print(
        f"=== Phase 2: Fetching attributes for {len(all_qids)} unique QIDs "
        f"in {total_chunks} chunks (size={chunk_size}) ===",
        flush=True,
    )

    chunks_dir = cache_dir / f"chunks_{chunk_size}"
    coord_by_q: dict[str, tuple[str, str]] = {}
    corp_by_q: dict[str, str] = {}
    dissolved_q: set[str] = set()
    labels: list[dict[str, Any]] = []
    countries: list[dict[str, Any]] = []
    industries: list[dict[str, Any]] = []
    parents: list[dict[str, Any]] = []
    websites: list[dict[str, Any]] = []
    replaced: list[dict[str, Any]] = []

    for cidx in range(total_chunks):
        batch_qids = all_qids[cidx * chunk_size : (cidx + 1) * chunk_size]
        rows = _cached_fetch(
            chunks_dir / f"chunk_{cidx:04d}.json",
            lambda bq=batch_qids: _fetch_chunk_union(client, bq),
            refresh=refresh,
            pace=_CHUNK_PACE_SECONDS,
        )
        for r in rows:
            q = str(r["q"])
            prop = str(r["p"])
            val = str(r["v"])
            if prop in ("label", "alt"):
                labels.append(
                    {
                        "qid": q,
                        "value": val,
                        "lang": str(r.get("l", "")),
                        "kind": prop,
                    }
                )
            elif prop == "p17":
                countries.append({"qid": q, "iso": val, "ended": r.get("f") == "1"})
            elif prop == "p452":
                industries.append({"qid": q, "industry_qid": val})
            elif prop == "p749":
                parents.append({"qid": q, "parent_qid": val, "ended": r.get("f") == "1"})
            elif prop == "p856":
                websites.append({"qid": q, "url": val})
            elif prop == "p1366":
                replaced.append({"qid": q, "replaced_by_qid": val})
            elif prop == "p3225":
                if q not in corp_by_q and val:
                    corp_by_q[q] = val
            elif prop == "p576":
                dissolved_q.add(q)
            elif prop == "coord" and q not in coord_by_q:
                m = _POINT_RE.search(val)
                if m:
                    coord_by_q[q] = (m.group(2), m.group(1))  # (lat, lon)
        if (cidx + 1) % 20 == 0 or cidx + 1 == total_chunks:
            print(
                f"  [chunk {cidx + 1:3d}/{total_chunks}] labels={len(labels)} "
                f"p17={len(countries)} p452={len(industries)} p856={len(websites)}",
                flush=True,
            )

    base_rows: list[dict[str, Any]] = []
    for q in all_qids:
        lat, lon = coord_by_q.get(q, (None, None))
        corp = corp_by_q.get(q)
        dis = q in dissolved_q
        for tqid in org_types[q]:
            base_rows.append(
                {
                    "qid": q,
                    "type_qid": tqid,
                    "lat": lat,
                    "lon": lon,
                    "nta_corp_number": corp,
                    "dissolved": dis,
                }
            )

    return {
        "base": base_rows,
        "labels": labels,
        "countries": countries,
        "industries": industries,
        "parents": parents,
        "websites": websites,
        "replaced": replaced,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Wikidata KB 2 段階分割取込 CLI")
    p.add_argument("--sector-map", type=Path, default=DEFAULT_SECTOR_MAP_PATH)
    p.add_argument("--cache-dir", type=Path, default=_DEFAULT_CACHE_DIR)
    p.add_argument("--chunk-size", type=int, default=_DEFAULT_CHUNK_SIZE)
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
        tables = fetch_all_split_tables(
            client,
            sector_map,
            args.cache_dir,
            refresh=args.refresh,
            chunk_size=args.chunk_size,
        )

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
