"""AGENTS.md にコード実態と矛盾する記号・モデル名が残らないことを固定する関門 (M11 / RP-10)。"""

from __future__ import annotations

import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_AGENTS_MD = _REPO_ROOT / "AGENTS.md"
_SRC_DIR = _REPO_ROOT / "src"

_BACKTICK_SYMBOL_RE = re.compile(r"`([A-Z][A-Z0-9_]*(?:_ALLOWLIST|_PATHS|_DENYLIST))`")


def _all_src_text() -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in sorted(_SRC_DIR.rglob("*.py")))


def test_agents_md_has_no_model_names_or_missing_symbols() -> None:
    """AGENTS.md に kuebiko-sft: 直書きと src/ に無いポリシー記号が残らないこと。"""
    text = _AGENTS_MD.read_text(encoding="utf-8")

    assert "kuebiko-sft:" not in text, (
        "AGENTS.md に kuebiko-sft: のモデル名を直書きしない "
        "(SSoT は src/tools/model_registry.py の RESIDENT_SLOTS と GET /api/v1/model-tiers)"
    )

    symbols = sorted(set(_BACKTICK_SYMBOL_RE.findall(text)))
    src_text = _all_src_text()
    missing = [sym for sym in symbols if sym not in src_text]
    assert not missing, f"AGENTS.md に src/ に実在しない記号があります: {missing}"
