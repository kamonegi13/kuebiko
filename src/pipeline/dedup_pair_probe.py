# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""配信直前の重複判定の抑止を、群化の定義 v2 の問いで確かめる (``DEDUP_PAIR_PROBE``、2026-11-27)。

対の判定 v2 の影の記録から、配信直前の重複判定が抑止した 70 組の Opus 判定で、抑止の 49% が別の事象
(またはまとめ記事と 1 件) だった。定義 v2 の 4 択の問い (``pair_probe.definition_question``) の P(同一) は
単独で AUC 0.971 (docs/replay_prereg/dedup_v2_check.md)。抑止の直前にこの問いを 1 回当て
(題 + 要約、0.3〜0.5 秒)、P(同一) が ``RELEASE_BELOW`` 未満なら抑止を外して配信する。

- ``0`` (コードの既定): 何もしない
- ``shadow``: 問いを当ててログ ``dedup_pair_probe`` (記事 id・根の id・P(同一)・外すか・層) だけ。抑止は不変
- ``1``: P(同一) < ``RELEASE_BELOW`` の抑止を外す (ログ ``dedup_pair_probe_release``)

根の記事が DB に無い (同じ run の中の一致で未保存)・問いが失敗・時間切れは、抑止のまま (従来どおり)。

問いの版 ``DEDUP_PAIR_PROBE_QUESTION`` = ``v2`` (既定、従来) / ``v3`` (4 択の問い v3、Gemma 4 の書式、新しい記事を先頭)。
12-12 の追補 (docs/replay_prereg/dedup_suppression_1212.md §5): 同じ 117 組で v3 は 外す側の別 97.2%・抑止のまま側の同一 86.4%・AUC 0.975 (v2 は 98.2%・66.1%・0.914)。
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

from src.config_loader import AppConfig
from src.eventnews.judge_v2 import DEF_CHOICES
from src.eventnews.pair_probe import definition_question
from src.eventnews.pair_probe_v3 import ArticleText, probe_pair_v3
from src.logging_config import get_logger
from src.tools.decision_probe import probe_choice
from src.tools.model_tiers import Step

_log = get_logger(__name__)

MODE_ENV = "DEDUP_PAIR_PROBE"
QUESTION_ENV = "DEDUP_PAIR_PROBE_QUESTION"
#: P(同一) がこれ未満なら抑止を外す (11-27 の 70 組で 誤った抑止 29/34 を外し 正しい抑止 2/36 を外す。
#: 同じ標本で見たしきい値なので、shadow の新しい記録で確かめてから 1 にする)
RELEASE_BELOW = 0.5
TIMEOUT_SECONDS = 15.0
SAME = DEF_CHOICES[0]


def mode() -> str:
    v = os.environ.get(MODE_ENV, "0").strip().lower()
    return v if v in ("shadow", "1") else "0"


def question_version() -> str:
    """``v2`` (既定) / ``v3``。読めない値は v2 (従来どおり)。"""
    v = os.environ.get(QUESTION_ENV, "v2").strip().lower()
    return "v3" if v == "v3" else "v2"


def _root_text(repo: Any, prior_article_id: str) -> tuple[str, str] | None:
    rec = repo.get_articles_by_ids([prior_article_id]).get(prior_article_id)
    if rec is None:
        return None
    return str(getattr(rec, "title", "") or ""), str(getattr(rec, "summary", "") or "")


async def p_same(
    repo: Any, *, title: str, summary: str, prior_article_id: str, config: AppConfig
) -> float | None:
    """新しい記事と根の記事の P(同一)。根が無い・失敗は None。"""
    root = _root_text(repo, prior_article_id)
    if root is None:
        return None
    if question_version() == "v3":
        probs = await asyncio.wait_for(
            probe_pair_v3(
                ArticleText(title, summary), ArticleText(root[0], root[1]), config=config
            ),
            timeout=TIMEOUT_SECONDS,
        )
        return None if probs is None else float(probs.get(SAME, 0.0))
    probs = await asyncio.wait_for(
        probe_choice(
            Step.PAIR_JUDGE,
            definition_question((title, summary), root),
            DEF_CHOICES,
            config=config,
        ),
        timeout=TIMEOUT_SECONDS,
    )
    return None if probs is None else float(probs.get(SAME, 0.0))


async def should_release(
    repo: Any,
    *,
    art_id: str,
    title: str,
    summary: str,
    prior_article_id: str | None,
    failure_reason: str,
    config: AppConfig,
) -> bool:
    """抑止を外すか。旗が 1 で P(同一) が低いときだけ True。例外は握って False (抑止のまま)。"""
    m = mode()
    if m == "0" or repo is None or not prior_article_id:
        return False
    try:
        p = await p_same(
            repo, title=title, summary=summary, prior_article_id=prior_article_id, config=config
        )
    except Exception as e:  # noqa: BLE001 — 抑止の判定を止めない
        _log.warning("dedup_pair_probe_failed", article_id=art_id, error_type=type(e).__name__)
        return False
    if p is None:
        return False
    release = p < RELEASE_BELOW
    layer = failure_reason.split(":")[0][:40]
    _log.info(
        "dedup_pair_probe",
        article_id=art_id,
        prior_article_id=prior_article_id,
        p_same=round(p, 4),
        would_release=release,
        layer=layer,
        mode=m,
        question=question_version(),
    )
    if m == "1" and release:
        _log.info("dedup_pair_probe_release", article_id=art_id, prior_article_id=prior_article_id)
        return True
    return False


__all__ = [
    "MODE_ENV",
    "QUESTION_ENV",
    "RELEASE_BELOW",
    "mode",
    "p_same",
    "question_version",
    "should_release",
]
