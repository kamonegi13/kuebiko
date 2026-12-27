"""scripts/check_flags.py の単体テスト (M1 / FL-09 / FL-15)。"""

from __future__ import annotations

import importlib.util
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from src.ops.flag_drift import FlagEntry

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_flags.py"


def _load_mod() -> Any:
    spec = importlib.util.spec_from_file_location("check_flags", _SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_strict_exit_codes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    mod = _load_mod()
    reg = tmp_path / "flags.yaml"
    reg.write_text(
        "excluded: []\n"
        "flags:\n"
        "  - {name: F_OK, state: final, decide_by: null, code_default: '1', prod_expected: '1'}\n"
        "  - {name: F_OLD, state: shadow, decide_by: '2026-12-01', code_default: shadow,"
        " prod_expected: shadow, judge_cmd: 'manual: check'}\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(mod, "_check_generated", lambda: True)
    monkeypatch.setattr(
        mod,
        "_read_compose_service_envs",
        lambda allowed: {
            "kuebiko": {"F_OK": "1", "F_OLD": "shadow"},
            "readonly": {"F_OK": "1", "F_OLD": "shadow"},
        },
    )
    monkeypatch.setattr(
        mod,
        "_read_running_service_envs",
        lambda entries: {
            "kuebiko": {"F_OK": "1", "F_OLD": "shadow"},
            "readonly": {"F_OK": "1", "F_OLD": "shadow"},
        },
    )

    # Without --strict -> 0 even with FAIL overdue
    assert mod.main(["--registry", str(reg)]) == 0
    out = capsys.readouterr().out
    assert "FAIL overdue" in out and "F_OLD" in out

    # With --strict -> 1
    assert mod.main(["--strict", "--registry", str(reg)]) == 1
    capsys.readouterr()

    # With --strict --allow-overdue F_OLD -> downgraded to WARN -> 0
    assert mod.main(["--strict", "--allow-overdue", "F_OLD", "--registry", str(reg)]) == 0
    out_allow = capsys.readouterr().out
    assert "WARN overdue" in out_allow and "fail=0" in out_allow

    # Missing registry -> exit 2
    assert mod.main(["--strict", "--registry", str(tmp_path / "missing.yaml")]) == 2


def test_never_prints_unregistered_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """秘密や未登録の env 値は text にも json にも一切出力されないこと。"""
    mod = _load_mod()
    reg = tmp_path / "flags.yaml"
    reg.write_text(
        "excluded: []\n"
        "flags:\n"
        "  - {name: F_OK, state: final, decide_by: null, code_default: '1', prod_expected: '1'}\n",
        encoding="utf-8",
    )
    secret_val = "sk-ant-SUPER-SECRET-NEVER-PRINT-12345"

    monkeypatch.setattr(mod, "_check_generated", lambda: True)
    monkeypatch.setattr(
        mod,
        "_read_compose_service_envs",
        lambda allowed: {
            "kuebiko": {"F_OK": "0", "ANTHROPIC_API_KEY": secret_val},
            "readonly": {"F_OK": "1", "DISCORD_WEBHOOK_ALERT": secret_val},
        },
    )
    monkeypatch.setattr(
        mod,
        "_read_running_service_envs",
        lambda entries: {
            "kuebiko": {"F_OK": "1", "POSTGRES_PASSWORD": secret_val},
            "readonly": {"F_OK": "1"},
        },
    )

    mod.main(["--registry", str(reg)])
    text_out = capsys.readouterr().out
    assert secret_val not in text_out
    assert "ANTHROPIC_API_KEY" not in text_out

    mod.main(["--json", "--registry", str(reg)])
    json_out = capsys.readouterr().out
    assert secret_val not in json_out
    assert "DISCORD_WEBHOOK_ALERT" not in json_out


def test_compares_both_kuebiko_and_readonly_services() -> None:
    mod = _load_mod()
    entries = (
        FlagEntry("F_SHARED", "final", None, "ident", code_default="ident"),
        FlagEntry(
            "F_RO_ONLY",
            "off",
            None,
            "0",
            code_default="0",
            passthrough=("readonly",),
        ),
    )
    items = mod.evaluate_flags(
        entries,
        next_envs={
            "kuebiko": {"F_SHARED": "ident"},
            "readonly": {"F_SHARED": "shadow", "F_RO_ONLY": "1"},
        },
        today=date(2026, 12, 28),
    )
    drifts = {i.name: i.message for i in items if i.kind == "drift"}
    assert "F_SHARED" in drifts and "readonly" in drifts["F_SHARED"]
    assert "F_RO_ONLY" in drifts and "readonly" in drifts["F_RO_ONLY"]


def test_list_redundant_prints_only_matching_registry_names(tmp_path: Path) -> None:
    mod = _load_mod()
    entries = (
        FlagEntry("SYNTHESIS_STATE", "final", None, "1", code_default="1"),
        FlagEntry("GEO_RESCUE_MODE", "final", None, "analysis", code_default="analysis"),
        FlagEntry("CUSTOM_DIFF", "final", None, "1", code_default="1"),
    )
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "# comment\n"
        "SYNTHESIS_STATE=1\n"
        "GEO_RESCUE_MODE=analysis\n"
        "CUSTOM_DIFF=0\n"
        "ANTHROPIC_API_KEY=sk-secret\n",
        encoding="utf-8",
    )
    assert mod.find_redundant_dotenv_flags(entries, dotenv) == [
        "GEO_RESCUE_MODE",
        "SYNTHESIS_STATE",
    ]
