"""記事 1 件の正規化モデル (source 横断で共有)。

source 横断の正規化モデル (Phase X-1 で取得層から切り出し)。
RSS / Grok / web scraper など全 source は本モデルに変換した上で
``run_pipeline()`` に渡す。
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict

# ``Article.published`` / ``articles.published_at_source`` の値 (T4)。
#   page        = 記事のページから抽出した公開日 (最も信用できる)
#   feed        = feed の pubDate / published
#   feed_updated= feed の updated (更新日。公開日とは限らない)
#   lastmod     = sitemap の lastmod (更新日。公開日とは限らない)
#   post        = Grok/X の投稿の時刻
#   ingest      = 出どころが取れず取込時刻 (RSS に日付が無い・Grok の通知メール受信時刻)
#   placeholder = 一覧系 watcher が取込時刻を代用 (後段がページ公開日で置き換えうる)
# NULL (空) = 不明 (この列を足す前の行・出どころを付けない経路)。
PUBLISHED_SOURCE_PAGE = "page"
PUBLISHED_SOURCE_FEED = "feed"
PUBLISHED_SOURCE_FEED_UPDATED = "feed_updated"
PUBLISHED_SOURCE_LASTMOD = "lastmod"
PUBLISHED_SOURCE_POST = "post"
PUBLISHED_SOURCE_INGEST = "ingest"
PUBLISHED_SOURCE_PLACEHOLDER = "placeholder"
PUBLISHED_SOURCES = frozenset(
    {
        PUBLISHED_SOURCE_PAGE,
        PUBLISHED_SOURCE_FEED,
        PUBLISHED_SOURCE_FEED_UPDATED,
        PUBLISHED_SOURCE_LASTMOD,
        PUBLISHED_SOURCE_POST,
        PUBLISHED_SOURCE_INGEST,
        PUBLISHED_SOURCE_PLACEHOLDER,
    }
)


class Article(BaseModel):
    """1 件の記事を表す source-agnostic な正規化モデル。"""

    model_config = ConfigDict(frozen=True, extra="ignore")

    id: str
    title: str
    url: str
    summary_html: str
    author: str | None = None
    published: datetime
    feed_title: str
    feed_url: str
    # 発信者種別 (現状 Grok/X の account_class のみ。空 = 未分類)。author の限定子。
    account_class: str = ""
    # **この source が本物のタイトルを持つか** (2026-08-24)。X/Grok の投稿には
    # タイトルが無く、``title`` には投稿本文の先頭を入れている。日本語の投稿だと
    # 「日本語のタイトルは翻訳せず原題を使う」規則に当たって本文がそのまま見出しに
    # なっていた (実測 913 件中 286 件 = 31%)。False の source では生成見出しを使う。
    has_title: bool = True
    # Phase 3 (収集の深掘り): triage 前に先行抽出した本文 (trafilatura)。thin feed の
    # triage 精度向上のため、ここに本文があれば triage / 本処理がこれを優先利用する
    # (本処理での再抽出を回避)。通常の fetch 時点では None。
    body_text: str | None = None
    # ``published`` が source から得た実公開日でなく取込時刻の代用値か (2026-08-16)。
    # sitemap の lastmod 無し / HTML 一覧のように、取得時点で公開日が判らない経路が
    # True を立てる。**「published が信用できるか」を後段が判定できるようにするための旗**で、
    # これが無いと取込時刻と実公開日が区別できず、古い記事が「今日」として扱われる。
    published_is_placeholder: bool = False
    # ``published`` の出どころ (docs/article_time_contract.md T4、``PUBLISHED_SOURCES``)。
    # 空 = 不明 (経路が付けていない)。DB の ``articles.published_at_source`` へ保存される。
    published_source: str = ""
