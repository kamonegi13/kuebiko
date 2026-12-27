"""モデル品質・出力上限・出力ドリフト・goldset 評価の M3 監視。"""

from __future__ import annotations

import contextlib
import json
from collections import Counter
from datetime import UTC, datetime, timedelta

from src.ops.findings import Finding
from src.storage.run_history import RunHistoryRepository

_GOLDSET_STALE_DAYS = 21


def _as_utc(raw: object) -> datetime:
    dt = raw if isinstance(raw, datetime) else datetime.fromisoformat(str(raw))
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def check_models(repo: RunHistoryRepository, now: datetime) -> list[Finding]:
    """外部ティア陥落・トークン上限到達・出力ドリフト・goldset 異常を Finding で返す。"""
    from src.tools.model_tiers import Tier, resolve_tier_model
    from src.ui.services.output_drift_watch import (
        LENGTH_WARN,
        MIN_ARTICLES,
        RATE_WARN,
        WINDOW_DAYS,
        ChangeEvent,
        _collect_events,
        _fetch,
        cluster_events,
        window_stats,
    )
    from src.ui.services.source_health import _EXTERNAL_TIER_STALE_HOURS
    from src.ui.services.token_cap_watch import (
        MONITOR_STEPS,
        WINDOW_HOURS,
        _is_warning,
    )

    findings: list[Finding] = []

    # 1. models.external_fallback:<tier>
    assigned = resolve_tier_model(Tier.NARRATIVE)
    if any(assigned.startswith(p) for p in ("claudecode:", "anthropic:")):
        with repo._connect() as conn:  # noqa: SLF001
            row = conn.execute(
                "SELECT MAX(generated_at) AS last_any, "
                "MAX(CASE WHEN model NOT LIKE ? AND (model LIKE ? OR model LIKE ?) "
                "THEN generated_at END) AS last_ok FROM event_item_versions",
                ("%→%", "claudecode:%", "anthropic:%"),
            ).fetchone()
        if row and row["last_any"]:
            last_any = _as_utc(row["last_any"])
            if not row["last_ok"]:
                findings.append(
                    Finding(
                        key="models.external_fallback:narrative",
                        severity="warn",
                        title=f"外部ティア ({assigned}) の成功記録がありません",
                        detail={"count": 1},
                    )
                )
            else:
                gap_h = (last_any - _as_utc(row["last_ok"])).total_seconds() / 3600
                if gap_h > _EXTERNAL_TIER_STALE_HOURS:
                    findings.append(
                        Finding(
                            key="models.external_fallback:narrative",
                            severity="warn",
                            title=(
                                f"外部ティア ({assigned}) が {gap_h:.0f}h "
                                "ローカルへ落ち続けています"
                            ),
                            detail={"count": int(gap_h)},
                        )
                    )

    # 2. models.token_cap:<step> (製品 5 step + article_summary)
    since_cap = (now - timedelta(hours=WINDOW_HOURS)).isoformat()
    steps = tuple(MONITOR_STEPS)
    marks = ", ".join("?" for _ in steps)
    with repo._connect() as conn:  # noqa: SLF001
        cap_rows = conn.execute(
            "SELECT step, COUNT(*) AS n, SUM(COALESCE(hit_token_cap, 0)) AS cap"  # noqa: S608
            f" FROM llm_usage WHERE ts >= ? AND step IN ({marks}) GROUP BY step",
            (since_cap, *steps),
        ).fetchall()
    for r in cap_rows:
        step = str(r["step"])
        calls = int(r["n"] or 0)
        hits = int(r["cap"] or 0)
        if _is_warning(step, calls, hits):
            label = MONITOR_STEPS.get(step, step)
            findings.append(
                Finding(
                    key=f"models.token_cap:{step}",
                    severity="warn",
                    title=f"出力上限到達 ({WINDOW_HOURS}h): {label} {hits}/{calls}",
                    detail={"hits": hits, "calls": calls},
                )
            )

    # 3. models.output_drift:<metric>
    span = timedelta(days=WINDOW_DAYS)
    events: list[ChangeEvent] = []
    with contextlib.suppress(Exception):
        events = list(cluster_events(_collect_events(repo, now - 2 * span - timedelta(days=1))))
    due = [e for e in events if now - span - timedelta(days=1) <= e.at < now - span]
    for ev in due:
        before = _fetch(repo, ev.at - span, ev.at)
        after = _fetch(repo, ev.at, ev.at + span)
        if len(before) < MIN_ARTICLES or len(after) < MIN_ARTICLES:
            continue
        pre = window_stats(before)
        post = window_stats(after, feed_weights=Counter(r.feed for r in before))
        if abs(post.low_std - pre.low) >= RATE_WARN:
            findings.append(
                Finding(
                    key="models.output_drift:low_rate",
                    severity="info",
                    title=f"出力ドリフト ({ev.label}): low 率 {pre.low:.0%}→{post.low_std:.0%}",
                    detail={"before": round(pre.low, 3), "after": round(post.low_std, 3)},
                )
            )
        if abs(post.high - pre.high) >= RATE_WARN:
            findings.append(
                Finding(
                    key="models.output_drift:high_rate",
                    severity="info",
                    title=f"出力ドリフト ({ev.label}): high 率 {pre.high:.0%}→{post.high:.0%}",
                    detail={"before": round(pre.high, 3), "after": round(post.high, 3)},
                )
            )
        if abs(post.median_chars - pre.median_chars) >= LENGTH_WARN * max(pre.median_chars, 1):
            findings.append(
                Finding(
                    key="models.output_drift:summary_chars",
                    severity="info",
                    title=(
                        f"出力ドリフト ({ev.label}): 要約中央値 "
                        f"{round(pre.median_chars)}→{round(post.median_chars)} 字"
                    ),
                    detail={
                        "before": round(pre.median_chars, 1),
                        "after": round(post.median_chars, 1),
                    },
                )
            )

    # 4. eval.goldset_failed & eval.goldset_stale
    with repo._connect() as conn:  # noqa: SLF001
        gs_row = conn.execute(
            "SELECT outcome, reason, counts_json FROM job_last_run"
            " WHERE job_id = 'weekly-goldset-eval'"
        ).fetchone()
        if gs_row is not None and str(gs_row["outcome"] or "") in ("failed", "degraded"):
            try:
                cnt = json.loads(str(gs_row["counts_json"] or "{}"))
            except ValueError:
                cnt = {}
            done = int(cnt.get("done", 0)) if isinstance(cnt, dict) else 0
            total = int(cnt.get("total", 0)) if isinstance(cnt, dict) else 0
            label = str(gs_row["reason"] or gs_row["outcome"])
            findings.append(
                Finding(
                    key="eval.goldset_failed",
                    severity="warn",
                    title=f"goldset 週次評価が未完/失敗 ({label})",
                    detail={"label": label[:120], "done": done, "total": total},
                )
            )

        ver_row = None
        with contextlib.suppress(Exception):
            ver_row = conn.execute(
                "SELECT version, created_at FROM app_config_versions"
                " WHERE config_key = 'summarizer_rubric' ORDER BY version DESC LIMIT 1"
            ).fetchone()
        if ver_row is not None and ver_row["created_at"]:
            ver = int(ver_row["version"])
            created = _as_utc(ver_row["created_at"])
            age_days = (now - created).days
            if age_days >= _GOLDSET_STALE_DAYS:
                eval_row = conn.execute(
                    "SELECT COUNT(*) AS n FROM tuning_evals"
                    " WHERE prompt_id = 'summarizer' AND kind = 'goldset_cutover'"
                    "   AND to_version = ?",
                    (ver,),
                ).fetchone()
                if eval_row is None or int(eval_row["n"] or 0) == 0:
                    findings.append(
                        Finding(
                            key="eval.goldset_stale",
                            severity="warn",
                            title=f"summarizer_rubric v{ver} の goldset 評価が {age_days} 日未完了",
                            detail={"version": ver, "days": age_days},
                        )
                    )

    # 5. models.artifact_mismatch (M10: 許可期限内でない成果物モデル不一致)
    try:
        from src.tools.artifact_models import check_live_artifact_mismatches

        unallowed = [
            m
            for m in check_live_artifact_mismatches(today=now.astimezone(UTC).date())
            if m.allowed_until is None
        ]
        if unallowed:
            summary = ",".join(
                f"{m.file}:{m.key}({m.built_for}->{m.assigned})" for m in unallowed[:5]
            )
            findings.append(
                Finding(
                    key="models.artifact_mismatch",
                    severity="warn",
                    title=f"判定モデル成果物の学習時モデルが現行割当と不一致 ({len(unallowed)} 件)",
                    detail={"count": len(unallowed), "items": summary},
                )
            )
    except Exception:  # noqa: BLE001 — 成果物検査の失敗で他のモデル監視を止めない
        pass

    return findings
