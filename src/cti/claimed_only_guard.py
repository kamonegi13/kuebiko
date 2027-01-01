"""未確認主張 (claimed_only / リークサイト単独公表) の速報分離ガード (Phase 1-05)。

設計契約 (``config/cti/lanes_and_theatres.yaml``, ``02_detail_phase1_safety_and_core.md §2.2``):
- ``confirmation == "claimed_only"`` (または ``claimed`` / DLS 単独公表) は
  **``#alert`` 送信をコードレベルで禁止**する。
- 日本関連の未確認主張は ``#japan_watch`` へのみ、見出し先頭に
  ``[攻撃者主張・未確認] `` を付けて配信する。
- 主題被害判定は L1 ``article_victims`` 駆動の ``ALERT_DEMOTION_V2`` (shadow) へ
  一本化 (2027-01-01)。
"""

from __future__ import annotations

from dataclasses import dataclass

CLAIMED_ONLY_PREFIX = "[攻撃者主張・未確認]"
_CLAIMED_CONFIRMATIONS: frozenset[str] = frozenset({"claimed_only", "claimed"})
_FORBIDDEN_CHANNELS: frozenset[str] = frozenset({"alert"})
_DEMOTE_TARGET_CHANNEL = "japan_watch"


@dataclass(frozen=True)
class ClaimedOnlyRoutingResult:
    """``claimed_only`` ガード適用後の配信先と見出し。"""

    channel: str
    title: str
    demoted: bool
    reason: str


def is_claimed_only(
    *, confirmation: str | None, source_type: str = "", feed_title: str = ""
) -> bool:
    """未確認主張 (``claimed_only`` / ``claimed`` / ransomware.live DLS) なら True。"""
    conf = str(confirmation or "").strip().lower()
    if conf in _CLAIMED_CONFIRMATIONS:
        return True
    ft = str(feed_title or "").strip().lower()
    st = str(source_type or "").strip().lower()
    return ft == "ransomware.live" or st == "ransomware_live"


def with_claimed_only_prefix(title: str) -> str:
    """見出しに ``[攻撃者主張・未確認]`` プレフィックスを冪等付与する。"""
    t = (title or "").strip()
    if t.startswith(CLAIMED_ONLY_PREFIX):
        return t
    return f"{CLAIMED_ONLY_PREFIX} {t}" if t else CLAIMED_ONLY_PREFIX


def enforce_claimed_only_routing(
    *,
    channel: str,
    title: str,
    confirmation: str | None,
    is_japan: bool,
    source_type: str = "",
    feed_title: str = "",
) -> ClaimedOnlyRoutingResult:
    """``claimed_only`` 記事が ``#alert`` に送られないことを強制する (Step A4 / H2)。

    ``is_japan`` は渡し忘れによる非日本案件の ``#japan_watch`` 汚染・日本案件の ``#watch``
    誤落下を防ぐため既定値なしの必須引数とする。
    """
    if not is_claimed_only(
        confirmation=confirmation, source_type=source_type, feed_title=feed_title
    ):
        return ClaimedOnlyRoutingResult(channel=channel, title=title, demoted=False, reason="ok")

    prefixed = with_claimed_only_prefix(title)
    if str(channel or "").strip().lower() in _FORBIDDEN_CHANNELS:
        target = _DEMOTE_TARGET_CHANNEL if is_japan else "watch"
        return ClaimedOnlyRoutingResult(
            channel=target,
            title=prefixed,
            demoted=True,
            reason="claimed_only_alert_forbidden",
        )
    return ClaimedOnlyRoutingResult(
        channel=channel,
        title=prefixed,
        demoted=False,
        reason="claimed_only_prefixed",
    )


__all__ = [
    "CLAIMED_ONLY_PREFIX",
    "ClaimedOnlyRoutingResult",
    "enforce_claimed_only_routing",
    "is_claimed_only",
    "with_claimed_only_prefix",
]
