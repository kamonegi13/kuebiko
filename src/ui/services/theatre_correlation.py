"""P4-07 / Step A1 (1D): 戦域別 ±14 日並列相関 (海外軍事・地政学動向 × CTI サイバー事案)。

SSoT:
- 戦域語彙は ``config/cti/lanes_and_theatres.yaml`` (``src/cti/lane_classifier.py``) を参照する。
- 時系列の錨は必ず ``src/storage/event_time.py`` の ``EVENT_TS_EXPR`` / ``event_ts_dt_sql`` を使う
  (DB 書込時刻 ``created_at`` を直接使わない — AGENTS.md §7)。
- ``articles.theatre`` が充填済ならそのまま採用し、未充填 (``NULL``/空) の過去記事は
  ``classify_theatre(title, summary, countries)`` でフォールバック判定する (CN/US 欠落防止)。
- 90 日週平均ベースラインと **実カバー日数 (coverage_days)**、因果断定禁止の免責注記を常に返す。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Final

from src.cti.lane_classifier import classify_theatre, load_lane_config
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

    lane_cfg = load_lane_config()
    theatres_specs = tuple(t for t in lane_cfg.theatres if t.id != "none")
    valid_tids = frozenset(t.id for t in theatres_specs)

    mil_daily: dict[str, list[int]] = {t.id: [0] * win for t in theatres_specs}
    cyb_daily: dict[str, list[int]] = {t.id: [0] * win for t in theatres_specs}
    mil_base_ids: dict[str, set[str]] = {t.id: set() for t in theatres_specs}
    cyb_base_ids: dict[str, set[str]] = {t.id: set() for t in theatres_specs}
    mil_win_ids: dict[str, set[str]] = {t.id: set() for t in theatres_specs}
    cyb_win_ids: dict[str, set[str]] = {t.id: set() for t in theatres_specs}
    seen_days: set[str] = set()

    store = repo or RunHistoryRepository()
    anchor_expr = EVENT_TS_EXPR.format(a="a")
    dt_expr = event_ts_dt_sql("a.")
    sql = (
        f"SELECT a.article_id, a.title, a.summary, a.category, a.theatre, "  # noqa: S608
        f"a.victim_country_iso, ({anchor_expr}) AS event_ts "
        "FROM articles a "
        "WHERE a.status = 'posted' "
        f"AND {dt_expr} >= datetime(?)"
    )

    with store._connect() as conn:  # noqa: SLF001 — 読み取り専用の集計接続
        rows = conn.execute(sql, (base_since_iso,)).fetchall()
        art_by_id: dict[str, tuple[str, str, str, str, str | None, str]] = {}
        for r in rows:
            aid = str(r["article_id"])
            if aid in art_by_id:
                continue
            day = _parse_iso_day(r["event_ts"])
            if not day:
                continue
            seen_days.add(day)
            cat = str(r["category"] or "").strip().lower()
            stored_t = str(r["theatre"] or "").strip()
            vcc = str(r["victim_country_iso"] or "").strip().upper() or None
            title = str(r["title"] or "")
            summary = str(r["summary"] or "")
            art_by_id[aid] = (cat, stored_t, title, summary, vcc, day)

        involved: dict[str, set[str]] = {}
        if art_by_id:
            aids = [aid for aid, rec in art_by_id.items() if rec[1] not in valid_tids]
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

    for aid, (cat, stored_t, title, summary, vcc, day) in art_by_id.items():
        if stored_t in valid_tids:
            tid = stored_t
        else:
            countries: set[str] = set(involved.get(aid, ()))
            if vcc:
                countries.add(vcc)
            tid = classify_theatre(title, summary, countries, config=lane_cfg)
            if tid not in valid_tids:
                continue

        is_geo = cat in _GEO_CATEGORIES
        is_cyber = cat not in _NON_CYBER_CATEGORIES
        in_win = day >= win_start_day
        idx = bucket_idx.get(day)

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
    for t in theatres_specs:
        m_win = len(mil_win_ids[t.id])
        c_win = len(cyb_win_ids[t.id])
        m_base_wk = round(len(mil_base_ids[t.id]) / weeks_denom, 2)
        c_base_wk = round(len(cyb_base_ids[t.id]) / weeks_denom, 2)
        theatre_rows.append(
            {
                "id": t.id,
                "label": t.label_ja,
                "isos": sorted(t.countries),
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


__all__ = ["NON_CAUSALITY_DISCLAIMER", "build_theatre_correlation"]
