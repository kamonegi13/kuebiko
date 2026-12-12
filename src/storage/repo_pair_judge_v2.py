# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""群化の対の判定 v2 の記録 (2026-11-27、docs/eventnews_grouping_plan_v2.md §15)。

- ``event_pair_probe``: 対の問いの確率の使い回し (同じ組・同じ問いの版・同じモデルは 1 回だけ問う)。本文・題は持たない。
- ``pair_judge_v2_shadow``: 統合の段の候補の組ごとに、今の判定役と v2 の確率・承認を並べて残す (本番の判断は不変)。
retention はどちらも 180 日 (``purge_pair_judge_v2``)。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from src.storage.repo_base import RunHistoryRepositoryBase
from src.storage.row_mappers import _to_iso


@dataclass(frozen=True)
class PairProbeRow:
    pair_key: str  # 「小|大」の記事 id
    question_version: str
    model: str
    p_def: dict[str, float] | None
    p_cur: float | None


@dataclass(frozen=True)
class PairJudgeV2ShadowRow:
    a: str
    b: str
    item_a: str
    item_b: str
    source: str  # entity / frequent / knn (候補の経路)
    p_old: float | None
    approve_old: bool
    p_new: float
    approve_new: bool


def pair_key(a: str, b: str) -> str:
    return f"{a}|{b}" if a <= b else f"{b}|{a}"


class PairJudgeV2Mixin(RunHistoryRepositoryBase):
    """``event_pair_probe`` と ``pair_judge_v2_shadow`` の読み書き。"""

    def get_pair_probes(
        self: Any, keys: Sequence[str], *, question_version: str, model: str
    ) -> dict[str, PairProbeRow]:
        if not keys:
            return {}
        out: dict[str, PairProbeRow] = {}
        with self._connect() as conn:
            for i in range(0, len(keys), 500):
                chunk = list(keys[i : i + 500])
                marks = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    "SELECT pair_key, question_version, model, p_def_json, p_cur FROM event_pair_probe"
                    f" WHERE question_version = ? AND model = ? AND pair_key IN ({marks})",  # noqa: S608
                    (question_version, model, *chunk),
                ).fetchall()
                for r in rows:
                    out[str(r["pair_key"])] = PairProbeRow(
                        pair_key=str(r["pair_key"]),
                        question_version=str(r["question_version"]),
                        model=str(r["model"]),
                        p_def=json.loads(r["p_def_json"]) if r["p_def_json"] else None,
                        p_cur=None if r["p_cur"] is None else float(r["p_cur"]),
                    )
        return out

    def put_pair_probes(self: Any, rows: Sequence[PairProbeRow]) -> int:
        if not rows:
            return 0
        ts = _to_iso(datetime.now(UTC))
        with self._connect() as conn:
            for r in rows:
                conn.execute(
                    "INSERT OR IGNORE INTO event_pair_probe"
                    " (pair_key, question_version, model, p_def_json, p_cur, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        r.pair_key,
                        r.question_version,
                        r.model,
                        json.dumps(r.p_def, ensure_ascii=False) if r.p_def is not None else None,
                        r.p_cur,
                        ts,
                    ),
                )
        return len(rows)

    def fill_failed_pair_probes(self: Any, rows: Sequence[PairProbeRow]) -> int:
        """確率が空 (問いの失敗) で残っている行を、問い直して取れた確率で埋める (空の行だけ)。"""
        if not rows:
            return 0
        ts = _to_iso(datetime.now(UTC))
        with self._connect() as conn:
            for r in rows:
                conn.execute(
                    "UPDATE event_pair_probe SET p_def_json = ?, created_at = ?"
                    " WHERE pair_key = ? AND question_version = ? AND model = ?"
                    " AND p_def_json IS NULL",
                    (
                        json.dumps(r.p_def, ensure_ascii=False) if r.p_def is not None else None,
                        ts,
                        r.pair_key,
                        r.question_version,
                        r.model,
                    ),
                )
        return len(rows)

    def record_pair_judge_v2_shadow(self: Any, rows: Sequence[PairJudgeV2ShadowRow]) -> int:
        if not rows:
            return 0
        ts = _to_iso(datetime.now(UTC))
        with self._connect() as conn:
            for r in rows:
                conn.execute(
                    "INSERT INTO pair_judge_v2_shadow (observed_at, a, b, item_a, item_b, source,"
                    " p_old, approve_old, p_new, approve_new) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        ts,
                        r.a,
                        r.b,
                        r.item_a,
                        r.item_b,
                        r.source,
                        r.p_old,
                        int(r.approve_old),
                        r.p_new,
                        int(r.approve_new),
                    ),
                )
        return len(rows)

    def recent_duplicate_pairs(self: Any, hours: int) -> list[tuple[str, str, str]]:
        """直近 ``hours`` に配信直前の重複で抑止した記事 → (記事, 根, 一致の層の理由の頭)。"""
        cutoff = _to_iso(datetime.now(UTC) - timedelta(hours=hours))
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT article_id, duplicate_of, failure_reason FROM articles"
                " WHERE duplicate_of IS NOT NULL AND created_at >= ?",
                (cutoff,),
            ).fetchall()
        return [
            (
                str(r["article_id"]),
                str(r["duplicate_of"]),
                str(r["failure_reason"] or "").split(":")[0],
            )
            for r in rows
            if r["article_id"] != r["duplicate_of"]
        ]

    def purge_pair_judge_v2(self: Any, days: int) -> int:
        cutoff = _to_iso(datetime.now(UTC) - timedelta(days=days))
        with self._connect() as conn:
            n1 = conn.execute(
                "DELETE FROM event_pair_probe WHERE created_at < ?", (cutoff,)
            ).rowcount
            n2 = conn.execute(
                "DELETE FROM pair_judge_v2_shadow WHERE observed_at < ?", (cutoff,)
            ).rowcount
        return int(n1 or 0) + int(n2 or 0)
