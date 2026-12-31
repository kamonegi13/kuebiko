"""P4-07: 戦域別 ±14 日並列相関 (海外軍事・地政学動向 × CTI サイバー事案) 集計サービス。

設計: docs/design/north_star_master/03_detail_phase2_3_4_models_and_convergence.md §3.3
- 時系列の錨は必ず ``src/storage/event_time.py`` の ``EVENT_TS_EXPR`` / ``event_ts_dt_sql`` を使う
  (DB 書込時刻 ``created_at`` を直接使わない — AGENTS.md §7)。
- 90 日週平均ベースラインと **実カバー日数 (coverage_days)** を併記し、収集欠損を隠さない。
- 並列表記は時間的近接の可視化であり、因果関係を断定しない免責注記を常に返す。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from src.storage.event_time import EVENT_TS_EXPR, event_ts_dt_sql
from src.storage.run_history import RunHistoryRepository

NON_CAUSALITY_DISCLAIMER: Final[str] = (
    "※ 並列表記は時間的近接の可視化であり、軍事・地政学動向とサイバー事案の"
    "因果関係を断定するものではありません。"
)

_GEO_CATEGORIES: Final[frozenset[str]] = frozenset({"geopolitical", "policy"})
_NON_CYBER_CATEGORIES: Final[frozenset[str]] = frozenset(
    {"geopolitical", "policy", "opinion", "recap"}
)


@dataclass(frozen=True)
class TheatreDef:
    id: str
    label: str
    isos: frozenset[str]


THEATRES: Final[tuple[TheatreDef, ...]] = (
    TheatreDef("east_asia", "東アジア・台湾海峡", frozenset({"CN", "TW", "KP", "KR", "JP", "PH"})),
    TheatreDef(
        "europe_eurasia",
        "欧州・ユーラシア",
        frozenset({"UA", "RU", "PL", "DE", "GB", "FR", "EE", "LV", "LT", "FI", "SE"}),
    ),
    TheatreDef(
        "middle_east",
        "中東・紅海",
        frozenset({"IR", "IL", "PS", "LB", "SY", "YE", "SA", "AE"}),
    ),
    TheatreDef(
        "indo_pacific_other",
        "印太・北米",
        frozenset({"IN", "PK", "AU", "SG", "VN", "US"}),
    ),
)

_ISO_TO_THEATRES: Final[dict[str, tuple[str, ...]]] = {}
for _t in THEATRES:
    for _iso in _t.isos:
        _ISO_TO_THEATRES[_iso] = (*_ISO_TO_THEATRES.get(_iso, ()), _t.id)


def _date_buckets(end_dt: datetime, window_days: int) -> list[str]:
    start_day = (end_dt - timedelta(days=window_days - 1)).date()
    return [(start_day + timedelta(days=i)).isoformat() for i in range(window_days)]


def _parse_iso_day(raw: object) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if len(text) < 10:
        return None
    return text[:10]


def build_theatre_correlation(
    *,
    window_days: int = 14,
    baseline_days: int = 90,
    now: datetime | None = None,
    repo: RunHistoryRepository | None = None,
) -> dict[str, Any]:
    """戦域別の軍事・地政学動向とサイバー事案の並列日次推移・90 日週平均を返す。"""
    win = max(7, min(28, int(window_days)))
    base = max(win, min(180, int(baseline_days)))
    ref_now = now or datetime.now(UTC)
    buckets = _date_buckets(ref_now, win)
    bucket_idx = {d: i for i, d in enumerate(buckets)}
    win_start_day = buckets[0]
    base_since_iso = (ref_now - timedelta(days=base)).isoformat()

    mil_daily: dict[str, list[int]] = {t.id: [0] * win for t in THEATRES}
    cyb_daily: dict[str, list[int]] = {t.id: [0] * win for t in THEATRES}
    mil_base_ids: dict[str, set[str]] = {t.id: set() for t in THEATRES}
    cyb_base_ids: dict[str, set[str]] = {t.id: set() for t in THEATRES}
    mil_win_ids: dict[str, set[str]] = {t.id: set() for t in THEATRES}
    cyb_win_ids: dict[str, set[str]] = {t.id: set() for t in THEATRES}
    seen_days: set[str] = set()

    store = repo or RunHistoryRepository()
    anchor_expr = EVENT_TS_EXPR.format(a="a")
    dt_expr = event_ts_dt_sql("a.")
    sql = (
        f"SELECT a.article_id, a.category, a.victim_country_iso, ({anchor_expr}) AS event_ts "  # noqa: S608
        "FROM articles a "
        "WHERE a.status = 'posted' "
        f"AND {dt_expr} >= datetime(?)"
    )

    with store._connect() as conn:  # noqa: SLF001 — 読み取り専用の集計接続
        rows = conn.execute(sql, (base_since_iso,)).fetchall()
        art_by_id: dict[str, tuple[str, str | None, str | None]] = {}
        for r in rows:
            aid = str(r["article_id"])
            if aid in art_by_id:
                continue
            day = _parse_iso_day(r["event_ts"])
            if not day:
                continue
            seen_days.add(day)
            cat = str(r["category"] or "").strip().lower()
            vcc = str(r["victim_country_iso"] or "").strip().upper() or None
            art_by_id[aid] = (cat, vcc, day)

        # involved_country も戦域へマッピング (地政学記事は victim_country_iso が空になりやすい)
        involved: dict[str, set[str]] = {}
        if art_by_id:
            aids = list(art_by_id)
            for i in range(0, len(aids), 400):
                chunk = aids[i : i + 400]
                ph = ",".join("?" for _ in chunk)
                for er in conn.execute(
                    "SELECT article_id, value FROM article_entities "  # noqa: S608
                    f"WHERE entity_type = 'involved_country' AND article_id IN ({ph})",
                    tuple(chunk),
                ).fetchall():
                    code = str(er["value"] or "").strip().upper()
                    if len(code) == 2 and code.isalpha():
                        involved.setdefault(str(er["article_id"]), set()).add(code)

    for aid, (cat, vcc, day) in art_by_id.items():
        if not day:
            continue
        isos: set[str] = set()
        if vcc:
            isos.add(vcc)
        isos.update(involved.get(aid, ()))
        theatres = {tid for iso in isos for tid in _ISO_TO_THEATRES.get(iso, ())}
        if not theatres:
            continue

        is_geo = cat in _GEO_CATEGORIES
        is_cyber = cat not in _NON_CYBER_CATEGORIES
        in_win = day >= win_start_day
        idx = bucket_idx.get(day)

        for tid in theatres:
            if is_geo:
                mil_base_ids[tid].add(aid)
                if in_win:
                    mil_win_ids[tid].add(aid)
                    if idx is not None:
                        mil_daily[tid][idx] += 1
            elif is_cyber:
                cyb_base_ids[tid].add(aid)
                if in_win:
                    cyb_win_ids[tid].add(aid)
                    if idx is not None:
                        cyb_daily[tid][idx] += 1

    coverage_days = len(seen_days)
    weeks_denom = max(coverage_days / 7.0, 1.0)
    win_weeks = win / 7.0

    theatre_rows: list[dict[str, Any]] = []
    for t in THEATRES:
        m_win = len(mil_win_ids[t.id])
        c_win = len(cyb_win_ids[t.id])
        m_base_wk = round(len(mil_base_ids[t.id]) / weeks_denom, 2)
        c_base_wk = round(len(cyb_base_ids[t.id]) / weeks_denom, 2)
        theatre_rows.append(
            {
                "id": t.id,
                "label": t.label,
                "isos": sorted(t.isos),
                "military_geo_count": m_win,
                "military_geo_weekly_rate": round(m_win / win_weeks, 2),
                "military_geo_weekly_baseline": m_base_wk,
                "military_geo_daily": mil_daily[t.id],
                "cyber_count": c_win,
                "cyber_weekly_rate": round(c_win / win_weeks, 2),
                "cyber_weekly_baseline": c_base_wk,
                "cyber_daily": cyb_daily[t.id],
            }
        )

    return {
        "generated_at": ref_now.isoformat(),
        "window_days": win,
        "baseline_days": base,
        "coverage_days": coverage_days,
        "time_anchor": "EVENT_TS_EXPR",
        "buckets": buckets,
        "theatres": theatre_rows,
        "disclaimer": NON_CAUSALITY_DISCLAIMER,
    }


__all__ = [
    "NON_CAUSALITY_DISCLAIMER",
    "THEATRES",
    "TheatreDef",
    "build_theatre_correlation",
]
