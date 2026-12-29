"""国税庁 法人番号公表データ 取込 (Cold SQLite 集計索引 + 国の機関/自治体 PG 昇格、KB-1-04)。

設計契約 (03 §2):
- ``--fetch``: 国税庁公式ページ (CAPTCHA・ログイン不要) の CSRF トークン + `#csv-unicode` 最新
  ``fileNo`` を用いて全国版 Unicode CSV ZIP を自動取得する。
- Cold SQLite (`data/kb/nta_houjin.sqlite`): 閉鎖済・外国会社 (`kind='401'`) を除いた生存国内法人を
  ``nta_norm_index (WITHOUT ROWID)`` へ集計格納し、一時ファイルから ``os.replace()`` で原子置換。
- PG 昇格 (`source='nta_gov'`, priority=35): ``kind IN ('101', '201')`` (国の機関・地方公共団体)
  のみを PG ``kb_entities`` / ``kb_aliases`` へ投入し、既存 ``cluster_id`` を保持する (C-A)。
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import sqlite3
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from src.kb.normalize import NORM_VERSION, org_match_key

NTA_ZENKEN_URL = "https://www.houjin-bangou.nta.go.jp/download/zenken/"
NTA_ZENKEN_POST_URL = "https://www.houjin-bangou.nta.go.jp/download/zenken/index.html"
NTA_LICENSE = "公共データ利用規約（第1.0版・CC-BY 4.0 互換）"
NTA_GOV_PRIORITY = 35

# 国税庁 CSV 列位置 (公式仕様 0-indexed)
_COL_CORP_NUM = 1
_COL_NAME = 6
_COL_KIND = 8
_COL_PREF_CODE = 13
_COL_CLOSE_DATE = 18
_COL_EN_NAME = 24

_GOV_KINDS: frozenset[str] = frozenset({"101", "201"})
_FOREIGN_KIND = "401"


@dataclass(frozen=True)
class NtaGovRow:
    corp_number: str
    name: str
    en_name: str | None
    kind: str
    pref_code: str


@dataclass(frozen=True)
class NtaBuildResult:
    norm_keys: int
    total_active_corps: int
    gov_rows: tuple[NtaGovRow, ...]
    sqlite_path: Path
    version_tag: str


def fetch_nta_unicode_zip(dest_dir: Path, *, timeout: float = 300.0) -> Path:
    """国税庁全国版 Unicode CSV ZIP を公式フォーム POST で自動取得する (CAPTCHA 不要)。"""
    dest_dir.mkdir(parents=True, exist_ok=True)
    with httpx.Client(follow_redirects=True, timeout=timeout) as client:
        page = client.get(NTA_ZENKEN_URL)
        page.raise_for_status()
        html = page.text
        m_tok = re.search(r'CNSFWTokenProcessor\.request\.token"\s+value="([^"]+)"', html)
        idx = html.find('id="csv-unicode"')
        if not m_tok or idx < 0:
            raise RuntimeError("NTA zenken page token or #csv-unicode section not found")
        m_no = re.search(r"doDownload\((\d+)\)", html[idx : idx + 3000])
        if not m_no:
            raise RuntimeError("NTA zenken #csv-unicode fileNo not found")
        payload = {
            "jp.go.nta.houjin_bangou.framework.web.common.CNSFWTokenProcessor.request.token": (
                m_tok.group(1)
            ),
            "event": "download",
            "selDlFileNo": m_no.group(1),
        }
        with client.stream("POST", NTA_ZENKEN_POST_URL, data=payload) as resp:
            resp.raise_for_status()
            cd = resp.headers.get("content-disposition", "")
            m_fn = re.search(r"filename\*=utf-8''([^;\s]+)|filename=\"?([^\";\s]+)", cd, re.I)
            fname = (
                m_fn.group(1) or m_fn.group(2)
                if m_fn
                else f"00_zenkoku_all_{datetime.now(UTC).strftime('%Y%m%d')}.zip"
            )
            # 先頭 'jp' 等が付く変種 (filename*=utf-8'jp'00_...) への対応
            m_jp = re.search(r"(00_zenkoku_all_\d{8}\.zip)", cd)
            if m_jp:
                fname = m_jp.group(1)
            out_path = dest_dir / Path(fname).name
            tmp_path = out_path.with_suffix(".zip.part")
            with tmp_path.open("wb") as fh:
                for chunk in resp.iter_bytes(chunk_size=1 << 20):
                    fh.write(chunk)
            os.replace(tmp_path, out_path)
            return out_path


def iter_nta_csv_rows_from_zip(zip_path: Path) -> Iterable[list[str]]:
    """全国版または都道府県 ZIP 内の CSV 行をストリーミング返却する。"""
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in sorted(zf.namelist()):
            if not member.lower().endswith(".csv"):
                continue
            with zf.open(member, "r") as raw_stream:
                text_stream = io.TextIOWrapper(raw_stream, encoding="utf-8-sig", errors="replace")
                yield from csv.reader(text_stream)


def iter_nta_csv_rows_from_dir(dir_path: Path) -> Iterable[list[str]]:
    """ディレクトリ配下の CSV / ZIP ファイルから行をストリーミング返却する。"""
    for p in sorted(dir_path.iterdir()):
        if p.suffix.lower() == ".zip":
            yield from iter_nta_csv_rows_from_zip(p)
        elif p.suffix.lower() == ".csv":
            with p.open("r", encoding="utf-8-sig", errors="replace") as fh:
                yield from csv.reader(fh)


def build_nta_sqlite(
    rows: Iterable[list[str]],
    out_sqlite: Path,
    *,
    version_tag: str,
    now_iso: str | None = None,
) -> NtaBuildResult:
    """NTA CSV 行列を集計し、Cold SQLite を原子生成＋国の機関/自治体行を返す。"""
    ts = now_iso or datetime.now(UTC).isoformat()
    # メモリ効率のため: norm_key -> [count, unique_corp_or_none, set_of_prefs, has_gov]
    agg: dict[str, list[Any]] = {}
    gov_rows: list[NtaGovRow] = []
    total_active = 0

    for row in rows:
        if len(row) <= _COL_CLOSE_DATE:
            continue
        close_date = row[_COL_CLOSE_DATE].strip()
        kind = row[_COL_KIND].strip()
        if close_date or kind == _FOREIGN_KIND:
            continue
        corp_num = row[_COL_CORP_NUM].strip()
        name = row[_COL_NAME].strip()
        if not corp_num or not name:
            continue
        pref = row[_COL_PREF_CODE].strip().zfill(2) if row[_COL_PREF_CODE].strip() else ""
        en_name = (
            row[_COL_EN_NAME].strip()
            if len(row) > _COL_EN_NAME and row[_COL_EN_NAME].strip()
            else None
        )
        total_active += 1
        is_gov = kind in _GOV_KINDS
        if is_gov:
            gov_rows.append(
                NtaGovRow(
                    corp_number=corp_num,
                    name=name,
                    en_name=en_name,
                    kind=kind,
                    pref_code=pref,
                )
            )
        nkey = org_match_key(name)
        if not nkey:
            continue
        entry = agg.get(nkey)
        if entry is None:
            agg[nkey] = [1, corp_num, {pref} if pref else set(), 1 if is_gov else 0]
        else:
            entry[0] += 1
            entry[1] = None  # 複数法人存在 → unique_corp_number は NULL
            if pref:
                entry[2].add(pref)
            if is_gov:
                entry[3] = 1

    out_sqlite.parent.mkdir(parents=True, exist_ok=True)
    tmp_sqlite = out_sqlite.with_suffix(".sqlite.tmp")
    if tmp_sqlite.exists():
        tmp_sqlite.unlink()
    con = sqlite3.connect(str(tmp_sqlite))
    try:
        con.execute("PRAGMA journal_mode=OFF")
        con.execute("PRAGMA synchronous=OFF")
        con.execute(
            "CREATE TABLE nta_norm_index ("
            "norm_key TEXT PRIMARY KEY, "
            "corp_count INTEGER NOT NULL, "
            "unique_corp_number TEXT, "
            "pref_codes TEXT NOT NULL, "
            "has_gov_or_muni INTEGER NOT NULL DEFAULT 0"
            ") WITHOUT ROWID"
        )
        con.execute("CREATE TABLE nta_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        batch: list[tuple[str, int, str | None, str, int]] = []
        for nkey in sorted(agg):
            cnt, uniq, prefs, has_gov = agg[nkey]
            batch.append((nkey, cnt, uniq, ",".join(sorted(prefs)), has_gov))
            if len(batch) >= 50_000:
                con.executemany(
                    "INSERT INTO nta_norm_index VALUES (?, ?, ?, ?, ?)",
                    batch,
                )
                batch.clear()
        if batch:
            con.executemany("INSERT INTO nta_norm_index VALUES (?, ?, ?, ?, ?)", batch)
        con.executemany(
            "INSERT INTO nta_meta VALUES (?, ?)",
            [
                ("version_tag", version_tag),
                ("norm_version", NORM_VERSION),
                ("row_count", str(len(agg))),
                ("total_active_corps", str(total_active)),
                ("ingested_at", ts),
                ("license", NTA_LICENSE),
            ],
        )
        con.commit()
    finally:
        con.close()
    os.replace(tmp_sqlite, out_sqlite)

    return NtaBuildResult(
        norm_keys=len(agg),
        total_active_corps=total_active,
        gov_rows=tuple(gov_rows),
        sqlite_path=out_sqlite,
        version_tag=version_tag,
    )


def apply_nta_gov_rows(
    con: Any,
    gov_rows: Iterable[NtaGovRow],
    *,
    version_tag: str,
    now_iso: str | None = None,
) -> dict[str, int]:
    """国の機関 ('101')・地方公共団体 ('201') を PG/SQLite ``kb_*`` へ投入 (cluster_id 保持)。"""
    ts = now_iso or datetime.now(UTC).isoformat()
    existing_clusters: dict[str, str] = {}
    for row in con.execute(
        "SELECT entity_id, cluster_id FROM kb_entities WHERE source = 'nta_gov'"
    ).fetchall():
        eid = str(row[0] if not hasattr(row, "keys") else row["entity_id"])
        cid = str(row[1] if not hasattr(row, "keys") else row["cluster_id"])
        existing_clusters[eid] = cid

    con.execute(
        "DELETE FROM kb_aliases WHERE entity_id IN "
        "(SELECT entity_id FROM kb_entities WHERE source = 'nta_gov')"
    )
    con.execute("DELETE FROM kb_entities WHERE source = 'nta_gov'")

    ent_params: list[tuple[Any, ...]] = []
    alias_params: list[tuple[str, str, str, str, str, int]] = []
    seen_eids: set[str] = set()
    kind_counts: dict[str, int] = {"101": 0, "201": 0}

    for g in gov_rows:
        eid = f"nta_gov:{g.corp_number}"
        if eid in seen_eids:
            continue
        seen_eids.add(eid)
        kind_counts[g.kind] = kind_counts.get(g.kind, 0) + 1
        ent_params.append(
            (
                eid,
                existing_clusters.get(eid, eid),
                "government",
                g.name,
                g.name,
                g.en_name,
                "JP",
                "government",
                g.corp_number,
                None,
                None,
                0,
                "nta_gov",
                NTA_GOV_PRIORITY,
                g.corp_number,
                ts,
            )
        )
        seen_a: set[tuple[str, str]] = set()
        for raw_val, akind, lang in (
            (g.name, "label_ja", "ja"),
            *([(g.en_name, "label_en", "en")] if g.en_name else []),
        ):
            nkey = org_match_key(raw_val)
            if nkey and (nkey, raw_val) not in seen_a:
                seen_a.add((nkey, raw_val))
                alias_params.append((nkey, eid, raw_val, akind, lang, NTA_GOV_PRIORITY))

    con.executemany(
        "INSERT INTO kb_entities "
        "(entity_id, cluster_id, entity_kind, canonical_name, canonical_name_ja, "
        "canonical_name_en, country_iso, sector_canonical, nta_corp_number, "
        "hq_lat, hq_lon, cve_count, source, source_priority, external_ref, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ent_params,
    )
    con.executemany(
        "INSERT INTO kb_aliases "
        "(norm_key, entity_id, alias_raw, alias_kind, lang, source_priority) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        alias_params,
    )
    con.execute(
        "INSERT INTO kb_meta "
        "(source, version_tag, norm_version, row_count, group_counts_json, "
        "ingested_at, license, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (source) DO UPDATE SET "
        "version_tag=excluded.version_tag, norm_version=excluded.norm_version, "
        "row_count=excluded.row_count, group_counts_json=excluded.group_counts_json, "
        "ingested_at=excluded.ingested_at, license=excluded.license, notes=excluded.notes",
        (
            "nta_gov",
            version_tag,
            NORM_VERSION,
            len(ent_params),
            json.dumps(kind_counts, sort_keys=True),
            ts,
            NTA_LICENSE,
            "NTA kind 101 (national) + 201 (municipality)",
        ),
    )
    con.commit()
    return {"nta_gov_entities": len(ent_params), "nta_gov_aliases": len(alias_params)}
