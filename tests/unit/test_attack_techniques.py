"""ATT&CK の技術 → 名前・戦術・親技術の辞書 (2026-09-27)。

記事の TTP は ID だけで、名前も戦術 (kill chain) も親技術との関係も無かった。
MITRE の STIX データには戦術があるのに、同期はアクターの TTP の表示名にしか使っていなかった。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import structlog.testing

from src.cti.attack_techniques import (
    DEFAULT_CATALOG_PATH,
    TechniqueInfo,
    load_technique_catalog,
    merge_technique_catalogs,
    parse_technique_catalog,
    save_technique_catalog,
)
from src.cti.ttp_evidence import limit_techniques

_OBJECTS: list[dict[str, Any]] = [
    {
        "type": "attack-pattern",
        "id": "attack-pattern--1",
        "name": "Phishing",
        "external_references": [{"source_name": "mitre-attack", "external_id": "T1566"}],
        "kill_chain_phases": [{"kill_chain_name": "mitre-attack", "phase_name": "initial-access"}],
    },
    {
        "type": "attack-pattern",
        "id": "attack-pattern--2",
        "name": "Spearphishing Attachment",
        "x_mitre_is_subtechnique": True,
        "external_references": [{"source_name": "mitre-attack", "external_id": "T1566.001"}],
        "kill_chain_phases": [{"kill_chain_name": "mitre-attack", "phase_name": "initial-access"}],
    },
    {
        "type": "attack-pattern",
        "id": "attack-pattern--3",
        "name": "Old",
        "revoked": True,
        "external_references": [{"source_name": "mitre-attack", "external_id": "T9999"}],
    },
    {
        "type": "attack-pattern",
        "id": "attack-pattern--4",
        "name": "Old Phishing",
        "revoked": True,
        "external_references": [{"source_name": "mitre-attack", "external_id": "T1192"}],
    },
    {
        "type": "relationship",
        "relationship_type": "revoked-by",
        "source_ref": "attack-pattern--4",
        "target_ref": "attack-pattern--2",
    },
]


def test_parse_catalog() -> None:
    cat = parse_technique_catalog(_OBJECTS)
    assert cat["T1566"] == TechniqueInfo("T1566", "Phishing", ("initial-access",), None)
    assert cat["T1566.001"].parent == "T1566"
    assert "T9999" not in cat  # 置き換え先の無い取り消しは載せない
    old = cat["T1192"]  # 取り消された ID は置き換え先の名前・戦術で読める
    assert (old.name, old.replaced_by, old.tactics) == (
        "Spearphishing Attachment",
        "T1566.001",
        ("initial-access",),
    )


def test_save_and_load_roundtrip(tmp_path: Path) -> None:
    p = tmp_path / "attack_techniques.json"
    save_technique_catalog(parse_technique_catalog(_OBJECTS), p)
    load_technique_catalog.cache_clear()
    cat = load_technique_catalog(str(p))
    assert cat["T1566.001"].tactics == ("initial-access",)


def test_missing_catalog_is_empty(tmp_path: Path) -> None:
    load_technique_catalog.cache_clear()
    assert load_technique_catalog(str(tmp_path / "none.json")) == {}


# ---- ICS / Mobile マトリクス (2026-11-28) ----

_ICS_OBJECTS: list[dict[str, Any]] = [
    {
        "type": "attack-pattern",
        "id": "attack-pattern--ics1",
        "name": "Modify Parameter",
        "external_references": [{"source_name": "mitre-ics-attack", "external_id": "T0836"}],
        "kill_chain_phases": [
            {"kill_chain_name": "mitre-ics-attack", "phase_name": "impair-process-control"}
        ],
    }
]
_MOBILE_OBJECTS: list[dict[str, Any]] = [
    {
        "type": "attack-pattern",
        "id": "attack-pattern--mob1",
        "name": "Application Discovery",
        "external_references": [{"source_name": "mitre-mobile-attack", "external_id": "T1418"}],
        "kill_chain_phases": [
            {"kill_chain_name": "mitre-mobile-attack", "phase_name": "discovery"}
        ],
    }
]


def test_parse_catalog_reads_ics_and_mobile_ids() -> None:
    ics = parse_technique_catalog(_ICS_OBJECTS)
    mobile = parse_technique_catalog(_MOBILE_OBJECTS)
    assert ics["T0836"].tactics == ("impair-process-control",)
    assert mobile["T1418"].tactics == ("discovery",)


def test_merge_catalogs_is_pure_and_first_wins() -> None:
    a = parse_technique_catalog(_OBJECTS)
    b = parse_technique_catalog(_ICS_OBJECTS)
    clash = {"T1566": TechniqueInfo("T1566", "Other", (), None)}
    before = dict(a)
    merged = merge_technique_catalogs(a, b, clash)
    assert {"T1566", "T0836"} <= merged.keys()
    assert merged["T1566"].name == "Phishing"
    assert a == before and "T0836" not in a


def test_default_catalog_path_is_absolute_and_package_relative() -> None:
    assert DEFAULT_CATALOG_PATH.is_absolute()
    assert DEFAULT_CATALOG_PATH.parts[-3:] == ("data", "cti", "attack_techniques.json")
    assert (DEFAULT_CATALOG_PATH.parents[2] / "src" / "cti" / "attack_techniques.py").exists()


def test_missing_catalog_logs_error(tmp_path: Path) -> None:
    load_technique_catalog.cache_clear()
    with structlog.testing.capture_logs() as logs:
        assert load_technique_catalog(str(tmp_path / "none.json")) == {}
    assert any(
        r["event"] == "attack_technique_catalog_missing" and r["log_level"] == "error" for r in logs
    )


def test_limit_techniques_keeps_ics_and_mobile_ids_with_merged_catalog() -> None:
    cat = merge_technique_catalogs(
        parse_technique_catalog(_OBJECTS),
        parse_technique_catalog(_ICS_OBJECTS),
        parse_technique_catalog(_MOBILE_OBJECTS),
    )
    kept = limit_techniques(
        ["T1566", "T0836", "T1418", "T0999"], [], "", mode="on", catalog=cat.keys()
    )
    assert kept == ["T1566", "T0836", "T1418"]  # 実在しない T0999 だけ落ちる
