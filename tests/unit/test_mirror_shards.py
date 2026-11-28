"""アドバンスドの詳細の束 (shards、2026-11-28)。

詳細は 1 件 1 ファイルから id のハッシュで決めた束へ移した (Pages の 20,000 ファイル上限)。
束の番号は画面側 frontend/src/api/mirrorShards.ts と **同じ規則** でなければ引けないので、
両側で同じ値 (下の _VECTORS) を固定する。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import export_mirror  # noqa: E402
from export_mirror import (  # noqa: E402
    SHARD_COUNTS,
    _final_gate,
    _gate,
    _write_shards,
    build_shards,
    shard_index,
    shard_relpath,
)

# frontend/src/api/mirrorShards.test.ts の PY_VECTORS と同じ値
_VECTORS = [
    ("https://example.com/a?token=x", 64, 32),
    ("ev-123", 15, 79),
    ("記事", 99, 131),
]


@pytest.fixture(autouse=True)
def _no_ops_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(export_mirror, "_ops_hosts", lambda: ())


@pytest.mark.parametrize(("item_id", "i128", "i160"), _VECTORS)
def test_shard_index_is_stable_and_matches_frontend(item_id: str, i128: int, i160: int) -> None:
    assert shard_index(item_id, 128) == i128
    assert shard_index(item_id, 160) == i160


def test_shard_counts_are_the_declared_kinds() -> None:
    assert set(SHARD_COUNTS) == {"articles", "eventnews"}
    assert all(n > 0 for n in SHARD_COUNTS.values())


def test_shard_relpath_is_zero_padded() -> None:
    assert shard_relpath("eventnews", 7) == "shards/eventnews/007.json"


def test_build_shards_keeps_every_item_exactly_once() -> None:
    # Arrange
    items = {f"id-{i}": {"n": i} for i in range(1000)}

    # Act
    bundles = build_shards("articles", items, 16)

    # Assert: 全ての束がある (空でも)・どの id も 1 回だけ・正しい束にいる
    assert [b["shard"] for b in bundles] == list(range(16))
    seen: list[str] = []
    for b in bundles:
        for entry in b["items"]:
            assert shard_index(entry["id"], 16) == b["shard"]
            assert entry["item"] == items[entry["id"]]
            seen.append(entry["id"])
    assert sorted(seen) == sorted(items)


def test_build_shards_is_deterministic_regardless_of_insertion_order() -> None:
    a = {f"id-{i}": i for i in range(50)}
    b = dict(reversed(list(a.items())))
    assert build_shards("eventnews", a, 8) == build_shards("eventnews", b, 8)


def test_build_shards_writes_empty_shards() -> None:
    bundles = build_shards("eventnews", {}, 4)
    assert [b["items"] for b in bundles] == [[], [], [], []]


def test_gate_per_item_strips_body_discord_links_before_bundling(tmp_path: Path) -> None:
    # Arrange: 本文・Discord のリンク・入れ子の構成記事の本文
    detail: dict[str, Any] = {
        "id": "ev-1",
        "headline": "見出し https://discord.com/channels/1/2/3",
        "body": "本文",
        "members": [{"article_id": "a", "body_ja": "和訳", "title": "T"}],
        "discord_url": "https://discord.com/channels/1/2/3",
    }

    # Act
    gated = {"ev-1": _gate(detail, "eventnews/ev-1")}
    _write_shards(tmp_path, "eventnews", gated, 4)

    # Assert
    raw = (tmp_path / shard_relpath("eventnews", shard_index("ev-1", 4))).read_text()
    assert "discord.com/channels" not in raw
    bundle = json.loads(raw)
    item = bundle["items"][0]["item"]
    assert "body" not in item
    assert "discord_url" not in item
    assert "body_ja" not in item["members"][0]
    assert item["members"][0]["title"] == "T"
    _final_gate(tmp_path)  # 束も最終関門を通る


def test_gate_rejects_credentials_per_item() -> None:
    with pytest.raises(SystemExit):
        _gate({"api_key": "sk-ant-abcdefghijklmnopqrstuv"}, "articles/x")


def test_url_ids_ending_in_credential_words_do_not_trip_the_key_gate(tmp_path: Path) -> None:
    # id を dict の項目名にすると「末尾が token」の項目名の関門に当たって止まる
    item_id = "https://example.com/reset-token"
    _write_shards(tmp_path, "articles", {item_id: {"title": "long enough value"}}, 2)
    _final_gate(tmp_path)


def test_write_shards_refuses_ungated_forbidden_keys(tmp_path: Path) -> None:
    # 関門を通さず混ぜた経路でも束ねた後の見直しで止まる
    with pytest.raises(SystemExit):
        _write_shards(tmp_path, "articles", {"a": {"body": "本文"}}, 2)


def test_final_gate_catches_forbidden_key_inside_shard(tmp_path: Path) -> None:
    path = tmp_path / shard_relpath("articles", 0)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"items": [{"id": "a", "item": {"body": "本文"}}]}))
    with pytest.raises(SystemExit):
        _final_gate(tmp_path)
