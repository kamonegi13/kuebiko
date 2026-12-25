"""根が push されない channel の重複抑止を外す動作 (2026-12-25 常時 ON 焼き込み) のテスト。"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from src.pipeline import dedup_nonpush_root as dnr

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


class TestRelease:
    """根が push されていない抑止は常時外して配信する。"""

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

    @pytest.mark.parametrize("root_channel", ["watch", "japan_watch"])
    def test_releases_when_root_saved_only(self, root_channel: str) -> None:
        assert self._release(_Repo({"root1": root_channel})) is True

    def test_releases_when_root_not_delivered(self) -> None:
        assert self._release(_Repo({"root1": None})) is True

    @pytest.mark.parametrize("root_channel", ["alert", "vuln", "brief"])
    def test_keeps_suppression_when_root_was_pushed(self, root_channel: str) -> None:
        assert self._release(_Repo({"root1": root_channel})) is False

    def test_keeps_suppression_when_article_would_not_push(self) -> None:
        assert self._release(_Repo({"root1": "watch"}), channel="watch") is False

    def test_japan_watch_exception_counts_as_pushing(self) -> None:
        meta = {"_severity_axes": {"confirmation": "confirmed", "impact": "data_exposure"}}
        assert (
            self._release(_Repo({"root1": "watch"}), channel="japan_watch", metadata=meta) is True
        )

    def test_run_local_roots(self) -> None:
        repo = _Repo({})
        assert self._release(repo, saved_only_in_run=["root1"]) is True
        assert self._release(repo, pushed_in_run=["root1"]) is False
        assert repo.calls == []

    def test_unknown_root_and_missing_id_keep_suppression(self) -> None:
        assert self._release(_Repo({})) is False
        assert self._release(_Repo({"root1": "watch"}), prior_article_id=None) is False
        assert self._release(None) is False

    def test_layer_parsing(self) -> None:
        assert dnr.layer_of("cve dedup: same CVE in this run (CVE-1)") == "cve dedup"
        assert dnr.layer_of("content_dedup: cross-source match") == "content_dedup"
        assert dnr.layer_of("") == "other"

    def test_lookup_failure_keeps_suppression(self) -> None:
        class _Broken:
            def get_articles_by_ids(self, *a: Any, **k: Any) -> dict[str, Any]:
                raise RuntimeError("db")

        assert self._release(_Broken()) is False
