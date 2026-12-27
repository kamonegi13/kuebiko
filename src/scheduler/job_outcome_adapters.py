"""各ジョブの戻り値を M2 契約の ``JobOutcome`` へ正規化するアダプタ群。

サービス層の既存戻り値 (dict 等) の後方互換を保ちつつ、スケジューラ登録側で
全ジョブが ``jobs.md`` の対応表どおりの ``JobOutcome`` を返すことを保証する。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from src.scheduler.job_outcome import JobOutcome, outcome_from_result


def _int(m: Mapping[str, Any], key: str, default: int = 0) -> int:
    val = m.get(key, default)
    if isinstance(val, bool) or not isinstance(val, int):
        return default
    return int(val)


def _all_ints(m: Mapping[str, Any]) -> dict[str, int]:
    return {str(k): v for k, v in m.items() if isinstance(v, int) and not isinstance(v, bool)}


def _skipped_reason(m: Mapping[str, Any]) -> str | None:
    s = m.get("skipped")
    if isinstance(s, str) and s.strip():
        return s.strip()[:200]
    return None


def wrap_async(
    fn: Callable[[], Awaitable[Any]],
    adapter: Callable[[Any], JobOutcome],
) -> Callable[[], Awaitable[JobOutcome]]:
    """非同期ジョブ関数を ``JobOutcome`` 返却関数へ包む。"""

    async def _wrapped() -> JobOutcome:
        return adapter(await fn())

    return _wrapped


def adapt_embedding_backfill(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    if not isinstance(res, Mapping):
        return outcome_from_result(res)
    if reason := _skipped_reason(res):
        return JobOutcome("skipped", reason=reason)
    counts = _all_ints(res)
    embedded = _int(res, "embedded")
    failed = _int(res, "failed")
    if failed > 0 and embedded == 0:
        return JobOutcome("failed", counts=counts, reason="all_embeddings_failed")
    if failed > 0:
        return JobOutcome("degraded", counts=counts, reason="partial_embedding_errors")
    if embedded == 0:
        return JobOutcome("empty", counts=counts)
    return JobOutcome("ok", counts=counts)


def adapt_pir_judge_hourly(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    if not isinstance(res, Mapping):
        return outcome_from_result(res)
    if reason := _skipped_reason(res):
        return JobOutcome("skipped", reason=reason)
    counts = {k: _int(res, k) for k in ("candidates", "judged", "errors")}
    if _int(res, "pirs", default=1) == 0:
        return JobOutcome("skipped", counts=counts, reason="no_pirs")
    aborted = res.get("aborted")
    if aborted:
        return JobOutcome("degraded", counts=counts, reason=str(aborted)[:200])
    errors = counts["errors"]
    judged = counts["judged"]
    if errors > 0 and judged == 0:
        return JobOutcome("failed", counts=counts, reason="all_judges_failed")
    if errors > 0:
        return JobOutcome("degraded", counts=counts, reason="partial_judge_errors")
    if counts["candidates"] == 0:
        return JobOutcome("empty", counts=counts)
    return JobOutcome("ok", counts=counts)


def adapt_eventnews_hourly(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    if not isinstance(res, Mapping):
        return outcome_from_result(res)
    if reason := _skipped_reason(res):
        return JobOutcome("skipped", reason=reason)
    attempted = _int(res, "attempted", default=_int(res, "candidates"))
    generated = _int(res, "generated")
    failed = _int(res, "failed")
    counts = {"attempted": attempted, "generated": generated, "failed": failed}
    if failed > 0 and generated == 0:
        return JobOutcome("failed", counts=counts, reason="all_eventnews_failed")
    if failed > 0:
        return JobOutcome("degraded", counts=counts, reason="partial_eventnews_errors")
    if attempted == 0:
        return JobOutcome("empty", counts=counts)
    return JobOutcome("ok", counts=counts)


def adapt_eventnews_merge(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    if not isinstance(res, Mapping):
        return outcome_from_result(res)
    if reason := _skipped_reason(res):
        if reason in ("ml_not_ready", "cannot_link_unavailable"):
            return JobOutcome("failed", reason=reason)
        return JobOutcome("skipped", reason=reason)
    counts = {
        k: _int(res, k) for k in ("pairs_scored", "applied_groups", "regenerated", "regen_pending")
    }
    if counts["pairs_scored"] == 0:
        return JobOutcome("empty", counts=counts)
    return JobOutcome("ok", counts=counts)


def adapt_kev_refresh(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    if not isinstance(res, Mapping):
        return outcome_from_result(res)
    counts = {k: _int(res, k) for k in ("total", "new", "recorded")}
    if res.get("error"):
        return JobOutcome("failed", counts=counts, reason=str(res["error"])[:200])
    if counts["new"] == 0:
        return JobOutcome("empty", counts=counts)
    return JobOutcome("ok", counts=counts)


def adapt_body_translate_backlog(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    if not isinstance(res, Mapping):
        return outcome_from_result(res)
    if reason := _skipped_reason(res):
        return JobOutcome("skipped", reason=reason)
    counts = _all_ints(res)
    picked = _int(res, "picked")
    translated = _int(res, "translated")
    failed = _int(res, "failed")
    if picked == 0:
        return JobOutcome("empty", counts=counts)
    if translated == 0 and failed > 0:
        return JobOutcome("failed", counts=counts, reason="all_translations_failed")
    if failed > 0:
        return JobOutcome("degraded", counts=counts, reason="partial_translation_errors")
    return JobOutcome("ok", counts=counts)


def adapt_body_refetch_backlog(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    if not isinstance(res, Mapping):
        return outcome_from_result(res)
    if reason := _skipped_reason(res):
        return JobOutcome("skipped", reason=reason)
    counts = _all_ints(res)
    if _int(res, "picked") == 0:
        return JobOutcome("empty", counts=counts)
    return JobOutcome("ok", counts=counts)


def adapt_severity_axes(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    if not isinstance(res, Mapping):
        return outcome_from_result(res)
    if reason := _skipped_reason(res):
        return JobOutcome("skipped", reason=reason)
    pending = _int(res, "pending")
    saved = _int(res, "saved")
    counts = {"pending": pending, "saved": saved}
    v2 = res.get("importance_v2")
    if isinstance(v2, Mapping) and v2.get("error"):
        return JobOutcome("degraded", counts=counts, reason=str(v2["error"])[:200])
    if pending == 0:
        return JobOutcome("empty", counts=counts)
    if saved == 0 and pending > 0:
        return JobOutcome("failed", counts=counts, reason="none_saved")
    return JobOutcome("ok", counts=counts)


def adapt_ledger_reassess(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    if not isinstance(res, Mapping):
        return outcome_from_result(res)
    if reason := _skipped_reason(res):
        return JobOutcome("skipped", reason=reason)
    counts = {"judgments": _int(res, "judgments"), "moved": _int(res, "moved")}
    if counts["judgments"] == 0:
        return JobOutcome("empty", counts=counts)
    return JobOutcome("ok", counts=counts)


def adapt_public_reachability(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    if not isinstance(res, Mapping):
        return outcome_from_result(res)
    if reason := _skipped_reason(res):
        return JobOutcome("skipped", reason=reason)
    counts = {"status": _int(res, "status")} if isinstance(res.get("status"), int) else {}
    if res.get("probe_broken"):
        return JobOutcome(
            "failed",
            counts=counts,
            reason=str(res.get("error") or "probe_broken")[:200],
        )
    if res.get("ok") is False:
        reason_text = str(res.get("error") or f"http_{res.get('status')}")[:200]
        return JobOutcome("failed", counts=counts, reason=reason_text)
    return JobOutcome("ok", counts=counts)


def adapt_semantic_gates(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    if not isinstance(res, Mapping):
        return outcome_from_result(res)
    if reason := _skipped_reason(res):
        return JobOutcome("skipped", reason=reason)
    counts: dict[str, int] = {}
    total_gates = 0
    error_gates: list[str] = []
    for gate, val in res.items():
        if not isinstance(val, Mapping):
            continue
        total_gates += 1
        if val.get("error"):
            error_gates.append(str(gate))
        else:
            counts[str(gate)] = sum(
                v for v in val.values() if isinstance(v, int) and not isinstance(v, bool)
            )
    if total_gates > 0 and len(error_gates) == total_gates:
        return JobOutcome(
            "failed", counts=counts, reason=f"all_gates_error:{','.join(error_gates)}"[:200]
        )
    if error_gates:
        return JobOutcome(
            "degraded", counts=counts, reason=f"gate_errors:{','.join(error_gates)}"[:200]
        )
    if sum(counts.values()) == 0:
        return JobOutcome("empty", counts=counts)
    return JobOutcome("ok", counts=counts)


def adapt_kev_rederive(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    if not isinstance(res, Mapping):
        return outcome_from_result(res)
    if reason := _skipped_reason(res):
        return JobOutcome("skipped", reason=reason)
    counts = {k: _int(res, k) for k in ("candidates", "processed", "up")}
    if res.get("error"):
        return JobOutcome("failed", counts=counts, reason=str(res["error"])[:200])
    if counts["candidates"] == 0:
        return JobOutcome("empty", counts=counts)
    return JobOutcome("ok", counts=counts)


def adapt_ransomware_ingest(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    if not isinstance(res, Mapping):
        return outcome_from_result(res)
    if reason := _skipped_reason(res):
        return JobOutcome("skipped", reason=reason)
    counts = {k: _int(res, k) for k in ("fetched", "new", "posted_jp", "collected", "skipped")}
    if counts["fetched"] == 0:
        return JobOutcome("failed", counts=counts, reason="fetched_zero")
    if counts["new"] == 0:
        return JobOutcome("empty", counts=counts)
    return JobOutcome("ok", counts=counts)


def adapt_graph_edges_daily(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    if not isinstance(res, Mapping):
        return outcome_from_result(res)
    if reason := _skipped_reason(res):
        return JobOutcome("skipped", reason=reason)
    written = _int(res, "written")
    counts = {"written": written}
    if written == 0:
        return JobOutcome("empty", counts=counts)
    return JobOutcome("ok", counts=counts)


def adapt_weekly_veto_sample(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    if not isinstance(res, Mapping):
        return outcome_from_result(res)
    if reason := _skipped_reason(res):
        return JobOutcome("skipped", reason=reason)
    counts = _all_ints(res)
    if res.get("recent_merge_error"):
        return JobOutcome(
            "degraded",
            counts=counts,
            reason=f"recent_merge:{res['recent_merge_error']}"[:200],
        )
    if not counts or all(v == 0 for v in counts.values()):
        return JobOutcome("empty", counts=counts)
    return JobOutcome("ok", counts=counts)


def adapt_actor_history_distill(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    if not isinstance(res, Mapping):
        return outcome_from_result(res)
    if reason := _skipped_reason(res):
        return JobOutcome("skipped", reason=reason)
    counts = _all_ints(res)
    if not counts or all(v == 0 for v in counts.values()):
        return JobOutcome("empty", counts=counts)
    return JobOutcome("ok", counts=counts)


def adapt_ua_health(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    if not isinstance(res, Mapping):
        return outcome_from_result(res)
    status = str(res.get("status") or "")
    counts = {"canaries": _int(res, "canaries")} if isinstance(res.get("canaries"), int) else {}
    if status == "degraded_no_fix":
        return JobOutcome("failed", counts=counts, reason="degraded_no_fix")
    if status == "no_canaries":
        return JobOutcome("empty", counts=counts, reason="no_canaries")
    if status in ("healthy", "self_healed", "updated"):
        return JobOutcome("ok", counts=counts, reason=status)
    return JobOutcome("ok", counts=counts, reason=status[:200])


def adapt_goldset_eval(res: Any) -> JobOutcome:
    if isinstance(res, JobOutcome):
        return res
    status = str(getattr(res, "status", "") or "")
    detail = str(getattr(res, "detail", "") or "")
    done = getattr(res, "done", 0)
    total = getattr(res, "total", 0)
    counts = {
        "done": int(done) if isinstance(done, int) and not isinstance(done, bool) else 0,
        "total": int(total) if isinstance(total, int) and not isinstance(total, bool) else 0,
    }
    if status == "ran":
        return JobOutcome("ok", counts=counts, reason=detail[:200])
    if status == "partial":
        return JobOutcome("degraded", counts=counts, reason=detail[:200] or "partial")
    if status in ("error", "skipped_no_goldset"):
        return JobOutcome("failed", counts=counts, reason=(detail or status)[:200])
    if status.startswith("skipped") or status == "dry_run":
        return JobOutcome("skipped", counts=counts, reason=(status or detail)[:200])
    return JobOutcome("failed", counts=counts, reason=(detail or status or "unknown")[:200])
