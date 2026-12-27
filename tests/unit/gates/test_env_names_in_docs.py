"""運用文書・AGENTS.md・.env.example の大文字環境変数名が登録済みか検査する関門 (M11 / RP-24)。"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from src.config_loader import AppConfig
from src.ops.flag_drift import load_registry

_REPO_ROOT = Path(__file__).resolve().parents[3]
_ALLOW_FILE = Path(__file__).resolve().parent / "allow" / "env_names_in_docs.txt"

_TARGET_DOCS: tuple[str, ...] = (
    "AGENTS.md",
    "README.md",
    "docs/deployment.md",
    "docs/mobile-access.md",
    "docs/pir_system.md",
    ".env.example",
)

# Backtick 内の大文字_名 (例: `READ_ONLY`, `EVENTNEWS_SUBJECT_SCHEMA=1`)
_BACKTICK_RE = re.compile(r"`([^`]+)`")
_UPPER_UNDERSCORE_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Z][A-Z0-9]*_[A-Z0-9_]+)(?![A-Za-z0-9_])")
# NAME= 形 (本文・コードブロック・.env.example)
_ASSIGN_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Z][A-Z0-9]*_[A-Z0-9_]+)=")


def _load_compose_env_keys() -> set[str]:
    compose = yaml.safe_load((_REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    keys: set[str] = set()
    for svc in (compose.get("services") or {}).values():
        env = (svc or {}).get("environment")
        if isinstance(env, dict):
            keys.update(str(k) for k in env)
        elif isinstance(env, list):
            for item in env:
                s = str(item)
                keys.add(s.split("=", 1)[0].strip())
    return keys


def _load_allowlist() -> dict[str, str]:
    entries: dict[str, str] = {}
    if not _ALLOW_FILE.exists():
        return entries
    for lineno, raw in enumerate(_ALLOW_FILE.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        assert "#" in line, f"{_ALLOW_FILE.name}:{lineno} には `# 理由` が必須です: {raw!r}"
        name, reason = line.split("#", 1)
        name = name.strip()
        assert reason.strip(), f"{_ALLOW_FILE.name}:{lineno} の理由が空です"
        entries[name] = reason.strip()
    return entries


def _extract_names(path: Path) -> set[str]:
    text = path.read_text(encoding="utf-8")
    found: set[str] = set()
    if path.name == ".env.example":
        for raw in text.splitlines():
            line = raw.strip().lstrip("#").strip()
            m = _ASSIGN_RE.match(line)
            if m:
                found.add(m.group(1))
        return found

    for line in text.splitlines():
        for m in _ASSIGN_RE.finditer(line):
            found.add(m.group(1))
        for bt in _BACKTICK_RE.finditer(line):
            inner = bt.group(1)
            for m in _UPPER_UNDERSCORE_RE.finditer(inner):
                found.add(m.group(1))
    return found


def test_documented_env_names_are_registered() -> None:
    """対象文書の大文字_名が registry / AppConfig / compose / 例外のいずれかに登録済であること。"""
    flag_names = {entry.name for entry in load_registry()}
    app_config_fields = {field.upper() for field in AppConfig.model_fields}
    compose_keys = _load_compose_env_keys()
    registered = flag_names | app_config_fields | compose_keys
    allowlist = _load_allowlist()

    all_found: dict[str, list[str]] = {}
    for rel in _TARGET_DOCS:
        for name in sorted(_extract_names(_REPO_ROOT / rel)):
            all_found.setdefault(name, []).append(rel)

    unknown = {
        name: docs
        for name, docs in sorted(all_found.items())
        if name not in registered and name not in allowlist
    }
    assert not unknown, (
        "未登録の環境変数名・大文字記号が文書にあります "
        "(消えた旗名は文書から消し、旗でない定数・ホスト専用変数のみ "
        "allow/env_names_in_docs.txt へ):\n"
        + "\n".join(f"  {name}: {', '.join(docs)}" for name, docs in unknown.items())
    )

    unused = sorted(name for name in allowlist if name not in all_found or name in registered)
    assert not unused, (
        f"{_ALLOW_FILE.name} に使われていない (または登録済みになった) 例外があります: {unused}"
    )
