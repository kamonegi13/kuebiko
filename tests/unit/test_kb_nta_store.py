"""Cold NTA SQLite 取込・nta_gov 昇格・NTAStore の単体テスト (KB-1-04)。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from src.kb.nta_ingest import apply_nta_gov_rows, build_nta_sqlite
from src.kb.nta_store import NTAStore
from src.storage.kb_schema import ensure_kb_schema


def _row(
    corp_num: str,
    name: str,
    kind: str = "301",
    pref: str = "13",
    close_date: str = "",
    en_name: str = "",
) -> list[str]:
    cols = [""] * 26
    cols[1] = corp_num
    cols[6] = name
    cols[8] = kind
    cols[13] = pref
    cols[18] = close_date
    cols[24] = en_name
    return cols


def test_build_nta_sqlite_lookup_gov_and_filters(tmp_path: Path) -> None:
    """閉鎖済・外国会社(401)除外、重複法人集約、101/201 PG昇格と cluster_id 保持を検証。"""
    rows = [
        _row("1000012010001", "防衛省", kind="101", pref="13", en_name="Ministry of Defense"),
        _row("2000020271004", "大阪市", kind="201", pref="27", en_name="Osaka City"),
        _row("3010001000001", "サンプル商事株式会社", kind="301", pref="13"),
        _row("3010001000002", "株式会社サンプル商事", kind="301", pref="27"),
        _row("3010001000003", "架空精機株式会社", kind="301", pref="23"),
        # 閉鎖済と外国会社 401 は除外
        _row("3010001000004", "閉鎖会社株式会社", kind="301", pref="13", close_date="2020-01-01"),
        _row("3010001000005", "外国法人X", kind="401", pref="13"),
    ]
    sqlite_path = tmp_path / "nta_houjin.sqlite"
    res = build_nta_sqlite(rows, sqlite_path, version_tag="20261228")
    assert res.total_active_corps == 5
    assert len(res.gov_rows) == 2

    store = NTAStore(sqlite_path, ttl_seconds=0.0)
    assert store.available is True
    assert store.version_tag == "20261228"

    hit_multi = store.lookup("サンプル商事")
    assert hit_multi is not None
    assert hit_multi.corp_count == 2
    assert hit_multi.unique_corp_number is None
    assert hit_multi.pref_codes == frozenset({"13", "27"})

    hit_single = store.lookup("架空精機株式会社")
    assert hit_single is not None
    assert hit_single.corp_count == 1
    assert hit_single.unique_corp_number == "3010001000003"
    assert hit_single.pref_codes == frozenset({"23"})

    assert store.lookup("閉鎖会社株式会社") is None
    assert store.lookup("外国法人X") is None
    store.close()

    # PG/SQLite nta_gov 投入と cluster_id 保持 (C-A)
    con = sqlite3.connect(":memory:")
    ensure_kb_schema(con, dialect="sqlite")
    stats = apply_nta_gov_rows(con, res.gov_rows, version_tag="20261228")
    assert stats["nta_gov_entities"] == 2
    con.execute(
        "UPDATE kb_entities SET cluster_id = 'wd:Q1320989' "
        "WHERE entity_id = 'nta_gov:1000012010001'"
    )
    con.commit()
    apply_nta_gov_rows(con, res.gov_rows, version_tag="20261229")
    cid = con.execute(
        "SELECT cluster_id FROM kb_entities WHERE entity_id = 'nta_gov:1000012010001'"
    ).fetchone()
    assert cid == ("wd:Q1320989",)


def test_nta_store_failopen_norm_mismatch_and_atomic_reload(tmp_path: Path) -> None:
    """H10 / M-b / NFR-05: 不在時フェイルオープン、版不一致拒否、os.replace 追従を検証。"""
    missing = tmp_path / "missing.sqlite"
    store = NTAStore(missing, ttl_seconds=0.0)
    assert store.available is False
    assert store.lookup("架空精機") is None

    # 初版ビルド → 読める
    build_nta_sqlite(
        [_row("3010001000003", "架空精機株式会社", kind="301", pref="23")],
        missing,
        version_tag="20261228",
    )
    assert store.available is True
    assert store.lookup("架空精機") is not None
    assert store.lookup("新設電子") is None

    # os.replace で新ファイルに原子置換 → inode 変化を検知して新データを返す (M-b)
    build_nta_sqlite(
        [_row("3010001000009", "新設電子株式会社", kind="301", pref="13")],
        missing,
        version_tag="20261229",
    )
    assert store.version_tag == "20261229"
    assert store.lookup("新設電子") is not None
    assert store.lookup("架空精機") is None

    # norm_version 不一致 → 安全無効化 (H10)
    bad = tmp_path / "bad.sqlite"
    build_nta_sqlite([_row("3010001000009", "新設電子株式会社")], bad, version_tag="20261229")
    con = sqlite3.connect(str(bad))
    con.execute("UPDATE nta_meta SET value = 'org_match_key:v0' WHERE key = 'norm_version'")
    con.commit()
    con.close()
    bad_store = NTAStore(bad, ttl_seconds=0.0)
    assert bad_store.available is False
    assert bad_store.lookup("新設電子") is None
    store.close()
    bad_store.close()
