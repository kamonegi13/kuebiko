"""敵対国の公式な発信 (``adversary_official``) の判定ヘルパ。

通信・取得ポリシー (``hostile_hosts.classify_host``、.ru/.cn ccTLD を含む) とは責務を分離し、
``source_reliability`` の SSoT で ``adversary_official`` に分類された発信元を判定する。
"""

from __future__ import annotations

from src.cti.source_basis import adversary_official_matches, classify_source_tier


def is_adversary_official(feed_title: str, feed_url: str) -> bool:
    """この source は敵対国の公式な発信 (「主張」) か。"""
    return adversary_official_matches(feed_title, feed_url) or (
        classify_source_tier(feed_title or "", feed_url or "") == "adversary_official"
    )
