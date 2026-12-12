# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""群化の 1 経路の判定の共通部品 (影の記録 ``one_path_shadow`` と本番 ``one_path_live``、2026-12-12)。

``one_path_shadow`` から切り出した。問いの確率の取得 (使い回し・件数と時間の上限) と、
記事の組の並べ方だけを持つ。**影の記録の挙動は切り出し前と同じ** (問いが失敗した組は中立値で
採点する)。本番は ``score_failures=False`` で、失敗した組を採点しない。
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from src.eventnews.judge_v2 import ArticleSide
from src.eventnews.judge_v3 import ProbeV3
from src.eventnews.pair_probe_v3 import QUESTION_VERSION_V3, ArticleText
from src.storage.repo_pair_judge_v2 import PairProbeRow, pair_key
from src.storage.run_history import RunHistoryRepository

Pair = tuple[str, str]
ProbeFn = Callable[..., Awaitable[Mapping[str, float] | None]]

PROBE_PAIRS_PER_RUN = 120
PROBE_BUDGET_SECONDS = 90.0


def ordered(p: Pair) -> Pair:
    return (p[0], p[1]) if p[0] < p[1] else (p[1], p[0])


def new_first(sides: Mapping[str, ArticleSide], a: str, b: str) -> Pair:
    """問いの記事A (新しい記事) を先に。同時刻は記事 id の大きい側 (学習の取り直しと同じ規則)。"""
    ka, kb = (sides[a].member.anchor_ts, a), (sides[b].member.anchor_ts, b)
    return (a, b) if ka >= kb else (b, a)


def members_by_item(
    sides: Mapping[str, ArticleSide], item_of: Mapping[str, str]
) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for a in sorted(sides):
        if a in item_of:
            out.setdefault(item_of[a], []).append(a)
    return out


@dataclass(frozen=True)
class ProbeResult:
    """問いの結果。``asked`` はこの回に新しく問うた数、``failed`` はそのうち確率が取れなかった数。"""

    probes: dict[Pair, ProbeV3] = field(default_factory=dict)
    asked: int = 0
    failed: int = 0


async def probe_pairs(
    repo: RunHistoryRepository,
    sides: Mapping[str, ArticleSide],
    needed: Sequence[Pair],
    *,
    model: str,
    config: Any,
    started: float,
    probe_fn: ProbeFn,
    score_failures: bool = True,
) -> ProbeResult:
    """問いの確率を取る。記録があれば使い回し、無ければ ``probe_fn`` で 1 回問う。

    1 回に新しく問うのは ``PROBE_PAIRS_PER_RUN`` 組・``PROBE_BUDGET_SECONDS`` 秒まで。
    ``score_failures`` が偽 (本番) なら、問いが失敗した組 (確率なし) は結果に入れず記録もしない。
    記録済みでも確率が空の組は問い直す (``asked`` に数え、また失敗すれば ``failed`` に数える。
    取れたら空の行を埋める)。影 (``score_failures`` が真) は従来どおり空の記録をそのまま使う。
    """
    keys = [pair_key(*ordered(p)) for p in needed]
    cached = repo.get_pair_probes(keys, question_version=QUESTION_VERSION_V3, model=model)
    out: dict[Pair, ProbeV3] = {}
    new_rows: list[PairProbeRow] = []
    fill_rows: list[PairProbeRow] = []
    asked = failed = 0
    for p in needed:
        o = ordered(p)
        k = pair_key(*o)
        retry = k in cached and not score_failures and not cached[k].p_def
        if k in cached and not retry:
            out[o] = ProbeV3(cached[k].p_def)
            continue
        if (
            len(new_rows) + len(fill_rows) + failed >= PROBE_PAIRS_PER_RUN
            or time.monotonic() - started > PROBE_BUDGET_SECONDS
        ):
            continue
        n, other = new_first(sides, *o)
        mn, mo = sides[n].member, sides[other].member
        p_def = await probe_fn(
            ArticleText(mn.title, mn.summary),
            ArticleText(mo.title, mo.summary),
            config=config,
            model=model,
        )
        asked += 1
        if not p_def and not score_failures:
            failed += 1
            continue
        out[o] = ProbeV3(p_def)
        row = PairProbeRow(k, QUESTION_VERSION_V3, model, dict(p_def) if p_def else None, None)
        (fill_rows if retry else new_rows).append(row)
    repo.put_pair_probes(new_rows)
    if fill_rows:
        repo.fill_failed_pair_probes(fill_rows)
    return ProbeResult(out, asked, failed)
