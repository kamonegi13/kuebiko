"""発表そのものが出来事の記事種別 — basis=reported を disclosed として扱う (2026-10-19)。

当局の発表 (authority)・流出サイトへの掲載 (leak_site)・勧告 (advisory) は、発表した日が
出来事の日なので、報道日の写し (reported) ではなく公表日 (disclosed) とみなしてよい
(利用者判断。s24b 教師の「発表そのものが出来事」と同じ定義)。

種別は本番の列から決定的に判定する (推測しない):
- advisory   = article_type == 'advisory' かつ発行元そのもの (official ティア / vendor_official)
- leak_site  = 流出サイトを巡回する source (feed_title のみ。category は見ない)
- authority  = 当局発の source (classify_source_tier が official かつ ベンダー/当事者でない)
               で、解説・論説・まとめでない記事

env EVENT_DATE_PUBLICATION_AS_EVENT=0 で旧挙動 (reported のまま)。

T8 (2026-11-28): 発表そのものが出来事かの判定は**この決定論の規則が唯一の出所**。本番の
judgment LLM は reported を出さない (プロンプトは例外 3 種を disclosed で書く) ため、
``resolve_publication_basis`` は新しい行で何もしない。LLM が日付を出さなかった (null / relative)
発表の出所の記事には、``apply_source_rule_event_date`` が報道日 (日本時間) + disclosed を付ける。
``EVENT_DATE_SOURCE_RULE_ONLY=0|shadow|1`` (コード既定 0。shadow はログのみ)。
"""

from __future__ import annotations

import os
from typing import Literal
from urllib.parse import urlparse

import structlog

_log = structlog.get_logger(__name__)

PublicationKind = Literal["authority", "leak_site", "advisory"]

FLAG_ENV = "EVENT_DATE_PUBLICATION_AS_EVENT"
# 流出サイトの掲載を取り込む source (feed_title、小文字比較)
LEAK_SITE_FEED_TITLES = frozenset({"ransomware.live", "distributed denial of secrets"})
X_HOSTS = frozenset({"x.com", "twitter.com"})
ADVISORY_ARTICLE_TYPE = "advisory"
# 当局発でも発表そのものとは言えない記事の型
NON_PUBLICATION_ARTICLE_TYPES = frozenset({"opinion", "tutorial", "research", "recap"})
NON_AUTHORITY_ACCOUNT_CLASSES = frozenset({"vendor_official", "affected_party"})


def is_enabled() -> bool:
    return os.environ.get(FLAG_ENV, "1").strip().lower() not in {"0", "false", "off", "no"}


def _source_tier(feed_title: str, feed_url: str, account_class: str) -> str:
    if not (feed_title or feed_url or account_class):
        return "unknown"
    from src.cti.source_basis import classify_source_tier

    return classify_source_tier(feed_title, feed_url, account_class=account_class)


def _is_x_feed(feed_title: str, feed_url: str) -> bool:
    """X (旧 Twitter) の投稿 feed か。feed_title は '@handle' 形式。"""
    host = (urlparse(feed_url).hostname or "").lower()
    on_x = host in X_HOSTS or any(host.endswith("." + h) for h in X_HOSTS)
    return on_x or feed_title.startswith("@")


def publication_kind(
    *,
    article_type: str | None = None,
    category: str | None = None,
    feed_title: str | None = None,
    feed_url: str | None = None,
    account_class: str | None = None,
) -> PublicationKind | None:
    """発表そのものが出来事の種別。当たらなければ None。

    解説・論説・まとめ・研究は 3 種別すべてで除外する。advisory は発行元そのもの
    (当局または vendor_official) が出したときだけ (報道媒体が勧告を報じた記事は
    報道日 != 勧告日のため対象外)。leak_site は feed_title だけで判定する。
    """
    atype = (article_type or "").strip()
    if atype in NON_PUBLICATION_ARTICLE_TYPES:
        return None
    title = (feed_title or "").strip()
    url = (feed_url or "").strip()
    acls = (account_class or "").strip()
    if title.lower() in LEAK_SITE_FEED_TITLES:
        return "leak_site"
    tier = _source_tier(title, url, acls)
    if atype == ADVISORY_ARTICLE_TYPE:
        is_issuer = tier == "official" and acls != "affected_party"
        if is_issuer and _is_x_feed(title, url):
            is_issuer = acls == "gov_official"
        return "advisory" if is_issuer else None
    if acls in NON_AUTHORITY_ACCOUNT_CLASSES:
        return None
    if acls == "gov_official" or tier == "official":
        return "authority"
    return None


def resolve_publication_basis(
    basis: str | None,
    *,
    article_type: str | None = None,
    category: str | None = None,
    feed_title: str | None = None,
    feed_url: str | None = None,
    account_class: str | None = None,
) -> str | None:
    """basis=reported かつ発表の種別なら disclosed、それ以外は basis をそのまま返す。"""
    if basis != "reported" or not is_enabled():
        return basis
    kind = publication_kind(
        article_type=article_type,
        category=category,
        feed_title=feed_title,
        feed_url=feed_url,
        account_class=account_class,
    )
    return "disclosed" if kind else basis


SOURCE_RULE_ENV = "EVENT_DATE_SOURCE_RULE_ONLY"
# LLM が日付を出さなかった basis (None = 日付なし、relative = 相対表現だけ)
_UNDATED_BASES = frozenset({None, "relative"})


def source_rule_mode() -> str:
    raw = os.environ.get(SOURCE_RULE_ENV, "0").strip().lower()
    return raw if raw in ("shadow", "1") else "0"


def apply_source_rule_event_date(
    event_date: str | None,
    basis: str | None,
    *,
    report_date: str | None,
    article_id: str = "",
    article_type: str | None = None,
    category: str | None = None,
    feed_title: str | None = None,
    feed_url: str | None = None,
    account_class: str | None = None,
) -> tuple[str | None, str | None, bool]:
    """(event_date, basis, 補ったか)。発表の出所で LLM が日付を出さなければ報道日 + disclosed。

    日付が既にある・basis が日付ありの種類・report_date が無い・出所の規則に当たらない
    ときは入力のまま。shadow はログ ``event_date_source_rule`` (記事 id・種別・元の basis) のみ。
    """
    if event_date or basis not in _UNDATED_BASES or not report_date:
        return event_date, basis, False
    mode = source_rule_mode()
    if mode == "0" or not is_enabled():
        return event_date, basis, False
    kind = publication_kind(
        article_type=article_type,
        category=category,
        feed_title=feed_title,
        feed_url=feed_url,
        account_class=account_class,
    )
    if kind is None:
        return event_date, basis, False
    _log.info("event_date_source_rule", mode=mode, article_id=article_id, kind=kind, basis=basis)
    if mode == "1":
        return report_date, "disclosed", True
    return event_date, basis, False
