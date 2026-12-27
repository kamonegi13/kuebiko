"""JobOutcome 型・adapter・集約・永続化のテスト (M2 移行 1)。"""

from __future__ import annotations

import json
from pathlib import Path

from src.scheduler.job_outcome import (
    JobOutcome,
    aggregate,
    legacy_status,
    outcome_from_result,
)
from src.storage.run_history import RunHistoryRepository


def test_error_dict_is_failed() -> None:
    out = outcome_from_result({"error": "upstream timeout"})
    assert out.status == "failed"
    assert out.reason == "upstream timeout"

    probe = outcome_from_result({"probe_broken": True})
    assert probe.status == "failed"
    assert probe.reason == "probe_broken"


def test_outcome_from_result_variants() -> None:
    existing = JobOutcome("degraded", counts={"a": 1}, reason="partial")
    assert outcome_from_result(existing) is existing

    none_out = outcome_from_result(None)
    assert none_out == JobOutcome("ok", reason="untyped")

    skipped = outcome_from_result({"skipped": "flag_off"})
    assert skipped == JobOutcome("skipped", reason="flag_off")

    counts_out = outcome_from_result({"fetched": 10, "ok": True, "label": "x", "saved": 3})
    assert counts_out == JobOutcome("ok", counts={"fetched": 10, "saved": 3})


def test_aggregate_one_failed_step_is_degraded() -> None:
    agg = aggregate(
        [
            ("step_a", JobOutcome("ok")),
            ("step_b", JobOutcome("failed", reason="boom")),
            ("step_c", JobOutcome("skipped", reason="heavy_window")),
        ]
    )
    assert agg.status == "degraded"
    assert agg.counts == {"ok": 1, "empty": 0, "skipped": 1, "degraded": 0, "failed": 1}
    assert "failed: step_b" in agg.reason
    assert "skipped: step_c" in agg.reason


def test_aggregate_all_branches() -> None:
    assert aggregate([]).status == "empty"
    assert aggregate([("a", JobOutcome("failed")), ("b", JobOutcome("failed"))]).status == "failed"
    assert (
        aggregate([("a", JobOutcome("skipped")), ("b", JobOutcome("skipped"))]).status == "skipped"
    )
    assert aggregate([("a", JobOutcome("empty")), ("b", JobOutcome("skipped"))]).status == "empty"
    assert aggregate([("a", JobOutcome("ok")), ("b", JobOutcome("empty"))]).status == "ok"


def test_legacy_status_mapping() -> None:
    assert legacy_status(JobOutcome("ok")) == "succeeded"
    assert legacy_status(JobOutcome("empty")) == "succeeded"
    assert legacy_status(JobOutcome("skipped")) == "succeeded"
    assert legacy_status(JobOutcome("degraded")) == "partial_failure"
    assert legacy_status(JobOutcome("failed")) == "failed"


def test_record_job_run_persists_outcome_columns(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "outcome.db")
    out = JobOutcome(
        status="degraded",
        counts={"fetched": 5, "failed": 1},
        reason="contact ops@example.com failed",
    )
    repo.record_job_run("demo-job", status=legacy_status(out), detail="d", outcome=out)

    with repo._connect() as conn:
        last = conn.execute(
            "SELECT status, outcome, reason, counts_json FROM job_last_run WHERE job_id = ?",
            ("demo-job",),
        ).fetchone()
        log = conn.execute(
            "SELECT status, outcome, reason, counts_json FROM job_run_log WHERE job_id = ?",
            ("demo-job",),
        ).fetchone()
    assert last is not None and log is not None
    for row in (last, log):
        assert row["status"] == "partial_failure"
        assert row["outcome"] == "degraded"
        assert "ops@example.com" not in row["reason"]
        assert "<masked-email>" in row["reason"]
        assert json.loads(row["counts_json"]) == {"failed": 1, "fetched": 5}


def test_upkeep_job_outcome_adapters() -> None:
    from src.scheduler import job_outcome_adapters as a

    assert a.adapt_embedding_backfill({"skipped": "flag_off"}).status == "skipped"
    assert a.adapt_embedding_backfill({"embedded": 0, "failed": 2}).status == "failed"
    assert a.adapt_embedding_backfill({"embedded": 3, "failed": 1}).status == "degraded"
    assert a.adapt_embedding_backfill({"embedded": 0, "failed": 0}).status == "empty"
    assert a.adapt_embedding_backfill({"embedded": 5, "failed": 0}).status == "ok"

    assert (
        a.adapt_pir_judge_hourly({"pirs": 0, "candidates": 0, "judged": 0, "errors": 0}).status
        == "skipped"
    )
    assert (
        a.adapt_pir_judge_hourly(
            {"pirs": 2, "candidates": 5, "judged": 1, "errors": 0, "aborted": "timeout"}
        ).status
        == "degraded"
    )
    assert (
        a.adapt_pir_judge_hourly({"pirs": 2, "candidates": 5, "judged": 0, "errors": 2}).status
        == "failed"
    )
    assert (
        a.adapt_pir_judge_hourly({"pirs": 2, "candidates": 5, "judged": 3, "errors": 1}).status
        == "degraded"
    )
    assert (
        a.adapt_pir_judge_hourly({"pirs": 2, "candidates": 0, "judged": 0, "errors": 0}).status
        == "empty"
    )
    assert (
        a.adapt_pir_judge_hourly({"pirs": 2, "candidates": 3, "judged": 3, "errors": 0}).status
        == "ok"
    )

    assert a.adapt_eventnews_hourly({"skipped": "flag_off"}).status == "skipped"
    assert (
        a.adapt_eventnews_hourly({"attempted": 2, "generated": 0, "failed": 2}).status == "failed"
    )
    assert (
        a.adapt_eventnews_hourly({"attempted": 2, "generated": 1, "failed": 1}).status == "degraded"
    )
    assert a.adapt_eventnews_hourly({"candidates": 0, "generated": 0}).status == "empty"
    assert a.adapt_eventnews_hourly({"candidates": 4, "generated": 2}).status == "ok"

    assert a.adapt_eventnews_merge({"skipped": "ml_not_ready"}).status == "failed"
    assert a.adapt_eventnews_merge({"skipped": "cannot_link_unavailable"}).status == "failed"
    assert a.adapt_eventnews_merge({"skipped": "flag_off"}).status == "skipped"
    assert a.adapt_eventnews_merge({"pairs_scored": 0}).status == "empty"
    assert a.adapt_eventnews_merge({"pairs_scored": 5, "applied_groups": 1}).status == "ok"

    assert (
        a.adapt_kev_refresh({"total": 0, "new": 0, "recorded": 0, "error": "boom"}).status
        == "failed"
    )
    assert a.adapt_kev_refresh({"total": 100, "new": 0, "recorded": 0}).status == "empty"
    assert a.adapt_kev_refresh({"total": 101, "new": 1, "recorded": 1}).status == "ok"

    assert (
        a.adapt_body_translate_backlog({"picked": 0, "translated": 0, "failed": 0}).status
        == "empty"
    )
    assert (
        a.adapt_body_translate_backlog({"picked": 3, "translated": 0, "failed": 3}).status
        == "failed"
    )
    assert (
        a.adapt_body_translate_backlog({"picked": 3, "translated": 2, "failed": 1}).status
        == "degraded"
    )
    assert (
        a.adapt_body_translate_backlog({"picked": 3, "translated": 3, "failed": 0}).status == "ok"
    )

    assert a.adapt_body_refetch_backlog({"picked": 0, "refetched_full": 0}).status == "empty"
    assert (
        a.adapt_body_refetch_backlog({"picked": 2, "refetched_full": 0, "still_stump": 2}).status
        == "ok"
    )

    assert a.adapt_severity_axes({"skipped": "flag_off"}).status == "skipped"
    assert (
        a.adapt_severity_axes({"pending": 0, "saved": 0, "importance_v2": {"error": "x"}}).status
        == "degraded"
    )
    assert a.adapt_severity_axes({"pending": 0, "saved": 0}).status == "empty"
    assert a.adapt_severity_axes({"pending": 3, "saved": 0}).status == "failed"
    assert a.adapt_severity_axes({"pending": 3, "saved": 2}).status == "ok"

    assert a.adapt_ledger_reassess({"skipped": "ledger_busy"}).status == "skipped"
    assert a.adapt_ledger_reassess({"judgments": 0, "moved": 0}).status == "empty"
    assert a.adapt_ledger_reassess({"judgments": 4, "moved": 1}).status == "ok"

    assert a.adapt_public_reachability({"skipped": "no_public_url"}).status == "skipped"
    assert a.adapt_public_reachability({"probe_broken": True, "error": "dns"}).status == "failed"
    assert (
        a.adapt_public_reachability({"ok": False, "status": 502, "error": None}).status == "failed"
    )
    assert a.adapt_public_reachability({"ok": True, "status": 200}).status == "ok"

    assert a.adapt_semantic_gates({"g1": {"error": "x"}}).status == "failed"
    assert a.adapt_semantic_gates({"g1": {"error": "x"}, "g2": {"checked": 2}}).status == "degraded"
    assert a.adapt_semantic_gates({"g1": {"checked": 0}}).status == "empty"
    assert a.adapt_semantic_gates({"g1": {"checked": 3}}).status == "ok"

    assert (
        a.adapt_kev_rederive({"candidates": 0, "processed": 0, "up": 0, "error": "e"}).status
        == "failed"
    )
    assert a.adapt_kev_rederive({"candidates": 0, "processed": 0, "up": 0}).status == "empty"
    assert a.adapt_kev_rederive({"candidates": 2, "processed": 2, "up": 1}).status == "ok"


def test_daily_and_weekly_job_outcome_adapters() -> None:
    from types import SimpleNamespace

    from src.scheduler import job_outcome_adapters as a

    assert a.adapt_ransomware_ingest({"fetched": 0, "new": 0}).status == "failed"
    assert a.adapt_ransomware_ingest({"fetched": 50, "new": 0}).status == "empty"
    assert a.adapt_ransomware_ingest({"fetched": 50, "new": 3, "posted_jp": 1}).status == "ok"

    assert a.adapt_graph_edges_daily({"written": 0}).status == "empty"
    assert a.adapt_graph_edges_daily({"written": 12}).status == "ok"

    assert a.adapt_weekly_veto_sample({"picked": 0, "marked": 0}).status == "empty"
    assert (
        a.adapt_weekly_veto_sample({"picked": 5, "recent_merge_error": "OSError"}).status
        == "degraded"
    )
    assert a.adapt_weekly_veto_sample({"picked": 5, "marked": 5}).status == "ok"

    assert a.adapt_actor_history_distill({"swept_titles": 0}).status == "empty"
    assert a.adapt_actor_history_distill({"swept_titles": 4}).status == "ok"

    assert a.adapt_ua_health({"status": "healthy", "canaries": 8}).status == "ok"
    assert a.adapt_ua_health({"status": "degraded_no_fix", "canaries": 8}).status == "failed"
    assert a.adapt_ua_health({"status": "no_canaries"}).status == "empty"

    assert a.adapt_goldset_eval(SimpleNamespace(status="ran", detail="ok")).status == "ok"
    assert (
        a.adapt_goldset_eval(SimpleNamespace(status="partial", detail="10/86")).status == "degraded"
    )
    assert a.adapt_goldset_eval(SimpleNamespace(status="error", detail="boom")).status == "failed"
    assert (
        a.adapt_goldset_eval(SimpleNamespace(status="skipped_no_goldset", detail="")).status
        == "failed"
    )
    assert (
        a.adapt_goldset_eval(SimpleNamespace(status="skipped_no_change", detail="")).status
        == "skipped"
    )
    assert a.adapt_goldset_eval(SimpleNamespace(status="dry_run", detail="")).status == "skipped"


def test_no_registered_job_callable_is_untyped() -> None:
    """全 bespoke/chain ジョブが dict / JobOutcome を返し untyped を防ぐ (M2 移行 7)。"""
    import ast
    import inspect

    app_path = Path(__file__).resolve().parents[2] / "src" / "ui" / "app.py"
    tree = ast.parse(app_path.read_text(encoding="utf-8"))

    # _register_bespoke_jobs 内のローカル関数定義と callables dict を検証
    reg_fn: ast.FunctionDef | None = None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_register_bespoke_jobs":
            reg_fn = node
            break
    assert reg_fn is not None

    local_fns: dict[str, ast.AsyncFunctionDef] = {}
    callables_dict: ast.Dict | None = None
    for stmt in reg_fn.body:
        if isinstance(stmt, ast.AsyncFunctionDef):
            local_fns[stmt.name] = stmt
        if (
            isinstance(stmt, ast.AnnAssign)
            and isinstance(stmt.target, ast.Name)
            and stmt.target.id == "callables"
            and isinstance(stmt.value, ast.Dict)
        ):
            callables_dict = stmt.value
    assert callables_dict is not None

    # 直接参照されるサービス関数の戻り値型も検査 (None 注釈を禁止)
    from src.eval.triage_drift import run_weekly_triage_drift
    from src.ui.services.cvss_refresh import run_cvss_refresh
    from src.ui.services.fill_rate_audit import run_weekly_fill_rate_audit
    from src.ui.services.geo_rescue_shadow_job import run_geo_rescue_shadow_hourly
    from src.ui.services.maintenance import run_daily_maintenance
    from src.ui.services.prompt_governance import run_weekly_prompt_governance
    from src.ui.services.source_health import run_daily_heartbeat

    direct_services: dict[str, object] = {
        "run_geo_rescue_shadow_hourly": run_geo_rescue_shadow_hourly,
        "run_cvss_refresh": run_cvss_refresh,
        "run_daily_maintenance": run_daily_maintenance,
        "run_daily_heartbeat": run_daily_heartbeat,
        "run_weekly_fill_rate_audit": run_weekly_fill_rate_audit,
        "run_weekly_prompt_governance": run_weekly_prompt_governance,
        "run_weekly_triage_drift": run_weekly_triage_drift,
    }

    offenders: list[str] = []
    for k_node, v_node in zip(callables_dict.keys, callables_dict.values, strict=True):
        assert isinstance(k_node, ast.Constant) and isinstance(k_node.value, str)
        jid = k_node.value
        # _oadapt.wrap_async(...) は必ず JobOutcome を返す
        if (
            isinstance(v_node, ast.Call)
            and isinstance(v_node.func, ast.Attribute)
            and v_node.func.attr == "wrap_async"
        ):
            continue
        if isinstance(v_node, ast.Name):
            fname = v_node.id
            if fname in local_fns:
                fn_ast = local_fns[fname]
                if fn_ast.returns is None or (
                    isinstance(fn_ast.returns, ast.Constant) and fn_ast.returns.value is None
                ):
                    offenders.append(f"{jid}: local {fname} returns None")
                continue
            if fname in direct_services:
                sig = inspect.signature(direct_services[fname])  # type: ignore[arg-type]
                if sig.return_annotation in (None, "None", inspect.Signature.empty):
                    offenders.append(f"{jid}: service {fname} returns None")
                continue
        offenders.append(f"{jid}: unrecognized callable {ast.dump(v_node)}")

    # _chain_runner の _run も None 返却でないこと
    chain_fn = next(
        s for s in reg_fn.body if isinstance(s, ast.FunctionDef) and s.name == "_chain_runner"
    )
    inner_run = next(s for s in chain_fn.body if isinstance(s, ast.AsyncFunctionDef))
    if inner_run.returns is None or (
        isinstance(inner_run.returns, ast.Constant) and inner_run.returns.value is None
    ):
        offenders.append("_chain_runner._run returns None")

    assert offenders == []
