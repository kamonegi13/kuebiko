"""事象ニュースの下書きに残った台湾の媒体の語を日本語に直す (``EVENTNEWS_ZH_TERMS``、2026-11-28)。

出力監査 P14: 台湾の媒体を含む事象で「蜜罐」「網銀」「無障礙」「偽冒短劇App」が訳されずに
本文へ出た (11-26〜28 で 3 事象)。構成記事の要約に混じる中国語の語を LLM が写す。
どれも日本語の文章には現れない語形なので、決定論の対応表で置き換える
(固有名詞の訳は扱わない)。語の追加は ``ZH_TERMS`` の 1 行。

``0`` (コードの既定): 何もしない / ``shadow``: 当たった語をログ ``eventnews_zh_terms`` に出すだけ /
``1``: 置き換える。
"""

from __future__ import annotations

import os
from typing import Any

from src.eventnews.list_dedup import LIST_FIELDS
from src.eventnews.models import EventNewsDraft, FactItem
from src.logging_config import get_logger

_log = get_logger(__name__)

MODE_ENV = "EVENTNEWS_ZH_TERMS"

#: 中国語 (台湾) の語 → 日本語。長い語を先に (置換の順序)
ZH_TERMS: tuple[tuple[str, str], ...] = (
    ("偽冒短劇", "偽のショートドラマ"),
    ("無障礙", "アクセシビリティ"),
    ("蜜罐", "ハニーポット"),
    ("網銀", "ネットバンキング"),
    ("盜轉", "不正送金"),
    ("短劇", "ショートドラマ"),
    ("偽冒", "偽装"),
    ("零時差", "ゼロデイ"),
    ("漏洞", "脆弱性"),
    ("駭客", "ハッカー"),
    ("資安", "セキュリティ"),
)


def mode() -> str:
    v = os.environ.get(MODE_ENV, "0").strip().lower()
    return v if v in ("shadow", "1") else "0"


def replace_zh_terms(text: str) -> tuple[str, dict[str, int]]:
    """1 行の置き換え。(置き換えた文, 語ごとの件数)。"""
    counts: dict[str, int] = {}
    out = text
    for zh, ja in ZH_TERMS:
        n = out.count(zh)
        if n:
            counts[zh] = n
            out = out.replace(zh, ja)
    return out, counts


def _fix_item(item: Any, total: dict[str, int]) -> Any:
    text = item.text if isinstance(item, FactItem) else str(item)
    fixed, counts = replace_zh_terms(text)
    for key, value in counts.items():
        total[key] = total.get(key, 0) + value
    if not counts:
        return item
    return item.model_copy(update={"text": fixed}) if isinstance(item, FactItem) else fixed


def apply_zh_terms(draft: EventNewsDraft) -> tuple[EventNewsDraft, dict[str, int]]:
    """旗に従って下書きの中国語の語を直す。shadow / 0 では draft を変えない。"""
    m = mode()
    if m == "0":
        return draft, {}
    total: dict[str, int] = {}
    update: dict[str, Any] = {
        f: [_fix_item(i, total) for i in getattr(draft, f)] for f in LIST_FIELDS
    }
    for field in ("headline", "bluf"):
        fixed, counts = replace_zh_terms(getattr(draft, field))
        update[field] = fixed
        for key, value in counts.items():
            total[key] = total.get(key, 0) + value
    if total:
        _log.info("eventnews_zh_terms", mode=m, terms=sorted(total))
    if m != "1" or not total:
        return draft, total
    return draft.model_copy(update=update), total


__all__ = ["MODE_ENV", "ZH_TERMS", "apply_zh_terms", "mode", "replace_zh_terms"]
