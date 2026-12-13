"""注目すべき脆弱性の読み込み層 (判定は ``src.cti.vuln_notability`` が SSoT)。

DB から主題記事・KEV 掲載日・事象の根を集めて判定へ渡し、画面用の dict にする。
LLM は使わない。窓は事象時刻の錨 (``event_time``) で切り、articles の重複行は 1 行に畳む。
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

from src.cti.roundup_detector import is_roundup_article
from src.cti.vuln_notability import (
    RETENTION_DAYS,
    CveEvidence,
    NotableCard,
    SubjectArticle,
    as_utc,
    bundle_by_event,
    is_subject,
    rank,
)
from src.logging_config import get_logger
from src.storage.event_time import event_ts_dt_sql

_log = get_logger(__name__)

#: 「最初の悪用の根拠」を見つけるため、退出の窓より長く遡る。
LOOKBACK_DAYS = 60
_IN_CHUNK = 400
_NVD_DETAIL = "https://nvd.nist.gov/vuln/detail/{cve}"


def _parse_ts(raw: object) -> datetime | None:
    if isinstance(raw, datetime):
        return as_utc(raw)
    try:
        return as_utc(datetime.fromisoformat(str(raw).strip().replace(" ", "T")))
    except ValueError:
        return None


def _load_rows(con: Any, since: datetime, until: datetime) -> list[Any]:
    ts = event_ts_dt_sql("a.")
    sql = (
        "SELECT ae.value AS cve, a.article_id AS article_id, a.title AS title, a.url AS url, "
        f"{ts} AS ts, a.category AS category, k.kind AS kind, "
        "v.severity AS severity, v.severity_basis AS basis, v.jp AS jp "
        "FROM article_entities ae "
        "JOIN articles a ON a.article_id = ae.article_id "
        "LEFT JOIN article_importance_v2 v ON v.article_id = a.article_id "
        "LEFT JOIN article_kinds k ON k.article_id = a.article_id "
        "WHERE ae.entity_type='cve' AND a.status='posted' AND a.analysis_only IS NULL "
        "AND a.id IN (SELECT MIN(id) FROM articles WHERE status='posted' GROUP BY article_id) "
        f"AND {ts} >= datetime(?) AND {ts} < datetime(?)"
    )
    return list(con.execute(sql, (since.isoformat(), until.isoformat())).fetchall())


def build_evidences(rows: Iterable[Any], kev_dates: dict[str, date | None]) -> list[CveEvidence]:
    """行を CVE ごとの主題記事の証拠にする。まとめ記事・列挙の CVE は主題にしない。"""
    cves_of: dict[str, set[str]] = defaultdict(set)
    materialized = list(rows)
    for r in materialized:
        cves_of[str(r["article_id"])].add(str(r["cve"]).upper())
    by_cve: dict[str, dict[str, SubjectArticle]] = defaultdict(dict)
    for r in materialized:
        cve = str(r["cve"]).upper()
        aid = str(r["article_id"])
        title = str(r["title"] or "")
        roundup = is_roundup_article(title, kind=r["kind"], category=r["category"])
        if not is_subject(cve, title, n_cves=len(cves_of[aid]), is_roundup=roundup):
            continue
        ts = _parse_ts(r["ts"])
        if ts is None:
            continue
        by_cve[cve][aid] = SubjectArticle(
            article_id=aid,
            title=title,
            url=str(r["url"] or ""),
            ts=ts,
            severity=str(r["severity"]) if r["severity"] else None,
            basis=str(r["basis"] or "no_axes"),
            jp=str(r["jp"] or "none"),
        )
    return [
        CveEvidence(cve=cve, kev_added=kev_dates.get(cve), articles=tuple(arts.values()))
        for cve, arts in by_cve.items()
    ]


def _chunks(items: Sequence[str]) -> Iterable[Sequence[str]]:
    for i in range(0, len(items), _IN_CHUNK):
        yield items[i : i + _IN_CHUNK]


def _event_roots(con: Any, article_ids: Sequence[str]) -> dict[str, str]:
    """article_id → 事象の根 (統合済みは統合先)。"""
    out: dict[str, str] = {}
    for chunk in _chunks(list(article_ids)):
        marks = ",".join("?" for _ in chunk)
        sql = (
            "SELECT m.article_id AS article_id, COALESCE(i.merged_into, i.id) AS root "
            "FROM event_item_members m JOIN event_items i ON i.id = m.item_id "
            f"WHERE m.article_id IN ({marks})"
        )
        for r in con.execute(sql, tuple(chunk)).fetchall():
            out[str(r["article_id"])] = str(r["root"])
    return out


def _headlines(con: Any, roots: Sequence[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for chunk in _chunks(list(roots)):
        marks = ",".join("?" for _ in chunk)
        sql = (
            "SELECT i.id AS id, v.headline AS headline FROM event_items i "
            "JOIN event_item_versions v ON v.item_id = i.id AND v.version = i.current_version "
            f"WHERE i.id IN ({marks})"
        )
        for r in con.execute(sql, tuple(chunk)).fetchall():
            if r["headline"]:
                out[str(r["id"])] = str(r["headline"])
    return out


def _event_jp(con: Any, roots: Sequence[str], since: datetime, until: datetime) -> dict[str, str]:
    """事象の根 → 保持期間内の記事が示す最も強い日本関連 (affected / targeted のみ)。"""
    ts = event_ts_dt_sql("a.")
    out: dict[str, str] = {}
    for chunk in _chunks(list(roots)):
        marks = ",".join("?" for _ in chunk)
        sql = (
            "SELECT COALESCE(i.merged_into, i.id) AS root, v.jp AS jp "
            "FROM event_item_members m JOIN event_items i ON i.id = m.item_id "
            "JOIN articles a ON a.article_id = m.article_id "
            "JOIN article_importance_v2 v ON v.article_id = m.article_id "
            "WHERE v.jp IN ('affected', 'targeted') AND a.status='posted' "
            "AND a.analysis_only IS NULL "
            "AND a.id IN (SELECT MIN(id) FROM articles WHERE status='posted' GROUP BY article_id) "
            f"AND {ts} >= datetime(?) AND {ts} < datetime(?) "
            f"AND COALESCE(i.merged_into, i.id) IN ({marks})"
        )
        params = (since.isoformat(), until.isoformat(), *chunk)
        for r in con.execute(sql, params).fetchall():
            out[str(r["root"])] = str(r["jp"])
    return out


def _root_by_cve(
    evidences: Iterable[CveEvidence], root_of_article: dict[str, str]
) -> dict[str, str]:
    """CVE → 主題記事の事象の根のうち最も多いもの。"""
    out: dict[str, str] = {}
    for ev in evidences:
        roots = Counter(
            root_of_article[a.article_id] for a in ev.articles if a.article_id in root_of_article
        )
        if roots:
            out[ev.cve.upper()] = roots.most_common(1)[0][0]
    return out


def _card_dict(card: NotableCard, kev: frozenset[str], cvss: dict[str, float]) -> dict[str, Any]:
    first = card.cves[0]
    scores = [cvss[c] for c in card.cves if c in cvss]
    return {
        "cve": first,
        "cves": list(card.cves),
        "headline": card.headline,
        "tier": card.tier,
        "reasons": list(card.reasons),
        "jp": card.jp,
        "severity": card.severity,
        "kev": any(c in kev for c in card.cves),
        "cvss": round(max(scores), 1) if scores else None,
        "title": card.title,
        "url": card.url,
        "article_id": card.article_id,
        "created_at": card.last_seen_at.isoformat(),
        # 主題記事だけを根拠にするのでまとめ記事由来の行は出ない。旧 frontend との互換のため残す。
        "is_roundup": False,
        "nvd_url": _NVD_DETAIL.format(cve=first),
    }


def _visible_at(ev: CveEvidence, t: datetime) -> CveEvidence:
    """時点 ``t`` で見える証拠: t より後の記事と、t より後の KEV 掲載は見えない。"""
    lo = t - timedelta(days=LOOKBACK_DAYS)
    added = ev.kev_added if ev.kev_added is not None and ev.kev_added <= t.date() else None
    return replace(ev, kev_added=added, articles=tuple(a for a in ev.articles if lo <= a.ts < t))


def _cards_at(
    con: Any, base: Sequence[CveEvidence], t: datetime, limit: int | None
) -> list[dict[str, Any]]:
    from src.tools.kev_client import get_kev_cve_set
    from src.tools.nvd_client import get_cvss

    evidences = [v for e in base if (v := _visible_at(e, t)).articles]
    cvss = {ev.cve.upper(): pair[0] for ev in evidences if (pair := get_cvss(ev.cve)) is not None}
    cutoff = t - timedelta(days=RETENTION_DAYS)
    live_ids = sorted({a.article_id for ev in evidences for a in ev.articles if a.ts >= cutoff})
    root_of_article = _event_roots(con, live_ids)
    root_by_cve = _root_by_cve(evidences, root_of_article)
    jp_by_root = _event_jp(con, sorted(set(root_by_cve.values())), cutoff, t)
    evidences = [
        replace(ev, context_jp=jp_by_root.get(root_by_cve.get(ev.cve.upper(), ""), "none"))
        for ev in evidences
    ]
    ranked = rank(evidences, t, cvss=cvss)
    headlines = _headlines(con, sorted(set(root_by_cve.values())))
    cards = bundle_by_event(ranked, root_by_cve=root_by_cve, headline_by_root=headlines)
    shown = cards if limit is None else cards[:limit]
    return [_card_dict(c, get_kev_cve_set(), cvss) for c in shown]


def notable_cards_at(
    con: Any, times: Sequence[datetime], *, limit: int | None = None
) -> list[list[dict[str, Any]]]:
    """複数の時点の注目すべき脆弱性を、記事の読み込み 1 回で求める (現在と前期の KPI 用)。"""
    from src.tools.kev_client import get_kev_added_dates

    since = min(times) - timedelta(days=LOOKBACK_DAYS)
    base = build_evidences(_load_rows(con, since, max(times)), get_kev_added_dates())
    return [_cards_at(con, base, t, limit) for t in times]


def notable_vulnerabilities(
    con: Any, now: datetime, *, limit: int | None = 6
) -> list[dict[str, Any]]:
    """注目すべき脆弱性を階層順に返す。CVSS は同順位の最後の並びと表示にだけ使う。"""
    return notable_cards_at(con, [now], limit=limit)[0]
