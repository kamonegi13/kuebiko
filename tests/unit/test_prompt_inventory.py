"""LM-06: プロンプト registry の全 spec が実ファイルと呼び出し先に届くことを固定する。"""

from __future__ import annotations

from pathlib import Path

from src.prompts.registry import all_specs

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC_ROOT = _REPO_ROOT / "src"

# 定義・管理基盤自身は呼び出し元として数えない。
_IGNORED_PREFIXES: tuple[str, ...] = (
    "src/prompts/",
    "src/ui/services/file_catalog.py",
    "src/ui/api/prompt_",
)


def _caller_sources() -> str:
    chunks: list[str] = []
    for py_path in sorted(_SRC_ROOT.rglob("*.py")):
        rel = py_path.relative_to(_REPO_ROOT).as_posix()
        if rel.startswith(_IGNORED_PREFIXES):
            continue
        chunks.append(py_path.read_text(encoding="utf-8"))
    return "\n".join(chunks)


def test_every_registry_spec_reaches_a_call_site() -> None:
    """registry の全 PromptSpec について、実ファイルが存在し本番コードから到達する。"""
    callers = _caller_sources()
    missing_files: list[str] = []
    unreferenced: list[str] = []

    for spec in all_specs():
        for path in (spec.seed_path, spec.legacy_path, spec.skeleton_path):
            if path is not None and not (_REPO_ROOT / path).exists():
                missing_files.append(f"{spec.prompt_id}: {path}")
        rel_template = (
            spec.legacy_path.relative_to("prompts").as_posix()
            if spec.legacy_path.parts[:1] == ("prompts",)
            else spec.legacy_path.as_posix()
        )
        needles = (spec.prompt_id, spec.config_key, rel_template)
        if not any(n in callers for n in needles):
            unreferenced.append(f"{spec.prompt_id} ({needles})")

    assert not missing_files, "存在しないファイルを参照する spec:\n" + "\n".join(missing_files)
    assert not unreferenced, "src/ に呼び出し先の無い spec:\n" + "\n".join(unreferenced)
