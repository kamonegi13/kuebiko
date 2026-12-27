"""prompts/**/*.j2 の全ファイルが参照されているか検査する関門 (M11 / RP-12)。"""

from __future__ import annotations

from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_PROMPTS_DIR = _REPO_ROOT / "prompts"
_ALLOW_FILE = Path(__file__).resolve().parent / "allow" / "prompts_referenced.txt"
# LM-07 の条件: UI カタログの記載は実運用参照に数えない。
_EXCLUDED_CORPUS = frozenset({"src/ui/services/file_catalog.py"})
_IGNORED_PROMPTS = frozenset({"_persona_local.j2"})


def _load_allowlist() -> dict[str, str]:
    entries: dict[str, str] = {}
    if not _ALLOW_FILE.exists():
        return entries
    for lineno, raw in enumerate(_ALLOW_FILE.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        assert "#" in line, f"{_ALLOW_FILE.name}:{lineno} には `# 理由` が必須です: {raw!r}"
        key, reason = line.split("#", 1)
        key = key.strip()
        assert reason.strip(), f"{_ALLOW_FILE.name}:{lineno} の理由が空です"
        entries[key] = reason.strip()
    return entries


def _corpus_texts() -> dict[Path, str]:
    files: list[Path] = []
    for root_name in ("src", "config"):
        root = _REPO_ROOT / root_name
        if not root.exists():
            continue
        for ext in ("*.py", "*.yaml", "*.yml"):
            for path in root.rglob(ext):
                rel = path.relative_to(_REPO_ROOT).as_posix()
                if rel not in _EXCLUDED_CORPUS:
                    files.append(path)
    files.extend(_PROMPTS_DIR.rglob("*.j2"))
    return {p: p.read_text(encoding="utf-8", errors="ignore") for p in files}


def test_every_prompt_file_is_referenced() -> None:
    """prompts/**/*.j2 (除く _persona_local.j2) が src/・config/・他 .j2 から参照されていること。"""
    allowlist = _load_allowlist()
    corpus = _corpus_texts()

    unreferenced: list[str] = []
    for prompt_path in sorted(_PROMPTS_DIR.rglob("*.j2")):
        if prompt_path.name in _IGNORED_PROMPTS:
            continue
        rel = prompt_path.relative_to(_PROMPTS_DIR).as_posix()
        basename = prompt_path.name
        referenced = any(
            (rel in text or basename in text) for p, text in corpus.items() if p != prompt_path
        )
        if not referenced:
            unreferenced.append(rel)

    unexpected = [p for p in unreferenced if p not in allowlist]
    assert not unexpected, (
        "どこからも参照されていない prompt ファイルがあります "
        "(削除するか、消す期日と理由を allow/prompts_referenced.txt に記載):\n"
        + "\n".join(f"  {p}" for p in unexpected)
    )

    unused = sorted(k for k in allowlist if k not in unreferenced)
    assert not unused, f"{_ALLOW_FILE.name} に使われていない例外があります: {unused}"
