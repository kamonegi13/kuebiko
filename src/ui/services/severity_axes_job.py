"""深刻度の軸を毎時付ける (毎時保守チェーンの段、2026-09-25)。

detect (朝夕) の時点で軸が揃っているよう、配信済み high/medium の記事に先回りで付ける。
detect 側にも穴埋め (上限 40) はあるが、朝夕の run でまとめて付けると数分かかるため
毎時に分散させる。1 件 ~3 秒 (s17) × 上限 40 ≈ 1 分 (並列 2)。

停止: ``SEVERITY_AXES_HOURLY=0``。軸の後に重要度の再設計の記録も付ける
(``importance_v2_job``、停止は ``IMPORTANCE_V2_RECORD=0``)。
上限: ``SEVERITY_AXES_HOURLY_CAP`` (既定 40)。
(深刻さ C の毎時記録は 2026-11-28 に停止・旗撤去済。過去記録は閲覧 API と保持期限のみ残す。)
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog

from src.tools import env

_log = structlog.get_logger(__name__)

_FLAG = "SEVERITY_AXES_HOURLY"
_CAP_ENV = "SEVERITY_AXES_HOURLY_CAP"
SUMMARY_TTP_AXIS_FILTER_ENV = "SUMMARY_TTP_AXIS_FILTER"
_TTP_FILTER_TARGET = "T1190"
DEFAULT_CAP = 40
#: 対象の窓。detect の候補窓 (24h) より広く取り、止まっていた時間の取りこぼしを拾う
LOOKBACK_HOURS = 72

_SQL = """
SELECT a.article_id, a.title, a.summary, a.importance
FROM articles a
WHERE a.status = 'posted' AND (a.importance IN ('high', 'medium'){low_jp})
  AND a.created_at >= ?
  AND NOT EXISTS (SELECT 1 FROM article_severity_axes s WHERE s.article_id = a.article_id)
ORDER BY a.created_at DESC
LIMIT ?
"""


_LOW_JP_CLAUSE = (
    " OR (a.importance = 'low' AND a.victim_country_iso = 'JP'"
    " AND a.category IN ('breach', 'incident'))"
)


def hourly_axes_enabled() -> bool:
    return env.flag(_FLAG, "1") != "0"


def hourly_axes_cap() -> int:
    raw = env.flag(_CAP_ENV, str(DEFAULT_CAP)).strip()
    return int(raw) if raw.isdigit() and int(raw) > 0 else DEFAULT_CAP


def ttp_axis_filter_mode() -> str:
    """IS-01: ``SUMMARY_TTP_AXIS_FILTER`` (``0``|``shadow``|``1``、既定 ``shadow``)。"""
    raw = env.flag(SUMMARY_TTP_AXIS_FILTER_ENV, "shadow").strip().lower()
    if raw in ("0", "shadow", "1"):
        return raw
    return "0"


def _delete_article_entity(repo: Any, article_id: str, entity_type: str, value: str) -> int:
    with repo._connect() as conn:  # noqa: SLF001 — repo 接続 seam 共有
        cur = conn.execute(
            "DELETE FROM article_entities WHERE article_id = ? AND entity_type = ? AND value = ?",
            (article_id, entity_type, value),
        )
        return int(cur.rowcount or 0)


def apply_ttp_axis_filter(repo: Any, article_ids: Sequence[str]) -> dict[str, int]:
    """IS-01: 軸保存後、``exploitation='disclosed_only'`` の記事から T1190 だけを外す。

    ``shadow`` は削除せず ``ttp_axis_filter_would_drop`` を記録する。``1`` でも同じ event を
    書き、戻すときに再投入できるようにする。過去の記事は遡って消さない。
    """
    mode = ttp_axis_filter_mode()
    if mode == "0" or not article_ids:
        return {"checked": 0, "candidates": 0, "dropped": 0}
    axes_map = repo.get_severity_axes(list(article_ids))
    candidates = 0
    dropped = 0
    for aid in article_ids:
        axes = axes_map.get(aid)
        if not axes or str(axes.get("exploitation") or "") != "disclosed_only":
            continue
        entities = repo.get_article_entities(aid)
        t1190_vals = [
            val for etype, val in entities if etype == "ttp" and val.upper() == _TTP_FILTER_TARGET
        ]
        if not t1190_vals:
            continue
        candidates += 1
        _log.info("ttp_axis_filter_would_drop", article_id=aid, mode=mode)
        if mode == "1":
            for val in t1190_vals:
                dropped += _delete_article_entity(repo, aid, "ttp", val)
    return {"checked": len(article_ids), "candidates": candidates, "dropped": dropped}


def pending_articles(
    repo: Any, *, cap: int, now: datetime | None = None
) -> list[tuple[str, str, str]]:
    """軸が無い配信済み high/medium を新しい順に最大 cap 件 (同一 id の重複行は 1 件に)。"""
    from src.cti.importance_v2_inline import low_jp_breach_mode

    since = ((now or datetime.now(UTC)) - timedelta(hours=LOOKBACK_HOURS)).isoformat()
    # AXES_LOW_JP_BREACH=1: low の国内の breach / incident も (inline と同じ対象、2026-11-28)
    low_jp = _LOW_JP_CLAUSE if low_jp_breach_mode() == "1" else ""
    with repo._connect() as conn:  # noqa: SLF001 — 読み取り専用の接続 seam 共有
        rows = conn.execute(_SQL.format(low_jp=low_jp), (since, cap * 2)).fetchall()
        # H-G: low JP 選抜は KB-2-06 通過まで KB 補完前値 (prev_value) で隔離する
        low_ids = [str(r["article_id"]) for r in rows if str(r["importance"] or "") == "low"]
        kb_prev: dict[str, str | None] = {}
        if low_ids:
            from src.kb.stage1_consumers import restore_pre_kb_field_map

            kb_prev = restore_pre_kb_field_map(conn, low_ids, "victim_country_iso")
    seen: dict[str, tuple[str, str, str]] = {}
    for r in rows:
        aid = str(r["article_id"])
        if str(r["importance"] or "") == "low" and aid in kb_prev and kb_prev[aid] != "JP":
            continue
        seen.setdefault(aid, (aid, str(r["title"] or ""), str(r["summary"] or "")))
    return list(seen.values())[:cap]


async def run_severity_axes_hourly() -> dict[str, Any]:
    """毎時ジョブの入口。戻り値は run_history に載せる要約。"""
    return await _run_axes_stage()


async def _run_axes_stage() -> dict[str, Any]:
    if not hourly_axes_enabled():
        _log.info("severity_axes_hourly_disabled")
        return {"skipped": "flag_off"}
    from src.config_loader import load_app_config
    from src.cti.severity_axes import classify_axes, fetch_bodies, fetch_published
    from src.storage.run_history import RunHistoryRepository
    from src.synthesis.grounded.detect_ml import ensure_axes
    from src.tools.model_tiers import Step, build_llm_for

    repo = RunHistoryRepository()
    cap = hourly_axes_cap()
    todo = pending_articles(repo, cap=cap)
    if not todo:
        return {"pending": 0, "saved": 0, "importance_v2": _record_v2(repo)}
    llm = build_llm_for(Step.SEVERITY_AXES, load_app_config())

    async def _classify(
        title: str, summary: str, body: str = "", published: str | None = None
    ) -> dict[str, str] | None:
        axes = await classify_axes(llm, title, summary, body, published)
        return axes.model_dump() if axes is not None else None

    saved = await ensure_axes(
        repo,
        todo,
        _classify,
        model_label=str(getattr(llm, "model", "")),
        limit=cap,
        bodies=fetch_bodies(repo, [t[0] for t in todo]),
        published=fetch_published(repo, [t[0] for t in todo]),
    )
    ttp_filter = apply_ttp_axis_filter(repo, [t[0] for t in todo])
    _log.info("severity_axes_hourly_done", pending=len(todo), saved=saved, ttp_filter=ttp_filter)
    return {
        "pending": len(todo),
        "saved": saved,
        "ttp_filter": ttp_filter,
        "importance_v2": _record_v2(repo),
    }


def _record_v2(repo: Any) -> dict[str, Any]:
    """軸が付いた記事に、重要度の再設計の記録を付ける (失敗しても軸の段は成功のまま)。"""
    from src.ui.services.importance_v2_job import record_importance_v2

    try:
        return record_importance_v2(repo)
    except Exception as e:  # noqa: BLE001 — 記録のみの段。本処理を止めない
        _log.warning("importance_v2_record_failed", error=type(e).__name__, detail=str(e)[:200])
        return {"error": type(e).__name__}
