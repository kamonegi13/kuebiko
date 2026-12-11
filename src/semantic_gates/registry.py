"""意味の関門の一覧 (SSoT) と、モデルの切替のときの検査 (2026-11-28)。

関門を足したらここへ 1 行足す (配信の経路の中で問う関門 = 主題の被害も載せる。
毎時の段は候補を集めない)。切替の検査 (``missing_thresholds``) は旗が ``1`` の関門だけを見る
(shadow の関門はしきい値が無くても切替を止めない。記録が未較正の印になるだけ)。
"""

from __future__ import annotations

from src.semantic_gates.article_scope import ARTICLE_SCOPE
from src.semantic_gates.claim_direction import CLAIM_DIRECTION
from src.semantic_gates.spec import THRESHOLD_QUESTION, GateSpec
from src.semantic_gates.subject_harm import SUBJECT_HARM
from src.tools.probe_format import probe_format_for
from src.tools.probe_thresholds import probe_threshold

GATES: tuple[GateSpec, ...] = (ARTICLE_SCOPE, CLAIM_DIRECTION, SUBJECT_HARM)


def active_gates() -> tuple[GateSpec, ...]:
    """旗が 0 でない関門。"""
    return tuple(g for g in GATES if g.mode() != "0")


def missing_thresholds(model: str) -> list[str]:
    """旗が ``1`` の関門のうち、``model`` × 本番の形式のしきい値の項が無いもの (切替の検査用)。"""
    return [
        g.name
        for g in GATES
        if g.mode() == "1"
        and probe_threshold(
            model, g.step, THRESHOLD_QUESTION, probe_format=probe_format_for(g.step.value)
        )
        is None
    ]


__all__ = ["GATES", "active_gates", "missing_thresholds"]
