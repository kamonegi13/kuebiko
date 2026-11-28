"""朝夕ブリーフの配信面の補い (2026-11-28、配信面の監査 P7・P9)。

- ``BRIEF_ALERT_BLOCK`` (P7): 高脅威の節は設計上 alert / vuln に流した記事を除く (速報で push
  しなかった high の安全網) ため、その日最大の国内事案 (委託先経由の大量漏えいの連鎖、
  alert 約 25 件) がブリーフ本文に 1 行も出なかった。「alert で配信した主な事案」として、
  alert・vuln・日本関連の注視の件数を常に 1 行と、alert の事象を記事数の多い順に上位
  ``ALERT_TOP_EVENTS`` 件を出す。
- ``BRIEF_SKIP_EVENING_LISTED`` (P9): 朝の窓 (24h) は前夜の夕の窓 (13h) を含み、夕に出した
  高脅威を朝にそのまま再掲していた。朝の高脅威から、直前の夕ブリーフ (保存済みの payload)
  に載った記事・事象を外し、外した件数を示す。

旗はどちらも ``0`` / ``shadow`` / ``1`` (コードの既定 0 = 従来と同一)。shadow は材料を計算して
ログに出すだけで、Discord の文面は変えない。DB は読むだけ・LLM なし。
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.digest.high_threat_digest import _connect, _in_clause, collect_event_info
from src.storage.run_history import DEFAULT_DB_PATH

ALERT_BLOCK_ENV = "BRIEF_ALERT_BLOCK"
SKIP_EVENING_ENV = "BRIEF_SKIP_EVENING_LISTED"
MODE_OFF = "0"
MODE_SHADOW = "shadow"
MODE_ON = "1"

ALERT_TOP_EVENTS = 3
#: 件数を数えるチャンネル (表示順)
COUNT_CHANNELS: tuple[tuple[str, str], ...] = (
    ("alert", "alert"),
    ("vuln", "vuln"),
    ("japan_watch", "日本関連の注視"),
)
#: 朝が参照する「直前の夕ブリーフ」の探す幅 (夕 19:30 → 朝 06:30 = 11h に余裕を見る)
EVENING_LOOKBACK_HOURS = 16
_TITLE_MAX = 90


def flag_mode(name: str) -> str:
    raw = os.environ.get(name, MODE_OFF).strip().lower()
    if raw in ("1", "on", "true"):
        return MODE_ON
    return MODE_SHADOW if raw == MODE_SHADOW else MODE_OFF


@dataclass(frozen=True)
class _AlertRow:
    article_id: str
    title: str
    dedup_key: str
    is_japan: bool


def _alert_rows(con: Any, since: datetime, end: datetime) -> list[_AlertRow]:
    rows = con.execute(
        "SELECT article_id, title, dedup_key, victim_country_iso FROM articles"
        " WHERE status = 'posted' AND analysis_only IS NULL AND posted_channel = 'alert'"
        " AND created_at >= ? AND created_at <= ? ORDER BY created_at DESC",
        [since.isoformat(), end.isoformat()],
    ).fetchall()
    return [
        _AlertRow(
            article_id=str(r["article_id"]),
            title=str(r["title"] or "").strip(),
            dedup_key=str(r["dedup_key"] or r["article_id"]),
            is_japan=str(r["victim_country_iso"] or "").upper() == "JP",
        )
        for r in rows
    ]


def _channel_counts(con: Any, since: datetime, end: datetime) -> dict[str, int]:
    keys = [k for k, _ in COUNT_CHANNELS]
    rows = con.execute(
        "SELECT posted_channel, COUNT(DISTINCT COALESCE(dedup_key, article_id)) AS n"
        " FROM articles WHERE status = 'posted' AND analysis_only IS NULL"
        f" AND posted_channel IN ({_in_clause(keys)})"
        " AND created_at >= ? AND created_at <= ? GROUP BY posted_channel",
        [*keys, since.isoformat(), end.isoformat()],
    ).fetchall()
    found = {str(r["posted_channel"]): int(r["n"]) for r in rows}
    return {k: found.get(k, 0) for k in keys}


def group_alert_events(
    rows: Sequence[_AlertRow], event_info: Mapping[str, tuple[str, str]]
) -> list[dict[str, Any]]:
    """alert の記事を事象ごとにまとめ、記事数の多い順 (同数は新しい順) に並べる。

    事象の無い記事は dedup_key ごとに 1 群。見出しは事象の見出し (無ければ最新の記事の題)。
    """
    order: list[str] = []
    groups: dict[str, list[_AlertRow]] = {}
    for r in rows:  # 新しい順
        key = event_info.get(r.article_id, ("", ""))[0] or f"key:{r.dedup_key}"
        if key not in groups:
            order.append(key)
            groups[key] = []
        groups[key].append(r)
    # 記事数の多い順、同数は出現順 (= 新しい順)。sorted は安定
    ranked = sorted(order, key=lambda k: -len(groups[k]))
    return [
        {
            "event_id": "" if key.startswith("key:") else key,
            "headline": event_info.get(groups[key][0].article_id, ("", ""))[1]
            or groups[key][0].title,
            "articles": len(groups[key]),
            "is_japan": any(m.is_japan for m in groups[key]),
        }
        for key in ranked
    ]


def collect_alert_digest(
    *,
    lookback_hours: int,
    db_path: Path = DEFAULT_DB_PATH,
    now: datetime | None = None,
) -> dict[str, Any]:
    """窓内の alert / vuln / 日本関連の注視の件数と、alert の事象の上位 (payload の形)。"""
    end = now or datetime.now(UTC)
    since = end - timedelta(hours=lookback_hours)
    con = _connect(db_path)
    try:
        rows = _alert_rows(con, since, end)
        counts = _channel_counts(con, since, end)
    finally:
        con.close()
    info = collect_event_info([r.article_id for r in rows], db_path=db_path) if rows else {}
    events = group_alert_events(rows, info)
    return {"counts": counts, "events": events[:ALERT_TOP_EVENTS], "event_total": len(events)}


def _clip(title: str) -> str:
    t = " ".join(title.split())
    return t if len(t) <= _TITLE_MAX else t[: _TITLE_MAX - 1] + "…"


def format_alert_block(digest: Mapping[str, Any] | None, *, with_items: bool = True) -> str:
    """Discord の節。件数の行は常に出す (0 件でも)。``with_items=False`` は件数の行だけ。"""
    if not digest:
        return ""
    counts = dict(digest.get("counts") or {})
    parts = [f"{label} {int(counts.get(key) or 0)} 件" for key, label in COUNT_CHANNELS]
    head = f"📨 **速報で配信** {' · '.join(parts)}"
    events = list(digest.get("events") or [])
    if not with_items or not events:
        return head
    lines = [head, "alert で配信した主な事案:"]
    for ev in events:
        flag = "🇯🇵 " if ev.get("is_japan") else ""
        n = int(ev.get("articles") or 0)
        count = f" (alert {n} 件)" if n > 1 else ""
        lines.append(f"・{flag}{_clip(str(ev.get('headline') or ''))}{count}")
    rest = int(digest.get("event_total") or 0) - len(events)
    if rest > 0:
        lines.append(f"…他 {rest} 事象")
    return "\n".join(lines)


# ── 前夜の夕ブリーフに載せた高脅威 (P9) ─────────────────────────────────


def evening_listed(payload: Mapping[str, Any] | None) -> tuple[set[str], set[str]]:
    """夕ブリーフの payload の高脅威 → (記事 id, 事象 id)。"""
    items = list(((payload or {}).get("high_threats") or {}).get("items") or [])
    article_ids = {str(it.get("article_id") or "") for it in items} - {""}
    event_ids = {str(it.get("event_id") or "") for it in items} - {""}
    return article_ids, event_ids


def load_previous_evening_payload(
    *, db_path: Path = DEFAULT_DB_PATH, now: datetime | None = None
) -> dict[str, Any] | None:
    """直前 (``EVENING_LOOKBACK_HOURS`` 以内) の夕ブリーフの payload。無ければ None。"""
    end = now or datetime.now(UTC)
    since = end - timedelta(hours=EVENING_LOOKBACK_HOURS)
    con = _connect(db_path)
    try:
        row = con.execute(
            "SELECT payload FROM daily_briefs WHERE slot = 'evening'"
            " AND generated_at >= ? AND generated_at <= ? ORDER BY generated_at DESC LIMIT 1",
            [since.isoformat(), end.isoformat()],
        ).fetchone()
    finally:
        con.close()
    if row is None or not row["payload"]:
        return None
    try:
        loaded = json.loads(str(row["payload"]))
    except ValueError:
        return None
    return loaded if isinstance(loaded, dict) else None


def split_already_listed(
    article_ids: Iterable[str],
    event_info: Mapping[str, tuple[str, str]],
    listed_articles: set[str],
    listed_events: set[str],
) -> tuple[list[str], list[str]]:
    """(残す記事 id, 前夜に既報として外す記事 id)。順序は入力どおり。"""
    keep: list[str] = []
    drop: list[str] = []
    for aid in article_ids:
        event_id = event_info.get(aid, ("", ""))[0]
        if aid in listed_articles or (event_id and event_id in listed_events):
            drop.append(aid)
        else:
            keep.append(aid)
    return keep, drop


__all__ = [
    "ALERT_BLOCK_ENV",
    "ALERT_TOP_EVENTS",
    "MODE_OFF",
    "MODE_ON",
    "MODE_SHADOW",
    "SKIP_EVENING_ENV",
    "collect_alert_digest",
    "evening_listed",
    "flag_mode",
    "format_alert_block",
    "group_alert_events",
    "load_previous_evening_payload",
    "split_already_listed",
]
