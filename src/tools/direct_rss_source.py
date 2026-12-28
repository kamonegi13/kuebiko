"""Direct RSS / Atom feed fetcher (Phase X-1)。

外部の feed 集約サービスを介さず HTTP で直接 RSS / Atom feed を fetch し、
Article に変換する。本パイプラインの主たる収集経路。

設計方針:
- ``ArticleSource`` Protocol 実装、既存 pipeline にそのまま挿入可能
- ``config/sources/feeds.yaml`` で feed list を宣言、site 固有 hardcode なし
- feedparser library で RSS 1.0 / 2.0 / Atom 1.0 を統一処理
- per-feed エラーは drop + log (1 feed 失敗で全体停止しない)
- async httpx で 並列 fetch、feedparser parse は to_thread で sync→async
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from collections import Counter, deque
from collections.abc import Callable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlsplit, urlunsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import feedparser  # type: ignore[import-untyped]
import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.logging_config import get_logger
from src.sources import source_store
from src.tools.article_model import (
    PUBLISHED_SOURCE_FEED,
    PUBLISHED_SOURCE_FEED_UPDATED,
    PUBLISHED_SOURCE_INGEST,
    Article,
)
from src.tools.fetch_policy import FEED_ACCEPT, staged_get
from src.tools.hostile_fetch import register_tagged_url
from src.tools.rss_unseen_breakdown import compute_unseen_breakdown
from src.tools.source_fetch_outcome import SourceFetchOutcome
from src.tools.text_utils import strip_html
from src.tools.url_normalizer import url_hash
from src.tools.user_agent import bot_user_agent
from src.tools.wp_json_feed import looks_like_json, wp_json_entries

_log = get_logger(__name__)

DEFAULT_FEEDS_YAML = Path("config/sources/feeds.yaml")
# 礼儀正しい bot 識別は保つが、**運用者個人に辿れる URL は載せない** (2026-08-16)。
# UA は購読先すべてに毎回送られるため、識別子を載せると「誰が・どのソースを・どの周期で
# 購読しているか」= 収集網の構成が相手側のログに残る。収集対象を監視する立場では、
# これは秘匿すべき情報。sitemap/html-listing/source-discovery と同じ役割名だけの形に揃える。
DEFAULT_USER_AGENT = bot_user_agent("rss-fetcher")  # SSoT = src/tools/user_agent.py
DEFAULT_HTTP_TIMEOUT = 30.0
DEFAULT_PER_FEED_LIMIT = 50
DEFAULT_CONCURRENT_FEEDS = 8
# 未見でもこれより古い published は返さない。新規 feed 追加時の過去記事流入と、
# dedup 記憶 purge 後の恒常掲載 URL 再出現を防ぐ (P0 収集飢餓修正の安全弁)。
DEFAULT_UNSEEN_MAX_AGE_DAYS = 14

# 公平枠の feed 巡回順 (既定 rotate: feed 名順の開始位置を epoch 時で max_count ずつ回す)。
#   oldest / name は比較テスト用の純粋関数モードのみ維持。
FAIR_ORDER_ROTATE = "rotate"
FAIR_ORDER_OLDEST = "oldest"
FAIR_ORDER_NAME = "name"
_SECONDS_PER_HOUR = 3600

# seen 済み url_hash の集合を返すバルク照合 (P0: 未見選別を切り詰めの前に行うための DI。
# tools/ 層は DB 非依存を保ち、呼び出し側が dedup repo のメソッドを注入する)。
SeenHashFilter = Callable[[Sequence[str]], AbstractSet[str]]


# JB-06: fragment を項目の識別子に使う feed (GCP Security Bulletins 等) で
# link に足すクエリパラメータ名。url_normalizer / url_hash を変えずに区別する。
FRAGMENT_ITEM_PARAM = "kb_item"


class FeedDef(BaseModel):
    """1 feed の定義。"""

    model_config = ConfigDict(frozen=True, extra="ignore")

    name: str
    url: str
    enabled: bool = True
    folder: str = ""
    # 取得ポリシーの印 (任意)。"hostile" = 敵対的 host として厳しめに取る
    # (src/tools/hostile_fetch.py、HOSTILE_FETCH_POLICY=1 で適用)。既定は host の自動分類に任せる。
    fetch_profile: Literal["default", "hostile"] = "default"
    # 時間帯の無い pubDate をこの時間帯で読む (任意、IANA 名)。iThome は台湾時間を時間帯なしで
    # 出し、UTC とみなされて約 8 時間未来になっていた (2026-11-20、11-19 監査 D2 P1-8b)
    published_tz: str | None = None
    # 除外する記事 URL の正規表現 (任意)。FDD /in_the_news/ のような外部転載リンク等を弾く。
    url_exclude_pattern: str | None = None
    # URL の #fragment を項目 ID として保持する (JB-06: GCP Security Bulletins 等)。
    keep_fragment: bool = False

    @field_validator("published_tz")
    @classmethod
    def _valid_tz(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as e:
            raise ValueError(f"不明な時間帯: {value}") from e
        return value

    @field_validator("url_exclude_pattern")
    @classmethod
    def _valid_exclude_pattern(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        try:
            re.compile(value)
        except re.error as e:
            raise ValueError(f"不正な url_exclude_pattern: {value}") from e
        return value


class FeedsConfig(BaseModel):
    """``config/sources/feeds.yaml`` の root schema。"""

    model_config = ConfigDict(extra="forbid")

    feeds: list[FeedDef] = Field(default_factory=list)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def order_feeds_for_selection(
    by_feed: dict[str, list[Article]],
    *,
    mode: str,
    max_count: int,
    now: datetime,
) -> list[str]:
    """公平枠 round-robin の feed 巡回順を決定論に返す (各 feed の list は新しい順)。

    feed 数が max_count を超える (キャッチアップ時) と先頭 max_count feed だけが
    1 周目で枠を取り切るため、固定の名前順だと末尾 feed が恒常的に 0 件になる。
    ``rotate`` は開始位置を epoch 時 × max_count で進め、1 周ごとに別の feed 群が先頭に来る
    (状態不要・同じ時刻なら同じ順)。``oldest`` は最古の未見が古い feed を先頭にするが、
    feed 内は新しい順に取るため最古の未見が残り続け、同じ feed が居座る病理がある
    (2026-10-31 の再現で rotate より悪化)。
    """
    names = sorted(by_feed)
    if mode == FAIR_ORDER_NAME or not names:
        return names
    if mode == FAIR_ORDER_OLDEST:
        return sorted(names, key=lambda n: (min(_aware(a.published) for a in by_feed[n]), n))
    hour_index = int(now.timestamp() // _SECONDS_PER_HOUR)
    offset = (hour_index * max_count) % len(names)
    return names[offset:] + names[:offset]


def load_feeds_config(path: Path | None = None) -> FeedsConfig:
    """feed list を load。

    runtime SSoT は config_store (DB)。yaml は seed 専用。``path`` 明示時のみ yaml を
    直読みする (テスト / seed)。flag 分岐の詳細は ``src/sources/source_store.py``。
    """
    entries = source_store.load_entries("rss", path=path)
    return FeedsConfig.model_validate({"feeds": entries})


@dataclass(frozen=True)
class FetchResult:
    """1 feed の fetch 結果 (debug 用)。"""

    feed: FeedDef
    articles: list[Article]
    error: str | None = None
    # どの段で取得できたか (fetch_policy)。"browser" = bot UA がブロックされ
    # エスカレーションで取得した feed (WAF 側の方針変化の観測点)
    stage: str = "bot"
    newest_item_at: str | None = None
    items_offered: int = 0
    items_distinct: int = 0
    last_http_status: int | None = None


#: pubDate の末尾の時間帯 (Z・±hh:mm・GMT/UTC/略号)。無ければ時間帯なし
_TZ_SUFFIX = re.compile(r"(Z|[+-]\d{2}:?\d{2}|\b[A-Z]{2,5})\s*$")


def _parse_published(entry: dict[str, Any], tz: str | None) -> datetime:
    """公開日時: published_parsed > updated_parsed > now。"""
    return _parse_published_with_source(entry, tz)[0]


def _parse_published_with_source(entry: dict[str, Any], tz: str | None) -> tuple[datetime, str]:
    """``_parse_published`` + 出どころ (feed / feed_updated / ingest、T4)。

    feedparser は時間帯の無い日付を UTC とみなす。feed に ``published_tz`` があり、生の
    文字列に時間帯が無いときだけ、その時間帯の時刻として読み直す。
    """
    for parsed_key, raw_key, source in (
        ("published_parsed", "published", PUBLISHED_SOURCE_FEED),
        ("updated_parsed", "updated", PUBLISHED_SOURCE_FEED_UPDATED),
    ):
        st = entry.get(parsed_key)
        if not st:
            continue
        naive = datetime(*st[:6])
        raw = str(entry.get(raw_key) or "").strip()
        if tz and raw and not _TZ_SUFFIX.search(raw):
            return naive.replace(tzinfo=ZoneInfo(tz)).astimezone(UTC), source
        return naive.replace(tzinfo=UTC), source
    return datetime.now(UTC), PUBLISHED_SOURCE_INGEST


def _rewrite_fragment_link(link: str) -> tuple[str, bool]:
    """``keep_fragment`` 用の URL 書き換え: ``#frag`` を ``kb_item=<frag>`` に写し断片も残す。"""
    parts = urlsplit(link)
    if not parts.fragment:
        return link, False
    param = f"{FRAGMENT_ITEM_PARAM}={quote(parts.fragment, safe='')}"
    new_query = f"{parts.query}&{param}" if parts.query else param
    return urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, parts.fragment)), True


def _entry_to_article(
    entry: dict[str, Any], feed: FeedDef, *, link_override: str | None = None
) -> Article | None:
    """feedparser entry を Article に変換。必須 field 欠落なら None。"""
    # link は title-only entry の場合 missing なので skip
    link = link_override if link_override is not None else (entry.get("link") or "")
    if not link:
        return None
    title = (entry.get("title") or "").strip() or "(no title)"

    # 本文: summary > content > description
    summary_html = ""
    if "summary" in entry:
        summary_html = entry["summary"] or ""
    elif "content" in entry and entry["content"]:
        summary_html = entry["content"][0].get("value", "") or ""
    elif "description" in entry:
        summary_html = entry["description"] or ""

    body_text: str | None = None
    if feed.keep_fragment:
        link, had_fragment = _rewrite_fragment_link(link)
        if had_fragment:
            body_text = strip_html(summary_html).strip() or title
            _log.info("rss_fragment_item_length", feed=feed.name, length=len(body_text))

    published, published_source = _parse_published_with_source(entry, feed.published_tz)

    # 著者
    author = entry.get("author") or None

    # ID: entry.id があれば使う、なければ URL の hash
    if entry.get("id"):
        article_id = f"rss:{entry['id']}"
    else:
        url_hash_short = hashlib.sha1(link.encode("utf-8")).hexdigest()[:16]  # noqa: S324
        article_id = f"rss:{url_hash_short}"

    return Article(
        id=article_id,
        title=title,
        url=link,
        summary_html=summary_html,
        body_text=body_text,
        author=author,
        published=published,
        published_source=published_source,
        feed_title=feed.name,
        feed_url=feed.url,
    )


# 公開時刻が取得時刻よりこれを超えて未来の記事は published_future に数える。
_FUTURE_PUBLISHED_TOLERANCE = timedelta(hours=1)


def log_future_published(
    feed: FeedDef, articles: Sequence[Article], *, now: datetime | None = None
) -> int:
    """取得時刻より 1 時間超未来の公開時刻を数えてログに残す (値は変えない)。

    時間帯の無い feed の時刻を UTC とみなして未来日になる件の観測用
    (docs/article_time_contract.md T3)。補正は後の判断。本文は出さない。
    """
    base = now or datetime.now(UTC)
    diffs = [
        (_aware(a.published) - base).total_seconds() / 3600
        for a in articles
        if _aware(a.published) - base > _FUTURE_PUBLISHED_TOLERANCE
    ]
    if not diffs:
        return 0
    _log.info(
        "published_future",
        feed=feed.name,
        count=len(diffs),
        max_diff_hours=round(max(diffs), 1),
    )
    return len(diffs)


def _pick_link(entry: Mapping[str, Any], counts: Mapping[str, int]) -> str:
    """JB-07: 重複する link や /category/・/tag/ の link は同ホストの URL guid に置き換える。"""
    link = str(entry.get("link") or "").strip()
    if not link:
        return ""
    parts = urlsplit(link)
    non_unique = counts.get(link, 0) >= 2 or "/category/" in parts.path or "/tag/" in parts.path
    if not non_unique:
        return link
    guid = str(entry.get("id") or "").strip()
    if not guid or guid == link:
        return link
    guid_parts = urlsplit(guid)
    if guid_parts.scheme in ("http", "https") and guid_parts.netloc.lower() == parts.netloc.lower():
        return guid
    return link


async def _fetch_one_feed(
    client: httpx.AsyncClient,
    feed: FeedDef,
    per_feed_limit: int = DEFAULT_PER_FEED_LIMIT,
    user_agent: str = DEFAULT_USER_AGENT,
) -> FetchResult:
    """1 feed を fetch + parse、Article list を返す。

    取得は fetch_policy の段階的エスカレーション (bot UA → ブロック時のみブラウザ UA)。
    プレビュー経路と同じポリシーを共有する (2026-08-01: 経路分岐でプレビューだけ
    成功し本番が 403 で連続失敗する事故の根治)。
    """
    stage = "bot"
    try:
        r, stage = await staged_get(
            client,
            feed.url,
            identity=user_agent,
            accept=FEED_ACCEPT,
            source_profile=feed.fetch_profile,
        )
        r.raise_for_status()
    except httpx.HTTPError as e:
        status_code = e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None
        _log.warning("rss_feed_http_error", feed=feed.name, url=feed.url, error=str(e))
        return FetchResult(
            feed=feed,
            articles=[],
            error=f"http: {e}",
            stage=stage,
            last_http_status=status_code,
        )

    # RSS が Cloudflare 等で取れず REST API だけ開いているサイト (WordPress) は、購読 URL に
    # /wp-json/wp/v2/posts を指定できる。応答が JSON のときだけ変換し、それ以外は従来どおり。
    entries: list[Any] | None = wp_json_entries(r.content) if looks_like_json(r.content) else None
    if entries is None:
        # feedparser は sync なので to_thread で wrap
        try:
            parsed = await asyncio.to_thread(feedparser.parse, r.content)
        except Exception as e:  # noqa: BLE001
            _log.warning("rss_feed_parse_error", feed=feed.name, error=str(e))
            return FetchResult(feed=feed, articles=[], error=f"parse: {e}", stage=stage)

        # feedparser bozo flag: 構造的に不正な feed
        if parsed.get("bozo") and not parsed.entries:
            bozo_exc = parsed.get("bozo_exception", "")
            _log.warning("rss_feed_bozo_no_entries", feed=feed.name, error=str(bozo_exc))
            return FetchResult(feed=feed, articles=[], error=f"bozo: {bozo_exc}", stage=stage)
        entries = list(parsed.entries)

    exclude_re = re.compile(feed.url_exclude_pattern) if feed.url_exclude_pattern else None
    excluded_count = 0
    replaced_links = 0
    sliced = entries[:per_feed_limit]
    link_counts = Counter(str(e.get("link") or "").strip() for e in sliced if e.get("link"))
    articles: list[Article] = []
    for entry in sliced:
        raw_link = str(entry.get("link") or "").strip()
        picked_link = _pick_link(entry, link_counts)
        if picked_link and picked_link != raw_link:
            replaced_links += 1
        article = _entry_to_article(entry, feed, link_override=picked_link)
        if article is None:
            continue
        if exclude_re is not None and exclude_re.search(article.url):
            excluded_count += 1
            continue
        articles.append(article)
        if feed.fetch_profile == "hostile":
            register_tagged_url(
                article.url, anchor_url=feed.url
            )  # 記事 URL の本文取得に印を引き継ぐ

    if replaced_links:
        _log.info("rss_duplicate_links", feed=feed.name, n=replaced_links)
    if excluded_count:
        _log.info(
            "rss_feed_url_excluded",
            feed=feed.name,
            excluded_count=excluded_count,
            pattern=feed.url_exclude_pattern,
        )

    dated = [a.published for a in articles if a.published_source != PUBLISHED_SOURCE_INGEST]
    newest_iso = max(_aware(dt) for dt in dated).isoformat() if dated else None
    items_offered = len(articles)
    items_distinct = len({url_hash(a.url) for a in articles})
    log_future_published(feed, articles)
    _log.info(
        "rss_feed_fetched",
        feed=feed.name,
        url=feed.url,
        entry_count=len(entries),
        article_count=len(articles),
        stage=stage,
    )
    return FetchResult(
        feed=feed,
        articles=articles,
        stage=stage,
        newest_item_at=newest_iso,
        items_offered=items_offered,
        items_distinct=items_distinct,
        last_http_status=r.status_code,
    )


class DirectRssSource:
    """``ArticleSource`` Protocol 実装、複数 RSS / Atom feed を直接 fetch。"""

    def __init__(
        self,
        feeds: list[FeedDef],
        *,
        http_timeout: float = DEFAULT_HTTP_TIMEOUT,
        per_feed_limit: int = DEFAULT_PER_FEED_LIMIT,
        concurrent_feeds: int = DEFAULT_CONCURRENT_FEEDS,
        user_agent: str = DEFAULT_USER_AGENT,
        seen_hash_filter: SeenHashFilter | None = None,
        unseen_max_age_days: int = DEFAULT_UNSEEN_MAX_AGE_DAYS,
    ) -> None:
        self._feeds = [f for f in feeds if f.enabled]
        self._timeout = http_timeout
        self._per_feed_limit = per_feed_limit
        self._concurrent = concurrent_feeds
        self._user_agent = user_agent
        self._seen_filter = seen_hash_filter
        self._unseen_max_age = timedelta(days=unseen_max_age_days)
        # 直近 fetch の per-feed 結果 (feed 死活検知が読む。fetch 前は空)
        self.last_results: tuple[FetchResult, ...] = ()

    async def fetch(self, max_count: int) -> list[Article]:
        """全 feed を並列 fetch、**未見記事のみ**が max_count を競う (P0 収集飢餓修正)。

        旧実装は全 feed 混合 pool を published 降順 top-N に切ってから下流で dedup して
        いたため、pool の ~97% を占める既知記事との recency 競争で、低頻度/バッチ日付
        feed (CISA advisories 等) の未見記事が構造的に飢餓した。ここでは
        seen 済み URL の除外 → 鮮度ガード → per-feed 公平枠 の順で選抜する。
        ``seen_hash_filter`` 未指定時 (テスト/独立利用) は旧挙動。
        """
        if not self._feeds:
            _log.info("rss_source_no_feeds")
            return []

        semaphore = asyncio.Semaphore(self._concurrent)
        # ヘッダは fetch_policy が per-request で組む (Accept の */* フォールバック含む)。
        # bot UA がブロックされた feed だけブラウザ UA へエスカレーションする
        async with httpx.AsyncClient(timeout=self._timeout, follow_redirects=True) as client:

            async def _bounded_fetch(feed: FeedDef) -> FetchResult:
                async with semaphore:
                    return await _fetch_one_feed(
                        client, feed, self._per_feed_limit, user_agent=self._user_agent
                    )

            results = await asyncio.gather(*[_bounded_fetch(f) for f in self._feeds])

        all_articles: list[Article] = []
        error_count = 0
        for r in results:
            if r.error:
                error_count += 1
            all_articles.extend(r.articles)
        self.last_results = tuple(results)

        if self._seen_filter is None:
            # 旧挙動 (テスト/独立利用): published 降順 top-N
            all_articles.sort(key=lambda a: a.published, reverse=True)
            truncated = all_articles[:max_count]
            _log.info(
                "rss_source_fetch_complete",
                feeds_total=len(self._feeds),
                feeds_failed=error_count,
                articles_total=len(all_articles),
                articles_returned=len(truncated),
                max_count=max_count,
            )
            return truncated

        selected, stats = self._select_unseen_fair(all_articles, max_count)
        _log.info(
            "rss_source_fetch_complete",
            feeds_total=len(self._feeds),
            feeds_failed=error_count,
            articles_total=len(all_articles),
            articles_returned=len(selected),
            max_count=max_count,
            **stats,
        )
        return selected

    def last_fetch_health(self) -> list[SourceFetchOutcome]:
        """直近 fetch の per-feed 死活 (transport 横断 seam、2026-08-02)。

        RSS の「行為の成立」は取得 + parse まで — entry 0 件は「ソースが 0 件提示した」
        という観測であって失敗ではない (feedparser は汎用パーサなので、自前 selector を
        使う html_scraper/sitemap とは境界が違う。src/tools/source_fetch_outcome.py 参照)。
        """
        return [
            SourceFetchOutcome(
                source_key=r.feed.url,
                name=r.feed.name,
                ok=r.error is None,
                item_count=len(r.articles),
                error=r.error or "",
                newest_item_at=r.newest_item_at,
                items_offered=r.items_offered,
                items_distinct=r.items_distinct,
                last_http_status=r.last_http_status,
            )
            for r in self.last_results
        ]

    def _log_unseen_breakdown(
        self,
        unseen_by_feed: dict[str, tuple[Article, ...]],
        selected: list[Article],
        now: datetime,
    ) -> None:
        """未見プールの年齢別・feed 別の内訳を 1 行で記録 (選抜は変えない、失敗しても止めない)。"""
        try:
            b = compute_unseen_breakdown(
                unseen_by_feed, selected, per_feed_limit=self._per_feed_limit, now=now
            )
            _log.info(
                "rss_unseen_breakdown",
                unseen_total=sum(len(v) for v in unseen_by_feed.values()),
                selected_total=len(selected),
                unseen_by_age=dict(b.unseen_by_age),
                selected_by_age=dict(b.selected_by_age),
                top_feeds=[
                    {"feed": e.feed, "unseen": e.unseen, "oldest_age_h": e.oldest_age_hours}
                    for e in b.top_feeds
                ],
                feeds_at_per_feed_limit=b.feeds_at_per_feed_limit,
                per_feed_limit=self._per_feed_limit,
            )
        except Exception as exc:
            _log.warning("rss_unseen_breakdown_failed", error_type=type(exc).__name__)

    def _select_unseen_fair(
        self,
        pool: list[Article],
        max_count: int,
        *,
        now: datetime | None = None,
        order_mode: str | None = None,
    ) -> tuple[list[Article], dict[str, int]]:
        """未見選別 → 鮮度ガード → per-feed 公平枠 (round-robin) の決定論選抜。

        公平枠: 未見数が max_count を超えるキャッチアップ時も、feed ごとに新しい順で
        1 件ずつ round-robin 採用する。単一の高頻度 feed が枠を独占して他 feed を
        飢餓させない (バースト時も全 feed に代表権)。選外の未見記事は seen 登録されない
        ため次 run で再候補になる (恒久ロストしない)。feed の巡回順は
        ``order_feeds_for_selection`` (既定 rotate)。
        """
        assert self._seen_filter is not None
        hashes = [url_hash(a.url) for a in pool]
        seen = self._seen_filter(hashes) if hashes else frozenset()
        now = now or datetime.now(UTC)
        cutoff = now - self._unseen_max_age

        batch: set[str] = set()
        fresh_unseen: list[Article] = []
        age_excluded = 0
        for article, h in zip(pool, hashes, strict=True):
            if h in seen or h in batch:
                continue
            batch.add(h)
            published = (
                article.published
                if article.published.tzinfo
                else article.published.replace(tzinfo=UTC)
            )
            if published < cutoff:
                age_excluded += 1
                continue
            fresh_unseen.append(article)

        by_feed: dict[str, list[Article]] = {}
        for article in fresh_unseen:
            by_feed.setdefault(article.feed_title, []).append(article)
        for lst in by_feed.values():
            lst.sort(key=lambda a: a.published, reverse=True)
        # 選抜は by_feed の lst を pop するため、記録用に選抜前の写しを持つ (記録のみ)
        unseen_by_feed = {n: tuple(lst) for n, lst in by_feed.items()}

        selected: list[Article] = []
        mode = order_mode or FAIR_ORDER_ROTATE
        feed_order = order_feeds_for_selection(by_feed, mode=mode, max_count=max_count, now=now)
        queues = deque((n, by_feed[n]) for n in feed_order)  # 決定論
        while queues and len(selected) < max_count:
            name, lst = queues.popleft()
            selected.append(lst.pop(0))
            if lst:
                queues.append((name, lst))
        selected.sort(key=lambda a: a.published, reverse=True)
        self._log_unseen_breakdown(unseen_by_feed, selected, now)

        stats = {
            "pool_seen": len(seen & set(hashes)),
            "pool_unseen_fresh": len(fresh_unseen),
            "age_excluded": age_excluded,
            "feeds_with_unseen": len(by_feed),
        }
        return selected, stats


__all__: list[str] = [
    "DirectRssSource",
    "FeedDef",
    "FeedsConfig",
    "FetchResult",
    "load_feeds_config",
]
