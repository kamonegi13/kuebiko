#!/usr/bin/env python3
"""Wikidata 拡張エンティティの 2 段階分割 WDQS 取得・ライブ QID 検証・投入 CLI (KB-1-02)。

特徴:
- 実行時 Egress ゼロのオフライン一括構築 (個別被害名は一切送信しない)。
- 本取得の前に `kb_wikidata_sector_map.yaml` 全 QID のライブ英語ラベルを検証 (C1)。
- Blazegraph 60 秒タイムアウトおよび JOIN 爆発を防ぐ 2 段階・UNION ゼロ取得:
  Phase 0: 国 QID → ISO-3166-1 alpha-2 表を 1 回だけ取得 (`country_iso_map.json`)
  Phase 1: 型ごとに QID 集合のみ高速取得 (`seed_<qid>.json`)
  Phase 2: 重複排除した QID を 4,000 件チャンクに分割し、UNION・OPTIONAL ゼロの
           `VALUES ?org` + `VALUES ?p` 4 本 (props / labels / coord / ended) で高速取得
           (`chunks_<size>/c<NNNN>_<part>.json` へ逐次保存、自動半分割リトライ・途中再開可)。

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
_SEED_PACE_SECONDS = 1.5
_CHUNK_PACE_SECONDS = 0.5
_DEFAULT_CHUNK_SIZE = 4000
_POINT_RE = re.compile(r"Point\(\s*([-+]?\d+(?:\.\d+)?)\s+([-+]?\d+(?:\.\d+)?)\s*\)")

# 大型クラスは Wikipedia 記事リンク (sitelinks >= 1) 付きまたは日本法人番号 (P3225) 付きに絞る
_SITELINK_GATED_CLASSES = frozenset(
    {"Q4830453", "Q163740", "Q16917", "Q2085381", "Q11032", "Q1616075"}
)

_PROP_URI_MAP = {
    "http://www.wikidata.org/prop/direct/P17": "p17",
    "http://www.wikidata.org/prop/direct/P452": "p452",
    "http://www.wikidata.org/prop/direct/P749": "p749",
    "http://www.wikidata.org/prop/direct/P856": "p856",
    "http://www.wikidata.org/prop/direct/P1366": "p1366",
    "http://www.wikidata.org/prop/direct/P3225": "p3225",
    "http://www.wikidata.org/prop/direct/P576": "p576",
}


class _WDQSTimeoutError(RuntimeError):
    """WDQS 応答途切れ (HTTP 200 途中 JSON 切断 / 504 / ReadTimeout / RemoteProtocolError)。"""


def _wdqs_query(
    client: httpx.Client,
    sparql: str,
    *,
    retries: int = 3,
) -> list[dict[str, Any]]:
    for attempt in range(retries):
        try:
            resp = client.post(
                _WDQS_ENDPOINT,
                data={"query": sparql},
                headers={"Accept": "application/sparql-results+json"},
                timeout=90.0,
            )
        except (httpx.ReadTimeout, httpx.ConnectTimeout, httpx.RemoteProtocolError) as exc:
            if attempt < retries - 1:
                wait = 8.0 * (attempt + 1)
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
                if attempt < retries - 1:
                    wait = 8.0 * (attempt + 1)
                    print(
                        f"  [truncated JSON] retry in {wait:.0f}s...",
                        file=sys.stderr,
                        flush=True,
                    )
                    time.sleep(wait)
                    continue
                raise _WDQSTimeoutError("WDQS truncated JSON response") from exc
            return list(data.get("results", {}).get("bindings", []))

        if resp.status_code == 429 and attempt < retries - 1:
            print("  [HTTP 429] backoff 65s...", file=sys.stderr, flush=True)
            time.sleep(65.0)
            continue
        if resp.status_code in (502, 503, 504):
            if attempt < retries - 1:
                wait = 12.0 * (attempt + 1)
                print(
                    f"  [HTTP {resp.status_code}] retry in {wait:.0f}s...",
                    file=sys.stderr,
                    flush=True,
                )
                time.sleep(wait)
                continue
            raise _WDQSTimeoutError(f"HTTP {resp.status_code}")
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


def _cached_json(
    cache_path: Path,
    fetcher: Any,
    *,
    refresh: bool,
    pace: float,
) -> Any:
    if cache_path.exists() and not refresh:
        return json.loads(cache_path.read_text(encoding="utf-8"))
    data = fetcher()
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cache_path)
    if pace > 0:
        time.sleep(pace)
    return data


def _fetch_country_iso_map(
    client: httpx.Client,
    cache_dir: Path,
    *,
    refresh: bool,
) -> dict[str, str]:
    def _go() -> dict[str, str]:
        rows = _wdqs_query(client, "SELECT ?c ?iso WHERE { ?c wdt:P297 ?iso . }")
        out: dict[str, str] = {}
        for r in rows:
            q = extract_qid(str(r["c"]["value"]))
            iso = str(r["iso"]["value"]).strip().upper()
            if q and len(iso) == 2:
                out[q] = iso
        return out

    return dict(
        _cached_json(
            cache_dir / "country_iso_map.json",
            _go,
            refresh=refresh,
            pace=_CHUNK_PACE_SECONDS,
        )
    )


def _fetch_seed_qids_for_type(
    client: httpx.Client,
    type_qid: str,
    cache_dir: Path,
    *,
    refresh: bool,
) -> list[str]:
    if type_qid in _SITELINK_GATED_CLASSES:
        q_sl = f"""
SELECT DISTINCT ?org WHERE {{
  ?org wdt:P31 wd:{type_qid} ; wdt:P17 ?c ; wikibase:sitelinks ?sl .
  FILTER(?sl >= 1)
}}
"""
        sl_rows = _cached_json(
            cache_dir / f"seed_{type_qid}_sl.json",
            lambda: [
                q
                for r in _wdqs_query(client, q_sl)
                if (q := extract_qid(str(r["org"]["value"]))) is not None
            ],
            refresh=refresh,
            pace=_SEED_PACE_SECONDS,
        )
        q_jp = f"""
SELECT DISTINCT ?org WHERE {{
  ?org wdt:P31 wd:{type_qid} ; wdt:P3225 ?corp .
}}
"""
        jp_rows = _cached_json(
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
    std_rows = _cached_json(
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


def _query_adaptive(
    client: httpx.Client,
    qids: list[str],
    builder: Any,
    parser: Any,
) -> list[Any]:
    """タイムアウト時はチャンクを自動半分割して完走させる汎用ヘルパ。"""
    if not qids:
        return []
    try:
        raw = _wdqs_query(client, builder(qids), retries=3)
    except _WDQSTimeoutError:
        if len(qids) <= 250:
            raise
        mid = len(qids) // 2
        print(f"  [split] {len(qids)} -> {mid} + {len(qids) - mid}", file=sys.stderr, flush=True)
        left = _query_adaptive(client, qids[:mid], builder, parser)
        time.sleep(_CHUNK_PACE_SECONDS)
        right = _query_adaptive(client, qids[mid:], builder, parser)
        return left + right
    return list(parser(raw))


def _q_props(qids: list[str]) -> str:
    vals = " ".join(f"wd:{q}" for q in qids)
    return (
        f"SELECT ?org ?p ?val WHERE {{ VALUES ?org {{ {vals} }} "
        "VALUES ?p { wdt:P17 wdt:P452 wdt:P749 wdt:P856 wdt:P1366 wdt:P3225 wdt:P576 } "
        "?org ?p ?val . }"
    )


def _parse_props(raw: list[dict[str, Any]]) -> list[list[str]]:
    out: list[list[str]] = []
    for r in raw:
        q = extract_qid(str(r["org"]["value"]))
        ptag = _PROP_URI_MAP.get(str(r["p"]["value"]))
        if q and ptag:
            out.append([q, ptag, str(r["val"]["value"])])
    return out


def _q_labels(qids: list[str]) -> str:
    vals = " ".join(f"wd:{q}" for q in qids)
    return (
        f"SELECT ?org ?p ?val WHERE {{ VALUES ?org {{ {vals} }} "
        "VALUES ?p { rdfs:label skos:altLabel } ?org ?p ?val . "
        'FILTER(LANG(?val) IN ("en", "ja")) }'
    )


def _parse_labels(raw: list[dict[str, Any]]) -> list[list[str]]:
    out: list[list[str]] = []
    for r in raw:
        q = extract_qid(str(r["org"]["value"]))
        if not q:
            continue
        p_uri = str(r["p"]["value"])
        kind = "label" if p_uri.endswith("#label") else "alt"
        val_obj = r["val"]
        out.append([q, kind, str(val_obj.get("xml:lang", "")), str(val_obj["value"])])
    return out


def _q_coords(qids: list[str]) -> str:
    vals = " ".join(f"wd:{q}" for q in qids)
    return (
        f"SELECT ?org ?val WHERE {{ VALUES ?org {{ {vals} }} "
        "?org wdt:P159 ?hq . ?hq wdt:P625 ?val . }"
    )


def _parse_coords(raw: list[dict[str, Any]]) -> list[list[str]]:
    out: list[list[str]] = []
    for r in raw:
        q = extract_qid(str(r["org"]["value"]))
        if not q:
            continue
        m = _POINT_RE.search(str(r["val"]["value"]))
        if m:
            out.append([q, m.group(2), m.group(1)])  # [qid, lat, lon]
    return out


def _q_ended(qids: list[str]) -> str:
    vals = " ".join(f"wd:{q}" for q in qids)
    return (
        f"SELECT ?org ?tag ?val WHERE {{ VALUES ?org {{ {vals} }} "
        'VALUES (?p ?ps ?tag) { (p:P17 ps:P17 "p17") (p:P749 ps:P749 "p749") } '
        "?org ?p ?s . ?s pq:P582 ?e ; ?ps ?val . }"
    )


def _parse_ended(raw: list[dict[str, Any]]) -> list[list[str]]:
    out: list[list[str]] = []
    for r in raw:
        q = extract_qid(str(r["org"]["value"]))
        if q:
            out.append([q, str(r["tag"]["value"]), str(r["val"]["value"])])
    return out


def fetch_all_split_tables(
    client: httpx.Client,
    sector_map: WikidataSectorMap,
    cache_dir: Path,
    *,
    refresh: bool = False,
    chunk_size: int = _DEFAULT_CHUNK_SIZE,
) -> dict[str, list[dict[str, Any]]]:
    """2 段階・UNION ゼロ分割取得。"""
    country_iso_map = _fetch_country_iso_map(client, cache_dir, refresh=refresh)
    print(f"[phase 0] loaded {len(country_iso_map)} country QID -> ISO2 mappings", flush=True)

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
        f"=== Phase 2: Fetching 4 zero-UNION streams for {len(all_qids)} unique QIDs "
        f"in {total_chunks} chunks (size={chunk_size}) ===",
        flush=True,
    )

    chunks_dir = cache_dir / f"v2_chunks_{chunk_size}"
    coord_by_q: dict[str, tuple[str, str]] = {}
    corp_by_q: dict[str, str] = {}
    dissolved_q: set[str] = set()
    labels: list[dict[str, Any]] = []
    raw_p17: list[tuple[str, str]] = []
    ended_p17: set[tuple[str, str]] = set()
    industries: list[dict[str, Any]] = []
    raw_p749: list[tuple[str, str]] = []
    ended_p749: set[tuple[str, str]] = set()
    websites: list[dict[str, Any]] = []
    replaced: list[dict[str, Any]] = []

    for cidx in range(total_chunks):
        bq = all_qids[cidx * chunk_size : (cidx + 1) * chunk_size]
        p_rows = _cached_json(
            chunks_dir / f"c{cidx:04d}_props.json",
            lambda qlist=bq: _query_adaptive(client, qlist, _q_props, _parse_props),
            refresh=refresh,
            pace=_CHUNK_PACE_SECONDS,
        )
        l_rows = _cached_json(
            chunks_dir / f"c{cidx:04d}_labels.json",
            lambda qlist=bq: _query_adaptive(client, qlist, _q_labels, _parse_labels),
            refresh=refresh,
            pace=_CHUNK_PACE_SECONDS,
        )
        c_rows = _cached_json(
            chunks_dir / f"c{cidx:04d}_coords.json",
            lambda qlist=bq: _query_adaptive(client, qlist, _q_coords, _parse_coords),
            refresh=refresh,
            pace=_CHUNK_PACE_SECONDS,
        )
        e_rows = _cached_json(
            chunks_dir / f"c{cidx:04d}_ended.json",
            lambda qlist=bq: _query_adaptive(client, qlist, _q_ended, _parse_ended),
            refresh=refresh,
            pace=_CHUNK_PACE_SECONDS,
        )

        for q, ptag, val in p_rows:
            if ptag == "p17":
                cq = extract_qid(val)
                if cq and cq in country_iso_map:
                    raw_p17.append((q, country_iso_map[cq]))
            elif ptag == "p452":
                industries.append({"qid": q, "industry_qid": val})
            elif ptag == "p749":
                raw_p749.append((q, val))
            elif ptag == "p856":
                websites.append({"qid": q, "url": val})
            elif ptag == "p1366":
                replaced.append({"qid": q, "replaced_by_qid": val})
            elif ptag == "p3225":
                if q not in corp_by_q and val:
                    corp_by_q[q] = val
            elif ptag == "p576":
                dissolved_q.add(q)

        for q, kind, lang, val in l_rows:
            labels.append({"qid": q, "value": val, "lang": lang, "kind": kind})

        for q, lat, lon in c_rows:
            if q not in coord_by_q:
                coord_by_q[q] = (lat, lon)

        for q, tag, val in e_rows:
            if tag == "p17":
                cq = extract_qid(val)
                if cq and cq in country_iso_map:
                    ended_p17.add((q, country_iso_map[cq]))
            elif tag == "p749":
                pq = extract_qid(val)
                if pq:
                    ended_p749.add((q, pq))

        if (cidx + 1) % 5 == 0 or cidx + 1 == total_chunks:
            print(
                f"  [chunk {cidx + 1:3d}/{total_chunks}] labels={len(labels)} "
                f"p17={len(raw_p17)} p452={len(industries)} p856={len(websites)} "
                f"coords={len(coord_by_q)}",
                flush=True,
            )

    countries = [{"qid": q, "iso": iso, "ended": (q, iso) in ended_p17} for q, iso in raw_p17]
    parents = [
        {
            "qid": q,
            "parent_qid": pval,
            "ended": (q, extract_qid(pval) or "") in ended_p749,
        }
        for q, pval in raw_p749
    ]
    # P1366 は廃止済み (P576) のエンティティのみ保持
    replaced_dissolved = [r for r in replaced if r["qid"] in dissolved_q]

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
        "replaced": replaced_dissolved,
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
        prune_low_signal=True,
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
