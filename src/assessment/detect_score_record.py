"""detect ML の候補ごとの確率の記録 (P0-17、2026-11)。

``detect_ml_shadow`` は閾値以上の上位だけで、前段 (上位 K 件 + 下限保証) に残った/落ちた候補の
確率分布は残らなかった。採点した**全候補**の確率と前段の扱いを ``detect_candidate_records`` に
残す (閾値・top_k の再校正、前段で落ちた記事の事後検証の材料)。**記録だけで開設・合流は変えない**。
旗 ``DETECT_SCORE_RECORD`` (既定 0)。本文は保存しない (article_id・確率・種別・フラグのみ)。
"""

from __future__ import annotations

import os
from collections.abc import Collection, Mapping
from dataclasses import dataclass

_FLAG_ENV = "DETECT_SCORE_RECORD"


def score_record_enabled() -> bool:
    """既定 off。``DETECT_SCORE_RECORD=1`` で採点した全候補を記録する。"""
    return os.environ.get(_FLAG_ENV, "0").strip() == "1"


@dataclass(frozen=True)
class CandidateScoreRecord:
    """detect_candidate_records の 1 行 (run_at × article_id が主キー)。"""

    run_at: str
    article_id: str
    probability: float
    kind: str
    in_llm_input: bool
    is_floor: bool
    is_rollup: bool
    threshold: float
    axes_model: str

    def to_row(self) -> tuple[object, ...]:
        return (
            self.run_at,
            self.article_id,
            float(self.probability),
            self.kind,
            int(self.in_llm_input),
            int(self.is_floor),
            int(self.is_rollup),
            float(self.threshold),
            self.axes_model,
        )


def build_score_records(
    *,
    run_at: str,
    scores: Mapping[str, float],
    kinds: Mapping[str, str],
    llm_input_ids: Collection[str],
    floor_ids: Collection[str],
    rollup_ids: Collection[str],
    threshold: float,
    axes_model: str,
) -> list[CandidateScoreRecord]:
    """採点した全候補の記録行を作る (純粋関数、article_id 順で決定的)。"""
    kept = set(llm_input_ids)
    floor = set(floor_ids)
    rollup = set(rollup_ids)
    return [
        CandidateScoreRecord(
            run_at=run_at,
            article_id=aid,
            probability=float(scores[aid]),
            kind=kinds.get(aid, "other"),
            in_llm_input=aid in kept,
            is_floor=aid in floor,
            is_rollup=aid in rollup,
            threshold=threshold,
            axes_model=axes_model,
        )
        for aid in sorted(scores)
    ]
