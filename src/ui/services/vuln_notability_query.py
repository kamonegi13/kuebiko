"""注目すべき脆弱性の読み込み層 (判定は ``src.cti.vuln_notability`` が SSoT)。

DB から主題記事・KEV 掲載日・事象の根を集めて判定へ渡し、画面用の dict にする。
LLM は使わない。窓は事象時刻の錨 (``event_time``) で切り、articles の重複行は 1 行に畳む。
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlparse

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
from src.tools import env

_log = get_logger(__name__)

#: 「最初の悪用の根拠」を見つけるため、退出の窓より長く遡る。
LOOKBACK_DAYS = 60
_IN_CHUNK = 400
_NVD_DETAIL = "https://nvd.nist.gov/vuln/detail/{cve}"
_CVE_RE = re.compile(r"CVE-\d{4}-\d{4,7}", re.IGNORECASE)
_JP_ADVISORY_HOSTS = ("jvn.jp", "jpcert.or.jp", "ipa.go.jp")
_SUBJECT_SCOPE_V2_ENV = "VULN_SUBJECT_SCOPE_V2"
SubjectScopeMode = Literal["0", "shadow", "1"]


def vuln_subject_scope_v2_mode() -> SubjectScopeMode:
    """``VULN_SUBJECT_SCOPE_V2`` (既定 ``0``)。未知の値は ``0`` に倒す。"""
    raw = env.flag(_SUBJECT_SCOPE_V2_ENV, "0").strip().lower()
    if raw == "shadow":
        return "shadow"
    if raw == "1":
        return "1"
    return "0"


def _load_summaries(con: Any, article_ids: Sequence[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for chunk in _chunks(list(dict.fromkeys(article_ids))):
        ph = ",".join(["?"] * len(chunk))
        try:
            for r in con.execute(
                f"SELECT article_id, summary FROM articles WHERE article_id IN ({ph})",  # noqa: S608
                tuple(chunk),
            ).fetchall():
                out[str(r["article_id"])] = str(r["summary"] or "")
        except Exception:  # noqa: BLE001 — 最小スキーマでは summary 無しでも継続
            return {}
    return out


def _infer_jp_signal(raw_jp: str, url: str) -> str:
    """v.jp が none のとき、国内公式注意喚起 (JVN/JPCERT/IPA) なら 'mentioned' を補う。

    実被害報告 ('affected'/'targeted') には格上げしない (T0 判定の厳密さを保つため)。
    """
    if raw_jp and raw_jp != "none":
        return raw_jp
    host = (urlparse(url).hostname or "").lower()
    if any(host == h or host.endswith("." + h) for h in _JP_ADVISORY_HOSTS):
        return "mentioned"
    return "none"


def _order_cves_by_headline(cves: tuple[str, ...], headline: str | None, title: str) -> list[str]:
    """複数 CVE カードで、見出し (headline/title) に最初に現れる CVE を代表先頭に置く。"""
    if len(cves) <= 1:
        return list(cves)
    text = f"{headline or ''} {title or ''}"
    cve_set = {c.upper(): c for c in cves}
    for m in _CVE_RE.finditer(text):
        hit = m.group(0).upper()
        if hit in cve_set:
            primary = cve_set[hit]
            return [primary] + [c for c in cves if c != primary]
    return list(cves)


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


def build_evidences(
    rows: Iterable[Any],
    kev_dates: dict[str, date | None],
    *,
    scopes: Mapping[str, str] | None = None,
    summaries: Mapping[str, str] | None = None,
    scope_mode: SubjectScopeMode = "0",
) -> list[CveEvidence]:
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
        legacy_ok = is_subject(cve, title, n_cves=len(cves_of[aid]), is_roundup=roundup)
        if scope_mode == "0":
            keep = legacy_ok
        else:
            sc = (scopes or {}).get(aid)
            v2_ok = is_subject(
                cve,
                title,
                n_cves=len(cves_of[aid]),
                is_roundup=roundup,
                scope=sc,
                summary=(summaries or {}).get(aid, ""),
            )
            if legacy_ok != v2_ok:
                _log.info(
                    "vuln_subject_scope_v2_shadow",
                    article_id=aid,
                    cve=cve,
                    scope=sc or "unknown",
                    legacy=legacy_ok,
                    v2=v2_ok,
                )
            keep = v2_ok if scope_mode == "1" else legacy_ok
        if not keep:
            continue
        ts = _parse_ts(r["ts"])
        if ts is None:
            continue
        url = str(r["url"] or "")
        by_cve[cve][aid] = SubjectArticle(
            article_id=aid,
            title=title,
            url=url,
            ts=ts,
            severity=str(r["severity"]) if r["severity"] else None,
            basis=str(r["basis"] or "no_axes"),
            jp=_infer_jp_signal(str(r["jp"] or "none"), url),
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


def _event_jp_rows(
    con: Any, roots: Sequence[str], since: datetime, until: datetime
) -> list[tuple[str, str, datetime]]:
    """事象の根 × 日本関連 (affected / targeted) 記事の (根, jp, 事象時刻)。窓は広く 1 回で取る。"""
    ts = event_ts_dt_sql("a.")
    out: list[tuple[str, str, datetime]] = []
    for chunk in _chunks(list(roots)):
        marks = ",".join("?" for _ in chunk)
        sql = (
            f"SELECT COALESCE(i.merged_into, i.id) AS root, v.jp AS jp, {ts} AS ts "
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
            when = _parse_ts(r["ts"])
            if when is not None:
                out.append((str(r["root"]), str(r["jp"]), when))
    return out


def _jp_in_window(
    rows: Sequence[tuple[str, str, datetime]],
    roots: frozenset[str],
    since: datetime,
    until: datetime,
) -> dict[str, str]:
    """共有した行から窓 [since, until) の根 → jp を求める (SQL の datetime() と同じ秒で切る)。"""
    lo = as_utc(since).replace(microsecond=0)
    hi = as_utc(until).replace(microsecond=0)
    out: dict[str, str] = {}
    for root, jp, when in rows:
        if root in roots and lo <= when < hi:
            out[root] = jp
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
    ordered = _order_cves_by_headline(card.cves, card.headline, card.title)
    first = ordered[0]
    scores = [cvss[c] for c in ordered if c in cvss]
    return {
        "cve": first,
        "cves": ordered,
        "headline": card.headline,
        "tier": card.tier,
        "reasons": list(card.reasons),
        "jp": card.jp,
        "severity": card.severity,
        "kev": any(c in kev for c in ordered),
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


@dataclass(frozen=True)
class _Prepared:
    """時点ごとの下準備 (DB 問い合わせの前まで)。"""

    t: datetime
    cutoff: datetime
    evidences: list[CveEvidence]
    cvss: dict[str, float]
    live_ids: frozenset[str]


def _prepare(base: Sequence[CveEvidence], t: datetime) -> _Prepared:
    from src.tools.nvd_client import get_cvss

    evidences = [v for e in base if (v := _visible_at(e, t)).articles]
    cvss = {ev.cve.upper(): pair[0] for ev in evidences if (pair := get_cvss(ev.cve)) is not None}
    cutoff = t - timedelta(days=RETENTION_DAYS)
    live = frozenset(a.article_id for ev in evidences for a in ev.articles if a.ts >= cutoff)
    return _Prepared(t, cutoff, evidences, cvss, live)


def notable_cards_at(
    con: Any, times: Sequence[datetime], *, limit: int | None = None
) -> list[list[dict[str, Any]]]:
    """複数の時点の注目すべき脆弱性を求める (現在と前期の KPI 用)。

    記事・事象の根・日本関連・見出しの問い合わせは時点をまたいで 1 回ずつにまとめ、
    時点ごとの窓の絞り込みは Python で行う (結果は時点ごとに問い合わせた場合と同じ)。
    """
    from src.tools.kev_client import get_kev_added_dates, get_kev_cve_set

    if not times:
        return []
    since = min(times) - timedelta(days=LOOKBACK_DAYS)
    rows = _load_rows(con, since, max(times))
    scope_mode = vuln_subject_scope_v2_mode()
    scopes: dict[str, str] = {}
    summaries: dict[str, str] = {}
    if scope_mode != "0" and rows:
        from src.eventnews.article_scope import lookup_scopes_from_conn

        aids = [str(r["article_id"]) for r in rows]
        scopes = {k: v.value for k, v in lookup_scopes_from_conn(con, aids).items()}
        summaries = _load_summaries(con, aids)
    base = build_evidences(
        rows, get_kev_added_dates(), scopes=scopes, summaries=summaries, scope_mode=scope_mode
    )
    prepared = [_prepare(base, t) for t in times]
    roots_all = _event_roots(con, sorted(set().union(*(p.live_ids for p in prepared))))
    per_time: list[tuple[_Prepared, dict[str, str]]] = []
    for p in prepared:
        root_of_article = {a: roots_all[a] for a in p.live_ids if a in roots_all}
        per_time.append((p, _root_by_cve(p.evidences, root_of_article)))
    all_roots = sorted({r for _, rbc in per_time for r in rbc.values()})
    jp_rows = (
        _event_jp_rows(con, all_roots, min(p.cutoff for p in prepared), max(times))
        if all_roots
        else []
    )
    headlines = _headlines(con, all_roots)
    kev = get_kev_cve_set()
    out: list[list[dict[str, Any]]] = []
    for p, root_by_cve in per_time:
        roots = frozenset(root_by_cve.values())
        jp_by_root = _jp_in_window(jp_rows, roots, p.cutoff, p.t)
        evidences = [
            replace(ev, context_jp=jp_by_root.get(root_by_cve.get(ev.cve.upper(), ""), "none"))
            for ev in p.evidences
        ]
        ranked = rank(evidences, p.t, cvss=p.cvss)
        cards = bundle_by_event(ranked, root_by_cve=root_by_cve, headline_by_root=headlines)
        shown = cards if limit is None else cards[:limit]
        out.append([_card_dict(c, kev, p.cvss) for c in shown])
    return out


def notable_vulnerabilities(
    con: Any, now: datetime, *, limit: int | None = 6
) -> list[dict[str, Any]]:
    """注目すべき脆弱性を階層順に返す。CVSS は同順位の最後の並びと表示にだけ使う。"""
    return notable_cards_at(con, [now], limit=limit)[0]
