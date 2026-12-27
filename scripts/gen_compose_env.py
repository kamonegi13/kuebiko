"""config/runtime_flags.yaml から env_registry.py と docker-compose.yml の旗区間を生成する (M1)。

使い方:
  uv run python scripts/gen_compose_env.py                   # 両方を書き出し
  uv run python scripts/gen_compose_env.py --check           # 差分検証 (差分=1, marker無=2)
  uv run python scripts/gen_compose_env.py --registry-only   # env_registry.py のみ書き出し/検証
"""

from __future__ import annotations

import argparse
import difflib
import sys
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
REGISTRY_YAML = REPO_ROOT / "config" / "runtime_flags.yaml"
ENV_REGISTRY_PY = REPO_ROOT / "src" / "tools" / "env_registry.py"
COMPOSE_YML = REPO_ROOT / "docker-compose.yml"

MARKER_START = "      # >>> generated flags (scripts/gen_compose_env.py) >>>"
MARKER_END = "      # <<< generated flags <<<"
DEFAULT_PASSTHROUGH: tuple[str, ...] = ("kuebiko", "readonly")
TARGET_SERVICES: tuple[str, ...] = ("kuebiko", "readonly")


def load_yaml(path: Path = REGISTRY_YAML) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"invalid registry yaml: {path}")
    return data


def render_env_registry(data: dict[str, Any]) -> str:
    """``src/tools/env_registry.py`` の生成済みソース文字列を返す。"""
    flags = data.get("flags") or []
    excluded = data.get("excluded") or []
    patterns = data.get("patterns") or []

    names = sorted({str(f["name"]) for f in flags} | {str(e) for e in excluded})
    prefixes = tuple(str(p)[:-1] for p in patterns if isinstance(p, str) and p.endswith("*"))

    lines: list[str] = [
        "# 生成物。手で直さない (scripts/gen_compose_env.py が runtime_flags.yaml から生成)。",
        '"""登録済みの環境変数名と接頭辞パターンの一覧 (M1 生成物)。"""',
        "",
        "from __future__ import annotations",
        "",
        "from typing import Final",
        "",
        "FLAG_NAMES: Final[frozenset[str]] = frozenset(",
        "    {",
    ]
    for name in names:
        lines.append(f'        "{name}",')
    lines.append("    }")
    lines.append(")")
    lines.append("")
    if len(prefixes) == 1:
        lines.append(f'NAME_PREFIXES: Final[tuple[str, ...]] = ("{prefixes[0]}",)')
    elif not prefixes:
        lines.append("NAME_PREFIXES: Final[tuple[str, ...]] = ()")
    else:
        lines.append("NAME_PREFIXES: Final[tuple[str, ...]] = (")
        for pfx in prefixes:
            lines.append(f'    "{pfx}",')
        lines.append(")")
    lines.append("")
    return "\n".join(lines)


def service_flags(data: dict[str, Any], service: str) -> list[str]:
    """指定 service に passthrough する旗名の昇順一覧を返す。"""
    out: list[str] = []
    for entry in data.get("flags") or []:
        pt = entry.get("passthrough")
        services = DEFAULT_PASSTHROUGH if pt is None else tuple(pt)
        if service in services:
            out.append(str(entry["name"]))
    return sorted(out)


def render_compose(compose_text: str, data: dict[str, Any]) -> str:
    """``docker-compose.yml`` 内の kuebiko/readonly の marker 区間を置換した文字列を返す。

    marker が不足している場合は ``ValueError`` を送出する。
    """
    lines = compose_text.splitlines(keepends=True)
    result: list[str] = []
    current_service: str | None = None
    replaced_services: set[str] = set()
    i = 0
    while i < len(lines):
        raw = lines[i]
        stripped = raw.rstrip("\r\n")
        # Top-level service heading under services: (2-space indent)
        if raw.startswith("  ") and not raw.startswith("   ") and stripped.endswith(":"):
            svc = stripped.strip().rstrip(":")
            if svc in TARGET_SERVICES:
                current_service = svc
            elif current_service is not None:
                current_service = None

        if stripped == MARKER_START and current_service in TARGET_SERVICES:
            result.append(raw)
            svc = current_service
            for name in service_flags(data, svc):
                result.append(f"      {name}: ${{{name}:-}}\n")
            i += 1
            found_end = False
            while i < len(lines):
                if lines[i].rstrip("\r\n") == MARKER_END:
                    result.append(lines[i])
                    found_end = True
                    replaced_services.add(svc)
                    i += 1
                    break
                i += 1
            if not found_end:
                raise ValueError(f"missing closing marker for service {svc}")
            continue

        result.append(raw)
        i += 1

    missing = [s for s in TARGET_SERVICES if s not in replaced_services]
    if missing:
        raise ValueError(
            f"missing generated flags markers in docker-compose.yml for: {', '.join(missing)}"
        )
    return "".join(result)


def _diff_text(path: Path, old: str, new: str) -> str:
    return "".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=str(path),
            tofile=f"{path} (generated)",
        )
    )


def run(
    *,
    check: bool = False,
    registry_only: bool = False,
    registry_yaml: Path = REGISTRY_YAML,
    env_registry_py: Path = ENV_REGISTRY_PY,
    compose_yml: Path = COMPOSE_YML,
) -> int:
    data = load_yaml(registry_yaml)
    want_registry = render_env_registry(data)
    diffs: list[str] = []

    old_registry = env_registry_py.read_text(encoding="utf-8") if env_registry_py.exists() else ""
    if old_registry != want_registry:
        if check:
            diffs.append(_diff_text(env_registry_py, old_registry, want_registry))
        else:
            env_registry_py.write_text(want_registry, encoding="utf-8")

    if not registry_only:
        old_compose = compose_yml.read_text(encoding="utf-8")
        try:
            want_compose = render_compose(old_compose, data)
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        if old_compose != want_compose:
            if check:
                diffs.append(_diff_text(compose_yml, old_compose, want_compose))
            else:
                compose_yml.write_text(want_compose, encoding="utf-8")

    if diffs:
        sys.stdout.write("".join(diffs))
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate env_registry.py and compose flag block")
    parser.add_argument("--check", action="store_true", help="verify without writing")
    parser.add_argument(
        "--registry-only",
        action="store_true",
        help="only generate/check src/tools/env_registry.py",
    )
    args = parser.parse_args(argv)
    return run(check=args.check, registry_only=args.registry_only)


if __name__ == "__main__":
    raise SystemExit(main())
