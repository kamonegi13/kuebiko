"""公開面書き出しの許可リスト投影 (M6)。

公開面へ出る項目を「許可木に書いたものだけ」に制限する。
未知のキーは落とし、件数を ``Projected.dropped`` に残す。
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

AllowNode = bool | str | Mapping[str, Any]
AllowTree = Mapping[str, AllowNode]

_EXPORT_DIR = Path(__file__).resolve().parent


class UnknownFamilyError(ValueError):
    """書き出し元 endpoint / ファイル名が families.json のどれにも一致しない。"""


@dataclass(frozen=True)
class Projected:
    """投影の結果。元の入力構造は変更しない。"""

    payload: Any
    dropped: Mapping[str, int]


def _join_path(prefix: str, key: str) -> str:
    return f"{prefix}.{key}" if prefix else key


def _project_value(
    value: Any,
    node: AllowNode,
    *,
    family: str,
    path: str,
    dropped: Counter[str],
) -> Any:
    if node == "**":
        return value
    if isinstance(value, list):
        return [
            _project_value(item, node, family=family, path=path, dropped=dropped) for item in value
        ]
    if isinstance(value, Mapping):
        if node is True:
            for k in value:
                dropped[f"{family}:{_join_path(path, str(k))}"] += 1
            return {}
        if isinstance(node, Mapping):
            out: dict[str, Any] = {}
            wildcard = node.get("*")
            for k, v in value.items():
                ks = str(k)
                if ks in node:
                    child_node = node[ks]
                    child_path = _join_path(path, ks)
                elif wildcard is not None:
                    child_node = wildcard
                    child_path = _join_path(path, "*")
                else:
                    dropped[f"{family}:{_join_path(path, ks)}"] += 1
                    continue
                out[ks] = _project_value(
                    v, child_node, family=family, path=child_path, dropped=dropped
                )
            return out
        # 許可木に未知の指定値 (false など) があった場合は安全側で落とす
        for k in value:
            dropped[f"{family}:{_join_path(path, str(k))}"] += 1
        return {}
    # スカラ / None はそのまま通す
    return value


def project(
    payload: Any,
    tree: AllowNode,
    *,
    family: str,
    prefix: str = "",
) -> Projected:
    """許可木 ``tree`` に従って ``payload`` を投影する (immutable)。"""
    dropped: Counter[str] = Counter()
    projected = _project_value(payload, tree, family=family, path=prefix, dropped=dropped)
    return Projected(payload=projected, dropped=dict(dropped))


@lru_cache(maxsize=4)
def load_allowlist(name: Literal["mirror", "public"]) -> Mapping[str, AllowTree]:
    """``src/export/<name>_allow.json`` を読み込む。"""
    path = _EXPORT_DIR / f"{name}_allow.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"allowlist root must be a JSON object: {path}")
    return raw


@lru_cache(maxsize=4)
def load_drops(name: Literal["mirror", "public"] = "mirror") -> Mapping[str, frozenset[str]]:
    """意図して落とすキーの表 (``src/export/<name>_drop.json``) を読み込む。"""
    path = _EXPORT_DIR / f"{name}_drop.json"
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"drop list root must be a JSON object: {path}")
    return {
        str(fam): frozenset(str(p) for p in paths)
        for fam, paths in raw.items()
        if isinstance(paths, list)
    }


def filter_intentional_drops(
    dropped: Mapping[str, int],
    drops: Mapping[str, Collection[str]],
) -> dict[str, int]:
    """意図して落としたキーを ``dropped`` から除いた新しい辞書を返す。"""
    unexpected: dict[str, int] = {}
    for key, count in dropped.items():
        if count <= 0:
            continue
        fam, sep, rel_path = key.rpartition(":")
        if sep and rel_path in drops.get(fam, ()):
            continue
        # family 自体にコロンを含む (shard:article-detail:items.item.x) 場合のため先頭マッチも見る
        matched = False
        for fam_name, paths in drops.items():
            prefix = f"{fam_name}:"
            if key.startswith(prefix) and key[len(prefix) :] in paths:
                matched = True
                break
        if matched:
            continue
        unexpected[key] = count
    return unexpected


@lru_cache(maxsize=1)
def _compiled_families() -> tuple[tuple[str, re.Pattern[str]], ...]:
    path = _EXPORT_DIR / "families.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"families.json root must be a JSON object: {path}")
    return tuple((str(fam), re.compile(str(pat))) for fam, pat in raw.items())


def family_of(endpoint: str) -> str:
    """``families.json`` を上から照合し、最初に一致した family 名を返す。"""
    for fam, pat in _compiled_families():
        if pat.search(endpoint):
            return fam
    raise UnknownFamilyError(f"unknown export family for endpoint: {endpoint}")
