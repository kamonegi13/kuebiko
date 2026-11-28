"""状況総括の見出しの第 1 文をパターンの件数から決定論で組む (出力監査 11-28 P3)。

``SYNTHESIS_HEADLINE_PATTERN=0|shadow|1`` (コードの既定 0、compose の既定 shadow)。パターン版の
見出しは「指名した 1 件の名前を必ず入れる」関門と、落ちた先の決定論の文 (最も重い 1 件の題 +
「注目: 題」) のどちらでも単独事案が先頭に来て、期間の構図が伝わらなかった (監査 15/17 窓)。

1 = パターンがある日は、第 1 文 = 件数の文 (コード。例「日本の侵害・情報漏えい 8 件
(うち S3 2)、海外の脆弱性悪用 3 件。」) + 第 2 文 = LLM の構図の 1 文 (名前の必須なし、
関門を通らなければ第 1 文だけ)。
「注目: 題」は見出しに足さない (注目の単独事案の節に任せる)。パターンの無い日は従来の決定論の文。
shadow = 第 1 文をログ ``synthesis_headline_pattern_shadow`` に出すだけ (出力は不変)。
"""

from __future__ import annotations

import os
from typing import Literal

from src.logging_config import get_logger
from src.synthesis.grounded.patterns import PatternPlan

_log = get_logger(__name__)

FLAG_ENV = "SYNTHESIS_HEADLINE_PATTERN"
Mode = Literal["0", "shadow", "1"]


def headline_pattern_mode() -> Mode:
    v = os.environ.get(FLAG_ENV, "0").strip().lower()
    return v if v in ("shadow", "1") else "0"  # type: ignore[return-value]


def count_sentence(plan: PatternPlan) -> str:
    """パターンごとの件数の 1 文 (パターンが無ければ空)。注目・そのほかは件数だけ添える。"""
    if not plan.patterns:
        return ""
    parts = [
        f"{p.region}の{p.kind_label} {p.count} 件"
        + (f" (うち S3 {p.s3_count})" if p.s3_count else "")
        for p in plan.patterns
    ]
    if plan.notable:
        parts.append(f"単独の重い事案 {len(plan.notable)} 件")
    if plan.rest:
        parts.append(f"そのほか {len(plan.rest)} 件")
    return "、".join(parts) + "。"


def compose_headline(plan: PatternPlan, llm_sentence: str | None) -> str:
    """件数の文 + (関門を通った) 構図の 1 文。"""
    head = count_sentence(plan)
    tail = (llm_sentence or "").strip()
    return head + tail if tail else head


def log_shadow(plan: PatternPlan) -> None:
    if headline_pattern_mode() == "shadow" and plan.patterns:
        _log.info("synthesis_headline_pattern_shadow", count_sentence=count_sentence(plan))
