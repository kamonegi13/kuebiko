"""Step A2 (1C): 独立毎時ジョブ ``victim-record-hourly`` & ransomware.live 決定論書込。

設計: docs/design/post_north_star_hardening/00_necessity_and_design.md §3 Step A2 (1C)
- 対象: ``status='posted'``・``victim_record_checked_at=''``・``victim_record_attempts < 3``・
  ``COALESCE(s.scope, '') <> 'no_victim'`` かつ被害関連 (``victim_org`` エンティティあり OR
  ``category IN ('breach','incident','apt','apt_leak','malware')``) の直近記事を
  ``EVENT_TS_EXPR DESC`` 順で取得。
- 二重上限 (H1): 最大 25 件/時 **かつ** 全体締切 300 秒・1 件タイムアウト 45 秒。
  推論中は DB トランザクションを保持しない。
- 無限再推論防止 (H1): 正常完了時は ``victims=[]`` でも ``victim_record_checked_at`` と
  ``victim_record_model`` を記録し、失敗・タイムアウト時は ``victim_record_attempts += 1``
  (上限 3 回で自動スキップ)。
- 構造化済の ``ransomware.live`` は LLM を使わず取込時に決定論で ``article_victims`` へ
  直書きする (H1 省力化)。
- 保存直後に ``evaluate_article_victims_shadow()`` を実行し、C1〜C7 30 日 shadow 実証時計を
  始動する。
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from src.cti.victim_record import (
    VictimRecord,
    build_victim_record_prompt,
    check_record,
)
from src.cti.victim_shadow import (
    LegacyC1ToC7Snapshot,
    evaluate_article_victims_shadow,
    parse_count_expr,
)
from src.kb.resolver import get_default_resolver
from src.logging_config import get_logger
from src.scheduler.job_outcome import JobOutcome
from src.storage.article_victims_store import ArticleVictimRow, upsert_article_victims
from src.storage.event_time import EVENT_TS_EXPR, event_ts_dt_sql
from src.storage.run_history import RunHistoryRepository
from src.tools.model_tiers import Step, build_llm_for
from src.tools.task_prefix import prefix_for

_log = get_logger(__name__)

VICTIM_RECORD_HOURLY_CAP = 25
VICTIM_RECORD_MAX_ATTEMPTS = 3
VICTIM_RECORD_LOOKBACK_DAYS = 7
VICTIM_RECORD_DEADLINE_SECONDS = 300.0
VICTIM_RECORD_PER_ITEM_TIMEOUT_SECONDS = 45.0

_VICTIM_CATEGORIES: tuple[str, ...] = ("breach", "incident", "apt", "apt_leak", "malware")


def _resolve_victim_row(
    article_id: str,
    idx: int,
    *,
    name: str,
    role: str,
    impact: str,
    confirmation: str,
    count_expr: str | None,
    count_scope: str,
    size: str,
    access_confirmed: bool,
    country_llm: str | None,
    sector_llm: str | None,
    resolver: Any,
    now_iso: str,
) -> ArticleVictimRow:
    country_resolved: str | None = (country_llm or "").strip().upper() or None
    sector_resolved: str | None = (sector_llm or "").strip().lower() or None
    kb_entity_id: str | None = None
    is_ci = False
    res_src = "article" if (country_resolved or sector_resolved) else "none"

    if resolver is not None and name.strip():
        try:
            kb = resolver.resolve_org(name)
            if kb.effective_country_iso:
                country_resolved = kb.effective_country_iso
                res_src = "kb_exact" if kb.kind == "entity" else "kb_nta"
            if kb.entity is not None:
                kb_entity_id = kb.entity.cluster_id
                if kb.entity.sector_canonical and not sector_resolved:
                    sector_resolved = kb.entity.sector_canonical
                is_ci = bool(kb.entity.is_critical_infra)
                res_src = "kb_exact"
        except Exception as e:  # noqa: BLE001 — KB 失敗で被害レコード保存自体は止めない
            _log.debug("victim_record_kb_resolve_failed", name=name[:60], error=str(e))

    return ArticleVictimRow(
        article_id=article_id,
        row_idx=idx,
        name=name.strip(),
        role=role,
        impact=impact,
        confirmation=confirmation,
        count_expr=count_expr,
        count_scope=count_scope,
        size=size,
        access_confirmed=access_confirmed,
        country_llm=country_llm,
        country_resolved=country_resolved,
        sector_llm=sector_llm,
        sector_resolved=sector_resolved,
        kb_entity_id=kb_entity_id,
        is_critical_infra=is_ci,
        resolution_source=res_src,
        created_at=now_iso,
    )


def record_ransomware_victim(
    repo: RunHistoryRepository,
    *,
    article_id: str,
    victim_name: str,
    country_iso: str | None = None,
    now: datetime | None = None,
) -> int:
    """構造化済の ransomware.live 声明を 0-LLM で ``article_victims`` へ決定論書込する (H1)。"""
    cleaned = (victim_name or "").strip()
    if not cleaned:
        return 0
    ref = now or datetime.now(UTC)
    now_iso = ref.isoformat()
    try:
        resolver: Any = get_default_resolver()
    except Exception:  # noqa: BLE001
        resolver = None
    row = _resolve_victim_row(
        article_id,
        0,
        name=cleaned,
        role="subject",
        impact="unknown",
        confirmation="claimed_only",
        count_expr=None,
        count_scope="none",
        size="unknown",
        access_confirmed=False,
        country_llm=(country_iso or "").strip().upper() or None,
        sector_llm=None,
        resolver=resolver,
        now_iso=now_iso,
    )
    saved = upsert_article_victims(repo, article_id, [row], now=ref)
    with repo._connect() as conn:  # noqa: SLF001
        conn.execute(
            "UPDATE articles "
            "SET victim_record_checked_at = ?, victim_record_model = ? "
            "WHERE article_id = ?",
            (now_iso, "deterministic:ransomware_live", article_id),
        )
    return saved


def pending_victim_record_articles(
    repo: RunHistoryRepository,
    *,
    cap: int = VICTIM_RECORD_HOURLY_CAP,
    lookback_days: int = VICTIM_RECORD_LOOKBACK_DAYS,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """未処理かつ試行上限未満の被害事案記事を ``EVENT_TS_EXPR DESC`` 順で取得する。"""
    ref = now or datetime.now(UTC)
    since = (ref - timedelta(days=lookback_days)).isoformat()
    anchor_expr = EVENT_TS_EXPR.format(a="a")
    dt_expr = event_ts_dt_sql("a.")
    cat_ph = ",".join("?" for _ in _VICTIM_CATEGORIES)
    sql = (
        f"SELECT a.article_id, a.title, a.feed_title, a.summary, a.body, a.category, "  # noqa: S608
        f"  a.posted_channel, a.importance, a.routing_jp, a.routing_severity, "
        f"  a.victim_country_iso, a.victim_sector_canonical, ({anchor_expr}) AS event_ts, "
        f"  s.confirmation AS axes_confirmation "
        "FROM articles a "
        "LEFT JOIN article_severity_axes s ON s.article_id = a.article_id "
        "WHERE a.status = 'posted' "
        "  AND COALESCE(a.victim_record_checked_at, '') = '' "
        "  AND COALESCE(a.victim_record_attempts, 0) < ? "
        "  AND COALESCE(s.scope, '') <> 'no_victim' "
        f"  AND {dt_expr} >= datetime(?) "
        f"  AND (LOWER(COALESCE(a.category, '')) IN ({cat_ph}) "
        "       OR EXISTS (SELECT 1 FROM article_entities e "
        "                  WHERE e.article_id = a.article_id AND e.entity_type = 'victim_org')) "
        f"ORDER BY ({anchor_expr}) DESC "
        "LIMIT ?"
    )
    params: tuple[Any, ...] = (VICTIM_RECORD_MAX_ATTEMPTS, since, *_VICTIM_CATEGORIES, int(cap))
    with repo._connect() as conn:  # noqa: SLF001
        rows = conn.execute(sql, params).fetchall()
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for r in rows:
        aid = str(r["article_id"])
        if aid in seen:
            continue
        seen.add(aid)
        out.append(dict(r))
    return out


def count_pending_victim_record_backlog(
    repo: RunHistoryRepository,
    *,
    older_than_hours: int = 3,
    lookback_days: int = VICTIM_RECORD_LOOKBACK_DAYS,
    now: datetime | None = None,
) -> int:
    """``older_than_hours`` 以上滞留している未処理被害記事の件数を返す (監視用)。"""
    ref = now or datetime.now(UTC)
    since = (ref - timedelta(days=lookback_days)).isoformat()
    stale_before = (ref - timedelta(hours=older_than_hours)).isoformat()
    dt_expr = event_ts_dt_sql("a.")
    cat_ph = ",".join("?" for _ in _VICTIM_CATEGORIES)
    sql = (
        "SELECT COUNT(DISTINCT a.article_id) AS cnt "  # noqa: S608
        "FROM articles a "
        "LEFT JOIN article_severity_axes s ON s.article_id = a.article_id "
        "WHERE a.status = 'posted' "
        "  AND COALESCE(a.victim_record_checked_at, '') = '' "
        "  AND COALESCE(a.victim_record_attempts, 0) < ? "
        "  AND COALESCE(s.scope, '') <> 'no_victim' "
        f"  AND {dt_expr} >= datetime(?) "
        "  AND a.created_at < ? "
        f"  AND (LOWER(COALESCE(a.category, '')) IN ({cat_ph}) "
        "       OR EXISTS (SELECT 1 FROM article_entities e "
        "                  WHERE e.article_id = a.article_id AND e.entity_type = 'victim_org'))"
    )
    params: tuple[Any, ...] = (
        VICTIM_RECORD_MAX_ATTEMPTS,
        since,
        stale_before,
        *_VICTIM_CATEGORIES,
    )
    with repo._connect() as conn:  # noqa: SLF001
        row = conn.execute(sql, params).fetchone()
    return int(row["cnt"] or 0) if row is not None else 0


def _build_legacy_snapshot(item: dict[str, Any]) -> LegacyC1ToC7Snapshot:
    vcc = str(item.get("victim_country_iso") or "").strip().upper()
    vsec = str(item.get("victim_sector_canonical") or "").strip().lower()
    rjp = str(item.get("routing_jp") or "").strip().lower()
    conf = str(item.get("axes_confirmation") or "").strip().lower()
    ch = str(item.get("posted_channel") or "").strip().lower()
    is_jp = vcc == "JP" or rjp in ("direct", "jp_direct", "true", "yes")
    is_confirmed = conf == "confirmed" or (conf == "" and ch == "alert")
    return LegacyC1ToC7Snapshot(
        c1_jp_urgent_eligible=is_jp and is_confirmed,
        c2_v2_alert_subject_confirmed=is_confirmed,
        c4_japan_subject=is_jp,
        c5_stated_victim_count=parse_count_expr(str(item.get("summary") or "")),
        c6_victim_country=vcc,
        c7_victim_sector=vsec,
        c7_jp_ci_hit=False,
    )


async def run_victim_record_hourly(
    *,
    repo: RunHistoryRepository | None = None,
    llm: Any | None = None,
    cap: int = VICTIM_RECORD_HOURLY_CAP,
    deadline_seconds: float = VICTIM_RECORD_DEADLINE_SECONDS,
    per_item_timeout: float = VICTIM_RECORD_PER_ITEM_TIMEOUT_SECONDS,
    now: datetime | None = None,
) -> JobOutcome:
    """毎時 ``victim-record-hourly`` の実行本体。"""
    from src.config_loader import load_app_config

    store = repo or RunHistoryRepository()
    ref_now = now or datetime.now(UTC)
    todo = pending_victim_record_articles(store, cap=cap, now=ref_now)
    if not todo:
        return JobOutcome("empty", reason="no_pending", counts={"processed": 0, "failed": 0})

    client = llm or build_llm_for(Step.VICTIM_RECORD, load_app_config())
    model_name = str(getattr(client, "model", "") or "unknown")
    prefix = prefix_for(Step.VICTIM_RECORD, model_name)
    try:
        resolver: Any = get_default_resolver()
    except Exception:  # noqa: BLE001
        resolver = None

    started = time.monotonic()
    processed = 0
    saved_rows = 0
    zero_victim = 0
    failed = 0
    timed_out = False

    for item in todo:
        if (time.monotonic() - started) >= deadline_seconds:
            timed_out = True
            break

        aid = str(item["article_id"])
        title = str(item.get("title") or "")
        feed_title = str(item.get("feed_title") or "")
        date_str = str(item.get("event_ts") or "")[:10]
        body = str(item.get("body") or item.get("summary") or "")
        prompt = build_victim_record_prompt(title, feed_title, date_str, body)

        try:
            from src.tools.provenance import prompt_scope

            with prompt_scope("victim_record"):
                rec: VictimRecord = await asyncio.wait_for(
                    client.generate_structured(
                        f"{prefix}{prompt}",
                        VictimRecord,
                        temperature=0.0,
                        think=False,
                        max_attempts=1,
                    ),
                    timeout=per_item_timeout,
                )
        except Exception as e:  # noqa: BLE001 — 失敗は attempts++ で詰まりを防止
            failed += 1
            _log.warning(
                "victim_record_extract_failed",
                article_id=aid,
                error_type=type(e).__name__,
                error=str(e)[:160],
            )
            with store._connect() as conn:  # noqa: SLF001
                conn.execute(
                    "UPDATE articles "
                    "SET victim_record_attempts = COALESCE(victim_record_attempts, 0) + 1 "
                    "WHERE article_id = ?",
                    (aid,),
                )
            continue

        viols = check_record(rec, title, body)
        if viols:
            _log.info(
                "victim_record_check_violations",
                article_id=aid,
                violations=[v.kind for v in viols[:5]],
            )

        now_iso = datetime.now(UTC).isoformat()
        rows = [
            _resolve_victim_row(
                aid,
                idx,
                name=v.name,
                role=v.role,
                impact=v.impact,
                confirmation=v.confirmation,
                count_expr=v.count_expr,
                count_scope=v.count_scope,
                size=v.size,
                access_confirmed=v.access_confirmed,
                country_llm=v.country,
                sector_llm=v.sector,
                resolver=resolver,
                now_iso=now_iso,
            )
            for idx, v in enumerate(rec.victims)
        ]
        n_saved = upsert_article_victims(store, aid, rows)
        with store._connect() as conn:  # noqa: SLF001
            conn.execute(
                "UPDATE articles "
                "SET victim_record_checked_at = ?, victim_record_model = ? "
                "WHERE article_id = ?",
                (now_iso, model_name, aid),
            )
        processed += 1
        saved_rows += n_saved
        if n_saved == 0:
            zero_victim += 1

        try:
            evaluate_article_victims_shadow(store, aid, _build_legacy_snapshot(item), emit_log=True)
        except Exception as e:  # noqa: BLE001 — shadow 記録失敗は抽出成功を壊さない
            _log.warning("victim_shadow_eval_failed", article_id=aid, error=str(e)[:120])

    remaining = max(0, len(todo) - processed - failed)
    counts = {
        "processed": processed,
        "saved_rows": saved_rows,
        "zero_victim": zero_victim,
        "failed": failed,
        "remaining": remaining,
        "timed_out": int(timed_out),
    }
    _log.info("victim_record_hourly_done", **counts)
    if processed == 0 and failed > 0:
        return JobOutcome("failed", reason="all_items_failed", counts=counts)
    if failed > 0 or timed_out:
        return JobOutcome("degraded", reason="partial_or_deadline", counts=counts)
    return JobOutcome("ok", reason="done", counts=counts)
