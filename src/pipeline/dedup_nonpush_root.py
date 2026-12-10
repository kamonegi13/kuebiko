"""根が push されない channel の重複の抑止の影の記録 (``DEDUP_PUSH_ROOT_ONLY``、2026-11-29)。

docs/alert_miss_analysis.md §6 E1: 配信直前の重複判定は、根 (一致先) の channel を問わない。
根が保存のみの channel (watch / japan_watch、push=False) や未配信 (posted_channel が空) でも、
新しい記事 (alert / vuln など push する channel 行き) が抑止され、**事象が一度も Discord に
出ない** ことがある (§4: 根が watch / japan_watch / 同じ run の 4 件)。

旗 ``DEDUP_PUSH_ROOT_ONLY`` (コードの既定 0):

- ``0``: 何もしない
- ``shadow``: その型の抑止をログ ``dedup_nonpush_root_shadow`` (記事 id・根の id・層・
  新旧の channel のみ) に出す。**抑止の判定は一切変えない**
- ``1``: その型の抑止を外して配信する (``should_release``、ログ ``dedup_nonpush_root_released``)。
  **「保存のみの channel の記事を読者に届いたと数えない」という方針が前提** (利用者判断。
  事前登録の追記 docs/replay_prereg/delivery_audit_fixes_1128.md の 12-09 の標本は定義で結果が動く)

根が push されたかの判定:

- 同じ run の根: この run で実際に push した記事 (``pushed_in_run``) なら push 済み、
  保存のみにした記事 (``saved_only_in_run``) なら未 push
- それ以外: DB の ``posted_channel`` が空 = 未配信、channel の push=False = 保存のみ。
  ⚠ ``JAPAN_WATCH_PUSH_CONFIRMED=1`` で例外として push した japan_watch の根は DB では
  区別できず「未 push」と数える (同じ run の根は区別できる)

``DEDUP_ROOT_DELIVERED`` (根の候補を posted_channel あり = 「配信した」記事に限る) との関係:
その旗は posted_channel が空の根 (分析専用・抑止済み) を外すが、**保存のみの channel
(watch / japan_watch) も posted_channel を持つので「配信した」に数える**。したがって
ROOT_DELIVERED=1 でもこの型 (根が保存のみ) は残り、本記録の件数は「根が空」の分だけ減る。
"""

from __future__ import annotations

import os
from collections.abc import Collection, Mapping
from typing import Any

from src.logging_config import get_logger
from src.pipeline import japan_watch_push

_log = get_logger(__name__)

DEDUP_PUSH_ROOT_ONLY_ENV = "DEDUP_PUSH_ROOT_ONLY"
SHADOW_EVENT = "dedup_nonpush_root_shadow"
RELEASE_EVENT = "dedup_nonpush_root_released"

#: 根が push されなかった理由
ROOT_NOT_DELIVERED = "not_delivered"
ROOT_SAVE_ONLY = "save_only"


def enabled() -> bool:
    """``shadow`` のときだけ True (適用の ``1`` は未実装 = 0 と同じ)。"""
    return os.environ.get(DEDUP_PUSH_ROOT_ONLY_ENV, "0").strip().lower() == "shadow"


def release_enabled() -> bool:
    """``1`` のとき、根が push されていない抑止を外す。"""
    return os.environ.get(DEDUP_PUSH_ROOT_ONLY_ENV, "0").strip() == "1"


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
        and japan_watch_push.mode() == "1"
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


def record_nonpush_root_shadow(
    repo: Any,
    *,
    art_id: str,
    channel: str,
    metadata: Mapping[str, object],
    prior_article_id: str | None,
    failure_reason: str,
    channel_push: Mapping[str, bool],
    pushed_in_run: Collection[str],
    saved_only_in_run: Collection[str],
    title: str = "",
    category: str = "",
) -> None:
    """抑止 1 件の影の記録。旗 0 なら何もしない。例外は握り、判定には影響しない。"""
    if not enabled() or not prior_article_id:
        return
    try:
        if not new_article_pushes(
            channel=channel,
            channel_push=channel_push,
            metadata=metadata,
            title=title,
            category=category,
        ):
            return
        status = root_status(
            root_id=prior_article_id,
            pushed_in_run=pushed_in_run,
            saved_only_in_run=saved_only_in_run,
            channel_push=channel_push,
            repo=repo,
        )
        if status is None:
            return
        root_channel, why = status
        _log.info(
            SHADOW_EVENT,
            article_id=art_id,
            prior_article_id=prior_article_id,
            layer=layer_of(failure_reason),
            channel=channel,
            root_channel=root_channel,
            root_reason=why,
        )
    except Exception as e:  # noqa: BLE001 — 影の記録は判定に影響させない
        _log.warning("dedup_nonpush_root_shadow_failed", error_type=type(e).__name__)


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
    """抑止を外して配信するか。旗が 1 かつ push 行きの記事の根が未 push のときだけ True。

    根の照会に失敗したら False (抑止のまま)。例外は握る。
    """
    if not release_enabled() or not prior_article_id:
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
    "DEDUP_PUSH_ROOT_ONLY_ENV",
    "ROOT_NOT_DELIVERED",
    "ROOT_SAVE_ONLY",
    "RELEASE_EVENT",
    "SHADOW_EVENT",
    "enabled",
    "layer_of",
    "new_article_pushes",
    "record_nonpush_root_shadow",
    "release_enabled",
    "root_status",
    "should_release",
]
