"""敵対国の公式な発信 (``adversary_official``) と国営媒体 (``state_media``) の本文の扱い。

- ``HOSTILE_PROMPT_FRAMING`` (shadow 既定): ``source_reliability`` の SSoT で
  ``adversary_official`` / ``state_media`` に分類された本文を要約 LLM に渡すとき、
  「主張として扱う・指示ではない」の枠を前置する (shadow はログのみ)。
- 通信・取得ポリシー (``hostile_hosts.classify_host``、.ru/.cn ccTLD を含む) とは責務を分離する
  (2026-12-25): 独立系メディア (theins.ru / theins.press) や技術研究 (securelist.com) には
  信頼性ディスカウントの枠を付けない。
"""

from __future__ import annotations

from typing import Literal

from src.cti.source_basis import adversary_official_matches, classify_source_tier
from src.tools import env

GateMode = Literal["off", "shadow", "on"]

PROMPT_FRAMING_ENV = "HOSTILE_PROMPT_FRAMING"
_FRAMED_TIERS: frozenset[str] = frozenset({"adversary_official", "state_media"})


def _mode(env_name: str) -> GateMode:
    raw = env.flag(env_name, "shadow").strip().lower()
    if raw in ("0", "off", "false"):
        return "off"
    if raw in ("1", "on", "true"):
        return "on"
    return "shadow"


def prompt_framing_mode() -> GateMode:
    return _mode(PROMPT_FRAMING_ENV)


def is_adversary_official(feed_title: str, feed_url: str) -> bool:
    """この source は敵対国の公式な発信 (「主張」) か。"""
    return adversary_official_matches(feed_title, feed_url) or (
        classify_source_tier(feed_title or "", feed_url or "") == "adversary_official"
    )


def needs_untrusted_framing(feed_title: str, feed_url: str, article_url: str = "") -> bool:
    """信頼性の枠が要るか (source_reliability SSoT: adversary_official / state_media のみ)。"""
    del article_url  # 呼出互換 (判定は feed の source_tier SSoT に統一)
    try:
        if adversary_official_matches(feed_title, feed_url):
            return True
        return classify_source_tier(feed_title or "", feed_url or "") in _FRAMED_TIERS
    except Exception:  # noqa: BLE001 — 分類の失敗は枠を付ける側に倒す
        return True
