"""src/tools/env.py の単体テスト (M1)。"""

from __future__ import annotations

import pytest

from src.tools import env


def test_flag_returns_default_for_unset_and_blank(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SYNTHESIS_STATE", raising=False)
    assert env.flag("SYNTHESIS_STATE", "0") == "0"
    assert env.flag("SYNTHESIS_STATE") == ""

    monkeypatch.setenv("SYNTHESIS_STATE", "")
    assert env.flag("SYNTHESIS_STATE", "1") == "1"

    monkeypatch.setenv("SYNTHESIS_STATE", "   \t ")
    assert env.flag("SYNTHESIS_STATE", "1") == "1"

    monkeypatch.setenv("SYNTHESIS_STATE", "shadow")
    assert env.flag("SYNTHESIS_STATE", "0") == "shadow"


def test_flag_rejects_unregistered_name() -> None:
    with pytest.raises(env.UnregisteredFlagError):
        env.flag("TOTALLY_UNKNOWN_FLAG_XYZ", "0")
    with pytest.raises(env.UnregisteredFlagError):
        env.is_set("TOTALLY_UNKNOWN_FLAG_XYZ")
    with pytest.raises(env.UnregisteredFlagError):
        env.set_runtime("TOTALLY_UNKNOWN_FLAG_XYZ", "1")


def test_prefix_pattern_accepts_pipeline_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    key = "PIPELINE_TIMEOUT_SECONDS_MORNING_BRIEF"
    monkeypatch.delenv(key, raising=False)
    assert env.flag(key, "1800") == "1800"
    monkeypatch.setenv(key, "2400")
    assert env.flag(key, "1800") == "2400"
    assert env.is_set(key) is True


def test_is_set_secret_environ_view_and_set_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    assert env.is_set("LOG_LEVEL") is False

    env.set_runtime("LOG_LEVEL", "DEBUG")
    assert env.is_set("LOG_LEVEL") is True
    assert env.flag("LOG_LEVEL") == "DEBUG"
    assert env.environ_view()["LOG_LEVEL"] == "DEBUG"

    monkeypatch.setenv("DISCORD_WEBHOOK_CUSTOM_TEST", "https://example.invalid/hook")
    assert env.secret("DISCORD_WEBHOOK_CUSTOM_TEST") == "https://example.invalid/hook"
    assert env.secret("UNSET_DYNAMIC_SECRET_XYZ") == ""
