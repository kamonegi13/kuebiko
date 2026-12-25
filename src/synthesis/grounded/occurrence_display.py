"""発生の確度を帰属 (ACH の見立て) の確度と分けて表示する (出力監査 11-28 P2)。

発生の印 (``confidence_basis`` に書かれた「発生: 確認済 (…)」) がある判定は

- 事案の行: 「(新規・発生: 被害組織の公表・帰属: 低確度)」
- 確度の定型文: 「発生は被害組織の公表で確認されている。」+ 帰属の見立ての文。見立てが
  「未実証・虚偽」「報道アーティファクト」(発生そのものを疑う仮説) なら見立ての文は出さない

印の無い判定は従来どおり (帰属の確度のみ)。
"""

from __future__ import annotations

import re

from src.synthesis.grounded.estimate import OCCURRENCE_MARK

#: 発生そのものを疑う見立て。発生が確認済みの判定では表示しない
OCCURRENCE_DOUBTING_HYPOTHESES: frozenset[str] = frozenset(
    {"unverified_or_false", "reporting_artifact"}
)
_CONF_JA = {"high": "高確度", "moderate": "中確度", "low": "低確度"}
_MARK_RE = re.compile(re.escape(OCCURRENCE_MARK) + r"\s*\(([^)]*)\)")

#: 帰属の見立ての文 (発生が確認済みのとき。二重否定の旧定型文を使わない)
ATTRIBUTION_SENTENCE = {
    "high": "帰属・動機の見立ては{label}で、その可能性が高い。",
    "moderate": "帰属・動機の見立ては{label}で、その可能性がある。",
    "low": "帰属・動機の見立ては{label}だが、確証はない。",
}


def occurrence_label(confidence_basis: str) -> str:
    """「発生: 確認済 (被害組織の公表)」の括弧の中身 (印が無ければ空)。"""
    m = _MARK_RE.search(confidence_basis or "")
    if m:
        return m.group(1).strip() or "確認済"
    return "確認済" if OCCURRENCE_MARK in (confidence_basis or "") else ""


def case_confidence_text(confidence: str, occurrence: str) -> str:
    """事案の行の確度の部分。発生の印があるときは発生と帰属を分けて出す。"""
    conf = _CONF_JA.get(confidence, confidence)
    if not occurrence:
        return conf
    return f"発生: {occurrence}・帰属: {conf}"


def split_certainty_sentence(confidence: str, hypothesis_id: str, label: str, occ: str) -> str:
    """発生が確認済みの判定の確度の文 (発生の文 + 必要なら帰属の見立ての文)。"""
    head = f"発生は{occ}で確認されている。" if occ != "確認済" else "発生は確認されている。"
    if hypothesis_id in OCCURRENCE_DOUBTING_HYPOTHESES:
        return head
    tmpl = ATTRIBUTION_SENTENCE.get(confidence, ATTRIBUTION_SENTENCE["low"])
    return head + tmpl.format(label=label)
