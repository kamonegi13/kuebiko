"""公開ニュース API (Tier0 = 匿名で読める唯一の読み物)。

**内部の `/api/v1/eventnews` を公開面へ流用しない**。あちらは分析者向けで、原記事の
要約・本文冒頭・判定メタデータまで返す。公開面はそれらを出してはいけないので、
「何を返さないか」を型と関門で固定できるよう別 API として持つ。

守る契約 (`tests/unit/test_public_news_api.py` が固定する):

1. **出版社の本文を返さない** — ``articles.body`` / ``body_ja`` は trafilatura で
   抽出した**原記事そのもの**であり、公開すれば再配布になる。CLAUDE.md §10 が
   robots.txt を無視する根拠を「配信は要約 + 引用 URL のみ」に置いているため、
   ここを破るとその前提ごと崩れる。
   一方 ``articles.summary`` は **kuebiko の LLM が書いた要約**で、§9 が明示的に
   認めている「要約と引用 URL に留める」そのもの。こちらは返してよい
2. **出典を必ず付ける** — 生成本文の有無に関わらず、媒体名と原記事 URL を返す。
   出典の無い項目は返さない
3. **high のみ** — 公開するのは重要度 high の事象だけ (2026-08-25 利用者判断)
4. **自前の重複判定を尊重する** — 全メンバーが ``skipped_duplicate`` で生成本文も
   無い事象は公開しない。dedup が「既に収集済みの重複」と判定したものを単独記事と
   して出すと、同じ事案を二重掲載することになる (実測 43 事象)
5. GET のみ
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Response

from src.cti.geocoder import Geocoder
from src.cti.source_basis import classify_source_tier
from src.eventnews import version_diff
from src.eventnews.citation_order import (
    citation_order,
    clear_removed_source_indices,
    present_citation_indices,
)
from src.eventnews.discrepancy_view import split_absence_rows
from src.eventnews.models import UPDATE_DRIVER_TYPES
from src.export.public_safety_query import (
    MaskSpec,
    is_event_public_safe,
    mark_public_safe_applied,
    public_mask_spec_for_articles,
    public_mask_specs_for_events,
    public_purge_epoch,
    scrub_public_payload,
)
from src.storage.repo_eventnews import EventItemRecord, EventUpdateMark, ImportanceRule
from src.storage.run_history import RunHistoryRepository

# カテゴリのグループ定義は記事側 facet と **同じものを使う** (グループの中身を
# 2 箇所に持つと必ずずれる)。公開面に出す 4 つだけを ``PUBLIC_CATEGORIES`` で選ぶ。
from src.ui.api.articles_feed import _CATEGORY_GROUPS  # noqa: PLC2701 — 分類の SSoT 共有
from src.ui.api.eventnews import related_payload
from src.ui.services.geo_cyber_map import _COUNTRIES_YAML, _yaml_display_map

public_news_api = APIRouter(prefix="/api/v1/public/news", tags=["public"])

# 公開する重要度と、重要度ごとの追加条件 (2026-08-31 に medium を開放)。
#
# ⭐ **medium は「統合記事が生成済み かつ 独立 2 媒体以上」のときだけ出す。**
# 生成済み medium は 84% が複数媒体で、生成済み high (24%) より突き合わせの
# 条件を満たしている — 既に作ってある 400 件強が見えていなかった。一方で
# medium を素通しすると 1 日 24 件 → 138 件になり、増えた分の 9 割が単独報の
# 要約になる。それは「事象単位で突き合わせた記事」から「収集の流し込み」への
# 変質で、この面を他と区別している性質そのものを薄める。
#
# ⭐ **high は単独報でも出す** (案 A)。重要だから 1 媒体でも知らせる、という
# 判断が既に働いた結果なので、突き合わせを条件にしない。medium にはその判断が
# 無いぶん条件を課す、という非対称は意図的なもの。
_PUBLIC_IMPORTANCES = ("high", "medium")
_PUBLIC_IMPORTANCE_RULES: dict[str, ImportanceRule] = {
    "medium": ImportanceRule(min_independent_sources=2, requires_news=True),
}


def _is_public(record: EventItemRecord) -> bool:
    """1 件が公開面に出せるか。**一覧・地図・詳細はすべてこの条件を通す。**

    一覧 (SQL) と詳細 (Python) で条件が分かれると、一覧に出ないものが直リンク
    では読める状態になる。判定は ``ImportanceRule`` 1 つから導く。
    """
    if record.merged_into:
        return False
    from src.cti.importance_tier import tier_consumer_enabled

    best_level = getattr(record.state, "best_level", None)
    if (
        tier_consumer_enabled("public")
        and best_level is not None
        and best_level <= 1
        and record.state.current_version > 0
    ):
        return True
    importance = record.state.importance
    if importance not in _PUBLIC_IMPORTANCES:
        return False
    rule = _PUBLIC_IMPORTANCE_RULES.get(importance)
    if rule is None:
        return True
    # ⚠ 生成の有無は **SQL 側と同じ列** (current_version) から見る。詳細だけ
    # 「版が 1 本でもあるか」で判定すると、列が古いときに一覧と食い違い、
    # 一覧に出ないものが直リンクで読める状態になる。
    return rule.allows(
        independent_sources=record.independent_sources,
        has_news=record.state.current_version > 0,
    )


_LIST_LIMIT_MAX = 60

# 公開サイトのカテゴリ (2026-12-21 実データ分布に基づき再編)。
# 旧 geopolitical は公開対象の 2% かつ非サイバー軍事記事が混ざるため独立枠から外し、
# 実務者の優先度が高く全体の 31% を占める「国内 (japan)」を先頭枠へ昇格。
PUBLIC_CATEGORIES: tuple[str, ...] = ("japan", "vuln", "incident_breach", "threat")

# 「注目」= **読み手が今いちばん知る必要がある事案**。
#
# 2026-08-25 に 2 度作り直した。
#   1. 新しい順          → その窓で最大の話題を 10 日中 7 日 逃していた
#   2. 媒体数順          → **報道量は注意の量であって重要性ではない** (利用者指摘)。
#      実測で日本関連は公開対象の 4.5%、一次情報 (政府・CERT) は 2.8% しかなく、
#      媒体数順ではまず選ばれない。英語圏で広く報じられる海外製品の脆弱性が並ぶ
#   3. **行動要度** (現行) → src/eventnews/urgency.py の配点で選ぶ。媒体数は使わない
FEATURED_WINDOW_HOURS = 72
# 静かな日に注目が空にならないよう、足りなければ窓を広げる
FEATURED_FALLBACK_HOURS = 24 * 7
FEATURED_COUNT = 3
# 採点する候補の上限。窓内の生成済み high は実測 28 件なので十分に余裕がある
_FEATURED_POOL_MAX = 200


# 記事 category → 公開カテゴリ key の逆引き (グループ定義から機械的に作る)。
# policy / geopolitical / other は空バッジ防止のため threat へ寄せる
# (タブ抽出は _CATEGORY_GROUPS のまま)。
_CONTENT_CATEGORIES: tuple[str, ...] = ("vuln", "incident_breach", "threat")
_CATEGORY_OF: dict[str, str] = {
    **{
        article_category: public_key
        for public_key in _CONTENT_CATEGORIES
        for article_category in _CATEGORY_GROUPS.get(public_key, [public_key])
    },
    "geopolitical": "threat",
    "policy": "threat",
    "other": "threat",
}


def _dominant_category(articles: dict[str, Any], member_ids: tuple[str, ...]) -> str:
    """事象の代表カテゴリ (構成記事の多数決)。該当が無ければ空文字。

    一覧のバッジに使う。同数のときは ``_CONTENT_CATEGORIES`` の並び順で決める
    (実行ごとに変わらないように)。
    """
    counts: dict[str, int] = {}
    for aid in member_ids:
        art = articles.get(aid)
        key = _CATEGORY_OF.get(str(getattr(art, "category", "") or "")) if art else None
        if key:
            counts[key] = counts.get(key, 0) + 1
    if not counts:
        return ""
    return max(counts, key=lambda k: (counts[k], -_CONTENT_CATEGORIES.index(k)))


def _categories_for(key: str) -> list[str] | None:
    """公開カテゴリ key → 記事 category の集合。未知の値は「絞らない」ではなく None。

    ``japan`` は記事カテゴリではなく被害国 ``JP`` で絞るため空リストを返す。
    """
    if key not in PUBLIC_CATEGORIES:
        return None
    if key == "japan":
        return []
    return list(_CATEGORY_GROUPS.get(key, [key]))


GENERATED_NOTE = "kuebiko が複数媒体の報道から生成した要約であり、原記事そのものではない"


def _repo() -> RunHistoryRepository:
    return RunHistoryRepository()


def _articles_by_ids(repo: RunHistoryRepository, ids: list[str]) -> dict[str, Any]:
    """一覧と詳細で同じ規則 (配信した行を優先) で article_id → 行を引く (P0-1)。"""
    return repo.get_articles_by_ids(ids, prefer_delivered=True)


def _is_duplicate_only(articles: dict[str, Any], member_ids: tuple[str, ...]) -> bool:
    """全メンバーが dedup で重複と判定されたか (契約 4)。

    ``skipped_duplicate`` / ``duplicate_of`` は「既に収集済みの記事と同じ事案」という自前の
    判定 (2026-10-02 以降、重複に当たった記事は status='posted' + duplicate_of で残る)。
    ``analysis_only`` (配信せず分析にだけ残した行、2026-10-30) も配信していない扱い — 分析専用の
    行だけの事象は公開しない (配信した行を 1 件でも含む事象は公開する)。
    生成本文があるなら複数媒体をまとめた読み物になっているので公開してよい。
    """
    known = [articles[a] for a in member_ids if a in articles]
    if not known:
        return True
    return all(
        getattr(a, "status", "") == "skipped_duplicate"
        or getattr(a, "duplicate_of", None)
        or getattr(a, "analysis_only", None)
        for a in known
    )


def _is_analysis_only_event(articles: dict[str, Any], member_ids: tuple[str, ...]) -> bool:
    """既知のメンバーが 1 件以上あり、全員が分析専用 (articles.analysis_only) か。"""
    known = [articles[a] for a in member_ids if a in articles]
    return bool(known) and all(getattr(a, "analysis_only", None) for a in known)


def _citations(
    repo: RunHistoryRepository,
    item_id: str,
    *,
    source_ids: Sequence[str] = (),
) -> list[dict[str, Any]]:
    """出典 (媒体名 + 原記事 URL)。**原記事の本文・要約は含めない**。

    CT-16: ``citation_order(source_ids, member_ids)`` の 1 始まり番号を割り当て、
    構成記事から抜けた id は欠番にして一覧に出さない。
    """
    members = repo.list_event_members(item_id)
    member_ids = [m.article_id for m in members]
    member_set = set(member_ids)
    ordered = citation_order(source_ids, member_ids)
    articles = _articles_by_ids(repo, member_ids)
    out: list[dict[str, Any]] = []
    for i, aid in enumerate(ordered, start=1):
        if aid not in member_set:
            continue
        art = articles.get(aid)
        # 出典は http(s) の URL だけ (相対パス等はリンク切れになる。全部外れたら 404、2026-11-28)
        if art is None or not str(art.url or "").lower().startswith(("http://", "https://")):
            continue
        feed_title = art.feed_title or ""
        out.append(
            {
                "index": i,
                "article_id": aid,
                "title": art.title,
                "url": art.url,
                "source": feed_title,
                "source_tier": classify_source_tier(
                    feed_title,
                    getattr(art, "feed_url", "") or "",
                    account_class=(getattr(art, "account_class", "") or ""),
                ),
                "published_at": art.published_at,
            }
        )
    return out


_FEATURED_TTL_SECONDS = 300.0
_featured_cache: dict[str, tuple[float, list[Any]]] = {}


def _featured_records(repo: RunHistoryRepository, common: dict[str, Any]) -> list[Any]:
    """注目枠。直近 72h の候補を **行動要度** で採点して上位を返す。

    採点には本文・CVSS・PIR が要るので SQL では順位を決められない。候補は窓内の
    生成済み high だけなので小さく (実測 28 事象 / 132 記事)、Python で採点できる。

    静かな日に空にならないよう、足りなければ窓を 7 日へ広げる。
    """
    # 採点は本文を読むので毎リクエストは走らせない (候補は 5 分あれば十分に新しい)
    cache_key = str(common.get("member_categories")) + "|" + str(common.get("member_country"))
    cached = _featured_cache.get(cache_key)
    if cached is not None and time.monotonic() - cached[0] < _FEATURED_TTL_SECONDS:
        return cached[1]

    now = datetime.now(UTC)
    scored: list[tuple[int, Any, frozenset[str]]] = []
    for hours in (FEATURED_WINDOW_HOURS, FEATURED_FALLBACK_HOURS):
        pool = repo.list_event_items(
            **common,
            has_news=True,
            since=now - timedelta(hours=hours),
            limit=_FEATURED_POOL_MAX,
        )
        scored = _score_pool(repo, pool, now=now)
        if len(scored) >= FEATURED_COUNT:
            break
    # 同点は新しい順 (順位に媒体数を混ぜない — 混ぜれば結局は量が決める)
    scored.sort(key=lambda t: (t[0], t[1].state.last_reported_at), reverse=True)
    # 同一 CVE で注目 3 枠が埋まらないよう多様性ガードを掛ける (1 CVE につき最大 1 枠)
    picked: list[Any] = []
    seen_cves: set[str] = set()
    deferred: list[Any] = []
    for _, record, cves in scored:
        if len(picked) >= FEATURED_COUNT:
            break
        if cves and (cves & seen_cves):
            deferred.append(record)
            continue
        picked.append(record)
        seen_cves |= cves
    if len(picked) < FEATURED_COUNT:
        picked.extend(deferred[: FEATURED_COUNT - len(picked)])
    _featured_cache[cache_key] = (time.monotonic(), picked)
    return picked


def _score_pool(
    repo: RunHistoryRepository, pool: list[Any], *, now: datetime | None = None
) -> list[tuple[int, Any, frozenset[str]]]:
    """候補を行動要度で採点する (まとめ記事は落とす)。"""
    from src.eventnews.urgency import is_excluded_category, urgency_score
    from src.tools.nvd_client import get_cvss

    ids = [a for r in pool for a in r.state.member_ids]
    if not ids:
        return []
    articles = _articles_by_ids(repo, ids)
    bodies = repo.get_article_bodies(ids)
    fresh_cutoff = (now or datetime.now(UTC)) - timedelta(hours=24)
    out: list[tuple[int, Any, frozenset[str]]] = []
    for record in pool:
        members = [articles[a] for a in record.state.member_ids if a in articles]
        if is_excluded_category(members):
            continue
        text = " ".join(
            (bodies.get(a, "") or "") + " " + ((articles[a].title if a in articles else "") or "")
            for a in record.state.member_ids
        )
        per_article = repo.count_entities_for_articles(list(record.state.member_ids))
        cves = list((per_article.get("cve") or {}).keys())
        scores = [hit[0] for c in cves if (hit := get_cvss(c))]
        score = urgency_score(
            text=text,
            max_cvss=max(scores) if scores else 0.0,
            japan_related=any(
                (getattr(m, "victim_country_iso", "") or "") == "JP"
                or (getattr(m, "posted_channel", "") or "") == "japan_watch"
                for m in members
            ),
            ransomware=any(getattr(m, "is_ransomware", 0) for m in members),
            pir_count=len(per_article.get("pir") or {}),
        )
        # 24h 以内の新着に +1 の鮮度加点 (同程度の行動要度なら当日の重要事案を優先)
        last_at = record.state.last_reported_at
        if last_at.tzinfo is None:
            last_at = last_at.replace(tzinfo=UTC)
        if last_at >= fresh_cutoff:
            score += 1
        out.append((score, record, frozenset(c.upper() for c in cves)))
    return out


def _public_citation(citation: dict[str, Any]) -> dict[str, Any]:
    """公開する出典の形 (内部 id は落とす)。"""
    return {k: v for k, v in citation.items() if k != "article_id"}


def _revisions(repo: RunHistoryRepository, versions: Sequence[Any]) -> list[dict[str, Any]]:
    """続報で本文が書き直された経緯 (古い順)。

    ``new_facts_json`` が空の版は **プロンプト改訂に伴う遡及再生成** であって
    続報ではない。ここに混ぜると「更新」と称して中身が変わっていない項目が並ぶ。
    """
    # 並びの鍵は生成時刻 (画面に出すのも同じ時刻)。版番号順とは一致しないことがある
    merges = [
        v
        for v in sorted(versions, key=lambda x: x.generated_at)
        if v.version > 1 and _has_new_facts(v.new_facts_json)
    ]
    if not merges:
        return []
    article_ids = [
        aid
        for aid in (version_diff.contributing_article_id(v.new_facts_json) for v in merges)
        if aid
    ]
    # 型別に 1 クエリずつ (既存 helper を使い回す — 新しい SQL を増やさない)
    entities: dict[str, list[tuple[str, str]]] = {}
    for entity_type in UPDATE_DRIVER_TYPES:
        for aid, values in repo.entities_for_articles(article_ids, entity_type=entity_type).items():
            entities.setdefault(aid, []).extend((entity_type, v) for v in values)
    articles = _articles_by_ids(repo, article_ids) if article_ids else {}
    out: list[dict[str, Any]] = []
    for v in merges:
        aid = version_diff.contributing_article_id(v.new_facts_json) or ""
        article = articles.get(aid)
        out.append(
            {
                "at": v.generated_at.isoformat(),
                "added": version_diff.resolve_additions(v.new_facts_json, entities.get(aid, ())),
                "note": version_diff.corroboration_note(v.new_facts_json),
                # 事象が初めて持った数値 (割合と日付は含めない — 大半が公開日で新事実ではない)
                "quantities": version_diff.new_quantities(v.new_facts_json),
                # どの媒体の続報で書き直したか (本文は返さない — 契約どおり)
                "source": (getattr(article, "feed_title", "") or "") if article else "",
                "url": (getattr(article, "url", "") or "") if article else "",
            }
        )
    return out


def _has_new_facts(new_facts_json: str) -> bool:
    """その版が「合流で持ち込まれた新事実」を伴って作られたか。

    空 (``[]``) は初回生成か遡及再生成。**続報ではない**。
    """
    return (new_facts_json or "").strip() not in ("", "[]", "{}", "null")


def _update_badge(mark: EventUpdateMark | None) -> dict[str, Any]:
    """続報の状態を表示用の 3 値に畳む。

    - ``rewritten``: 新事実で本文を作り直した (差分を出せる)
    - ``follow_up``: 他媒体が同じ内容を報じた (裏取りが増えただけ・本文は不変)
    - ``None``: 初報のまま

    区別する理由: 「更新」と出したのに本文が 1 字も変わっていないと、読み手は
    差分を探して見つけられない。**内容が変わったときだけ「更新」を名乗る**。
    """
    if mark is None:
        return {"update_kind": None, "updated_at": None, "follow_up_sources": 0}
    if mark.rewritten_at is not None:
        return {
            "update_kind": "rewritten",
            "updated_at": mark.rewritten_at.isoformat(),
            "follow_up_sources": mark.follow_up_sources,
        }
    if mark.follow_up_sources > 0:
        return {
            "update_kind": "follow_up",
            "updated_at": None,
            "follow_up_sources": mark.follow_up_sources,
        }
    return {"update_kind": None, "updated_at": None, "follow_up_sources": 0}


@public_news_api.get("")
def list_public_news(
    response: Response = None,  # type: ignore[assignment]
    limit: int = 30,
    offset: int = 0,
    search: str | None = None,
    category: str | None = None,
    country: str | None = None,
    featured: bool = False,
) -> dict[str, Any]:
    """公開ニュース一覧 (high のみ、新しい順)。

    冒頭テキストは統合済みなら生成本文の BLUF、単独報なら **kuebiko が書いた要約**。
    出版社の本文 (``body`` / ``body_ja``) は決して返さない。

    ``country`` は被害国 ISO (地図からの遷移)。``category`` は ``PUBLIC_CATEGORIES``
    のいずれか。``featured`` は「注目」枠で、
    複数媒体が報じ かつ 統合本文を持つ事象に絞る。どちらも **LIMIT より前**に効く。
    """
    # 未知のカテゴリで **絞らない** にすると綴り違いが全件表示になり気付けない。
    # 明示的に弾く (2026-08-25: `?category=policy` が全件を返していた)。
    categories = _categories_for(category) if category else None
    if category and categories is None:
        raise HTTPException(status_code=404, detail="unknown category")
    member_country = (country or "").strip().upper() or None
    if category == "japan":
        categories = None
        member_country = member_country or "JP"

    repo = _repo()
    term = (search or "").strip()
    search_item_ids = repo.search_event_versions(term) if term else None
    from src.cti.importance_tier import tier_consumer_enabled

    promote_level = 1 if tier_consumer_enabled("public") else None
    common: dict[str, Any] = {
        "origin": "live",
        "importances": list(_PUBLIC_IMPORTANCES),
        "importance_rules": _PUBLIC_IMPORTANCE_RULES,
        "promote_level": promote_level,
        "exclude_merged": True,
        # **LIMIT より前**に効かせる (取得後の間引きはページングを壊す)
        "exclude_duplicate_only": True,
        "member_categories": categories,
        # 地図から国を選んだときの絞り込み (被害国 ISO) または国内タブ (JP)
        "member_country": member_country,
        "search_item_ids": search_item_ids,
    }
    if featured:
        records = _featured_records(repo, common)
    else:
        records = repo.list_event_items(
            **common,
            limit=min(max(limit, 1), _LIST_LIMIT_MAX),
            offset=max(0, offset),
        )
    versions = repo.latest_event_versions([r.state.item_id for r in records])
    marks = repo.event_update_marks([r.state.item_id for r in records])
    all_member_ids = [a for r in records for a in r.state.member_ids]
    articles = _articles_by_ids(repo, all_member_ids)
    specs = public_mask_specs_for_events(
        repo, {r.state.item_id: r.state.member_ids for r in records}
    )
    items: list[dict[str, Any]] = []
    for r in records:
        latest = versions.get(r.state.item_id)
        source_ids = getattr(latest, "source_ids", ()) if latest is not None else ()
        citations = _citations(repo, r.state.item_id, source_ids=source_ids)
        if not citations:
            continue  # 出典を示せない項目は公開しない (契約 2)
        if latest is not None:
            body = json.loads(latest.body_json) if latest.body_json else {}
            headline = latest.headline
            summary = str(body.get("bluf", ""))
        else:
            # 単独報: 見出しは原題、要約は **kuebiko が書いたもの** (契約 1)。
            # ``ArticleRecord`` は body を持たないので、ここから本文が漏れることはない。
            headline = citations[0]["title"]
            first = articles.get(str(citations[0]["article_id"]))
            summary = (getattr(first, "summary", "") or "") if first else ""
        item: dict[str, Any] = {
            "id": r.state.item_id,
            "headline": headline,
            "summary": summary,
            # 一覧のバッジ用。読み手が最初に見るのは「何の話か」であって媒体数ではない
            "category": _dominant_category(articles, r.state.member_ids),
            "generated": latest is not None,
            "sources": len(citations),
            "independent_sources": r.independent_sources,
            # published_at は **最終報の時刻** (並びの鍵と一致させる)。ただし
            # これだけでは初報と続報が見分けられないので、初報時刻と続報の種類を
            # 併せて返し、表示側でバッジにする (2026-08-27 利用者指摘)。
            "published_at": r.state.last_reported_at.isoformat(),
            "first_reported_at": r.state.first_reported_at.isoformat(),
            **_update_badge(marks.get(r.state.item_id)),
            "citations": [_public_citation(c) for c in citations[:3]],
        }
        spec = specs.get(r.state.item_id, MaskSpec())
        if spec.active:
            item = scrub_public_payload(item, spec.forbidden, protected_names=spec.protected)
        # C2 検索漏洩防止: マスク後の公開テキストに検索語が残らない事象は返さない
        if term and spec.active:
            low_term = term.lower()
            hay = f"{item['headline']} {item['summary']}".lower()
            if low_term not in hay:
                continue
        items.append(item)
    mark_public_safe_applied(response)
    return {"items": items, "note": GENERATED_NOTE, "categories": list(PUBLIC_CATEGORIES)}


# 地図の集計はやや重い (公開対象の全事象を走査) ので短 TTL を挟む (epoch 込みで即時失効)。
_MAP_TTL_SECONDS = 300.0
_map_cache: dict[tuple[int, int], tuple[float, dict[str, Any]]] = {}


@public_news_api.get("/map")
def get_public_map(
    response: Response = None,  # type: ignore[assignment]
    days: int = 30,
) -> dict[str, Any]:
    """公開ニュースの **被害国** 分布。

    ⚠ 分析画面の脅威マップ (`/api/v1/geo/*`) を公開へ流用しない。あちらは
    アクター帰属と意図 (Diamond Model) の層を重ねており、**報道された事実ではなく
    kuebiko の分析判断**を含む。公開面は根拠の連鎖を示せないので出さない。

    ⚠ **母集団を記事一覧と一致させる**。別母集団だと「地図は 592 件なのに記事は
    30 件」と食い違い、読み手が混乱する。ここは公開対象 (high・重複判定のみを除く)
    と同じ集合だけを数える。

    ⚠ **地図は収集網の観測であって世界ではない**。国が特定できなかった件数を必ず
    併せて返す (実測では公開対象の 56% に国が付いていない)。読み手が「これが世界の
    実態」と読むのを防ぐのは、割合を隠さないことでしかできない。
    """
    repo = _repo()
    window = max(1, min(365, days))
    epoch = public_purge_epoch(db_path=repo.db_path)
    cache_key = (window, epoch)
    now = time.monotonic()
    cached = _map_cache.get(cache_key)
    if cached is not None and now - cached[0] < _MAP_TTL_SECONDS:
        mark_public_safe_applied(response)
        return cached[1]

    from src.cti.importance_tier import tier_consumer_enabled

    since = datetime.now(UTC) - timedelta(days=window)
    records = repo.list_event_items(
        origin="live",
        importances=list(_PUBLIC_IMPORTANCES),
        importance_rules=_PUBLIC_IMPORTANCE_RULES,
        promote_level=1 if tier_consumer_enabled("public") else None,
        exclude_merged=True,
        exclude_duplicate_only=True,
        since=since,
        limit=5000,
    )
    articles = _articles_by_ids(repo, [a for r in records for a in r.state.member_ids])

    counts: dict[str, int] = {}
    unplaced = 0
    for r in records:
        iso = ""
        for aid in r.state.member_ids:
            art = articles.get(aid)
            value = (getattr(art, "victim_country_iso", "") or "") if art else ""
            if value:
                iso = value.upper()
                break
        if iso:
            counts[iso] = counts.get(iso, 0) + 1
        else:
            unplaced += 1

    geocoder = Geocoder()
    # 表示名の SSoT は config/cti/countries.yaml (分析画面と同じ解決経路を使う)
    labels = _yaml_display_map(str(_COUNTRIES_YAML))
    nodes: list[dict[str, Any]] = []
    for iso, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        point = geocoder.country(iso)
        if point is None:
            unplaced += count  # 座標が引けないものも「置けなかった」に数える
            continue
        nodes.append(
            {
                "iso": iso,
                "label": labels.get(iso, iso),
                "lat": point.lat,
                "lon": point.lon,
                "count": count,
            }
        )

    payload = {
        "nodes": nodes,
        "window_days": window,
        # 読み手に割合を示すための 3 値。placed / total を隠さない
        "placed": sum(n["count"] for n in nodes),
        "unplaced": unplaced,
        "total": len(records),
        "note": (
            "掲載記事のうち被害国を特定できたものだけを地図にしています。"
            "収集した報道の分布であり、世界全体の実態を示すものではありません。"
        ),
    }
    _map_cache[cache_key] = (now, payload)
    mark_public_safe_applied(response)
    return payload


@public_news_api.get("/{item_id}")
def get_public_news(
    item_id: str,
    response: Response = None,  # type: ignore[assignment]
) -> dict[str, Any]:
    """公開ニュース 1 件。生成本文 (見出し / BLUF / 事実行) と **出典全件**。"""
    repo = _repo()
    record = repo.get_event_item(item_id)
    if record is None:
        raise HTTPException(status_code=404, detail="not found")
    if not _is_public(record) or not is_event_public_safe(repo, item_id):
        raise HTTPException(status_code=404, detail="not found")
    versions = repo.list_event_versions(item_id)
    latest = versions[0] if versions else None
    source_ids = getattr(latest, "source_ids", ()) if latest is not None else ()
    citations = _citations(repo, item_id, source_ids=source_ids)
    if not citations:
        raise HTTPException(status_code=404, detail="not found")

    members = _articles_by_ids(repo, list(record.state.member_ids))
    # 分析専用の行だけの事象は一覧と同じく生成済みでも出さない (配信した行を含めば出す)
    if _is_analysis_only_event(members, record.state.member_ids):
        raise HTTPException(status_code=404, detail="not found")
    if not versions and _is_duplicate_only(members, record.state.member_ids):
        raise HTTPException(status_code=404, detail="not found")
    body = json.loads(latest.body_json) if latest and latest.body_json else {}
    revisions = _revisions(repo, versions)
    # 「どの記事も特定していない」の行は食い違いではなく不明点として出す (v8 以降の版だけ)
    conflicts, unknowns = split_absence_rows(latest.prompt_version if latest else "", body)
    from src.ui.api.eventnews import build_related_identifiers

    ordered_ids, present_indices = present_citation_indices(
        source_ids, list(record.state.member_ids)
    )
    facts = clear_removed_source_indices(body.get("facts", []), present_indices)
    conflicts = clear_removed_source_indices(conflicts, present_indices)
    caveats = clear_removed_source_indices(body.get("caveats", []), present_indices)
    related_idents = build_related_identifiers(
        repo, latest, ordered_ids, set(record.state.member_ids)
    )
    if latest is not None:
        bluf = str(body.get("bluf", ""))
    else:
        first = _articles_by_ids(repo, [str(citations[0]["article_id"])]).get(
            str(citations[0]["article_id"])
        )
        bluf = (getattr(first, "summary", "") or "") if first else ""
    payload: dict[str, Any] = {
        "id": item_id,
        "headline": latest.headline if latest else citations[0]["title"],
        "category": _dominant_category(
            _articles_by_ids(repo, list(record.state.member_ids)), record.state.member_ids
        ),
        "generated": latest is not None,
        "bluf": bluf,
        # 要点は拾い読み用の箇条書き (BLUF は流れで読ませる文)。出典番号は持たない
        "key_points": body.get("key_points", []),
        # 事実行は出典番号を持つ (どの媒体が報じたかを本文中で示す)
        "facts": facts,
        # 構成記事に出てくるが本文に無い cve / cvss (IN-05)
        "related_identifiers": related_idents,
        # 続報の経緯。本文は毎回書き直されるので行単位の差分は出せない — 代わりに
        # 合流判定が決定論で記録した「加わった要素」を時系列で見せる (2026-08-27)
        "revisions": revisions,
        "discrepancies": conflicts,
        # 原文が自ら付けた但し書き。数字の誤読を防ぐので、本文と同じ面に出す
        "caveats": caveats,
        "unknowns": unknowns,
        "published_at": record.state.last_reported_at.isoformat(),
        "first_reported_at": record.state.first_reported_at.isoformat(),
        **_update_badge(repo.event_update_marks([item_id]).get(item_id)),
        "independent_sources": record.independent_sources,
        "citations": [_public_citation(c) for c in citations],
        # 「別事象だが関連」— 非公開の子は出さない (リンク先が 404 になる)
        "related": related_payload(
            repo,
            record,
            visible=lambda r: _is_public(r) and is_event_public_safe(repo, r.state.item_id),
        ),
        "note": GENERATED_NOTE,
    }
    spec = public_mask_spec_for_articles(repo, list(record.state.member_ids))
    if spec.active:
        payload = scrub_public_payload(payload, spec.forbidden, protected_names=spec.protected)
    mark_public_safe_applied(response)
    return payload
