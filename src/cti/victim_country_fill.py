"""被害国の取りこぼしを埋める決定論の規則 (2026-10-22)。

背景: 常設の問いの根拠記事の 45% で被害国が空だった。内訳を測ると (直近 30 日、
``data/eval/victim_country_gap_2026_10_22.md``)、空の大半は意図どおり
(被害組織の無い勧告・研究・論説 = ``victim_country_gate``、被害者が未特定のリークサイト
投稿、法執行・政策の記事) で、**埋めるべきなのに空** なのは速報 (breaking) のサイバー記事に
残る一部だけだった。この関門は誤った国を付けるより欠落の方が害が小さいので、
**取りこぼしを埋める側だけ**、確実な根拠のある型に絞る:

1. ``jp_legal_form``: 被害組織・見出し・要約に日本の法人格 (株式会社 等) があり、他国への言及・
   子会社/海外の語が無い → JP。
2. ``jp_notice_title``: 見出しが日本の事業者の開示文の定型 (お詫びとお知らせ・第 N 報・最終報告)
   で、他国への言及が無い (breach / incident のみ) → JP。
3. ``org_legal_suffix``: 被害組織名の法人格が単一国に決まるもの (Pty Ltd=AU、S.p.A.=IT、
   Sp. z o.o.=PL)。GmbH / Co., Ltd / Inc / S.r.l. / Ltda 等は複数国で使われるので使わない。
4. ``org_history``: 自前の過去データ (365 日) から導く組織→国の対応で、外部辞書を持たない。
   組織名が見出しに出ていて (見出しに無い組織は、事案の舞台として触れられただけの
   基盤サービスで、被害者とは限らない)、次の 3 つをすべて満たすときだけ使う
   (v2、2026-11-28。v1 は「単独の被害者として同じ国で 2 回以上・全件一致」だけで、
   少数の誤った過去の記録が多国籍の取引所・本社が別の国のサービスへ広がった。
   docs/replay_prereg/victim_country_fill_v2.md):
   (a) 単独・一覧を問わず、**別の国の記録が 1 つも無い**
   (b) 単独の被害者として同じ国が ``ORG_HISTORY_MIN_ARTICLES`` 記事・
       ``ORG_HISTORY_MIN_FEEDS`` 媒体以上
   (c) 単独の被害者の記録のうち国つきの割合が ``ORG_HISTORY_MIN_TAGGED_RATIO`` 以上
       (国なしの記録が多い組織は国が自明でない = 多国籍・世界規模のサービス)
   推論した行は履歴に入れない (循環強化の防止)。

規則どうしが食い違えば何も埋めない。LLM が値を出していた行 (raw が空でない) には触れない。
(注: ``VICTIM_COUNTRY_FILL`` は常時有効に確定済み — `config/runtime_flags.yaml` 参照)。
"""

from __future__ import annotations

import re
import time
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from src.cti.nation_gazetteer import nations_in_text
from src.cti.org_normalizer import SUBSIDIARY_WORDS, org_match_key
from src.logging_config import get_logger

if TYPE_CHECKING:
    from src.kb.resolver import KnowledgeResolver

_log = get_logger(__name__)

#: 埋める対象の記事種別 (速報のみ。勧告・研究・論説の空は関門による意図どおりの空)
FILL_ARTICLE_TYPE = "breaking"
#: 埋める対象のカテゴリ (被害者のいるサイバー事案)
FILL_CATEGORIES: frozenset[str] = frozenset({"breach", "incident", "malware", "apt"})
#: 開示文の定型の見出しを JP とみなすカテゴリ
NOTICE_CATEGORIES: frozenset[str] = frozenset({"breach", "incident"})

#: 履歴の規則: 同じ組織が単独の被害者として同じ国で記録された記事数の下限
ORG_HISTORY_MIN_ARTICLES = 3
#: 履歴の規則: その記録の媒体 (feed) 数の下限
ORG_HISTORY_MIN_FEEDS = 2
#: 履歴の規則: 単独の被害者の記録のうち国つきの割合の下限
ORG_HISTORY_MIN_TAGGED_RATIO = 0.5
#: 履歴を作る窓 (日)
ORG_HISTORY_WINDOW_DAYS = 365
#: 履歴の再読込間隔 (秒) / 読込失敗時に再試行するまでの間隔 (秒)
ORG_HISTORY_TTL_SECONDS = 3600.0
ORG_HISTORY_RETRY_SECONDS = 60.0

#: 推論した行の victim_country_raw に付ける接頭辞 (履歴からの除外・出所の識別に使う)
INFERRED_RAW_PREFIX = "inferred:"

_JP = "JP"
_JP_LEGAL_FORM = re.compile(r"株式会社|有限会社|合同会社|㈱|\(株\)|（株）")
_JA_SCRIPT = re.compile(r"[\u3041-\u309f\u30a1-\u30fa\u4e00-\u9fff]")
_SUBSIDIARY_WORDS = SUBSIDIARY_WORDS  # 正本: src.cti.org_normalizer.SUBSIDIARY_WORDS (M9)
_NOTICE_TITLE = re.compile(r"お詫び|お知らせ|第\s*[0-9０-９一二三四五六七八九十]+\s*報|最終報告")

#: 法人格 → 国。単一国に決まるものだけ。GmbH・Co., Ltd・Inc・SARL に加え、S.r.l. (IT/RO/AR)・
#: Ltda (BR/CL/CO)・Pvt Ltd (IN/PK/NP)・B.V. (NL/CW)・(Pty) Ltd (ZA) は複数国で使われるため除外
#: (replay で Ltda が CL を BR と誤る例を確認)
_LEGAL_SUFFIX_COUNTRY: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?<!\()\bPty\.?\s*Ltd\b", re.IGNORECASE), "AU"),
    (re.compile(r"\bS\.p\.A\b|\bSpA\b"), "IT"),
    (re.compile(r"Sp\.\s*z\s*o\.\s*o\."), "PL"),
)


@dataclass(frozen=True)
class OrgHistory:
    """1 組織の過去の記録の集計 (履歴の規則の材料)。

    ``countries``: 単独・一覧を問わず国つきの記録の国 → 記事数。
    ``single_by_country``: 単独の被害者の記録の国 → 記事数。
    ``single_feeds``: 単独の被害者の記録の国 → 媒体 (feed) の集合。
    ``single_total``: 単独の被害者の記録の数 (国なしを含む)。
    """

    countries: Mapping[str, int]
    single_by_country: Mapping[str, int]
    single_feeds: Mapping[str, frozenset[str]]
    single_total: int


@dataclass(frozen=True)
class CountryFill:
    """埋める値と、それを出した規則名。"""

    iso: str
    rule: str
    value_source: str | None = None
    snapshot_id: str = ""


def _non_empty(orgs: Sequence[str]) -> list[str]:
    return [o.strip() for o in orgs if o and o.strip()]


def _has_foreign_nation(text: str) -> bool:
    return bool(nations_in_text(text) - {_JP})


def _rule_jp_legal_form(orgs: list[str], title: str, summary: str) -> str | None:
    haystack = "\n".join([*orgs, title, summary])
    if not _JP_LEGAL_FORM.search(haystack):
        return None
    prose = f"{title}\n{summary}"
    if _has_foreign_nation(prose) or _SUBSIDIARY_WORDS.search(prose):
        return None
    return _JP


def _rule_jp_notice_title(category: str, title: str, summary: str) -> str | None:
    if category not in NOTICE_CATEGORIES or not _NOTICE_TITLE.search(title):
        return None
    prose = f"{title}\n{summary}"
    if _has_foreign_nation(prose) or _SUBSIDIARY_WORDS.search(prose):
        return None
    return _JP


def _rule_org_legal_suffix(orgs: list[str]) -> str | None:
    if not orgs:
        return None
    isos: set[str] = set()
    for org in orgs:
        matched = {iso for pat, iso in _LEGAL_SUFFIX_COUNTRY if pat.search(org)}
        if len(matched) != 1:
            return None
        isos |= matched
    return next(iter(isos)) if len(isos) == 1 else None


def _history_key(org: str) -> str:
    """履歴照合キー (org_match_key 統一、空文字時は lower/trim へフォールバック)。"""
    raw = org.strip().lower()
    if not raw:
        return ""
    return org_match_key(org) or raw


def _rule_org_history(
    orgs: list[str], title: str, history: Mapping[str, OrgHistory] | None
) -> str | None:
    if not history or len(orgs) != 1 or orgs[0].lower() not in title.lower():
        return None
    record = history.get(_history_key(orgs[0])) or history.get(orgs[0].lower())
    if record is None or len(record.countries) != 1:
        return None  # 記録なし、または別の国の記録がある (多国籍・誤った過去の記録)
    iso = next(iter(record.countries))
    agree = record.single_by_country.get(iso, 0)
    if agree < ORG_HISTORY_MIN_ARTICLES:
        return None
    if len(record.single_feeds.get(iso, frozenset())) < ORG_HISTORY_MIN_FEEDS:
        return None
    if agree / max(record.single_total, 1) < ORG_HISTORY_MIN_TAGGED_RATIO:
        return None  # 国なしの記録が多い = 国が自明でない組織
    return iso


def _rule_jp_domestic_feed(
    orgs: list[str], title: str, summary: str, is_domestic: bool
) -> str | None:
    text = f"{title}\n{summary}"
    if not is_domestic or not orgs:
        return None
    if _has_foreign_nation(text) or _SUBSIDIARY_WORDS.search(text):
        return None
    return _JP if all(_JA_SCRIPT.search(o) for o in orgs) else None


def _infer_country_via_kb(
    *,
    orgs: list[str],
    victim_cities: Sequence[str],
    title: str,
    summary: str,
    kb: KnowledgeResolver,
    multi_org_policy: Literal["strict_all", "resolved_unanimous"],
) -> CountryFill | None:
    """消費者 #1: ローカル KB による被害国フォールバック解決 (KB_VICTIM_COUNTRY_FILL)。"""
    from src.kb.flags import emit_kb_shadow, kb_victim_country_fill_mode
    from src.kb.models import ResolutionContext

    mode = kb_victim_country_fill_mode()
    if mode == "0":
        return None
    prose = f"{title}\n{summary}"
    cities_clean = tuple(c.strip() for c in victim_cities if c and c.strip())
    ctx = ResolutionContext(
        cities_in_article=cities_clean,
        article_countries=frozenset(nations_in_text(prose)),
        allow_local_override=False,  # M-a: local_override は articles 列へ書かない
    )

    chosen_iso: str | None = None
    chosen_rule = ""
    chosen_vsrc = ""
    if orgs:
        resolved_isos: list[str] = []
        rules_used: set[str] = set()
        sources_used: set[str] = set()
        all_resolved = True
        for org in orgs:
            res = kb.resolve_org(org, ctx=ctx)
            if (
                res.kind == "entity"
                and res.confidence == "high"
                and res.entity is not None
                and not res.entity.has_local_override
                and res.effective_country_iso
            ):
                if res.effective_country_iso == _JP and _has_foreign_nation(prose):
                    if res.is_local_subsidiary or not _SUBSIDIARY_WORDS.search(prose):
                        resolved_isos.append(res.effective_country_iso)
                    else:
                        all_resolved = False
                        continue
                else:
                    resolved_isos.append(res.effective_country_iso)
                rules_used.add("kb_org_high")
                sources_used.add(res.entity.field_sources.get("country_iso", "wikidata"))
            elif (
                res.kind == "country_only"
                and res.confidence == "high"
                and res.effective_country_iso
            ):
                # Tier C NTA / JP legal form 補完は他国言及・現地法人語があれば慎重に棄権
                if res.effective_country_iso == _JP and (
                    _has_foreign_nation(prose) or _SUBSIDIARY_WORDS.search(prose)
                ):
                    all_resolved = False
                    continue
                resolved_isos.append(res.effective_country_iso)
                rules_used.add(f"kb_{res.matched_via}")
                sources_used.add("nta_sqlite" if res.matched_via.startswith("nta_") else "kb_rule")
            else:
                all_resolved = False

        if (
            resolved_isos
            and len(set(resolved_isos)) == 1
            and (multi_org_policy == "resolved_unanimous" or all_resolved)
        ):
            chosen_iso = resolved_isos[0]
            chosen_rule = sorted(rules_used)[0]
            chosen_vsrc = f"kb_{sorted(sources_used)[0]}"

    # 組織未解決時は victim_city の高信頼逆引きへフォールバック (H8)
    if chosen_iso is None and cities_clean:
        city_isos: set[str] = set()
        for city in cities_clean:
            pr = kb.resolve_place(city, article_countries=ctx.article_countries)
            if pr.confidence == "high" and pr.country_iso:
                city_isos.add(pr.country_iso)
        if len(city_isos) == 1:
            chosen_iso = next(iter(city_isos))
            chosen_rule = "kb_city_high"
            chosen_vsrc = "kb_geonames"

    if chosen_iso is None:
        return None
    if mode == "shadow":
        emit_kb_shadow(
            "victim_country",
            iso=chosen_iso,
            rule=chosen_rule,
            snapshot_id=kb.snapshot_id,
        )
        return None
    return CountryFill(
        iso=chosen_iso,
        rule=chosen_rule,
        value_source=chosen_vsrc,
        snapshot_id=kb.snapshot_id,
    )


def infer_victim_country(
    *,
    article_type: str,
    category: str,
    victim_orgs: Sequence[str],
    title: str,
    summary: str,
    org_history: Mapping[str, OrgHistory] | None = None,
    is_domestic_feed: bool = False,
    victim_cities: Sequence[str] = (),
    kb: KnowledgeResolver | None = None,
    kb_multi_org_policy: Literal["strict_all", "resolved_unanimous"] = "resolved_unanimous",
) -> CountryFill | None:
    """被害国が空の速報サイバー記事に、確実な根拠がある場合だけ国を返す。"""
    if article_type != FILL_ARTICLE_TYPE or category not in FILL_CATEGORIES:
        return None
    orgs = _non_empty(victim_orgs)
    candidates: list[CountryFill] = []
    rules: tuple[tuple[str, str | None], ...] = (
        ("jp_legal_form", _rule_jp_legal_form(orgs, title, summary)),
        ("jp_notice_title", _rule_jp_notice_title(category, title, summary)),
        ("org_legal_suffix", _rule_org_legal_suffix(orgs)),
        ("org_history", _rule_org_history(orgs, title, org_history)),
        ("jp_domestic_feed", _rule_jp_domestic_feed(orgs, title, summary, is_domestic_feed)),
    )
    for name, iso in rules:
        if iso:
            candidates.append(CountryFill(iso=iso, rule=name))
    if candidates:
        if len({c.iso for c in candidates}) != 1:
            return None
        return candidates[0]
    if kb is not None:
        return _infer_country_via_kb(
            orgs=orgs,
            victim_cities=victim_cities,
            title=title,
            summary=summary,
            kb=kb,
            multi_org_policy=kb_multi_org_policy,
        )
    return None


#: build_org_history の入力行: (article_id, 被害組織名, 被害国 ISO, その記事の被害組織数, 媒体名)
HistoryRow = tuple[str, str, str | None, int, str]


def build_org_history(rows: Iterable[HistoryRow]) -> dict[str, OrgHistory]:
    """過去の記録の行から組織 → :class:`OrgHistory` を作る。

    国の有無・被害組織数を問わず全件を数える (国なし・一覧記事も「国が自明か」「別の国の
    記録があるか」の材料になる)。同じ (article_id, 組織) は最初の行だけを数える
    (呼び出し側は新しい順に渡す)。
    """
    seen: set[tuple[str, str]] = set()
    countries: dict[str, Counter[str]] = {}
    single: dict[str, Counter[str]] = {}
    feeds: dict[str, dict[str, set[str]]] = {}
    single_total: Counter[str] = Counter()
    for article_id, org, iso, org_count, feed in rows:
        name = _history_key(org)
        key = (article_id, name)
        if not name or key in seen:
            continue
        seen.add(key)
        code = (iso or "").strip().upper()
        if code:
            countries.setdefault(name, Counter())[code] += 1
        if org_count != 1:
            continue
        single_total[name] += 1
        if code:
            single.setdefault(name, Counter())[code] += 1
            feeds.setdefault(name, {}).setdefault(code, set()).add(feed.strip())
    names = set(countries) | set(single_total)
    return {
        name: OrgHistory(
            countries=dict(countries.get(name, {})),
            single_by_country=dict(single.get(name, {})),
            single_feeds={c: frozenset(f) for c, f in feeds.get(name, {}).items()},
            single_total=single_total[name],
        )
        for name in names
    }


_HISTORY_SQL = """
SELECT a.article_id AS article_id, e.value AS org, a.victim_country_iso AS iso,
       COALESCE(a.feed_title, '') AS feed,
       (SELECT COUNT(*) FROM article_entities e2
         WHERE e2.article_id = a.article_id AND e2.entity_type = 'victim_org') AS org_count
FROM articles a
JOIN article_entities e ON e.article_id = a.article_id AND e.entity_type = 'victim_org'
WHERE a.status = 'posted'
  AND COALESCE(a.victim_country_raw, '') NOT LIKE ?
  AND a.created_at >= ?
ORDER BY a.id DESC
"""

_cache: dict[str, Any] = {"history": {}, "expires_at": 0.0}


def load_org_history(*, window_days: int = ORG_HISTORY_WINDOW_DAYS) -> dict[str, OrgHistory]:
    """DB から組織→国の履歴を読む (推論行は除く)。"""
    from datetime import UTC, datetime, timedelta

    from src.storage.db_backend import connect

    since = (datetime.now(UTC) - timedelta(days=window_days)).isoformat()
    conn = connect()
    try:
        cur = conn.cursor()
        # LIKE の型は引数で渡す (SQL に % を直書きすると psycopg がプレースホルダと読む)
        cur.execute(_HISTORY_SQL, (f"{INFERRED_RAW_PREFIX}%", since))
        rows: list[HistoryRow] = [
            (str(r["article_id"]), str(r["org"]), r["iso"], int(r["org_count"]), str(r["feed"]))
            for r in cur.fetchall()
        ]
    finally:
        conn.close()
    return build_org_history(rows)


def get_org_history() -> dict[str, OrgHistory]:
    """履歴を TTL 付きで返す。PG 未使用 (tests / dev) や読込失敗では空 (規則 4 が働かないだけ)。"""
    from src.storage.db_backend import is_pg_enabled

    now = time.monotonic()
    if now < float(_cache["expires_at"]):
        history: dict[str, OrgHistory] = _cache["history"]
        return history
    if not is_pg_enabled():
        return {}
    try:
        history = load_org_history()
        _cache.update(history=history, expires_at=now + ORG_HISTORY_TTL_SECONDS)
    except Exception as exc:  # noqa: BLE001 — 履歴が無くても他の規則で動く (欠落側に倒す)
        _log.warning("victim_org_history_load_failed", error=str(exc))
        history = {}
        _cache.update(history=history, expires_at=now + ORG_HISTORY_RETRY_SECONDS)
    return history
