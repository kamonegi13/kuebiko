"""P3-02: 対称 5 KPI Canary 判定 (model_canary & check_model_canary) テスト。"""

from __future__ import annotations

import json
from pathlib import Path

from scripts.check_model_canary import main as cli_main
from src.ops.model_canary import CanaryMetrics, evaluate_canary


def test_all_green_promotes() -> None:
    res = evaluate_canary(
        CanaryMetrics(
            json_fail_rate=0.002,
            json_max_consecutive_failures=1,
            step_p50_latency_deltas={"severity_axes": 0.05, "article_summary": -0.04},
            class_drift_max_pp=0.06,
            major_false_alerts=0,
            kb_or_template_leaks=0,
        )
    )
    assert res.verdict == "green"
    assert "PROMOTE" in res.action
    assert all(c.verdict == "green" for c in res.checks)


def test_yellow_band_extends_48h() -> None:
    res = evaluate_canary(
        CanaryMetrics(
            json_fail_rate=0.008,  # 0.5..1.5% -> yellow
            step_p50_latency_deltas={"event_news": 0.14},  # +10..+25% -> yellow
            class_drift_max_pp=0.12,  # 10..15pp -> yellow
        )
    )
    assert res.verdict == "yellow"
    assert "EXTEND_48H" in res.action


def test_any_red_triggers_immediate_rollback() -> None:
    # 1. consecutive failures >= 5
    r1 = evaluate_canary(CanaryMetrics(json_fail_rate=0.003, json_max_consecutive_failures=5))
    assert r1.verdict == "red"

    # 2. latency > +25%
    r2 = evaluate_canary(
        CanaryMetrics(json_fail_rate=0.0, step_p50_latency_deltas={"triage": 0.28})
    )
    assert r2.verdict == "red"

    # 3. class drift > 15pp
    r3 = evaluate_canary(CanaryMetrics(json_fail_rate=0.0, class_drift_max_pp=0.18))
    assert r3.verdict == "red"

    # 4. major false alert >= 1
    r4 = evaluate_canary(CanaryMetrics(json_fail_rate=0.0, major_false_alerts=1))
    assert r4.verdict == "red"

    # 5. local: KB or {{}} leak >= 1
    r5 = evaluate_canary(CanaryMetrics(json_fail_rate=0.0, kb_or_template_leaks=1))
    assert r5.verdict == "red"
    assert "model_tiers/revert" in r5.action


def test_cli_metrics_file_exit_codes(tmp_path: Path) -> None:
    g = tmp_path / "g.json"
    g.write_text(json.dumps({"json_fail_rate": 0.001}), encoding="utf-8")
    assert cli_main(["--metrics-file", str(g), "--json"]) == 0

    y = tmp_path / "y.json"
    y.write_text(json.dumps({"json_fail_rate": 0.01}), encoding="utf-8")
    assert cli_main(["--metrics-file", str(y), "--json"]) == 1

    r = tmp_path / "r.json"
    r.write_text(json.dumps({"json_fail_rate": 0.0, "kb_or_template_leaks": 1}), encoding="utf-8")
    assert cli_main(["--metrics-file", str(r), "--json"]) == 2
