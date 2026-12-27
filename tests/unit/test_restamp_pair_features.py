"""scripts/restamp_pair_features.py の単体テスト (LM-09 A1-2)。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.restamp_pair_features import (
    KIND_COLUMN_INDICES,
    apply_kinds,
    extract_ids,
    main,
)
from src.eventnews.pair_features import FEATURE_NAMES


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8",
    )


def _base_vector(fill: float = 0.25) -> list[float]:
    # FEATURE_NAMES (23) + EXTRA_NAMES (8) = 31 列
    return [fill + i * 0.01 for i in range(len(FEATURE_NAMES) + 8)]


def test_replaces_only_kind_columns(tmp_path: Path) -> None:
    base = tmp_path / "features.jsonl"
    kinds = tmp_path / "kinds.jsonl"
    out = tmp_path / "out.jsonl"

    orig_x = _base_vector()
    _write_jsonl(
        base,
        [{"key": "a1|a2", "label": "same", "ia": "e1", "ib": "e2", "x": orig_x}],
    )
    _write_jsonl(
        kinds,
        [
            {"article_id": "a1", "kind": "advisory", "model": "kuebiko-sft:s27det28c"},
            {"article_id": "a2", "kind": "breach", "model": "kuebiko-sft:s27det28c"},
        ],
    )

    count = apply_kinds(base, kinds, kinds_model="kuebiko-sft:s27det28c", out=out)

    assert count == 1
    got = json.loads(out.read_text(encoding="utf-8").strip())
    assert got["key"] == "a1|a2"
    new_x = got["x"]
    assert len(new_x) == len(orig_x)
    # 種別対 4 列 (advisory vs breach -> same=0, adv_vs_inc=1, roundup=0, stats=0) だけ置換
    assert [new_x[i] for i in KIND_COLUMN_INDICES] == [0.0, 1.0, 0.0, 0.0]
    for i in range(len(orig_x)):
        if i not in KIND_COLUMN_INDICES:
            assert new_x[i] == orig_x[i]


def test_fails_on_missing_kind(tmp_path: Path) -> None:
    base = tmp_path / "features.jsonl"
    kinds = tmp_path / "kinds.jsonl"
    out = tmp_path / "out.jsonl"

    _write_jsonl(
        base,
        [{"key": "a1|a2", "label": "same", "ia": "e1", "ib": "e2", "x": _base_vector()}],
    )
    _write_jsonl(
        kinds,
        [{"article_id": "a1", "kind": "breach", "model": "kuebiko-sft:s27det28c"}],
    )

    with pytest.raises(ValueError, match="1 件"):
        apply_kinds(base, kinds, kinds_model="kuebiko-sft:s27det28c", out=out)
    assert not out.exists()


def test_fails_on_model_mismatch(tmp_path: Path) -> None:
    base = tmp_path / "features.jsonl"
    kinds = tmp_path / "kinds.jsonl"
    out = tmp_path / "out.jsonl"

    _write_jsonl(
        base,
        [{"key": "a1|a2", "label": "same", "ia": "e1", "ib": "e2", "x": _base_vector()}],
    )
    _write_jsonl(
        kinds,
        [
            {"article_id": "a1", "kind": "breach", "model": "kuebiko-sft:s26r"},
            {"article_id": "a2", "kind": "breach", "model": "kuebiko-sft:s27det28c"},
        ],
    )

    assert (
        main(
            [
                "apply",
                "--base",
                str(base),
                "--kinds",
                str(kinds),
                "--kinds-model",
                "kuebiko-sft:s27det28c",
                "--out",
                str(out),
            ]
        )
        == 1
    )
    assert not out.exists()


def test_extract_ids_unique_sorted(tmp_path: Path) -> None:
    base = tmp_path / "features.jsonl"
    out = tmp_path / "ids.json"
    _write_jsonl(
        base,
        [
            {"key": "b|a", "x": []},
            {"key": "a|c", "x": []},
        ],
    )
    assert extract_ids(base, out) == ["a", "b", "c"]
    assert json.loads(out.read_text(encoding="utf-8")) == ["a", "b", "c"]
