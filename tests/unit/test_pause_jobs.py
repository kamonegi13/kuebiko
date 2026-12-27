"""Tests for scripts/gpu_window/pause_jobs.py (M4 / HO-03)."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

_GPU_WIN = Path(__file__).resolve().parents[2] / "scripts" / "gpu_window"
sys.path.insert(0, str(_GPU_WIN))
import pause_jobs as pj  # noqa: E402


def _job(job_id: str, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": job_id,
        "enabled": True,
        "kind": "bespoke",
        "chain_id": None,
        "protection": "optional",
        "next_run_at": None,
    }
    base.update(kw)
    return base


def test_refuses_when_brief_within_window(tmp_path: Path) -> None:
    now = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)  # 19:00 JST
    jobs = [
        _job(
            "evening-brief",
            kind="pipeline",
            next_run_at=(now + timedelta(minutes=30)).isoformat(),
            protection="critical",
        ),
        _job("hourly-collect", kind="chain"),
    ]
    marker = tmp_path / "maintenance_pause.json"
    # Even if --allow-skip evening-brief is passed, morning/evening-brief MUST be refused (exit 6)
    rc = pj.cmd_stop(
        api="http://fake",
        marker=marker,
        max_minutes=60,
        reason="eval",
        token="tok1",
        allow_skip={"evening-brief"},
        fetch_jobs_fn=lambda: jobs,
        toggle_fn=lambda _j, _e, _c: None,
        now_fn=lambda: now,
    )
    assert rc == pj.EXIT_WINDOW_REFUSED
    assert not marker.exists()

    # Another pipeline job inside window is refused unless in allow_skip
    jobs2 = [
        _job(
            "grok-briefing",
            kind="pipeline",
            next_run_at=(now + timedelta(minutes=20)).isoformat(),
        ),
    ]
    rc2 = pj.cmd_stop(
        api="http://fake",
        marker=marker,
        max_minutes=60,
        reason="eval",
        token="tok2",
        allow_skip=set(),
        fetch_jobs_fn=lambda: jobs2,
        toggle_fn=lambda _j, _e, _c: None,
        now_fn=lambda: now,
    )
    assert rc2 == pj.EXIT_WINDOW_REFUSED


def test_stops_all_enabled_non_reactive_jobs_watchdog_last(tmp_path: Path) -> None:
    jobs = [
        _job("job-recovery-watchdog", protection="critical"),
        _job("hourly-collect", kind="chain", protection="critical"),
        _job("direct-rss-fetch", chain_id="hourly-collect"),  # chain step -> skip
        _job("reactive-hook", kind="reactive"),  # reactive -> skip
        _job("already-off", enabled=False),  # disabled -> skip
        _job("ransomware-live-ingest"),
    ]
    calls: list[tuple[str, bool, bool]] = []
    enabled_state = {j["id"]: j["enabled"] for j in jobs}

    def _toggle(jid: str, enabled: bool, confirm: bool) -> None:
        calls.append((jid, enabled, confirm))
        enabled_state[jid] = enabled

    def _fetch() -> list[dict[str, Any]]:
        return [{**j, "enabled": enabled_state[j["id"]]} for j in jobs]

    marker = tmp_path / "maintenance_pause.json"
    rc = pj.cmd_stop(
        api="http://fake",
        marker=marker,
        max_minutes=60,
        reason="eval",
        token="tok3",
        allow_skip=set(),
        fetch_jobs_fn=_fetch,
        toggle_fn=_toggle,
    )
    assert rc == pj.EXIT_OK
    assert [c[0] for c in calls] == [
        "hourly-collect",
        "ransomware-live-ingest",
        "job-recovery-watchdog",
    ]
    assert calls[0] == ("hourly-collect", False, True)
    assert calls[1] == ("ransomware-live-ingest", False, False)
    assert calls[2] == ("job-recovery-watchdog", False, True)


def test_restore_ignores_stale_token(tmp_path: Path) -> None:
    marker = tmp_path / "maintenance_pause.json"
    marker.write_text(
        json.dumps(
            {
                "version": 1,
                "mode": "jobs",
                "since_epoch": 1000,
                "until_epoch": 5000,
                "reason": "eval",
                "token": "new-token",
                "stopped_jobs": ["hourly-collect"],
            }
        ),
        encoding="utf-8",
    )
    calls: list[str] = []
    rc = pj.cmd_restore(
        api="http://fake",
        marker=marker,
        token="old-stale-token",
        force=False,
        toggle_fn=lambda j, _e, _c: calls.append(j),
    )
    assert rc == pj.EXIT_OK
    assert calls == []
    assert marker.exists()

    # Matching token restores and removes marker
    rc2 = pj.cmd_restore(
        api="http://fake",
        marker=marker,
        token="new-token",
        force=False,
        toggle_fn=lambda j, _e, _c: calls.append(j),
    )
    assert rc2 == pj.EXIT_OK
    assert calls == ["hourly-collect"]
    assert not marker.exists()


def test_stop_failure_restores_what_was_stopped(tmp_path: Path) -> None:
    jobs = [_job("a"), _job("b"), _job("c")]
    calls: list[tuple[str, bool]] = []

    def _toggle(jid: str, enabled: bool, _confirm: bool) -> None:
        calls.append((jid, enabled))
        if not enabled and jid == "b":
            raise OSError("boom")

    marker = tmp_path / "maintenance_pause.json"
    rc = pj.cmd_stop(
        api="http://fake",
        marker=marker,
        max_minutes=30,
        reason="eval",
        token="tok4",
        allow_skip=set(),
        fetch_jobs_fn=lambda: jobs,
        toggle_fn=_toggle,
        sleep_fn=lambda _s: None,
    )
    assert rc == pj.EXIT_ERROR
    # Attempted a and b -> restores b then a in reverse order, removes marker
    assert calls == [("a", False), ("b", False), ("b", True), ("a", True)]
    assert not marker.exists()


def test_restore_failure_reports_manual_commands() -> None:
    def _boom(_j: str, _e: bool, _c: bool) -> None:
        raise OSError("down")

    failed = pj.restore_all(["a", "b"], _boom, sleep=lambda _: None, retries=2)
    assert failed == ["b", "a"]
    cmds = pj.manual_restore_commands(failed, "http://x")
    assert "jobs/b/toggle" in cmds[0] and '"enabled": true' in cmds[0]


def test_pause_jobs_imports_under_system_python3() -> None:
    """Ensure pause_jobs.py + gpu_window_common.py parse & import under /usr/bin/python3 (3.9+)."""
    import subprocess

    py = "/usr/bin/python3" if Path("/usr/bin/python3").exists() else sys.executable
    res = subprocess.run(
        [py, "-c", f"import sys; sys.path.insert(0, {str(_GPU_WIN)!r}); import pause_jobs"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr


def test_intent_is_marked_before_toggle() -> None:
    seen: list[list[str]] = []
    stopped: list[str] = []
    plan = pj.build_plan([_job("hourly-upkeep")])
    pj._stop_all(
        plan,
        lambda _j, _e, _c: seen.append(list(stopped)),
        stopped,
        lambda: None,
    )
    assert seen == [["hourly-upkeep"]]


def test_verify_stopped_and_404_resolution() -> None:
    import urllib.error

    assert pj.verify_stopped([_job("a"), _job("b", enabled=False)], ["a", "b"]) == ["a"]

    def toggle(job_id: str, _enabled: bool, _confirm: bool) -> None:
        if job_id == "gone":
            raise urllib.error.HTTPError("u", 404, "m", None, None)  # type: ignore[arg-type]

    stopped: list[str] = []
    plan = [pj.PlanItem("gone", "stop", "x"), *pj.build_plan([_job("hourly-collect")])]
    pj._stop_all(plan, toggle, stopped, lambda: None)
    assert stopped == ["hourly-collect"]
    assert pj.restore_all(["gone", "hourly-collect"], toggle, sleep=lambda _: None) == []


def test_restore_failure_gives_distinct_exit_code(tmp_path: Path) -> None:
    marker = tmp_path / "m.json"
    marker.write_text(
        json.dumps(
            {
                "version": 1,
                "mode": "jobs",
                "since_epoch": 1000,
                "until_epoch": 5000,
                "reason": "eval",
                "token": "t",
                "stopped_jobs": ["a"],
            }
        ),
        encoding="utf-8",
    )

    def fail(_j: str, _e: bool, _c: bool) -> None:
        raise OSError("down")

    rc = pj.cmd_restore(
        api="http://x",
        marker=marker,
        token="t",
        toggle_fn=fail,
        sleep_fn=lambda _: None,
    )
    assert rc == pj.EXIT_RESTORE_FAILED
    assert json.loads(marker.read_text(encoding="utf-8"))["stopped_jobs"] == ["a"]
