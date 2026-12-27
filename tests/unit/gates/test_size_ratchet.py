"""ファイルサイズ・AGENTS.md 行数と節番号の維持を固定する関門 (M12 / RP-11)。"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_AGENTS_MD = _REPO_ROOT / "AGENTS.md"
_AGENTS_MD_MAX_LINES = 350

_SECTION_HEADING_RE = re.compile(r"^##\s+(\d+)\.\s+", re.MULTILINE)
_SECTION_REF_RE = re.compile(r"(?:AGENTS|CLAUDE)\.md\s*§(\d+)")


def test_agents_md_line_limit() -> None:
    """AGENTS.md の行数が上限 (350 行) 以下であること。"""
    lines = _AGENTS_MD.read_text(encoding="utf-8").splitlines()
    assert len(lines) <= _AGENTS_MD_MAX_LINES, (
        f"AGENTS.md が {len(lines)} 行あり、上限 {_AGENTS_MD_MAX_LINES} 行を超えています"
    )


def test_agents_md_keeps_all_referenced_sections() -> None:
    """src/ と docs/ が参照するすべての §N 節番号が AGENTS.md に残っていること。"""
    agents_text = _AGENTS_MD.read_text(encoding="utf-8")
    present = {int(m.group(1)) for m in _SECTION_HEADING_RE.finditer(agents_text)}

    referenced: set[int] = set()
    tracked = subprocess.check_output(
        ["git", "ls-files", "src/", "docs/"],
        cwd=_REPO_ROOT,
        text=True,
    ).splitlines()
    for rel in tracked:
        p = _REPO_ROOT / rel
        if not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for m in _SECTION_REF_RE.finditer(text):
            referenced.add(int(m.group(1)))

    missing = sorted(referenced - present)
    assert not missing, (
        f"src/ または docs/ から参照されている AGENTS.md の節番号が欠落しています: "
        f"{[f'§{n}' for n in missing]}"
    )
