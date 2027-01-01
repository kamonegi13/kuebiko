"""追跡中の Markdown ファイル内の相対リンク切れと file:// を禁じる関門 (M11 / RP-15)。"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

_REPO_ROOT = Path(__file__).resolve().parents[3]
_FENCE_RE = re.compile(r"^\s*(?:```|~~~)")
_INLINE_CODE_RE = re.compile(r"`[^`]*`")
# Markdown link or image: [label](target) — allow one level of nested parens in target.
_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+(?:\([^)]*\)[^)\s]*)*)(?:\s+[\"'][^\"']*[\"'])?\)")
# HTML <img ... src="..."> / <a ... href="..."> (README ロゴ・画像リンク切れ検査用)
_HTML_SRC_RE = re.compile(r"""<img\b[^>]*\bsrc=["']([^"']+)["']""", re.IGNORECASE)


def _tracked_markdown_files() -> list[Path]:
    out = subprocess.check_output(
        ["git", "ls-files", "*.md"],
        cwd=_REPO_ROOT,
        text=True,
    )
    return [_REPO_ROOT / line for line in out.splitlines() if line.strip()]


def _iter_links(md_path: Path) -> list[tuple[int, str]]:
    in_fence = False
    found: list[tuple[int, str]] = []
    for lineno, line in enumerate(md_path.read_text(encoding="utf-8").splitlines(), start=1):
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        cleaned = _INLINE_CODE_RE.sub("", line)
        for match in _LINK_RE.finditer(cleaned):
            target = match.group(1).strip()
            if target.startswith("<") and target.endswith(">"):
                target = target[1:-1].strip()
            found.append((lineno, target))
        for match in _HTML_SRC_RE.finditer(cleaned):
            found.append((lineno, match.group(1).strip()))
    return found


def test_relative_links_resolve() -> None:
    """git ls-files '*.md' の全相対リンクが存在し、file:// が含まれないこと。"""
    failures: list[str] = []
    for md_path in _tracked_markdown_files():
        rel_md = md_path.relative_to(_REPO_ROOT)
        for lineno, raw_target in _iter_links(md_path):
            if raw_target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            if raw_target.startswith("file://"):
                failures.append(f"{rel_md}:{lineno}: forbidden file:// link -> {raw_target}")
                continue
            path_part = unquote(raw_target.split("#", 1)[0].split("?", 1)[0])
            if not path_part:
                continue
            if path_part.startswith("/"):
                resolved = (_REPO_ROOT / path_part.lstrip("/")).resolve()
            else:
                resolved = (md_path.parent / path_part).resolve()
            if not resolved.exists():
                failures.append(f"{rel_md}:{lineno}: broken link -> {raw_target}")
    assert not failures, (
        f"壊れた相対リンクまたは file:// リンクが {len(failures)} 件あります:\n"
        + "\n".join(failures[:100])
    )
