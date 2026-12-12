"""枠で訳した結果の決定論の検証 (評価の道具・テストから使う)。

原文のチャンクの識別子 (形で決まるもの) と換算できる数量が、訳文に 1 文字も変わらず
(数量は換算後の文字列で) 在るかを確かめる。訳文にだけ現れる識別子の形 (崩れの疑い) と
残ったままの枠のトークンも違反として返す。本文は持たず、値は評価の読み手のために返す。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from src.cti.translate_quantity import find_quantity_spans
from src.cti.translate_slots import SLOT_TOKEN_RE, find_identifier_spans


@dataclass(frozen=True)
class Violation:
    kind: str  # identifier_missing / identifier_changed / quantity_missing / slot_token_left
    value: str


def _identifier_values(text: str) -> list[str]:
    return [s.original for s in find_identifier_spans(text)]


def _missing(src_values: list[str], ja_text: str) -> list[str]:
    """原文の値のうち、訳文に出現回数ぶん在らないもの。"""
    need = Counter(src_values)
    return [v for v, n in need.items() if ja_text.count(v) < n]


def verify_restored(
    src_chunk: str, ja_chunk: str, *, identifiers: bool = True, quantities: bool = True
) -> list[Violation]:
    """原文と復元後の訳を突き合わせて違反を返す (空なら問題なし)。"""
    out: list[Violation] = []
    if identifiers:
        src_ids = _identifier_values(src_chunk)
        out.extend(Violation("identifier_missing", v) for v in _missing(src_ids, ja_chunk))
        known = set(src_ids)
        for value in dict.fromkeys(_identifier_values(ja_chunk)):
            if value not in known and value not in src_chunk:
                out.append(Violation("identifier_changed", value))
    if quantities:
        flat = ja_chunk.replace(",", "")
        expected = [q.restored for q in find_quantity_spans(src_chunk)]
        for value in dict.fromkeys(expected):
            if value.replace(",", "") not in flat:
                out.append(Violation("quantity_missing", value))
    out.extend(Violation("slot_token_left", m.group(0)) for m in SLOT_TOKEN_RE.finditer(ja_chunk))
    return out
