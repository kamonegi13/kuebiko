"""ファイルサイズ・AGENTS.md 行数と節番号の維持を固定する関門 (M12 / RP-11)。"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_AGENTS_MD = _REPO_ROOT / "AGENTS.md"
_AGENTS_MD_MAX_LINES = 350
_BASELINE_PATH = Path(__file__).resolve().parent / "baseline.json"

_SECTION_HEADING_RE = re.compile(r"^##\s+(\d+)\.\s+", re.MULTILINE)
_SECTION_REF_RE = re.compile(r"(?:AGENTS|CLAUDE)\.md\s*§(\d+)")
_GETSOURCE_RE = re.compile(r"\bgetsource\b")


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


def test_no_new_or_grown_oversize_files() -> None:
    """800 行を超える src/ ファイルが新規に増えず、既存の超過ファイルも太らないこと (RP-19)。"""
    baseline = json.loads(_BASELINE_PATH.read_text(encoding="utf-8"))
    limit = int(baseline["oversize_limit_lines"])
    known: dict[str, int] = dict(baseline["oversize_files"])

    violations: list[str] = []
    for p in sorted((_REPO_ROOT / "src").rglob("*.py")):
        rel = p.relative_to(_REPO_ROOT).as_posix()
        lines = len(p.read_text(encoding="utf-8").splitlines())
        if lines <= limit:
            continue
        if rel not in known:
            violations.append(f"新規超過: {rel} ({lines} 行 > {limit} 行)")
        elif lines > known[rel]:
            violations.append(f"肥大化: {rel} ({lines} 行 > baseline {known[rel]} 行)")

    assert not violations, "800 行超のファイルが増えました (分割して抑えてください):\n" + "\n".join(
        violations
    )


def test_getsource_uses_do_not_grow() -> None:
    """tests/ 内の inspect.getsource 参照数が増えないこと (RP-20)。"""
    baseline = json.loads(_BASELINE_PATH.read_text(encoding="utf-8"))
    known_total = int(baseline["getsource_total"])
    known_files: dict[str, int] = dict(baseline["getsource_files"])

    current_files: dict[str, int] = {}
    for p in sorted((_REPO_ROOT / "tests").rglob("*.py")):
        rel = p.relative_to(_REPO_ROOT).as_posix()
        if rel == "tests/unit/gates/test_size_ratchet.py":
            continue
        cnt = len(_GETSOURCE_RE.findall(p.read_text(encoding="utf-8")))
        if cnt:
            current_files[rel] = cnt

    total = sum(current_files.values())
    grown = [
        f"{rel}: {cnt} > baseline {known_files.get(rel, 0)}"
        for rel, cnt in sorted(current_files.items())
        if cnt > known_files.get(rel, 0)
    ]
    assert total <= known_total and not grown, (
        f"tests/ の getsource 使用数が増えました (total {total} vs baseline {known_total}): "
        + ", ".join(grown)
    )
