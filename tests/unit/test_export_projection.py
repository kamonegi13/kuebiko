"""公開面許可リスト投影 (src/export/projection.py) の単体テスト (M6)。"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from src.export.projection import (
    AllowTree,
    UnknownFamilyError,
    family_of,
    filter_intentional_drops,
    load_allowlist,
    load_drops,
    project,
)


def test_unknown_key_is_dropped_and_counted() -> None:
    tree: AllowTree = {"id": True, "items": {"name": True}}
    payload = {
        "id": "x1",
        "secret_flag": "leak",
        "items": [
            {"name": "a", "extra": 1},
            {"name": "b", "extra": 2, "other": 3},
        ],
    }

    res = project(payload, tree, family="/api/v1/demo")

    assert res.payload == {"id": "x1", "items": [{"name": "a"}, {"name": "b"}]}
    assert res.dropped == {
        "/api/v1/demo:secret_flag": 1,
        "/api/v1/demo:items.extra": 2,
        "/api/v1/demo:items.other": 1,
    }


def test_wildcard_and_subtree_keys() -> None:
    tree: AllowTree = {
        "by_key": {"*": {"count": True}},
        "raw_blob": "**",
    }
    payload = {
        "by_key": {
            "JP": {"count": 3, "internal": "drop"},
            "US": {"count": 5},
        },
        "raw_blob": {"nested": [{"any_key": "kept"}]},
    }

    res = project(payload, tree, family="/api/v1/demo")

    assert res.payload == {
        "by_key": {"JP": {"count": 3}, "US": {"count": 5}},
        "raw_blob": {"nested": [{"any_key": "kept"}]},
    }
    assert res.dropped == {"/api/v1/demo:by_key.*.internal": 1}


def test_projection_does_not_mutate_input() -> None:
    tree: AllowTree = {"keep": True, "nested": {"ok": True}}
    payload: dict[str, Any] = {
        "keep": 1,
        "drop": 2,
        "nested": [{"ok": True, "bad": "x"}],
    }
    snapshot = copy.deepcopy(payload)

    res = project(payload, tree, family="meta.json")

    assert payload == snapshot
    assert res.payload == {"keep": 1, "nested": [{"ok": True}]}


def test_family_of_unknown_endpoint_raises() -> None:
    assert (
        family_of("/api/v1/intel-graph/daily-briefs/42") == "/api/v1/intel-graph/daily-briefs/{id}"
    )
    assert (
        family_of("/api/v1/intel-graph/daily-briefs?limit=60&meta_only=1")
        == "/api/v1/intel-graph/daily-briefs"
    )
    assert family_of("/api/v1/pir/pir_jp/kpi") == "/api/v1/pir/{id}/kpi"
    assert family_of("/api/v1/pir/pir_jp") == "/api/v1/pir/{id}"
    assert family_of("/api/v1/pir/options") == "/api/v1/pir/options"
    assert family_of("/api/v1/pir") == "/api/v1/pir"
    assert family_of("shard:article-detail") == "shard:article-detail"

    with pytest.raises(UnknownFamilyError):
        family_of("/api/v1/notes")


def test_scalar_leaf_rejects_nested_dict() -> None:
    tree = {"leaf": True, "empty_ok": True}
    payload = {"leaf": {"nested_a": 1, "nested_b": 2}, "empty_ok": {}}

    res = project(payload, tree, family="/api/v1/demo")

    assert res.payload == {"leaf": {}, "empty_ok": {}}
    assert res.dropped == {
        "/api/v1/demo:leaf.nested_a": 1,
        "/api/v1/demo:leaf.nested_b": 1,
    }


def test_filter_intentional_drops_handles_colon_families() -> None:
    dropped = {
        "shard:article-detail:items.item.article.routing_rule_id": 10,
        "shard:article-detail:items.item.article.new_unknown": 2,
        "/api/v1/pir:pending_draft_count": 1,
        "/api/v1/pir:surprise": 1,
    }
    drops = load_drops("mirror")
    unexpected = filter_intentional_drops(dropped, drops)
    assert unexpected == {
        "shard:article-detail:items.item.article.new_unknown": 2,
        "/api/v1/pir:surprise": 1,
    }


def test_mirror_allowlist_covers_every_screen_and_reference_endpoint() -> None:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import export_mirror as em

    allow = load_allowlist("mirror")
    for ep in (*em.SCREEN_ENDPOINTS, *em.REFERENCE_ENDPOINTS):
        fam = family_of(ep)
        assert fam in allow, f"{ep} -> {fam} missing in mirror_allow.json"
