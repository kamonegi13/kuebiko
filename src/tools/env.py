"""実行時環境変数 (旗) の読み書き唯一の入口 (M1)。

src/ 配下の他モジュールは ``os.environ`` / ``os.getenv`` を直接使わず本モジュールを通す。
未登録の旗名は実行時に ``UnregisteredFlagError`` を送出し、``config/runtime_flags.yaml``
との乖離を構造的に防ぐ (``env_registry.py`` は ``scripts/gen_compose_env.py`` の生成物)。
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from types import MappingProxyType

from src.tools.env_registry import FLAG_NAMES, NAME_PREFIXES


class UnregisteredFlagError(KeyError):
    """``config/runtime_flags.yaml`` に未登録の環境変数名が参照された。"""


def _validate_name(name: str) -> None:
    if name in FLAG_NAMES:
        return
    if any(name.startswith(prefix) for prefix in NAME_PREFIXES):
        return
    raise UnregisteredFlagError(f"unregistered env flag: {name!r}")


def flag(name: str, default: str = "") -> str:
    """登録済みの旗を読む。未設定または空白のみなら ``default``、それ以外は生値を返す。"""
    _validate_name(name)
    val = os.environ.get(name)
    if val is None or not val.strip():
        return default
    return val


def is_set(name: str) -> bool:
    """登録済みの環境変数が存在し、空白以外の値を持つとき ``True``。"""
    _validate_name(name)
    val = os.environ.get(name)
    return val is not None and bool(val.strip())


def secret(name: str) -> str:
    """動的な資格情報キー (webhook / endpoint key 等) を読む。名簿検査なし、未設定は ``""``。"""
    return os.environ.get(name, "")


def environ_view() -> Mapping[str, str]:
    """現在のプロセス環境変数の読み取り専用ビュー (子プロセス・監視用)。"""
    return MappingProxyType(os.environ)


def set_runtime(name: str, value: str) -> None:
    """登録済みの環境変数へ書く唯一の口 (``os.environ[name] = value``)。"""
    _validate_name(name)
    os.environ[name] = value
