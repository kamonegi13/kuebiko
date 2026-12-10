"""DEDUP_PUSH_ROOT_ONLY (根が push されない channel の重複の抑止の影の記録) のテスト。"""

from __future__ import annotations

from collections.abc import MutableMapping
from types import SimpleNamespace
from typing import Any

import pytest
import structlog

from src.pipeline import dedup_nonpush_root as dnr

_ENV = dnr.DEDUP_PUSH_ROOT_ONLY_ENV
_PUSH = {"alert": True, "vuln": True, "brief": True, "watch": False, "japan_watch": False}


class _Repo:
    def __init__(self, channels: dict[str, str | None]) -> None:
        self.channels = channels
        self.calls: list[list[str]] = []

    def get_articles_by_ids(
        self, ids: list[str], *, prefer_delivered: bool = False
    ) -> dict[str, Any]:
        self.calls.append(list(ids))
        return {
            i: SimpleNamespace(posted_channel=self.channels[i]) for i in ids if i in self.channels
        }


def _record(repo: Any, **kw: Any) -> list[MutableMapping[str, Any]]:
    base: dict[str, Any] = {
        "art_id": "new1",
        "channel": "alert",
        "metadata": {},
        "prior_article_id": "root1",
        "failure_reason": "victim_org dedup: prior post 48h (org=x)",
        "channel_push": _PUSH,
        "pushed_in_run": [],
        "saved_only_in_run": [],
    }
    base.update(kw)
    with structlog.testing.capture_logs() as logs:
        dnr.record_nonpush_root_shadow(repo, **base)
    return [e for e in logs if e["event"] == dnr.SHADOW_EVENT]


class TestFlag:
    @pytest.mark.parametrize("raw", [None, "0", "1", "x"])
    def test_not_shadow_records_nothing_and_reads_nothing(
        self, monkeypatch: pytest.MonkeyPatch, raw: str | None
    ) -> None:
        if raw is None:
            monkeypatch.delenv(_ENV, raising=False)
        else:
            monkeypatch.setenv(_ENV, raw)
        repo = _Repo({"root1": "watch"})
        assert _record(repo) == []
        assert repo.calls == []


class TestShadow:
    @pytest.fixture(autouse=True)
    def _on(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_ENV, "shadow")
        monkeypatch.delenv("JAPAN_WATCH_PUSH_CONFIRMED", raising=False)

    @pytest.mark.parametrize("root_channel", ["watch", "japan_watch"])
    def test_save_only_root_db(self, root_channel: str) -> None:
        ev = _record(_Repo({"root1": root_channel}))
        assert ev == [
            {
                "event": dnr.SHADOW_EVENT,
                "article_id": "new1",
                "prior_article_id": "root1",
                "layer": "victim_org dedup",
                "channel": "alert",
                "root_channel": root_channel,
                "root_reason": dnr.ROOT_SAVE_ONLY,
                "log_level": "info",
            }
        ]

    def test_undelivered_root(self) -> None:
        ev = _record(_Repo({"root1": None}))
        assert [(e["root_channel"], e["root_reason"]) for e in ev] == [("", dnr.ROOT_NOT_DELIVERED)]

    @pytest.mark.parametrize("root_channel", ["alert", "vuln", "brief"])
    def test_pushed_root_not_recorded(self, root_channel: str) -> None:
        assert _record(_Repo({"root1": root_channel})) == []

    def test_new_article_on_save_only_channel_not_recorded(self) -> None:
        assert _record(_Repo({"root1": "watch"}), channel="watch") == []

    def test_in_run_roots_use_run_state(self) -> None:
        repo = _Repo({})
        assert _record(repo, pushed_in_run=["root1"]) == []
        ev = _record(repo, saved_only_in_run=["root1"])
        assert [e["root_reason"] for e in ev] == [dnr.ROOT_SAVE_ONLY]
        assert repo.calls == []

    def test_unknown_root_and_missing_id_skip(self) -> None:
        assert _record(_Repo({})) == []
        assert _record(_Repo({"root1": "watch"}), prior_article_id=None) == []
        assert _record(None) == []

    def test_layer_parsing(self) -> None:
        assert dnr.layer_of("cve dedup: same CVE in this run (CVE-1)") == "cve dedup"
        assert dnr.layer_of("content_dedup: cross-source match") == "content_dedup"
        assert dnr.layer_of("") == "other"

    def test_japan_watch_exception_counts_only_when_on(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        meta = {"_severity_axes": {"confirmation": "confirmed", "impact": "data_exposure"}}
        repo = _Repo({"root1": "watch"})
        assert _record(repo, channel="japan_watch", metadata=meta) == []
        monkeypatch.setenv("JAPAN_WATCH_PUSH_CONFIRMED", "1")
        ev = _record(repo, channel="japan_watch", metadata=meta)
        assert [e["channel"] for e in ev] == ["japan_watch"]

    def test_repo_failure_is_swallowed(self) -> None:
        class _Boom:
            def get_articles_by_ids(self, *_a: object, **_k: object) -> dict[str, Any]:
                raise RuntimeError("db")

        assert _record(_Boom()) == []


class TestRelease:
    """``DEDUP_PUSH_ROOT_ONLY=1``: 根が push されていない抑止を外して配信する (判定の適用)。"""

    def _release(self, repo: Any, **kw: Any) -> bool:
        base: dict[str, Any] = {
            "art_id": "new1",
            "channel": "alert",
            "metadata": {},
            "prior_article_id": "root1",
            "channel_push": _PUSH,
            "pushed_in_run": [],
            "saved_only_in_run": [],
        }
        base.update(kw)
        return dnr.should_release(repo, **base)

    @pytest.mark.parametrize("raw", [None, "0", "shadow", "x"])
    def test_only_mode_1_releases(self, monkeypatch: pytest.MonkeyPatch, raw: str | None) -> None:
        if raw is None:
            monkeypatch.delenv(_ENV, raising=False)
        else:
            monkeypatch.setenv(_ENV, raw)
        assert self._release(_Repo({"root1": "watch"})) is False

    def test_releases_when_root_saved_only(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_ENV, "1")
        assert self._release(_Repo({"root1": "watch"})) is True

    def test_releases_when_root_not_delivered(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_ENV, "1")
        assert self._release(_Repo({"root1": None})) is True

    def test_keeps_suppression_when_root_was_pushed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_ENV, "1")
        assert self._release(_Repo({"root1": "alert"})) is False

    def test_keeps_suppression_when_article_would_not_push(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(_ENV, "1")
        assert self._release(_Repo({"root1": "watch"}), channel="watch") is False

    def test_run_local_roots(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_ENV, "1")
        assert self._release(None, saved_only_in_run=["root1"]) is True
        assert self._release(None, pushed_in_run=["root1"]) is False

    def test_lookup_failure_keeps_suppression(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_ENV, "1")

        class _Broken:
            def get_articles_by_ids(self, *a: Any, **k: Any) -> dict[str, Any]:
                raise RuntimeError("db")

        assert self._release(_Broken()) is False

    def test_no_prior_keeps_suppression(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(_ENV, "1")
        assert self._release(_Repo({}), prior_article_id=None) is False
