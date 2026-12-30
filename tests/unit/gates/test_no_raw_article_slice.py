"""WF-1-03: 記事本文・要約の生スライス (summary[:N] / body[:N]) 増殖を防ぐ AST ゲート。

新規コードは ``src.tools.text_budget`` または ``src.tools.article_views`` 経由で切断する。
既存の未移行箇所は ``allow/no_raw_article_slice.txt`` に上限件数・理由・期日つきで固定する。
"""

from __future__ import annotations

import ast
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_ALLOW_PATH = Path(__file__).resolve().parent / "allow" / "no_raw_article_slice.txt"
_TARGET_DIRS = (
    _REPO_ROOT / "src/eventnews",
    _REPO_ROOT / "src/spotlight",
    _REPO_ROOT / "src/digest",
    _REPO_ROOT / "src/synthesis",
)
_TARGET_ATTRS = frozenset({"summary", "body", "body_text", "summary_text"})


def _load_allowlist() -> dict[str, int]:
    out: dict[str, int] = {}
    for raw in _ALLOW_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        rel, cnt_s = line.rsplit(":", 1)
        out[rel.strip()] = int(cnt_s.strip())
    return out


def _count_raw_slices(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Subscript)
            and isinstance(node.slice, ast.Slice)
            and node.slice.upper is not None
        ):
            val = node.value
            name: str | None = None
            if isinstance(val, ast.Name) and val.id in _TARGET_ATTRS:
                name = val.id
            elif isinstance(val, ast.Attribute) and val.attr in _TARGET_ATTRS:
                name = val.attr
            if name is not None:
                hits.append((node.lineno, name))
    return sorted(hits)


def test_no_new_raw_article_slices() -> None:
    allow = _load_allowlist()
    violations: list[str] = []
    for root in _TARGET_DIRS:
        for path in sorted(root.rglob("*.py")):
            rel = path.relative_to(_REPO_ROOT).as_posix()
            hits = _count_raw_slices(path)
            allowed_max = allow.get(rel, 0)
            if len(hits) > allowed_max:
                violations.append(f"{rel}: {len(hits)} > allow {allowed_max} ({hits})")
    assert not violations, (
        "新規の raw article slice を検出しました (text_budget / article_views を使用):\n"
        + "\n".join(violations)
    )
