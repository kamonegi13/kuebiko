"""プロンプト統治の週次監査 (2026-08-20)。

「日付待ちの検証」を口約束・手動実行に置かない — 忘れる方が実害、という利用者判断で
週次ジョブ化した。やることは 2 つ:

1. **禁止事項監査** (``scripts/audit_prompt_prohibitions``): 判定基準の禁止が実データで
   守られているか (OK / VIOLATED / INCONCLUSIVE)。
2. **最新 rubric 切替の合否** (``scripts/verify_prompt_cutover``): summarizer_rubric の
   最新版の切替前後で LLM 出力が劣化していないか。cutover 時刻は config_store の版履歴
   から自動で取り、窓は 1〜7 日に clamp する。窓の純度 (中でさらに版が動いた) の判定は
   script 側の関門が担うので、ここは呼ぶだけでよい。

⚠ 判定ロジックの SSoT は script 側 — 本 module は **subprocess で呼ぶ薄い scheduler
ラッパ** に徹する (判定・閾値・語彙をここへ複製しない)。exit code (0=OK/PASS,
1=VIOLATED/FAIL, 2=INCONCLUSIVE) と stdout の総合行だけを読む。
失敗しても例外は上げない (scheduler job を殺さない)。
"""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

from src.logging_config import get_logger
from src.storage.db_backend import raise_if_infrastructure

_log = get_logger(__name__)

# 検証対象は registry の全プロンプト (層分けの一般化 2026-08-20 — 追加に自動追従)
_MAX_WINDOW_DAYS = 7
_SUBPROCESS_TIMEOUT_SEC = 300
# ops 投稿の本文上限 (Discord embed の余裕を残す)。超過は先頭優先で切る。
_BODY_LIMIT = 1800

_STATUS_ICON = {0: "✅", 1: "🔴", 2: "⏳"}


def clamp_window_days(now: datetime, cutover: datetime) -> int | None:
    """切替からの経過で検証窓 (日) を決める。1 日未満は None (= 今週は判定しない)。

    窓は前後同幅なので、経過日数より広い窓を指定しても post 側が埋まらないだけ —
    経過ぶんに合わせて 1〜7 日に clamp する (7 日で頭打ちなのは verify 側の較正が
    7 日窓で行われているため)。
    """
    elapsed_days = int((now - cutover).total_seconds() // 86400)
    if elapsed_days < 1:
        return None
    return min(elapsed_days, _MAX_WINDOW_DAYS)


def _summary_line(stdout: str, *, prefix: str) -> str:
    """stdout から総合行 (`総合: X` / `総合判定: X`) を拾う。無ければ末尾行で代用。"""
    lines = [ln.strip() for ln in stdout.splitlines() if ln.strip()]
    for ln in reversed(lines):
        if ln.startswith(prefix):
            return ln
    return lines[-1] if lines else "(出力なし)"


def _violated_lines(stdout: str) -> list[str]:
    """監査表から VIOLATED 行だけを抜く (ops 本文は要点のみ)。"""
    return [ln.strip() for ln in stdout.splitlines() if "VIOLATED" in ln and "総合" not in ln]


async def _run_script(args: list[str]) -> tuple[int, str]:
    """repo 内 script を subprocess で実行し (exit_code, stdout) を返す。"""
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=_SUBPROCESS_TIMEOUT_SEC)
    except TimeoutError:
        proc.kill()
        return (1, "(timeout)")
    return (proc.returncode or 0, out.decode("utf-8", errors="replace"))


def _latest_cutover(config_key: str) -> tuple[int, datetime] | None:
    """config_key の最新版 (version, created_at)。履歴が無い/読めないなら None。"""
    from src.storage.config_store import list_history

    history = list_history(config_key, limit=1)
    if not history:
        return None
    latest = history[0]
    try:
        parsed = datetime.fromisoformat(latest.created_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return (latest.version, parsed)


async def run_weekly_prompt_governance() -> object:
    """週次: 禁止事項監査 + 最新 rubric 切替の合否を ops へ 1 通で投稿し JobOutcome を返す。"""
    from src.scheduler.job_outcome import JobOutcome

    try:
        sections: list[str] = []
        worst_exit = 0
        inner_errors = 0

        # 1) 禁止事項監査
        audit_exit, audit_out = await _run_script(["scripts.audit_prompt_prohibitions"])
        worst_exit = max(worst_exit, audit_exit if audit_exit in (0, 1, 2) else 1)
        violated_list = _violated_lines(audit_out)
        sections.append(
            f"{_STATUS_ICON.get(audit_exit, '🔴')} 禁止事項監査: "
            f"{_summary_line(audit_out, prefix='総合:')}"
        )
        sections.extend(f"　{ln}" for ln in violated_list[:6])

        # 2) 管理対象プロンプトの最新切替 (registry に自動追従)
        #
        # ⚠ 統計検証 (verify_prompt_cutover) は **summarizer のみ**。指標が articles
        # (summarizer 出力) の充足率なので、他プロンプトの切替に流すと帰属が壊れる。
        # block 系 (status_synthesis 等、1 run/日) は標本が構造的に不足するため、
        # golden (seed=legacy byte 一致) + 保存時 render 検証 + 版履歴で担保し、
        # ここでは最新版の存在だけを正直に報告する。
        from src.prompts.registry import all_specs

        for spec in all_specs():
            latest = _latest_cutover(spec.config_key)
            if latest is None:
                sections.append(f"⏳ {spec.prompt_id}: 版履歴なし (seed 未投入?)")
                worst_exit = max(worst_exit, 2)
                continue
            version, cutover = latest
            if spec.prompt_id != "summarizer":
                sections.append(
                    f"ℹ️ {spec.prompt_id}: v{version} (統計検証は対象外 — 版履歴/golden で担保)"
                )
                continue
            days = clamp_window_days(datetime.now(UTC), cutover)
            if days is None:
                sections.append(
                    f"⏳ {spec.prompt_id} 切替検証: v{version} は切替後 1 日未満 — 次週判定"
                )
                continue
            cutover_iso = cutover.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            verify_exit, verify_out = await _run_script(
                [
                    "scripts.verify_prompt_cutover",
                    "--cutover",
                    cutover_iso,
                    "--days",
                    str(days),
                ]
            )
            worst_exit = max(worst_exit, verify_exit if verify_exit in (0, 1, 2) else 1)
            sections.append(
                f"{_STATUS_ICON.get(verify_exit, '🔴')} {spec.prompt_id} 切替検証 "
                f"(v{version}, {days} 日窓): "
                f"{_summary_line(verify_out, prefix='総合判定:')}"
            )

        # 予測較正の外部会計 (F′、2026-08-22)。synthesis は予測の発火も確度も自己申告
        # するため、正解の無い場に自己採点しか並ばない。決定論で「確度が自分の発火率を
        # 予測できているか」を検算して併記する。⚠ 番兵専用 — 目標関数にしない。
        try:
            from src.assessment.forecast_calibration import calibration_lines, collect_calibration
            from src.assessment.situation_store import SituationStore

            sections.extend(calibration_lines(collect_calibration(SituationStore())))
        except Exception as e:  # noqa: BLE001 — 較正の失敗で監査投稿を止めない
            _log.warning("forecast_calibration_failed", error=str(e))
            inner_errors += 1

        # seed 版ずれの検知 (2026-08-22)。プロンプト本文の SSoT は DB (config_store) で、
        # ⭐**リポジトリの seed yaml を編集しても実行時には効かない** (yaml は初回 seed 専用)。
        # 実際に「seed を直して効いたつもり」で半日運転した事故があったため、乖離を常設検知する。
        # golden テストは seed==legacy のファイル間一致しか見ておらず DB 乖離を素通りする。
        try:
            import json as _json

            import yaml as _yaml

            from src.prompts.registry import all_specs
            from src.storage.config_store import get_config

            drifted: list[str] = []
            for spec in all_specs():
                seed_path = Path(spec.seed_path)
                if not seed_path.exists():
                    continue
                seed = _yaml.safe_load(seed_path.read_text(encoding="utf-8"))
                live = get_config(spec.config_key)
                if live is None:
                    continue
                if _json.dumps(seed, sort_keys=True, ensure_ascii=False) != _json.dumps(
                    live, sort_keys=True, ensure_ascii=False
                ):
                    drifted.append(spec.prompt_id)
            if drifted:
                # 乖離自体は正常方向にも起きる (UI 調整で DB が seed より先行)。警告に
                # せず事実として出す — 目的は「seed を直して効いたつもり」を気付かせること。
                sections.append(
                    f"ℹ️ seed 版ずれ {len(drifted)} 本 ({', '.join(sorted(drifted)[:6])}): "
                    "稼働中の本文は **DB 版**。リポジトリの seed yaml を編集しても反映されない"
                    " (適用するには UI/API から保存する)"
                )
            from src.ops.monitors.policy_drift import check_policy_drift
            from src.storage.run_history import RunHistoryRepository

            policy_drifts = check_policy_drift(RunHistoryRepository(), datetime.now(UTC))
            if policy_drifts:
                sections.append(
                    f"⚠️ 学習済ポリシー乖離 {len(policy_drifts)} 本: "
                    + ", ".join(str(f.detail.get("prompt_id", f.key)) for f in policy_drifts[:6])
                )
                worst_exit = max(worst_exit, 1)
        except Exception as e:  # noqa: BLE001 — 検知の失敗で監査投稿を止めない
            # 基盤の失敗 (DB 未達) は seed へ degrade しない — 出荷時の既定で
            # 走った結果が永久に保存されるため (2026-08-25)
            raise_if_infrastructure(e, context="prompt_governance")
            _log.warning("prompt_seed_drift_check_failed", error=str(e))
            inner_errors += 1

        title = "プロンプト統治 週次監査"
        body = "\n".join(sections)[:_BODY_LIMIT]
        importance = "medium" if worst_exit == 1 else "low"
        from src.ui.services.ops_notify import post_ops_message

        sent = await post_ops_message(title=title, body=body, importance=importance)
        _log.info("prompt_governance_audit", sent=sent, worst_exit=worst_exit)
        # M3 移行3 (週次監査): 違反ルールを run_monitors 経由で記録
        try:
            from src.ops.finding_runner import run_monitors
            from src.ops.findings import Finding, Monitor
            from src.storage.run_history import RunHistoryRepository

            gov_findings = [
                Finding(
                    key=f"content.prompt_rule_violated:{ln.split()[0][:40] or f'rule_{idx}'}",
                    severity="warn",
                    title=f"プロンプト禁止事項違反: {ln[:160]}",
                    detail={"rate": 1.0},
                )
                for idx, ln in enumerate(violated_list)
            ]
            run_monitors(
                RunHistoryRepository(),
                [Monitor(name="weekly_prompt_governance", check=lambda _r, _n: gov_findings)],
            )
        except Exception as fe:  # noqa: BLE001
            _log.warning("weekly_prompt_governance_findings_failed", error=str(fe)[:160])
        counts = {"rules": len(sections), "violated": len(violated_list)}
        if inner_errors > 0:
            return JobOutcome("degraded", counts=counts, reason="inner_check_failed")
        return JobOutcome("ok", counts=counts)
    except Exception as e:  # noqa: BLE001 — 監査自体の失敗で scheduler を汚さない
        err = f"{type(e).__name__}: {e}"
        _log.error("prompt_governance_audit_failed", error=err)
        return JobOutcome("failed", counts={"rules": 0, "violated": 0}, reason=err[:200])
