"""注目すべき脆弱性の再現 (事前登録 docs/replay_prereg/vuln_notability_1213.md §3 の M1〜M4)。

読み取りのみ・LLM なし。過去 ``--weeks`` 週の毎日 12:00 JST (03:00 UTC) 時点の上位 6 件を、
旧 (窓内の KEV → CVSS 降順) と新 (``cti.vuln_notability`` の階層) で比べる。

限界 (事前登録 §5 + 実装上):
- importance_v2 の値は「今の版」。KEV 掲載日は当時の時点に切る (掲載日 <= 時点)。
- 事象への束ね・同一事象の日本関連 (context_jp) は再現しない (CVE 単位の上位 6 件で比べる)。
- 新の上位 6 件は CVE 単位 (カードにすると同じ事象の CVE は 1 枠になるため、新に有利になる)。

使い方: DATABASE_URL を設定して ``uv run python scripts/replay_vuln_notability.py``
"""

from __future__ import annotations

import argparse
import statistics
from datetime import UTC, date, datetime, timedelta
from typing import Any

from src.cti.vuln_notability import CveEvidence, classify, rank
from src.storage.db_backend import connect
from src.tools.kev_client import get_kev_added_dates
from src.tools.nvd_client import get_cvss
from src.ui.services.vuln_notability_query import (
    LOOKBACK_DAYS,
    _load_rows,
    build_evidences,
)

TOP_N = 6
OLD_WINDOW_DAYS = 7
SNAPSHOT_HOUR_UTC = 3  # 12:00 JST
CENSOR_DAYS = 14


def _snapshots(end: datetime, weeks: int) -> list[datetime]:
    day0 = end.replace(hour=SNAPSHOT_HOUR_UTC, minute=0, second=0, microsecond=0)
    if day0 > end:
        day0 -= timedelta(days=1)
    return [day0 - timedelta(days=i) for i in range(weeks * 7)][::-1]


def _old_rows(con: Any, since: datetime, until: datetime) -> list[tuple[str, datetime]]:
    sql = (
        "SELECT ae.value AS cve, a.created_at AS created_at FROM article_entities ae "
        "JOIN articles a ON a.article_id = ae.article_id "
        "WHERE ae.entity_type='cve' AND a.status='posted' "
        "AND datetime(a.created_at) >= datetime(?) AND datetime(a.created_at) < datetime(?)"
    )
    out = []
    for r in con.execute(sql, (since.isoformat(), until.isoformat())).fetchall():
        ts = r["created_at"]
        ts = ts if isinstance(ts, datetime) else datetime.fromisoformat(str(ts).replace(" ", "T"))
        out.append((str(r["cve"]).upper(), ts if ts.tzinfo else ts.replace(tzinfo=UTC)))
    return out


def _old_top(
    rows: list[tuple[str, datetime]], t: datetime, kev: dict[str, date | None]
) -> list[str]:
    seen = {c for c, ts in rows if t - timedelta(days=OLD_WINDOW_DAYS) <= ts < t}
    on_kev = {c for c in seen if c in kev and (kev[c] is None or kev[c] <= t.date())}  # type: ignore[operator]

    def key(c: str) -> tuple[bool, float]:
        pair = get_cvss(c)
        return (c in on_kev, pair[0] if pair else 0.0)

    return sorted(seen, key=key, reverse=True)[:TOP_N]


def _visible(ev: CveEvidence, t: datetime) -> CveEvidence:
    lo = t - timedelta(days=LOOKBACK_DAYS)
    arts = tuple(a for a in ev.articles if lo <= a.ts < t)
    added = ev.kev_added if ev.kev_added and ev.kev_added <= t.date() else None
    return CveEvidence(cve=ev.cve, kev_added=added, articles=arts)


def _new_top(evs: list[CveEvidence], t: datetime) -> list[str]:
    visible = [_visible(e, t) for e in evs]
    cvss = {e.cve: p[0] for e in visible if (p := get_cvss(e.cve))}
    return [v.cve for v in rank(visible, t, cvss=cvss)[:TOP_N]]


def _jaccard_distance(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    return 1 - len(sa & sb) / len(sa | sb) if sa | sb else 0.0


def _first_display(tops: dict[datetime, list[str]], cve: str, t0: datetime) -> float | None:
    for t in sorted(tops):
        if t >= t0 and cve in tops[t]:
            return (t - t0).total_seconds() / 86400
    return None


def _eligible(evs: list[CveEvidence], start: datetime, end: datetime) -> dict[str, datetime]:
    """範囲内に KEV 入りし主題記事がある CVE → 両方がそろった時刻 (M1 の起点)。"""
    out: dict[str, datetime] = {}
    for e in evs:
        # 事前登録 §3 M1: 「過去 N 週に KEV へ入った」CVE だけ。古い掲載の CVE は対象外。
        if e.kev_added is None or not e.articles or e.kev_added < start.date():
            continue
        kev_at = datetime(e.kev_added.year, e.kev_added.month, e.kev_added.day, tzinfo=UTC)
        t0 = max(kev_at, min(a.ts for a in e.articles))
        if start <= t0 <= end - timedelta(days=CENSOR_DAYS):
            out[e.cve] = t0
    return out


def _share_without(
    tops: dict[datetime, list[str]], evs: dict[str, CveEvidence], *, need: str
) -> float:
    total = bad = 0
    for t, cves in tops.items():
        for c in cves:
            total += 1
            ev = _visible(evs[c], t) if c in evs else None
            v = classify(ev, t) if ev else None
            if need == "exploit":
                bad += 0 if v and v.tier in {"T0", "T1", "T2"} else 1
            else:  # subject
                live = ev and any(a.ts >= t - timedelta(days=14) for a in ev.articles)
                bad += 0 if live else 1
    return bad / total if total else 0.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--weeks", type=int, default=8)
    ap.add_argument(
        "--end-days-ago", type=int, default=0, help="基準時刻を過去へずらす (holdout の期間用)"
    )
    args = ap.parse_args()
    now = datetime.now(UTC) - timedelta(days=args.end_days_ago)
    snaps = _snapshots(now, args.weeks)
    con = connect()
    kev = get_kev_added_dates()
    evs = build_evidences(_load_rows(con, snaps[0] - timedelta(days=LOOKBACK_DAYS), now), kev)
    by_cve = {e.cve: e for e in evs}
    old_rows = _old_rows(con, snaps[0] - timedelta(days=OLD_WINDOW_DAYS), now)
    old = {t: _old_top(old_rows, t, kev) for t in snaps}
    new = {t: _new_top(evs, t) for t in snaps}

    elig = _eligible(evs, snaps[0], now)
    delays = {c: (_first_display(old, c, t0), _first_display(new, c, t0)) for c, t0 in elig.items()}
    cens = float(CENSOR_DAYS)
    o = [d[0] if d[0] is not None else cens for d in delays.values()]
    n = [d[1] if d[1] is not None else cens for d in delays.values()]
    worse = sum(1 for a, b in zip(o, n, strict=True) if b > a)
    print(f"snapshots={len(snaps)} eligible_cves(M1)={len(delays)}")
    print(f"M1 median delay days  old={statistics.median(o):.2f} new={statistics.median(n):.2f}")
    print(
        f"M1 never displayed    old={sum(d[0] is None for d in delays.values())} "
        f"new={sum(d[1] is None for d in delays.values())}"
    )
    print(f"M1 new slower than old: {worse} / {len(delays)}")
    print(
        f"M2 top6 without exploitation  old={_share_without(old, by_cve, need='exploit'):.3f} "
        f"new={_share_without(new, by_cve, need='exploit'):.3f}"
    )
    print(
        f"M3 top6 without subject article  old={_share_without(old, by_cve, need='subject'):.3f} "
        f"new={_share_without(new, by_cve, need='subject'):.3f}"
    )
    ds = sorted(snaps)
    for label, tops in (("old", old), ("new", new)):
        d = [_jaccard_distance(tops[a], tops[b]) for a, b in zip(ds, ds[1:], strict=False)]
        print(f"M4 mean day-to-day jaccard distance {label}={statistics.mean(d):.3f}")
    slow = [(c, delays[c]) for c in delays if (delays[c][1] or cens) > (delays[c][0] or cens)]
    for c, (a, b) in slow[:10]:
        print("  slower:", c, "old", a, "new", b)


if __name__ == "__main__":
    main()
