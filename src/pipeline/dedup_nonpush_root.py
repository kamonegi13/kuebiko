"""根が push されない channel の重複抑止を外す (2026-12-25 常時 ON 焼き込み)。

docs/alert_miss_analysis.md §6 E1: 配信直前の重複判定は、根 (一致先) の channel を問わない。
根が保存のみの channel (watch / japan_watch、push=False) や未配信 (posted_channel が空) でも、
新しい記事 (alert / vuln など push する channel 行き) が抑止され、**事象が一度も Discord に
出ない** ことがあった。2026-12-25 の Opus 裁定 (層化 45 組、vuln では 17/20 = 85.0% が
別事案・独立警報の誤抑止) により、常時 ``should_release`` を適用する形に焼き込んだ。

根が push されたかの判定:

- 同じ run の根: この run で実際に push した記事 (``pushed_in_run``) なら push 済み、
  保存のみにした記事 (``saved_only_in_run``) なら未 push
- それ以外: DB の ``posted_channel`` が空 = 未配信、channel の push=False = 保存のみ。
  ⚠ ``JAPAN_WATCH_PUSH_CONFIRMED=1`` で例外として push した japan_watch の根は DB では
  区別できず「未 push」と数える (同じ run の根は区別できる)
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

from src.logging_config import get_logger
from src.pipeline import japan_watch_push

_log = get_logger(__name__)

RELEASE_EVENT = "dedup_nonpush_root_released"

#: 根が push されなかった理由
ROOT_NOT_DELIVERED = "not_delivered"
ROOT_SAVE_ONLY = "save_only"


def layer_of(failure_reason: str) -> str:
    """一致の層 (``DedupGateResult.failure_reason`` の ``:`` の前、例 ``victim_org dedup``)。"""
    head = failure_reason.split(":", 1)[0].strip()
    return head or "other"


def new_article_pushes(
    *,
    channel: str,
    channel_push: Mapping[str, bool],
    metadata: Mapping[str, object],
    title: str = "",
    category: str = "",
) -> bool:
    """抑止されなければこの記事は push されたか (japan_watch の例外は旗 1 のときだけ数える)。"""
    if channel_push.get(channel, True):
        return True
    return (
        channel == japan_watch_push.JAPAN_WATCH_CHANNEL
        and japan_watch_push.is_push_candidate(metadata=metadata, title=title, category=category)
    )


def root_status(
    *,
    root_id: str,
    pushed_in_run: Collection[str],
    saved_only_in_run: Collection[str],
    channel_push: Mapping[str, bool],
    repo: Any,
) -> tuple[str, str] | None:
    """``(根の channel, 未 push の理由)``。根が push 済み・不明なら None。"""
    if root_id in pushed_in_run:
        return None
    if root_id in saved_only_in_run:
        return "", ROOT_SAVE_ONLY
    if repo is None:
        return None
    rec = repo.get_articles_by_ids([root_id], prefer_delivered=True).get(root_id)
    if rec is None:
        return None
    root_channel = str(getattr(rec, "posted_channel", None) or "")
    if not root_channel:
        return "", ROOT_NOT_DELIVERED
    if not channel_push.get(root_channel, True):
        return root_channel, ROOT_SAVE_ONLY
    return None


def should_release(
    repo: Any,
    *,
    art_id: str,
    channel: str,
    metadata: Mapping[str, object],
    prior_article_id: str | None,
    channel_push: Mapping[str, bool],
    pushed_in_run: Collection[str],
    saved_only_in_run: Collection[str],
    title: str = "",
    category: str = "",
) -> bool:
    """push 行きの記事の根が未 push (保存のみ / 未配信) なら True (抑止を外して配信する)。

    根の照会に失敗したら False (抑止のまま)。例外は握る。
    """
    if not prior_article_id:
        return False
    try:
        if not new_article_pushes(
            channel=channel,
            channel_push=channel_push,
            metadata=metadata,
            title=title,
            category=category,
        ):
            return False
        status = root_status(
            root_id=prior_article_id,
            pushed_in_run=pushed_in_run,
            saved_only_in_run=saved_only_in_run,
            channel_push=channel_push,
            repo=repo,
        )
    except Exception as e:  # noqa: BLE001 — 失敗は抑止のまま (配信を増やす向きに倒さない)
        _log.warning("dedup_nonpush_root_release_failed", error_type=type(e).__name__)
        return False
    if status is None:
        return False
    _log.info(
        RELEASE_EVENT,
        article_id=art_id,
        prior_article_id=prior_article_id,
        channel=channel,
        root_channel=status[0],
        root_reason=status[1],
    )
    return True


__all__ = [
    "ROOT_NOT_DELIVERED",
    "ROOT_SAVE_ONLY",
    "RELEASE_EVENT",
    "layer_of",
    "new_article_pushes",
    "root_status",
    "should_release",
]
