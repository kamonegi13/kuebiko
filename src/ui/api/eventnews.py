"""事象単位ニュースの read-only API (Tier0 = 匿名で閲覧可)。

設計 SSoT: docs/event_news_design.md。読み手向けの唯一の出口で、以下を守る:

- **生成物と原ソースを構造で区別する** (§3)。本文は「kuebiko が生成」であることを
  レスポンスで明示し、構成記事は**必ず全件**返す (省略しない)。事実行は
  ``source_index`` を持ち、フロントが文末の出典番号として描く
- **裏取りは「独立媒体数 × tier」で返す** (§3-3)。記事数だけを裏取りとして出さない。
  国営・未分類は 3 値で別に返し、**未分類を 0 と見せない**
- GET のみ。readonly instance でも追加ガードなしで動く (Tier0)
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from fastapi import APIRouter, HTTPException, Request, Response

from src.cti.importance_v2 import importance_level
from src.cti.source_basis import classify_source_tier
from src.eventnews.citation_order import (
    citation_order,
    clear_removed_source_indices,
    present_citation_indices,
)
from src.eventnews.discrepancy_view import split_absence_rows
from src.eventnews.fidelity import draft_text, entity_gaps
from src.storage.run_history import RunHistoryRepository
from src.ui.api.articles_feed import RELATED_ENTITY_TYPE_ORDER
from src.ui.services.eventnews_focus_job import focus_payload

_log = structlog.get_logger(__name__)

eventnews_api = APIRouter(prefix="/api/v1/eventnews", tags=["eventnews"])

# 読み手に「これは生成物である」ことを常に伝える注記 (UI がそのまま表示する)
GENERATED_NOTE = "kuebiko が複数媒体の記事から生成した要約であり、原記事そのものではない"

_LIST_LIMIT_MAX = 200


def _repo() -> RunHistoryRepository:
    return RunHistoryRepository()


def _version_payload(
    repo: RunHistoryRepository,
    item_id: str,
    *,
    versions: Sequence[Any] | None = None,
    present_indices: set[int] | None = None,
) -> dict[str, Any] | None:
    if versions is None:
        versions = repo.list_event_versions(item_id)
    if not versions:
        return None
    latest = versions[0]  # version DESC で返るので先頭が最新
    body = json.loads(latest.body_json) if latest.body_json else {}
    # 「どの記事も特定していない」の行は食い違いではなく不明点として出す (v8 以降の版だけ)
    conflicts, unknowns = split_absence_rows(latest.prompt_version, body)
    if present_indices is None:
        member_ids = [m.article_id for m in repo.list_event_members(item_id)]
        _, present_indices = present_citation_indices(getattr(latest, "source_ids", ()), member_ids)
    facts = clear_removed_source_indices(body.get("facts", []), present_indices)
    from src.eventnews.handover import parse_handover_rows

    handover_rows = parse_handover_rows(getattr(latest, "rows_json", None))
    if handover_rows:
        enriched_facts: list[dict[str, Any]] = []
        by_text = {str(r.get("text", "")): r for r in handover_rows if r.get("text")}
        for idx, row in enumerate(facts):
            if not isinstance(row, dict):
                enriched_facts.append(row)
                continue
            meta = (
                handover_rows[idx]
                if idx < len(handover_rows) and handover_rows[idx].get("text") == row.get("text")
                else by_text.get(str(row.get("text", "")))
            )
            if meta:
                merged = dict(row)
                if meta.get("date") and not merged.get("date"):
                    merged["date"] = str(meta["date"])
                if meta.get("date_role") and not merged.get("date_role"):
                    merged["date_role"] = str(meta["date_role"])
                if meta.get("status"):
                    merged["status"] = str(meta["status"])
                enriched_facts.append(merged)
            else:
                enriched_facts.append(row)
        facts = enriched_facts
    conflicts = clear_removed_source_indices(conflicts, present_indices)
    caveats = clear_removed_source_indices(body.get("caveats", []), present_indices)
    return {
        "version": latest.version,
        "generated_at": latest.generated_at.isoformat(),
        "model": latest.model,
        "headline": latest.headline,
        "bluf": body.get("bluf", ""),
        # 要点は公開面と同じものを返す (同一の版を読んでいるので中身は共通)。
        # 2026-08-26 より前の版には無いので、既定は空配列。
        "key_points": body.get("key_points", []),
        "facts": facts,
        "discrepancies": conflicts,
        "caveats": caveats,
        "unknowns": unknowns,
        # 関門が黙って落とした量を読み手にも見せる (落下率の常設監視、§9)
        "dropped_lines": latest.dropped_lines,
        # 元記事の固有情報 (CVE・版・数値・ラテン文字の固有名) のうち要約に無いもの (2026-09-26)。
        # 点数ではなく **欠けたものの一覧** を見せる — 1 本の網羅率は分母で揺れるため
        "fidelity": _fidelity_payload(repo, item_id, latest),
        "resolved_ids": latest.repaired_ids,
        "history": [
            {"version": v.version, "generated_at": v.generated_at.isoformat()} for v in versions
        ],
    }


def _fidelity_payload(
    repo: RunHistoryRepository, item_id: str, latest: Any
) -> dict[str, Any] | None:
    """構成記事から抽出済みの固有情報 (CVE・アクター・マルウェア・被害組織・製品・ベンダ) のうち、
    要約に書かれていないもの。点数でなく **欠けたものの一覧** を返す (2026-09-26)。
    """
    try:
        ids = [str(m.article_id) for m in repo.list_event_members(item_id)]
        raw = repo.count_entities_for_articles(ids) if ids else {}
        body = json.loads(latest.body_json) if latest.body_json else {}
        checked, missing = entity_gaps(
            {t: list(v) for t, v in raw.items()}, draft_text(body, latest.headline or "")
        )
    except Exception as e:  # noqa: BLE001 — 補助情報の失敗で詳細を落とさない
        _log.warning("eventnews_fidelity_failed", item_id=item_id, error=str(e)[:160])
        return None
    if not checked:
        return None
    return {
        "checked": checked,
        "missing": [{"type": t, "value": v} for t, v in missing],
    }


_PREVIEW_CHARS = 160


def _clip(text: str) -> str:
    """一覧の冒頭 1 行に畳む (本文は生テキストなので改行・連続空白が入る)。"""
    return " ".join(text.split())[:_PREVIEW_CHARS]


def _preview_text(art: Any) -> str:
    """単独報の冒頭。要約が無ければ **本文**から作る。

    事象は被覆のため ``skipped_duplicate`` の記事も構成記事に含むが、重複判定された
    記事は要約 LLM を通らないため ``summary`` が空になる。summary だけを見ていると
    一覧に**本文が一切出ないカード**が並ぶ (2026-08-25 に利用者が発見)。本文は
    取得済みなので、そこから冒頭を出す。
    """
    summary = (getattr(art, "summary", "") or "").strip()
    if summary:
        return _clip(summary)
    # ArticleRecord は body を持たない (一覧で本文を毎回運ぶと重い)。
    # 空を返した分は呼び手が ``get_article_bodies`` でまとめて埋める。
    return ""


def _headlines_and_previews(
    repo: RunHistoryRepository, records: Sequence[Any], *, public_safe: bool = False
) -> dict[str, tuple[str, str]]:
    """一覧の見出しと冒頭を一括解決する (public_safe 時は公開可記事のみ・本文参照禁止)。"""
    versions = repo.latest_event_versions([r.state.item_id for r in records])
    need_article = [r for r in records if r.state.item_id not in versions]
    cand_ids = [aid for r in need_article for aid in r.state.member_ids]
    if public_safe and cand_ids:
        from src.export.public_safety_query import allowed_public_article_ids

        allowed = allowed_public_article_ids(repo, cand_ids)
        cand_ids = [aid for aid in cand_ids if aid in allowed]
    articles = repo.get_articles_by_ids(cand_ids)
    out: dict[str, tuple[str, str]] = {}
    need_body: dict[str, str] = {}
    for r in records:
        latest = versions.get(r.state.item_id)
        if latest is not None:
            body = json.loads(latest.body_json) if latest.body_json else {}
            out[r.state.item_id] = (latest.headline, str(body.get("bluf", ""))[:160])
            continue
        for aid in r.state.member_ids:
            art = articles.get(aid)
            if art is not None:
                preview = _preview_text(art)
                out[r.state.item_id] = (art.title, preview)
                if not preview and not public_safe:
                    need_body[r.state.item_id] = aid
                break
        else:
            out[r.state.item_id] = ("(記事の取得に失敗)", "")

    if need_body:
        bodies = repo.get_article_bodies(list(need_body.values()))
        for item_id, aid in need_body.items():
            text = bodies.get(aid, "")
            if text:
                headline, _ = out[item_id]
                out[item_id] = (headline, _clip(text))
    return out


def _members_payload(
    repo: RunHistoryRepository,
    item_id: str,
    *,
    source_ids: Sequence[str] = (),
    members: Sequence[Any] | None = None,
) -> list[dict[str, Any]]:
    """構成記事を **全件** 返す (CT-16: citation_order 順・欠番維持)。"""
    if members is None:
        members = repo.list_event_members(item_id)
    by_id = {m.article_id: m for m in members}
    member_ids = [m.article_id for m in members]
    ordered = citation_order(source_ids, member_ids)
    articles = repo.get_articles_by_ids(member_ids)
    out: list[dict[str, Any]] = []
    for i, aid in enumerate(ordered, start=1):
        m = by_id.get(aid)
        if m is None:
            continue
        art = articles.get(aid)
        feed_title = art.feed_title if art else ""
        feed_url = getattr(art, "feed_url", "") or "" if art else ""
        account_class = (getattr(art, "account_class", "") or "") if art else ""
        out.append(
            {
                "index": i,
                "article_id": aid,
                "title": art.title if art else "",
                "url": art.url if art else "",
                "feed_title": feed_title,
                # tier は発信者種別を加味する (X の著名研究者と転載 bot を同じにしない)
                "source_tier": classify_source_tier(
                    feed_title or "", feed_url, account_class=account_class
                ),
                "account_class": account_class,
                "published_at": art.published_at if art else None,
                "summary": (art.summary if art else "") or "",
                "joined_at": m.joined_at.isoformat(),
                "contributed_new_facts": bool(m.contributed_new_facts),
            }
        )
    return out


# メタデータの 1 種別あたり表示上限。ttp / ioc は 1 事象で数十件になりうるため、
# 全件返すと読み手が本文に辿り着けない。省いた数は必ず返す (黙って切らない)。
_METADATA_VALUE_CAP = 24

# facet キー → (表示名, 値のラベル解決に使う語彙名)。語彙は既存のものを使い回す
# (sector / country / intent / category は /api/v1/vocabularies が配信済み)。
_FACET_LABELS: dict[str, tuple[str, str]] = {
    "victim_sector": ("被害セクター", "sector"),
    "victim_country": ("被害国", "country"),
    "intent": ("意図", "intent"),
    "category": ("分類", "category"),
    "stance": ("論調", "stance"),
    "channel": ("配信先", "channel"),
}

# PMESII-PT 軸 (ArticleRecord の boolean 列 → frontend の軸キー)。
_PMESII_COLUMNS: tuple[tuple[str, str], ...] = (
    ("pmesii_p", "p"),
    ("pmesii_m", "m"),
    ("pmesii_e", "e"),
    ("pmesii_s", "s"),
    ("pmesii_i_infra", "i_infra"),
    ("pmesii_i_cyber", "i_cyber"),
    ("pmesii_p_env", "p_env"),
)

# 自由記述の判定欄 (記事画面の「意図根拠 / 技術面 / 対処 / 所見」)。事象は複数記事を
# 束ねるため、**1 本にまとめず記事ごとに出典番号付きで並べる** — 要約すると
# 生成物になってしまい、決定論の集計という性質が崩れる。
_TEXT_FIELDS: tuple[tuple[str, str], ...] = (
    ("socio_political_rationale", "意図根拠"),
    ("technical_axis_summary", "技術面"),
    ("remediation", "対処"),
    ("analyst_note", "所見"),
)


def _metadata_payload(
    repo: RunHistoryRepository,
    members: Sequence[Any],
    *,
    source_ids: Sequence[str] = (),
) -> dict[str, Any]:
    """構成記事から **決定論で** 集約したメタデータ + 判定。

    生成本文とは別物として返す — ここは LLM を通らないので、値の正しさは抽出層の
    品質そのもの。記事画面 (ArticleReadView) の「Diamond / 判定」「エンティティ」
    カードと **同じ行・同じ語彙** を出せるように整えるのがこの関数の責務。

    ラベル自体は ``_FACET_LABELS`` が持つ (表示名の SSoT を frontend に複製しない)。
    """
    ids = [str(m.article_id) for m in members]
    empty: dict[str, Any] = {"entities": [], "subject_actors": [], "facets": [], "judgement": {}}
    if not ids:
        return empty

    raw = repo.count_entities_for_articles(ids)
    ordered = [*RELATED_ENTITY_TYPE_ORDER, *sorted(set(raw) - set(RELATED_ENTITY_TYPE_ORDER))]
    groups: list[dict[str, Any]] = []
    for etype in ordered:
        values = raw.get(etype)
        if not values:
            continue
        ranked = sorted(values.items(), key=lambda kv: (-kv[1], kv[0]))
        entry: dict[str, Any] = {
            "type": etype,
            "values": [{"value": v, "articles": n} for v, n in ranked[:_METADATA_VALUE_CAP]],
            "omitted": max(0, len(ranked) - _METADATA_VALUE_CAP),
        }
        if etype == "cve":
            from src.tools.nvd_client import get_affected, get_cvss

            scores: dict[str, Any] = {}
            affected: dict[str, Any] = {}
            for v, _ in ranked[:_METADATA_VALUE_CAP]:
                info = get_cvss(v)
                if info:
                    scores[v] = {"score": info[0], "severity": info[1]}
                vendors, products = get_affected(v)
                if vendors or products:
                    affected[v] = {"vendors": vendors, "products": products}
            if scores:
                entry["cvss"] = scores
            if affected:
                entry["affected"] = affected
        groups.append(entry)

    articles = repo.get_articles_by_ids(ids)
    subject_counts: dict[str, int] = {}
    facet_counts: dict[str, dict[str, int]] = {}
    confidence_counts: dict[str, int] = {}
    pmesii: dict[str, int] = {}
    texts: dict[str, list[dict[str, Any]]] = {}

    member_set = set(ids)
    ordered = citation_order(source_ids, ids)
    for index, aid in enumerate(ordered, start=1):
        if aid not in member_set:
            continue
        art = articles.get(aid)
        if art is None:
            continue
        for sid in (art.subject_actor_ids or "").split(","):
            if sid.strip():
                subject_counts[sid.strip()] = subject_counts.get(sid.strip(), 0) + 1
        for key, value in (
            ("victim_sector", art.victim_sector_canonical),
            ("victim_country", art.victim_country_iso),
            ("intent", art.socio_political_intent),
            ("category", art.category),
            ("stance", art.editorial_stance),
            ("channel", art.posted_channel),
        ):
            if value:
                # ⚠ 代入文は右辺が先に評価される。``setdefault(...)[v] = facet_counts[key]...``
                # と 1 行で書くと右辺の facet_counts[key] が KeyError になる。
                bucket = facet_counts.setdefault(key, {})
                bucket[value] = bucket.get(value, 0) + 1
        if art.socio_political_intent and art.intent_confidence:
            confidence_counts[art.intent_confidence] = (
                confidence_counts.get(art.intent_confidence, 0) + 1
            )
        for column, axis in _PMESII_COLUMNS:
            if getattr(art, column, False):
                pmesii[axis] = pmesii.get(axis, 0) + 1
        for column, label in _TEXT_FIELDS:
            text = (getattr(art, column, None) or "").strip()
            if text:
                texts.setdefault(label, []).append({"text": text, "source_index": index})

    from src.cti.actor_normalizer import load_actor_aliases

    registry = load_actor_aliases()
    subject_actors = [
        {
            "id": sid,
            "label": (
                entry_.canonical
                if (entry_ := registry.by_id(registry.resolve_actor_id(sid))) is not None
                else sid
            ),
            "articles": n,
        }
        for sid, n in sorted(subject_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    def _facet(key: str) -> dict[str, Any] | None:
        vals = facet_counts.get(key)
        if not vals:
            return None
        return {
            "key": key,
            # 表示名と、値のラベル解決に使う語彙名を **backend が指定する**
            # (表示名の SSoT を frontend に複製しない、ui_copy_policy)。
            "label": _FACET_LABELS[key][0],
            "vocab": _FACET_LABELS[key][1],
            "values": [
                {"value": v, "articles": n}
                for v, n in sorted(vals.items(), key=lambda kv: (-kv[1], kv[0]))
            ],
        }

    facets = [f for f in (_facet(k) for k in _FACET_LABELS) if f is not None]
    judgement = {
        # 記事画面の「Diamond / 判定」と同じ行を出すための材料。
        "intent": _facet("intent"),
        "intent_confidence": [
            {"value": v, "articles": n}
            for v, n in sorted(confidence_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        "texts": [{"label": label, "items": items} for label, items in texts.items()],
        "stance": _facet("stance"),
        "victim_sector": _facet("victim_sector"),
        "victim_country": _facet("victim_country"),
        "channel": _facet("channel"),
        "category": _facet("category"),
        "pmesii": [
            {"axis": a, "articles": n}
            for a, n in sorted(pmesii.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
    }
    return {
        "entities": groups,
        "subject_actors": subject_actors,
        "facets": facets,
        "judgement": judgement,
    }


def _corroboration_payload(members: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """裏取りの内訳 = **媒体単位** の tier 分布。

    「独立 3 媒体」だけでは、ニュース媒体 3 社の裏取りなのか X の転載 bot 3 件なのかが
    区別できない。tier は発信者種別 (Grok の account_class) を加味して決まるので、
    著名研究者の一次情報は 'research'、アグリゲータは 'social' として現れる。

    記事数ではなく **媒体数** で数える (同一媒体の連投を裏取りに数えない、§3-3)。
    """
    by_media: dict[str, str] = {}
    for m in members:
        key = str(m.get("feed_title") or m.get("url") or m.get("article_id") or "")
        if key:
            by_media[key] = str(m.get("source_tier") or "unknown")
    counts: dict[str, int] = {}
    for tier in by_media.values():
        counts[tier] = counts.get(tier, 0) + 1
    return [
        {"tier": t, "media": n} for t, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


# 記事側フィルタを事象へ持ち上げるときに走査する記事の上限。ここを超える結果は
# 「該当が多すぎる」ので、利用者は絞り込みを足す (黙って切らず件数を返す)。
_ARTICLE_SCAN_CAP = 2000

# 意味検索で拾う記事の上限と類似度の下限。
# 実測 (2026-08-25、5 クエリ): 語句検索と重なるのは 0-4 件で、**16-20 件は意味検索に
# しか出ない**。「ランサムウェアによる製造業への攻撃」は語句 0 件 / 意味 20 件だった。
# 言い換えと多言語をまたぐため、事象ニュースの検索でも効く。
_SEMANTIC_TOP_K = 120
_SEMANTIC_MIN_SIMILARITY = 0.45


def _semantic_article_ids(request: Request, term: str, since_hours: int) -> list[str] | None:
    """クエリに意味的に近い記事の id。embedder 未設定なら None (語句検索のみで動く)。

    ⚠ **公開面 (Tier0) からは呼ばない**。匿名に embedding 計算を開放しないため、
    この経路は分析者向けの `/api/v1/eventnews` にだけ置く。
    """
    from src.ui.api.articles_feed import _resolve_embedder

    embedder = _resolve_embedder(request)
    if embedder is None or not term:
        return None

    # この endpoint は同期 (def) なので threadpool の worker で走る。worker には
    # event loop が無いので asyncio.run で完結させてよい (loop は塞がない)。
    import asyncio

    try:
        response = asyncio.run(embedder.embed(term, kind="query"))
    except Exception as e:  # noqa: BLE001 — 意味検索が落ちても語句検索は返す
        _log.warning("eventnews_semantic_embed_failed", error=str(e))
        return None

    repo = request.app.state.repo
    hits = repo.find_similar_embeddings(
        list(response.vector),
        model=embedder.model,
        top_k=_SEMANTIC_TOP_K,
        threshold=_SEMANTIC_MIN_SIMILARITY,
        window_hours=since_hours,
    )
    by_url = repo.get_articles_by_urls([url for _, url, _ in hits])
    return [a.article_id for _, url, _ in hits if (a := by_url.get(url)) is not None]


#: 日本との関係の強さの順 (代表値の選定用、src/cti/importance_v2.py:JapanRelation と同じ順)
_JP_RANK: dict[str | None, int] = {"targeted": 3, "affected": 2, "mentioned": 1, "none": 0}


def _strongest_jp(values: Any) -> str | None:
    """構成記事の ``jp`` のうち最も強いもの。未記録の記事しかなければ None。"""
    best: str | None = None
    for v in values:
        if v is not None and _JP_RANK.get(v, -1) > _JP_RANK.get(best, -1):
            best = v
    return best


def _event_level(
    member_ids: Sequence[str], iv2_by_article: Mapping[str, dict[str, Any]]
) -> tuple[str | None, int | None, bool, bool]:
    """事象の重要度 = 構成記事のうち最良 (最小) の level。severity はその記事のもの。

    構成記事のうち 1 件でも重要度 v2 を記録していなければ (severity, level) = (None, None)。
    3 つ目の戻り値は「軸なし (severity=None) で strategic_weight='heavy' の構成記事を
    1 件でも含むか」(旧 level_filter="notable" / include_strategic の client 側再現用、
    2026-10-04)。4 つ目は「関連性ありの構成記事を 1 件でも含むか」(relevant_only の
    client 側再現用。深刻さを持つ最良メンバーとは別の記事が関連性を持つこともあるため、
    level の奇偶だけでは再現できない)。
    """
    best_level: int | None = None
    best_severity: str | None = None
    heavy_no_level = False
    any_relevant = False
    for aid in member_ids:
        info = iv2_by_article.get(aid)
        if info is None:
            continue
        if info["severity"] is None and info.get("strategic_weight") == "heavy":
            heavy_no_level = True
        if info.get("relevant"):
            any_relevant = True
        level = importance_level(info["severity"], info["relevant"])
        if level is not None and (best_level is None or level < best_level):
            best_level = level
            best_severity = info["severity"]
    return best_severity, best_level, heavy_no_level, any_relevant


def _matching_article_ids(request: Request, **filters: Any) -> list[str] | None:
    """記事側フィルタに該当する article_id。フィルタ無指定なら None (絞らない)。

    **既存のニュース検索 (`_build_facets` + `repo.list_articles`) をそのまま使う**。
    同じ条件語で違う結果が出ないようにするため、ここで SQL を書き直さない。
    """
    entity_type = (filters.pop("entity_type", None) or "").strip().lower()
    entity_value = (filters.pop("entity_value", None) or "").strip()
    search = (filters.pop("search", None) or "").strip() or None
    since_hours = int(filters.pop("since_hours", 0) or 0)
    active = {k: v for k, v in filters.items() if v}
    if not (active or search or since_hours or (entity_type and entity_value)):
        return None

    repo = request.app.state.repo
    if entity_type and entity_value:
        # pivot は entity 完全一致 (articles_feed の /pivot と同じ経路)
        since = datetime.now(UTC) - timedelta(hours=since_hours) if since_hours > 0 else None
        articles = repo.list_articles(
            entity_type=entity_type,
            entity_value=entity_value.lower(),
            since=since,
            limit=_ARTICLE_SCAN_CAP,
        )
        return [a.article_id for a in articles]

    from src.ui.api.articles_feed import _build_facets

    facets = _build_facets(
        importance=None,
        category=active.get("category"),
        feed=active.get("feed"),
        channel=active.get("channel"),
        cve=active.get("cve"),
        malware=active.get("malware"),
        intent=active.get("intent"),
        pir=active.get("pir"),
        actor=active.get("actor"),
        affected_vendor=active.get("affected_vendor"),
        since_hours=since_hours,
        since_iso=None,
        # 事象は skipped_duplicate も構成記事に含むため status で絞らない
        # (SearchFacets は status=None を「絞らない」と解釈する。"all" は
        #  literal として渡ってしまい 0 件になる)
        status=None,
        body=None,
        jp=active.get("jp"),
    )
    articles = repo.list_articles(
        **facets.to_query_kwargs(), search=search, limit=_ARTICLE_SCAN_CAP
    )
    return [a.article_id for a in articles]


@eventnews_api.get("")
def list_event_news(  # noqa: PLR0913
    request: Request,
    response: Response = None,  # type: ignore[assignment]
    limit: int = 50,
    offset: int = 0,
    status: str | None = None,
    importance: str | None = None,
    search: str | None = None,
    category: str | None = None,
    channel: str | None = None,
    feed: str | None = None,
    actor: str | None = None,
    cve: str | None = None,
    malware: str | None = None,
    intent: str | None = None,
    pir: str | None = None,
    affected_vendor: str | None = None,
    entity_type: str | None = None,
    entity_value: str | None = None,
    jp: str | None = None,
    level_filter: str | None = None,
    min_severity: str | None = None,
    relevant_only: bool = False,
    include_strategic: bool = False,
    sort: str | None = None,
    since_hours: int = 0,
    min_independent_sources: int = 0,
    has_news: bool | None = None,
    semantic: bool = False,
) -> dict[str, Any]:
    """事象一覧 (新着順・origin='live' のみ)。public_safe 時は公開安全フィルタを強制適用。"""
    from src.export import public_safety_query as _psq

    ps = _psq.is_public_safe_request(request)
    repo = _repo()
    order_by = "level" if sort == "level" else "recency"
    statuses = [s.strip() for s in status.split(",")] if status else None
    wanted = [i.strip() for i in importance.split(",")] if importance else None
    level_filter_norm = level_filter if level_filter in ("top", "notable", "relevant") else None
    min_severity_norm = min_severity if min_severity in ("S3", "S2", "S1") else None
    # 記事側の絞り込みは **既存のニュース検索と同じ経路** で解決する
    # (意味論を二重化しない — 2026-08-24 の「評価と本番で取得が分かれると挙動が
    # 一致しない」の教訓)。該当記事を含む事象だけを返す。
    term = (search or "").strip()
    # 検索語だけは他フィルタと分けて解決する。「生成本文に含む」または
    # 「構成記事に含む」の **OR** で一致とするため (他フィルタは AND のまま)。
    search_item_ids = repo.search_event_versions(term) if term else None
    search_member_ids = (
        _matching_article_ids(request, search=term, since_hours=since_hours) if term else None
    )
    # 意味検索は語句検索と **OR** で足す (言い換え・多言語を拾うのが目的で、
    # 語句一致を狭めるためではない)。embedder 未設定なら黙って語句検索のみ。
    if semantic and term:
        semantic_ids = _semantic_article_ids(request, term, since_hours)
        if semantic_ids:
            search_member_ids = list(dict.fromkeys([*(search_member_ids or []), *semantic_ids]))
    member_ids = _matching_article_ids(
        request,
        category=category,
        channel=channel,
        feed=feed,
        actor=actor,
        cve=cve,
        malware=malware,
        intent=intent,
        pir=pir,
        affected_vendor=affected_vendor,
        entity_type=entity_type,
        entity_value=entity_value,
        jp=jp,
        since_hours=since_hours,
    )
    # 絞り込みは **LIMIT より前** に効かせる。取得後に filter すると「新着 N 件のうち
    # high のもの」になり、「high の新着 N 件」にならない (遡及構築で 2,000 件規模に
    # なって顕在化: high 絞り込みが数件しか出なくなる)。
    shown = repo.list_event_items(
        origin="live",
        statuses=statuses,
        importances=wanted,
        level_filter=level_filter_norm,
        min_severity=min_severity_norm,
        relevant_only=bool(relevant_only),
        include_strategic=bool(include_strategic),
        exclude_merged=True,
        public_safe=ps,
        min_independent_sources=max(0, min_independent_sources),
        has_news=has_news,
        member_article_ids=member_ids,
        search_item_ids=search_item_ids,
        search_member_article_ids=search_member_ids,
        order_by=order_by,
        limit=min(limit, _LIST_LIMIT_MAX),
        offset=max(0, offset),
    )
    resolved = _headlines_and_previews(repo, shown, public_safe=ps)
    all_member_ids = [aid for r in shown for aid in r.state.member_ids]
    jp_by_article = repo.jp_relation_by_article(all_member_ids)
    iv2_by_article = repo.importance_v2_by_article(all_member_ids)
    items = []
    for r in shown:
        headline, preview = resolved[r.state.item_id]
        severity, level, heavy_no_level, any_relevant = _event_level(
            r.state.member_ids, iv2_by_article
        )
        items.append(
            {
                "id": r.state.item_id,
                "headline": headline,
                "preview": preview,
                "status": r.state.status,
                "change_kind": r.change_kind,
                "importance": r.state.importance,
                "jp": _strongest_jp(jp_by_article.get(aid) for aid in r.state.member_ids),
                "level": level,
                "severity": severity,
                "strategic_weight_heavy_no_level": heavy_no_level,
                "relevant": any_relevant,
                "member_count": len(r.state.member_ids),
                "independent_sources": r.independent_sources,
                "state_media_count": r.state_media_count,
                "unclassified_sources": r.unclassified_sources,
                "best_source_tier": r.best_source_tier,
                "first_reported_at": r.state.first_reported_at.isoformat(),
                "last_reported_at": r.state.last_reported_at.isoformat(),
                "current_version": r.state.current_version,
                "has_news": r.state.current_version > 0,
            }
        )
    if ps:
        specs = _psq.public_mask_specs_for_events(
            repo, {r.state.item_id: r.state.member_ids for r in shown}
        )
        items = [
            _psq.scrub_public_payload(it, sp.forbidden, protected_names=sp.protected)
            if (sp := specs.get(str(it["id"]))) and sp.active
            else it
            for it in items
        ]
        _psq.mark_public_safe_applied(response)
    return {
        "items": items,
        "note": GENERATED_NOTE,
        "scan_capped": any(
            ids is not None and len(ids) >= _ARTICLE_SCAN_CAP
            for ids in (member_ids, search_member_ids)
        ),
    }


def related_payload(
    repo: RunHistoryRepository,
    record: Any,
    *,
    visible: Callable[[Any], bool] | None = None,
) -> dict[str, Any]:
    """「別事象だが関連」(related_to) の親と子。app / 公開面 / 静的書き出しで共通。

    ⭐ 分割は読み手から一覧性を奪う (SafePay の別被害者 11 件が別ページになる) ので、
    同一性を偽らずにここで返す (2026-09-03)。親子は分割の由来 = 決定論のみ。
    ``visible`` は公開面のゲート (非公開の子へのリンクは 404 になるので出さない)。
    """
    parent_rec = repo.get_event_item(record.related_to) if record.related_to else None
    if parent_rec is not None and parent_rec.merged_into:
        parent_rec = None
    children = repo.list_related_events(record.state.item_id)
    if visible is not None:
        parent_rec = parent_rec if parent_rec is not None and visible(parent_rec) else None
        children = [c for c in children if visible(c)]
    shown = ([parent_rec] if parent_rec else []) + children
    if not shown:
        return {"parent": None, "children": []}
    titles = _headlines_and_previews(repo, shown, public_safe=(visible is not None))

    def entry(r: Any) -> dict[str, Any]:
        headline, _ = titles.get(r.state.item_id, ("", ""))
        return {
            "id": r.state.item_id,
            "headline": headline,
            "member_count": len(r.state.member_ids),
            "last_reported_at": r.state.last_reported_at.isoformat(),
        }

    return {
        "parent": entry(parent_rec) if parent_rec else None,
        "children": [entry(c) for c in children],
    }


_BASIS_PREFIX = {"victim": "被害組織", "cve": "CVE", "cap": "道具", "actor": "攻撃者"}


def _basis_label(basis: str) -> str:
    """根拠の内部表記 (``victim:acme``) を画面の文言へ (生の enum を出さない)。"""
    kind, _, value = basis.partition(":")
    label = _BASIS_PREFIX.get(kind)
    if label is None:
        return basis
    if kind == "actor":  # 主題アクターは辞書の id — 正式名で出す
        from src.cti.actor_normalizer import load_actor_aliases

        actor = load_actor_aliases().by_id(value)
        value = actor.canonical if actor is not None else value
    return f"{label}: {value}"


def _first_member_title(repo: Any, item_id: str) -> str:
    """本文 (版) が未生成の事象の見出しの代わり = 構成記事の先頭の見出し。"""
    members = [m.article_id for m in repo.list_event_members(item_id)[:1]]
    arts = repo.get_articles_by_ids(members) if members else {}
    return next((str(a.title or "") for a in arts.values()), "")


@eventnews_api.get("/{item_id}/relations")
def event_news_relations(item_id: str) -> dict[str, Any]:
    """事象から導いた関係 (同じ出来事の関連 / 同じアクター、2026-09-27)。

    関係は表に持たず、その都度計算する (src/eventnews/relations.py)。同じ出来事の系統は分類器
    (relation_model)、同じアクターは信頼できる主題アクターの共有。⚠ 同期 def (初回は全事象を読む、
    以後 30 分キャッシュ)。
    """
    from src.eventnews.relations import RELATION_LABELS, relations_by_event
    from src.graph.edge_tiers import tier_for_rel_type

    repo = _repo()
    rels = relations_by_event(repo).get(item_id, [])
    others = [r.b if r.a == item_id else r.a for r in rels]
    versions = repo.latest_event_versions(others) if others else {}
    items = []
    for r, other in zip(rels, others, strict=True):
        v = versions.get(other)
        items.append(
            {
                "item_id": other,
                "headline": v.headline if v is not None else _first_member_title(repo, other),
                "rel_type": r.rel_type,
                "label": RELATION_LABELS.get(r.rel_type, r.rel_type),
                # 用途の範囲 (定数 src/graph/edge_tiers.py から。表の行は読まない)
                "tier": tier_for_rel_type(r.rel_type),
                # 向き: この事象が先 (a) か後 (b) か。包含は a = まとめの側
                "role": "a" if r.a == item_id else "b",
                "basis": [_basis_label(b) for b in r.basis],
                # 同じ出来事の系統の確率 (分類器)。同じアクターは決定論なので出さない
                "confidence": float(r.extra["p"]) if r.rel_type != "same_actor" else None,
            }
        )
    return {"relations": items}


@eventnews_api.get("/{item_id}/stix")
def event_news_stix(item_id: str) -> Response:
    """1 事象の STIX 2.1 bundle (2026-09-27、docs/stix_export.md)。

    事象 = kuebiko が書いた report (見出し・BLUF・要点、事実は出典の記事 id つきで拡張へ) が
    構成記事の report を指す。⚠ 同期 def (記事ごとに DB を読むため)。
    """
    from src.cti.actor_normalizer import load_actor_aliases
    from src.cti.stix.event import build_event_bundle

    b = build_event_bundle(_repo(), load_actor_aliases(), item_id)
    if b is None:
        raise HTTPException(status_code=404, detail="not found")
    safe = "".join(c for c in item_id if c.isalnum() or c in "-_")[:40]
    filename = f"kuebiko_event_{safe}.stix.json"
    return Response(
        content=json.dumps(b, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def build_related_identifiers(
    repo: RunHistoryRepository,
    latest: Any,
    ordered_ids: Sequence[str],
    present_member_ids: set[str],
) -> list[dict[str, Any]]:
    """構成記事に出てくるが生成本文に無い cve / cvss を決定論で抽出する (IN-05 手順2)。"""
    if latest is None or not ordered_ids:
        return []
    from src.eventnews import identifier_gate
    from src.eventnews.models import MemberArticle

    indexed: list[tuple[int, str]] = [
        (idx, aid) for idx, aid in enumerate(ordered_ids, start=1) if aid in present_member_ids
    ]
    if not indexed:
        return []
    aids = [aid for _, aid in indexed]
    articles = repo.get_articles_by_ids(aids)
    get_bodies = getattr(repo, "get_article_bodies", None)
    bodies: dict[str, str] = get_bodies(aids) if callable(get_bodies) else {}
    member_objs: list[MemberArticle] = []
    index_map: list[int] = []
    for idx, aid in indexed:
        art = articles.get(aid)
        if art is None and aid not in bodies:
            continue
        member_objs.append(
            MemberArticle(
                article_id=aid,
                title=str(getattr(art, "title", "") or "") if art else "",
                summary=str(getattr(art, "summary", "") or "") if art else "",
                body=str(bodies.get(aid, "") or ""),
                url=str(getattr(art, "url", "") or "") if art else "",
                feed_title=str(getattr(art, "feed_title", "") or "") if art else "",
                feed_url=str(getattr(art, "feed_url", "") or "") if art else "",
                host="",
                anchor_ts=datetime.now(UTC),
                importance=str(getattr(art, "importance", "") or "medium") if art else "medium",
                category=str(getattr(art, "category", "") or "other") if art else "other",
                status=str(getattr(art, "status", "") or "posted") if art else "posted",
                entities=frozenset(),
            )
        )
        index_map.append(idx)
    if not member_objs:
        return []
    body = json.loads(latest.body_json) if latest.body_json else {}
    return identifier_gate.related_identifiers(
        body,
        member_objs,
        headline=str(getattr(latest, "headline", "") or ""),
        index_map=index_map,
    )


@eventnews_api.get("/{item_id}")
def get_event_news(
    item_id: str,
    request: Request = None,  # type: ignore[assignment]
    response: Response = None,  # type: ignore[assignment]
) -> dict[str, Any]:
    """1 事象の詳細 — 生成本文 + 構成記事 (全件)。"""
    from src.export import public_safety_query as _psq

    ps = _psq.is_public_safe_request(request)
    repo = _repo()
    record = repo.get_event_item(item_id)
    if record is None or (ps and not _psq.is_event_public_safe(repo, item_id)):
        raise HTTPException(status_code=404, detail="not found")
    if record.merged_into:
        raise HTTPException(
            status_code=404,
            detail=f"merged into {repo.event_roots([item_id]).get(item_id, record.merged_into)}",
        )
    versions = repo.list_event_versions(item_id)
    latest = versions[0] if versions else None
    source_ids = getattr(latest, "source_ids", ()) if latest is not None else ()
    members = repo.list_event_members(item_id)
    all_member_ids = [m.article_id for m in members]
    if ps:
        allowed_ids = _psq.allowed_public_article_ids(repo, all_member_ids)
        members = [m for m in members if m.article_id in allowed_ids]
    member_ids = [m.article_id for m in members]
    ordered_ids, present_indices = present_citation_indices(source_ids, member_ids)
    members_payload = _members_payload(repo, item_id, source_ids=source_ids, members=members)
    rel_vis = (lambda rec: _psq.is_event_public_safe(repo, rec.state.item_id)) if ps else None
    payload: dict[str, Any] = {
        "id": record.state.item_id,
        "status": record.state.status,
        "change_kind": record.change_kind,
        "importance": record.state.importance,
        "independent_sources": record.independent_sources,
        "state_media_count": record.state_media_count,
        "unclassified_sources": record.unclassified_sources,
        "best_source_tier": record.best_source_tier,
        "first_reported_at": record.state.first_reported_at.isoformat(),
        "last_reported_at": record.state.last_reported_at.isoformat(),
        "news": _version_payload(repo, item_id, versions=versions, present_indices=present_indices),
        "related_identifiers": build_related_identifiers(
            repo, latest, ordered_ids, set(member_ids)
        ),
        "members": members_payload,
        "corroboration": _corroboration_payload(members_payload),
        "metadata": _metadata_payload(repo, members, source_ids=source_ids),
        "related": related_payload(repo, record, visible=rel_vis),
        "focus": focus_payload(repo, item_id),
        "note": GENERATED_NOTE,
    }
    if ps:
        spec = _psq.public_mask_spec_for_articles(repo, all_member_ids)
        if spec.active:
            payload = _psq.scrub_public_payload(
                payload, spec.forbidden, protected_names=spec.protected
            )
        _psq.mark_public_safe_applied(response)
    return payload
