"""goldset 3 者比較の cron 化 (2026-08-22)。

summarizer_rubric の版が変わった週だけ、凍結 gold set で 旧版 1 回 + 新版 2 回 (2 本目が
揺らぎの床 = 対照) を自動実行し、フィールド別の合否を tuning_evals へ記録して ops へ
報告する。**測定のみ** — rollback の判断は週次ガバナンス (本番統計の
verify_prompt_cutover) が担い、本評価はその独立な証拠 (入力凍結 = コーパス交絡なし)。

判定ロジックの SSoT は ``scripts/eval_goldset.py`` — 本 module は subprocess で呼ぶ
薄い scheduler ラッパに徹する (prompt_governance と同じ原則。床・二項 sd・変化判定を
ここへ複製しない)。冪等性は tuning_evals の (prompt_id, kind, to_version) 既存行が担う。
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.logging_config import get_logger

_log = get_logger(__name__)

_PROMPT_ID = "summarizer"
_CONFIG_KEY = "summarizer_rubric"
_KIND = "goldset_cutover"
# 最新版がこれより古ければ評価しない (JB-05: 翌週再開のため 28 日)
_RECENT_DAYS = 28
# 件数に応じた予算 (JB-05): 1 件 60s 目安、1 run 最低 1800s、全体 135 分
_PER_ITEM_BUDGET_SECONDS = 60
_MIN_RUN_BUDGET_SECONDS = 1800
_TOTAL_BUDGET_SECONDS = 135 * 60
_GOLDSET_PATH = Path("data/eval/goldset.jsonl")
_RUNS_DIR = Path("data/eval/runs")


def _count_goldset_items(goldset_path: Path) -> int:
    """goldset.jsonl の非空行数を返す。"""
    try:
        return sum(1 for ln in goldset_path.read_text(encoding="utf-8").splitlines() if ln.strip())
    except OSError:
        return 0


def _count_completed_rows(run_path: Path) -> int:
    """実行済み jsonl のうち _error を含まない正常行の件数を返す。"""
    if not run_path.is_file():
        return 0
    done = 0
    try:
        for raw in run_path.read_text(encoding="utf-8").splitlines():
            if not raw.strip():
                continue
            try:
                rec = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(rec, dict) and "_error" not in rec and rec.get("article_id"):
                done += 1
    except OSError:
        return 0
    return done


def compute_run_budget(items: int) -> int:
    """標本件数に応じた 1 run あたりの秒予算 (JB-05)。"""
    return max(_MIN_RUN_BUDGET_SECONDS, items * _PER_ITEM_BUDGET_SECONDS)


_STDERR_TAIL_CHARS = 2000

RunScript = Callable[[list[str], int], Awaitable[tuple[int, str, str]]]


@dataclass(frozen=True)
class GoldsetCronOutcome:
    """1 回の cron 実行の結末 (テスト・ログ用)。"""

    status: str  # ran / partial / skipped_no_change / skipped_already / skipped_no_goldset /
    # dry_run / error
    detail: str = ""
    verdict: str = ""
    done: int = 0
    total: int = 0
    label: str = ""


async def _run_script(args: list[str], timeout_sec: int) -> tuple[int, str, str]:
    """repo 内 script を subprocess で実行し (exit_code, stdout, stderr_tail) を返す (JB-05)。"""
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        return (1, "", "(timeout)")
    return (
        proc.returncode or 0,
        out.decode("utf-8", errors="replace"),
        err.decode("utf-8", errors="replace")[-_STDERR_TAIL_CHARS:],
    )


def _last_nonempty_line(text: str) -> str:
    """進捗の \\r を除き、理由として使える末尾の非空行を返す。"""
    cleaned = text.replace("\r", "\n")
    for line in reversed(cleaned.splitlines()):
        stripped = line.strip()
        if stripped:
            return stripped[:240]
    return ""


def _parse_created_at(raw: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


async def run_weekly_goldset_eval(
    *,
    dry_run: bool = False,
    repo: Any | None = None,
    run_script: RunScript | None = None,
    goldset_path: Path = _GOLDSET_PATH,
    runs_dir: Path | None = None,
    now: datetime | None = None,
) -> GoldsetCronOutcome:
    """週次: rubric の版が変わっていれば goldset 3 者比較を実行する。

    例外は握って error (scheduler job を殺さない)。
    """
    try:
        return await _run_impl(
            dry_run=dry_run,
            repo=repo,
            run_script=run_script or _run_script,
            goldset_path=goldset_path,
            runs_dir=runs_dir if runs_dir is not None else _RUNS_DIR,
            now=now or datetime.now(UTC),
        )
    except Exception as e:  # noqa: BLE001 — 評価の失敗で scheduler を汚さない
        _log.error("goldset_cron_failed", error=f"{type(e).__name__}: {e}")
        return GoldsetCronOutcome(status="error", detail=f"{type(e).__name__}: {e}")


async def _run_impl(
    *,
    dry_run: bool,
    repo: Any | None,
    run_script: RunScript,
    goldset_path: Path,
    runs_dir: Path,
    now: datetime,
) -> GoldsetCronOutcome:
    from src.storage.config_store import list_history
    from src.storage.run_history import RunHistoryRepository

    history = list_history(_CONFIG_KEY, limit=2)
    if len(history) < 2:
        return GoldsetCronOutcome(status="skipped_no_change", detail="版が 1 つ以下")
    latest, prev = history[0], history[1]

    created = _parse_created_at(latest.created_at)
    if created is None or (now - created) > timedelta(days=_RECENT_DAYS):
        return GoldsetCronOutcome(
            status="skipped_no_change",
            detail=f"最新版 v{latest.version} は {_RECENT_DAYS} 日より古い",
        )

    _repo = repo if repo is not None else RunHistoryRepository()
    if _repo.find_tuning_eval(prompt_id=_PROMPT_ID, kind=_KIND, to_version=latest.version):
        return GoldsetCronOutcome(status="skipped_already", detail=f"v{latest.version} は評価済み")

    if not goldset_path.exists():
        await _notify(
            title="goldset 切替評価: gold set 未整備",
            body=(
                f"{_PROMPT_ID} v{prev.version}→v{latest.version} の切替を検出しましたが"
                f" {goldset_path} がありません。eval_goldset build で凍結してください。"
            ),
            importance="medium",
        )
        return GoldsetCronOutcome(status="skipped_no_goldset", detail=str(goldset_path))

    items = _count_goldset_items(goldset_path)
    prev_reuse_label = f"cron-v{prev.version}-a"
    reuse_prev = (
        items > 0 and _count_completed_rows(runs_dir / f"{prev_reuse_label}.jsonl") >= items
    )
    label_prev = prev_reuse_label if reuse_prev else f"cron-v{prev.version}"
    label_cur_a = f"cron-v{latest.version}-a"
    label_cur_b = f"cron-v{latest.version}-b"
    if dry_run:
        return GoldsetCronOutcome(
            status="dry_run",
            detail=(
                f"v{prev.version}→v{latest.version} を評価予定"
                f" ({label_prev}/{label_cur_a}/{label_cur_b})"
            ),
        )

    # 3 者を全て明示版で pin する (実行中に rubric が動いても評価は汚れない)。
    # 前回の新版 run (cron-v{prev}-a.jsonl) が全件揃っていれば再利用し旧版を走らせない (JB-05)。
    runs: list[tuple[str, int]] = []
    if not reuse_prev:
        runs.append((label_prev, prev.version))
    runs.extend([(label_cur_a, latest.version), (label_cur_b, latest.version)])

    run_budget = compute_run_budget(items)
    started = time.monotonic()
    for label, version in runs:
        remaining = max(1, int(_TOTAL_BUDGET_SECONDS - (time.monotonic() - started)))
        timeout = min(run_budget, remaining)
        exit_code, out, err = await run_script(
            [
                "scripts.eval_goldset",
                "run",
                "--label",
                label,
                "--rubric-version",
                str(version),
                "--resume",
            ],
            timeout,
        )
        if exit_code != 0:
            done = _count_completed_rows(runs_dir / f"{label}.jsonl")
            reason_line = _last_nonempty_line(err) or _last_nonempty_line(out) or "unknown error"
            is_timeout = "(timeout)" in err or "(timeout)" in out
            _log.warning(
                "goldset_cron_run_failed",
                label=label,
                done=done,
                total=items,
                timeout=is_timeout,
                reason=reason_line,
            )
            if is_timeout and (items == 0 or done < items):
                return GoldsetCronOutcome(
                    status="partial",
                    detail=f"{label} timeout ({done}/{items})",
                    done=done,
                    total=items,
                    label=label,
                )
            await _notify(
                title="goldset 切替評価: 実行失敗",
                body=(
                    f"{label} (rubric v{version}) の実行が失敗しました "
                    f"({done}/{items} 件完了)。\n理由: {reason_line}\n来週再試行します。"
                ),
                importance="medium",
            )
            return GoldsetCronOutcome(
                status="error",
                detail=f"run {label} failed ({done}/{items}): {reason_line}"[:200],
                done=done,
                total=items,
                label=label,
            )

    exit_code, out, err = await run_script(
        [
            "scripts.eval_goldset",
            "compare",
            label_prev,
            label_cur_a,
            "--floor",
            label_cur_a,
            label_cur_b,
            "--json",
        ],
        300,
    )
    if exit_code != 0:
        reason_line = _last_nonempty_line(err) or _last_nonempty_line(out) or "compare failed"
        return GoldsetCronOutcome(
            status="error", detail=f"compare failed: {reason_line}"[:200], done=items, total=items
        )
    payload = json.loads(out)

    fields = payload.get("fields", [])
    degraded = [f for f in fields if f.get("is_change") and f.get("delta_pt", 0) < 0]
    improved = [f for f in fields if f.get("is_change") and f.get("delta_pt", 0) > 0]
    verdict = "degraded" if degraded else "pass"

    _repo.record_tuning_eval(
        prompt_id=_PROMPT_ID,
        kind=_KIND,
        verdict=verdict,
        mode="measure",
        from_version=prev.version,
        to_version=latest.version,
        detail=json.dumps(
            {
                "shared": payload.get("shared"),
                "floor_shared": payload.get("floor_shared"),
                "degraded": [
                    {"field": f["field"], "delta_pt": round(f["delta_pt"], 1)} for f in degraded
                ],
                "improved": [
                    {"field": f["field"], "delta_pt": round(f["delta_pt"], 1)} for f in improved
                ],
            },
            ensure_ascii=False,
        ),
    )

    outcome_label = f"🔴 劣化 {len(degraded)} 項目" if degraded else "✅ PASS"
    lines = [
        f"{_PROMPT_ID} v{prev.version}→v{latest.version} (同一入力 {payload.get('shared')} 件、"
        f"床 = 新版 2 実行): {outcome_label}",
    ]
    lines.extend(
        f"　🔻 {f['field']}: {f['delta_pt']:+.1f}pt (床 ±{f.get('noise_pt', 0):.1f}pt)"
        for f in degraded[:6]
    )
    lines.extend(f"　🔺 {f['field']}: {f['delta_pt']:+.1f}pt" for f in improved[:4])
    lines.append("測定のみ — rollback 判断は週次ガバナンス (本番統計) が担う")
    await _notify(
        title=f"goldset 切替評価: {verdict.upper()}",
        body="\n".join(lines),
        importance="medium" if degraded else "low",
    )
    _log.info(
        "goldset_cron_complete",
        from_version=prev.version,
        to_version=latest.version,
        verdict=verdict,
        degraded=len(degraded),
        improved=len(improved),
    )
    return GoldsetCronOutcome(status="ran", verdict=verdict, done=items, total=items)


async def _notify(*, title: str, body: str, importance: str) -> None:
    try:
        from src.ui.services.ops_notify import post_ops_message

        await post_ops_message(title=title, body=body, importance=importance)
    except Exception as e:  # noqa: BLE001 — 通知失敗で評価結果を捨てない
        _log.warning("goldset_cron_notify_failed", error=str(e))
