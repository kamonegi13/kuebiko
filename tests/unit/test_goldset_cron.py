"""tuning_evals repo + goldset 切替評価 cron のテスト。"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.eval.goldset_cron import GoldsetCronOutcome, run_weekly_goldset_eval
from src.storage.config_store import ConfigVersion
from src.storage.run_history import RunHistoryRepository

_NOW = datetime(2026, 8, 22, 3, 10, 0, tzinfo=UTC)


@pytest.fixture
def repo(tmp_path: Path) -> RunHistoryRepository:
    return RunHistoryRepository(db_path=tmp_path / "evals.db")


class TestTuningEvalsRepo:
    def test_record_find_list(self, repo: RunHistoryRepository) -> None:
        eid = repo.record_tuning_eval(
            prompt_id="summarizer",
            kind="goldset_cutover",
            verdict="pass",
            mode="measure",
            detail="{}",
            from_version=4,
            to_version=5,
        )
        assert eid > 0
        found = repo.find_tuning_eval(prompt_id="summarizer", kind="goldset_cutover", to_version=5)
        assert found is not None
        assert found["verdict"] == "pass"
        assert (
            repo.find_tuning_eval(prompt_id="summarizer", kind="goldset_cutover", to_version=6)
            is None
        )
        rows = repo.list_tuning_evals()
        assert len(rows) == 1
        assert rows[0]["from_version"] == 4


def _versions(latest_at: datetime) -> list[ConfigVersion]:
    return [
        ConfigVersion(version=5, note="UI から保存", created_at=latest_at.isoformat()),
        ConfigVersion(version=4, note="", created_at=(latest_at - timedelta(days=9)).isoformat()),
    ]


class TestGoldsetCron:
    @pytest.fixture(autouse=True)
    def silence_notify(self, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
        notices: list[tuple[str, str]] = []

        async def _capture(*, title: str, body: str, importance: str) -> None:
            del importance
            notices.append((title, body))

        monkeypatch.setattr("src.eval.goldset_cron._notify", _capture)
        return notices

    @pytest.mark.asyncio
    async def test_no_second_version_skips(
        self, repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "src.storage.config_store.list_history",
            lambda key, *, limit=50: [_versions(_NOW)[0]],
        )
        out = await run_weekly_goldset_eval(repo=repo, now=_NOW)
        assert out.status == "skipped_no_change"

    @pytest.mark.asyncio
    async def test_old_change_skips_quietly(
        self, repo: RunHistoryRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "src.storage.config_store.list_history",
            lambda key, *, limit=50: _versions(_NOW - timedelta(days=30)),
        )
        out = await run_weekly_goldset_eval(repo=repo, now=_NOW)
        assert out.status == "skipped_no_change"

    @pytest.mark.asyncio
    async def test_missing_goldset_warns(
        self,
        repo: RunHistoryRepository,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        silence_notify: list[tuple[str, str]],
    ) -> None:
        monkeypatch.setattr(
            "src.storage.config_store.list_history", lambda key, *, limit=50: _versions(_NOW)
        )
        out = await run_weekly_goldset_eval(
            repo=repo, now=_NOW, goldset_path=tmp_path / "missing.jsonl"
        )
        assert out.status == "skipped_no_goldset"
        assert any("未整備" in t for t, _ in silence_notify)

    @pytest.mark.asyncio
    async def test_full_run_records_verdict_and_is_idempotent(
        self,
        repo: RunHistoryRepository,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        monkeypatch.setattr(
            "src.storage.config_store.list_history", lambda key, *, limit=50: _versions(_NOW)
        )
        goldset = tmp_path / "goldset.jsonl"
        goldset.write_text("{}\n", encoding="utf-8")

        calls: list[list[str]] = []

        async def fake_run(args: list[str], timeout: int) -> tuple[int, str, str]:
            calls.append(args)
            if args[1] == "run":
                return (0, "ok", "")
            payload = {
                "label_a": "cron-v4",
                "label_b": "cron-v5-a",
                "shared": 86,
                "floor_shared": 86,
                "fields": [
                    {
                        "field": "analyst_note",
                        "delta_pt": -8.2,
                        "noise_pt": 3.0,
                        "is_change": True,
                    },
                    {"field": "summary", "delta_pt": 0.5, "noise_pt": 3.0, "is_change": False},
                    {
                        "field": "victim_sector",
                        "delta_pt": 6.0,
                        "noise_pt": 2.0,
                        "is_change": True,
                    },
                ],
            }
            return (0, json.dumps(payload), "")

        out = await run_weekly_goldset_eval(
            repo=repo, now=_NOW, goldset_path=goldset, run_script=fake_run
        )
        assert out.status == "ran"
        assert out.verdict == "degraded"  # analyst_note -8.2pt が床超え
        # 3 run とも明示版で pin されている
        run_calls = [c for c in calls if c[1] == "run"]
        assert len(run_calls) == 3
        assert all("--rubric-version" in c for c in run_calls)
        rec = repo.find_tuning_eval(prompt_id="summarizer", kind="goldset_cutover", to_version=5)
        assert rec is not None and rec["verdict"] == "degraded"

        # 2 回目は評価済みスキップ (冪等)
        out2 = await run_weekly_goldset_eval(
            repo=repo, now=_NOW, goldset_path=goldset, run_script=fake_run
        )
        assert out2.status == "skipped_already"

    @pytest.mark.asyncio
    async def test_run_failure_records_nothing(
        self,
        repo: RunHistoryRepository,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        monkeypatch.setattr(
            "src.storage.config_store.list_history", lambda key, *, limit=50: _versions(_NOW)
        )
        goldset = tmp_path / "goldset.jsonl"
        goldset.write_text("{}\n", encoding="utf-8")

        async def fail_run(args: list[str], timeout: int) -> tuple[int, str, str]:
            return (1, "boom", "RuntimeError: ollama unreachable")

        out = await run_weekly_goldset_eval(
            repo=repo, now=_NOW, goldset_path=goldset, run_script=fail_run
        )
        assert out.status == "error"
        assert repo.list_tuning_evals() == []  # 来週再試行できる

    @pytest.mark.asyncio
    async def test_dry_run_reports_plan_without_llm(
        self,
        repo: RunHistoryRepository,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        monkeypatch.setattr(
            "src.storage.config_store.list_history", lambda key, *, limit=50: _versions(_NOW)
        )
        goldset = tmp_path / "goldset.jsonl"
        goldset.write_text("{}\n", encoding="utf-8")

        async def must_not_run(args: list[str], timeout: int) -> tuple[int, str, str]:
            raise AssertionError("dry_run で subprocess を呼んではいけない")

        out = await run_weekly_goldset_eval(
            dry_run=True, repo=repo, now=_NOW, goldset_path=goldset, run_script=must_not_run
        )
        assert isinstance(out, GoldsetCronOutcome)
        assert out.status == "dry_run"
        assert "v4→v5" in out.detail

    @pytest.mark.asyncio
    async def test_budget_scales_with_items(
        self,
        repo: RunHistoryRepository,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        monkeypatch.setattr(
            "src.storage.config_store.list_history", lambda key, *, limit=50: _versions(_NOW)
        )
        goldset = tmp_path / "goldset.jsonl"
        goldset.write_text("\n".join(json.dumps({"article_id": f"a{i}"}) for i in range(86)) + "\n")
        timeouts: list[int] = []

        async def fake_run(args: list[str], timeout: int) -> tuple[int, str, str]:
            if args[1] == "run":
                timeouts.append(timeout)
                assert "--resume" in args
                return (0, "ok", "")
            return (0, json.dumps({"shared": 86, "floor_shared": 86, "fields": []}), "")

        out = await run_weekly_goldset_eval(
            repo=repo,
            now=_NOW,
            goldset_path=goldset,
            runs_dir=tmp_path / "runs",
            run_script=fake_run,
        )
        assert out.status == "ran"
        # 86 件 × 60s = 5160s (> 1800s)
        assert timeouts and all(t == 86 * 60 for t in timeouts)

    @pytest.mark.asyncio
    async def test_partial_output_is_resumed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """scripts/eval_goldset.py の --resume は既存正常行を飛ばし残りだけ追記する (JB-05)。"""
        from scripts import eval_goldset as eg
        from src.eval.goldset import GoldArticle

        monkeypatch.setattr(eg, "RUNS_DIR", tmp_path)
        existing = tmp_path / "demo.jsonl"
        existing.write_text(
            json.dumps({"article_id": "a1", "summary": "ok"})
            + "\n"
            + json.dumps({"article_id": "a2", "_error": "timeout"})
            + "\n",
            encoding="utf-8",
        )
        seen: list[str] = []

        async def _fake_one(_llm: object, _tpl: object, art: GoldArticle) -> dict[str, str]:
            seen.append(art.article_id)
            return {"article_id": art.article_id, "summary": "new"}

        monkeypatch.setattr(eg, "_TARGETS", {"summarizer": (_fake_one, False)})
        monkeypatch.setattr("src.config_loader.load_app_config", lambda: object())
        monkeypatch.setattr("src.tools.model_tiers.build_llm_for", lambda *_a, **_k: object())

        articles = [
            GoldArticle(
                article_id=aid,
                title="t",
                body="b",
                feed_title="f",
                published=None,
                category="incident",
                importance="high",
            )
            for aid in ("a1", "a2", "a3")
        ]
        out_path = await eg._run_all(articles, "demo", [], resume=True)
        # a1 は既存正常なのでスキップ、a2 (前回 _error) と a3 のみ実行される
        assert seen == ["a2", "a3"]
        rows = [json.loads(ln) for ln in out_path.read_text(encoding="utf-8").splitlines() if ln]
        assert len(rows) == 4  # 元の 2 行 + 追記 2 行

    @pytest.mark.asyncio
    async def test_reuses_previous_version_run(
        self,
        repo: RunHistoryRepository,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        monkeypatch.setattr(
            "src.storage.config_store.list_history", lambda key, *, limit=50: _versions(_NOW)
        )
        goldset = tmp_path / "goldset.jsonl"
        goldset.write_text(
            "\n".join(json.dumps({"article_id": f"a{i}"}) for i in range(3)) + "\n",
            encoding="utf-8",
        )
        runs_dir = tmp_path / "runs"
        runs_dir.mkdir()
        (runs_dir / "cron-v4-a.jsonl").write_text(
            "\n".join(json.dumps({"article_id": f"a{i}", "summary": "x"}) for i in range(3)) + "\n",
            encoding="utf-8",
        )
        calls: list[list[str]] = []

        async def fake_run(args: list[str], timeout: int) -> tuple[int, str, str]:
            calls.append(args)
            if args[1] == "run":
                return (0, "ok", "")
            return (0, json.dumps({"shared": 3, "floor_shared": 3, "fields": []}), "")

        out = await run_weekly_goldset_eval(
            repo=repo, now=_NOW, goldset_path=goldset, runs_dir=runs_dir, run_script=fake_run
        )
        assert out.status == "ran"
        run_labels = [c[c.index("--label") + 1] for c in calls if c[1] == "run"]
        # cron-v4 は走らせず cron-v4-a を compare に渡す
        assert run_labels == ["cron-v5-a", "cron-v5-b"]
        compare_call = next(c for c in calls if c[1] == "compare")
        assert compare_call[2] == "cron-v4-a"

    @pytest.mark.asyncio
    async def test_failure_notice_contains_reason(
        self,
        repo: RunHistoryRepository,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        silence_notify: list[tuple[str, str]],
    ) -> None:
        """失敗通知に n/total と stderr の末尾行が入り、時間切れは partial (通知なし) になる。"""
        monkeypatch.setattr(
            "src.storage.config_store.list_history", lambda key, *, limit=50: _versions(_NOW)
        )
        goldset = tmp_path / "goldset.jsonl"
        goldset.write_text(
            "\n".join(json.dumps({"article_id": f"a{i}"}) for i in range(10)) + "\n",
            encoding="utf-8",
        )
        runs_dir = tmp_path / "runs"
        runs_dir.mkdir()
        (runs_dir / "cron-v4.jsonl").write_text(
            "\n".join(json.dumps({"article_id": f"a{i}", "summary": "x"}) for i in range(4)) + "\n",
            encoding="utf-8",
        )

        async def fail_with_stderr(args: list[str], timeout: int) -> tuple[int, str, str]:
            del args, timeout
            return (1, "", "  4/10\rValueError: rubric key missing\n")

        out = await run_weekly_goldset_eval(
            repo=repo,
            now=_NOW,
            goldset_path=goldset,
            runs_dir=runs_dir,
            run_script=fail_with_stderr,
        )
        assert out.status == "error"
        assert out.done == 4 and out.total == 10
        assert len(silence_notify) == 1
        _title, body = silence_notify[0]
        assert "4/10" in body
        assert "ValueError: rubric key missing" in body

        # 時間切れ (残件あり) は status=partial で通知しない (M3 eval.goldset_failed が受ける)
        silence_notify.clear()

        async def timeout_run(args: list[str], timeout: int) -> tuple[int, str, str]:
            del args, timeout
            return (1, "", "(timeout)")

        out_t = await run_weekly_goldset_eval(
            repo=repo,
            now=_NOW,
            goldset_path=goldset,
            runs_dir=runs_dir,
            run_script=timeout_run,
        )
        assert out_t.status == "partial"
        assert out_t.done == 4 and out_t.total == 10
        assert silence_notify == []

        from src.ops.monitors.models import check_models
        from src.scheduler.job_outcome import legacy_status
        from src.scheduler.job_outcome_adapters import adapt_goldset_eval

        job_out = adapt_goldset_eval(out_t)
        assert job_out.status == "degraded"
        repo.record_job_run("weekly-goldset-eval", status=legacy_status(job_out), outcome=job_out)
        findings = check_models(repo, _NOW)
        gs_findings = [f for f in findings if f.key == "eval.goldset_failed"]
        assert len(gs_findings) == 1
        assert gs_findings[0].detail["done"] == 4
        assert gs_findings[0].detail["total"] == 10
