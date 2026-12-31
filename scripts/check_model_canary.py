#!/usr/bin/env python3
"""P3-02: SFT 更新 (P3-A) / 非 SFT 切替 (P3-B) 共通 48–72h 対称 Canary 検査スクリプト。

設計: docs/design/north_star_master/03_detail_phase2_3_4_models_and_convergence.md §2.3
終了コード:
  0 = green (昇格確定)
  1 = yellow (+48h 観測延長)
  2 = red (即時ロールバック: POST /api/v1/config-history/model_tiers/revert)

使い方:
  # オフライン/CI (JSON メトリクスファイルから判定)
  uv run python scripts/check_model_canary.py --metrics-file metrics.json --json

  # 本番 DB (直近 48h vs 過去 14d ベースライン)
  DATABASE_URL=... uv run python scripts/check_model_canary.py --window-hours 48 --baseline-days 14
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.ops.model_canary import CanaryMetrics, evaluate_canary  # noqa: E402
from src.storage.run_history import RunHistoryRepository  # noqa: E402

_LEAK_TOKENS: tuple[str, ...] = ("local:", "{{", "}}")


def _load_metrics_file(path: Path) -> CanaryMetrics:
    raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return CanaryMetrics(
        json_fail_rate=float(raw.get("json_fail_rate", 0.0)),
        json_max_consecutive_failures=int(raw.get("json_max_consecutive_failures", 0)),
        step_p50_latency_deltas={
            str(k): float(v) for k, v in (raw.get("step_p50_latency_deltas") or {}).items()
        },
        class_drift_max_pp=float(raw.get("class_drift_max_pp", 0.0)),
        major_false_alerts=int(raw.get("major_false_alerts", 0)),
        kb_or_template_leaks=int(raw.get("kb_or_template_leaks", 0)),
    )


def _median(vals: list[float]) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    mid = len(s) // 2
    return s[mid] if len(s) % 2 == 1 else (s[mid - 1] + s[mid]) / 2.0


def collect_db_metrics(
    repo: RunHistoryRepository,
    *,
    window_hours: int = 48,
    baseline_days: int = 14,
    major_false_alerts: int = 0,
    now: datetime | None = None,
) -> CanaryMetrics:
    """DB (`llm_usage`, `articles`, `event_item_versions`) から 5 KPI を実測する。"""
    ref_now = now or datetime.now(UTC)
    canary_start = (ref_now - timedelta(hours=window_hours)).isoformat()
    base_start = (ref_now - timedelta(days=baseline_days)).isoformat()

    json_fail_rate = 0.0
    max_consec = 0
    step_deltas: dict[str, float] = {}
    drift_pp = 0.0
    leaks = 0

    with repo._connect() as conn:  # noqa: SLF001 — 読み取り専用の観測 seam
        # 1 & 2. llm_usage: JSON 失敗率 + ステップ別 P50 遅延増減
        try:
            rows = conn.execute(
                "SELECT step, latency_ms, status, created_at FROM llm_usage "
                "WHERE created_at >= ? ORDER BY created_at ASC",
                (base_start,),
            ).fetchall()
            c_total = c_fail = cur_consec = 0
            c_lat: dict[str, list[float]] = {}
            b_lat: dict[str, list[float]] = {}
            for r in rows:
                step = str(r["step"] or "")
                lat = float(r["latency_ms"] or 0.0)
                status = str(r["status"] or "ok").lower()
                ts = str(r["created_at"] or "")
                if ts >= canary_start:
                    c_total += 1
                    if status not in ("ok", "success", "succeeded"):
                        c_fail += 1
                        cur_consec += 1
                        max_consec = max(max_consec, cur_consec)
                    else:
                        cur_consec = 0
                    if lat > 0 and step:
                        c_lat.setdefault(step, []).append(lat)
                elif lat > 0 and step:
                    b_lat.setdefault(step, []).append(lat)
            json_fail_rate = (c_fail / c_total) if c_total > 0 else 0.0
            for step, c_vals in c_lat.items():
                b_vals = b_lat.get(step, [])
                if len(c_vals) >= 5 and len(b_vals) >= 10:
                    b_med = _median(b_vals)
                    if b_med > 0:
                        step_deltas[step] = (_median(c_vals) - b_med) / b_med
        except Exception:  # noqa: BLE001 — テーブル未作成時は既定値
            pass

        # 3. クラス分布ドリフト (articles.importance の 14d 比)
        try:
            c_rows = conn.execute(
                "SELECT importance FROM articles WHERE created_at >= ?", (canary_start,)
            ).fetchall()
            b_rows = conn.execute(
                "SELECT importance FROM articles WHERE created_at >= ? AND created_at < ?",
                (base_start, canary_start),
            ).fetchall()
            if len(c_rows) >= 20 and len(b_rows) >= 50:
                c_cnt = Counter(str(r["importance"] or "unknown") for r in c_rows)
                b_cnt = Counter(str(r["importance"] or "unknown") for r in b_rows)
                for cls in set(c_cnt) | set(b_cnt):
                    p_c = c_cnt[cls] / len(c_rows)
                    p_b = b_cnt[cls] / len(b_rows)
                    drift_pp = max(drift_pp, abs(p_c - p_b))
        except Exception:  # noqa: BLE001
            pass

        # 5. local: KB 漏れ / 未展開 {{}} 検査 (直近窓の要約・事象見出し)
        try:
            a_rows = conn.execute(
                "SELECT summary FROM articles WHERE created_at >= ? AND summary IS NOT NULL",
                (canary_start,),
            ).fetchall()
            for r in a_rows:
                txt = str(r["summary"] or "")
                if any(tok in txt for tok in _LEAK_TOKENS):
                    leaks += 1
        except Exception:  # noqa: BLE001
            pass

    return CanaryMetrics(
        json_fail_rate=json_fail_rate,
        json_max_consecutive_failures=max_consec,
        step_p50_latency_deltas=step_deltas,
        class_drift_max_pp=drift_pp,
        major_false_alerts=major_false_alerts,
        kb_or_template_leaks=leaks,
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="P3-02 Symmetric 5-KPI Model Canary Gate")
    ap.add_argument("--metrics-file", type=Path, default=None, help="JSON metrics file (offline)")
    ap.add_argument(
        "--window-hours", type=int, default=48, help="Canary observation window (hours)"
    )
    ap.add_argument("--baseline-days", type=int, default=14, help="Baseline window (days)")
    ap.add_argument(
        "--major-false-alerts",
        type=int,
        default=0,
        help="Audited #alert / #japan-watch major false alert count in Canary window",
    )
    ap.add_argument("--json", action="store_true", help="Output JSON")
    args = ap.parse_args(argv)

    if args.metrics_file is not None:
        metrics = _load_metrics_file(args.metrics_file)
    else:
        metrics = collect_db_metrics(
            RunHistoryRepository(),
            window_hours=args.window_hours,
            baseline_days=args.baseline_days,
            major_false_alerts=args.major_false_alerts,
        )

    result = evaluate_canary(metrics)
    if args.json:
        print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
    else:
        print(f"Canary verdict: {result.verdict.upper()} — {result.action}")
        for c in result.checks:
            print(f"  [{c.verdict.upper():6s}] {c.key}: {c.detail}")

    return {"green": 0, "yellow": 1, "red": 2}[result.verdict]


if __name__ == "__main__":
    raise SystemExit(main())
