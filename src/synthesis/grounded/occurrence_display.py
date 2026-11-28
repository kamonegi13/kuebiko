"""発生の確度を帰属 (ACH の見立て) の確度と分けて表示する (出力監査 11-28 P2)。

``SYNTHESIS_OCCURRENCE_DISPLAY=0|shadow|1`` (コードの既定 0、compose の既定 shadow)。
表示は帰属の確度だけを出しており、被害組織自身が公表した侵害が「(新規・低確度)」「見立ては
「未実証・虚偽」だが…」と描かれていた (監査で台帳 63/108 件が誤認させる表示)。発生の印
(``LEDGER_OCCURRENCE_FLOOR`` が ``confidence_basis`` に書く「発生: 確認済 (…)」) がある判定は

- 事案の行: 「(新規・発生: 被害組織の公表・帰属: 低確度)」
- 確度の定型文: 「発生は被害組織の公表で確認されている。」+ 帰属の見立ての文。見立てが
  「未実証・虚偽」「報道アーティファクト」(発生そのものを疑う仮説) なら見立ての文は出さない

印の無い判定は従来と同一。shadow はログ ``synthesis_occurrence_display_shadow``
(変わる行の数) のみ。
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from typing import Literal

from src.logging_config import get_logger
from src.synthesis.grounded.estimate import OCCURRENCE_MARK

_log = get_logger(__name__)

FLAG_ENV = "SYNTHESIS_OCCURRENCE_DISPLAY"
Mode = Literal["0", "shadow", "1"]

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


def occurrence_display_mode() -> Mode:
    v = os.environ.get(FLAG_ENV, "0").strip().lower()
    return v if v in ("shadow", "1") else "0"  # type: ignore[return-value]


def occurrence_label(confidence_basis: str) -> str:
    """「発生: 確認済 (被害組織の公表)」の括弧の中身 (印が無ければ空)。"""
    m = _MARK_RE.search(confidence_basis or "")
    if m:
        return m.group(1).strip() or "確認済"
    return "確認済" if OCCURRENCE_MARK in (confidence_basis or "") else ""


def case_confidence_text(confidence: str, occurrence: str) -> str:
    """事案の行の確度の部分。発生の印が無いか旗が 1 でなければ従来 (帰属の確度だけ)。"""
    conf = _CONF_JA.get(confidence, confidence)
    if not occurrence or occurrence_display_mode() != "1":
        return conf
    return f"発生: {occurrence}・帰属: {conf}"


def split_certainty_sentence(confidence: str, hypothesis_id: str, label: str, occ: str) -> str:
    """発生が確認済みの判定の確度の文 (発生の文 + 必要なら帰属の見立ての文)。"""
    head = f"発生は{occ}で確認されている。" if occ != "確認済" else "発生は確認されている。"
    if hypothesis_id in OCCURRENCE_DOUBTING_HYPOTHESES:
        return head
    tmpl = ATTRIBUTION_SENTENCE.get(confidence, ATTRIBUTION_SENTENCE["low"])
    return head + tmpl.format(label=label)


def log_shadow(surface: str, occurrences: Iterable[str]) -> None:
    """shadow: 表示が変わる行の数をログに残す (出力は不変)。"""
    if occurrence_display_mode() != "shadow":
        return
    n = sum(1 for o in occurrences if o)
    if n:
        _log.info("synthesis_occurrence_display_shadow", surface=surface, changed=n)
