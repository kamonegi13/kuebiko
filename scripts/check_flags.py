"""デプロイ前の旗整合検査 (M1 / FL-09 / FL-15)。

使い方:
  uv run python scripts/check_flags.py [--strict] [--json] [--allow-overdue NAME ...]
  uv run python scripts/check_flags.py --list-redundant

終了コード:
  0: --strict でない、または FAIL が 0 件
  1: --strict で FAIL が 1 件以上
  2: registry が読めない・docker が使えないなど評価不能
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.ops.flag_drift import (  # noqa: E402
    REGISTRY_PATH,
    FlagEntry,
    effective_actual,
    effective_expected,
    find_contradictions,
    find_overdue,
    find_value_drift,
    load_registry,
)

_SERVICES: tuple[str, ...] = ("kuebiko", "readonly")


@dataclass(frozen=True)
class CheckItem:
    level: str  # "FAIL" | "WARN"
    kind: str  # "generated" | "drift" | "overdue" | "pending" | "contradiction"
    name: str
    message: str


def _load_gen_module() -> Any:
    path = REPO_ROOT / "scripts" / "gen_compose_env.py"
    spec = importlib.util.spec_from_file_location("gen_compose_env", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _check_generated() -> bool:
    gen = _load_gen_module()
    return int(gen.run(check=True, registry_only=False)) == 0


def _read_compose_service_envs(
    allowed_names: frozenset[str],
    *,
    cwd: Path = REPO_ROOT,
) -> dict[str, dict[str, str]]:
    """docker compose config --format json から登録済みの旗名だけを抽出する (秘密は捨てる)。"""
    proc = subprocess.run(
        ["docker", "compose", "config", "--format", "json"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"docker compose config failed: {proc.stderr.strip()[:200]}")
    cfg = json.loads(proc.stdout)
    services = cfg.get("services") or {}
    out: dict[str, dict[str, str]] = {}
    for svc in _SERVICES:
        raw_env = (services.get(svc) or {}).get("environment") or {}
        if isinstance(raw_env, dict):
            out[svc] = {
                str(k): "" if v is None else str(v)
                for k, v in raw_env.items()
                if str(k) in allowed_names
            }
        else:
            out[svc] = {}
    return out


def _read_running_service_envs(
    entries: tuple[FlagEntry, ...],
) -> dict[str, dict[str, str]]:
    """稼働中コンテナから登録済みの旗名だけを 1 回の exec で取得する (秘密は捨てる)。"""
    out: dict[str, dict[str, str]] = {}
    for svc in _SERVICES:
        names = [e.name for e in entries if svc in e.passthrough]
        if not names:
            out[svc] = {}
            continue
        code = (
            "import json, os, sys; "
            "print(json.dumps({k: os.environ.get(k, '') for k in sys.argv[1:]}))"
        )
        proc = subprocess.run(
            ["docker", "exec", svc, "python", "-c", code, *names],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"docker exec {svc} failed: {proc.stderr.strip()[:200]}")
        loaded = json.loads(proc.stdout)
        out[svc] = {str(k): str(v) for k, v in loaded.items() if str(k) in set(names)}
    return out


def _filter_env(raw: Mapping[str, str], allowed: frozenset[str]) -> dict[str, str]:
    return {k: v for k, v in raw.items() if k in allowed}


def evaluate_flags(
    entries: tuple[FlagEntry, ...],
    *,
    next_envs: Mapping[str, Mapping[str, str]],
    running_envs: Mapping[str, Mapping[str, str]] | None = None,
    generated_ok: bool = True,
    today: date | None = None,
    allow_overdue: frozenset[str] = frozenset(),
) -> list[CheckItem]:
    """純粋関数: 登録簿・次 deploy 環境・稼働中環境から検査結果リストを組む。"""
    day = today or datetime.now(UTC).date()
    allowed = frozenset(e.name for e in entries)
    by_name = {e.name: e for e in entries}
    items: list[CheckItem] = []

    if not generated_ok:
        items.append(
            CheckItem(
                level="FAIL",
                kind="generated",
                name="",
                message="docker-compose.yml is out of sync (run scripts/gen_compose_env.py)",
            )
        )

    kuebiko_next = _filter_env(next_envs.get("kuebiko", {}), allowed)
    readonly_next = _filter_env(next_envs.get("readonly", {}), allowed)

    # 1. drift (kuebiko 側 + readonly 固有 / 両 service 間の食い違い)
    seen_drift: set[str] = set()
    kuebiko_entries = tuple(e for e in entries if "kuebiko" in e.passthrough)
    for name in find_value_drift(kuebiko_entries, kuebiko_next):
        e = by_name[name]
        items.append(
            CheckItem(
                level="FAIL",
                kind="drift",
                name=name,
                message=(
                    f"next={effective_actual(e, kuebiko_next)} expected={effective_expected(e)}"
                ),
            )
        )
        seen_drift.add(name)

    readonly_entries = tuple(e for e in entries if "readonly" in e.passthrough)
    for name in find_value_drift(readonly_entries, readonly_next):
        if name in seen_drift:
            continue
        e = by_name[name]
        items.append(
            CheckItem(
                level="FAIL",
                kind="drift",
                name=name,
                message=(
                    f"readonly next={effective_actual(e, readonly_next)} "
                    f"expected={effective_expected(e)}"
                ),
            )
        )

    # 2. overdue
    for name in find_overdue(entries, today=day):
        e = by_name[name]
        assert e.decide_by is not None
        level = "WARN" if name in allow_overdue else "FAIL"
        items.append(
            CheckItem(
                level=level,
                kind="overdue",
                name=name,
                message=f"decide_by={e.decide_by.isoformat()} judge: {e.judge_cmd}",
            )
        )

    # 3. pending (running vs next diff)
    if running_envs is not None:
        kuebiko_run = _filter_env(running_envs.get("kuebiko", {}), allowed)
        for e in sorted(kuebiko_entries, key=lambda x: x.name):
            run_v = effective_actual(e, kuebiko_run)
            nxt_v = effective_actual(e, kuebiko_next)
            if run_v != nxt_v:
                items.append(
                    CheckItem(
                        level="WARN",
                        kind="pending",
                        name=e.name,
                        message=f"running={run_v} next={nxt_v}",
                    )
                )

    # 4. contradiction
    for name, cond in find_contradictions(kuebiko_entries, kuebiko_next):
        items.append(
            CheckItem(
                level="WARN",
                kind="contradiction",
                name=name,
                message=cond,
            )
        )

    return items


def find_redundant_dotenv_flags(
    entries: tuple[FlagEntry, ...],
    dotenv_path: Path,
) -> list[str]:
    """FL-09: .env の値が code_default と同じ登録済み旗の名前だけを返す (値は出さない)。"""
    if not dotenv_path.exists():
        return []
    by_name = {e.name: e for e in entries}
    redundant: list[str] = []
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        if key not in by_name:
            continue
        val = val.strip().strip('"').strip("'")
        if val == by_name[key].code_default:
            redundant.append(key)
    return sorted(set(redundant))


def format_report(items: list[CheckItem]) -> str:
    lines: list[str] = []
    for item in items:
        if item.name:
            lines.append(f"{item.level:<4} {item.kind:<13} {item.name} {item.message}")
        else:
            lines.append(f"{item.level:<4} {item.kind:<13} {item.message}")
    fail_n = sum(1 for i in items if i.level == "FAIL")
    warn_n = sum(1 for i in items if i.level == "WARN")
    lines.append(f"check_flags: fail={fail_n} warn={warn_n}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Preflight check for runtime flags (M1)")
    parser.add_argument("--strict", action="store_true", help="exit 1 if any FAIL")
    parser.add_argument("--json", action="store_true", dest="as_json", help="JSON output")
    parser.add_argument(
        "--allow-overdue",
        action="append",
        default=[],
        metavar="NAME",
        help="downgrade overdue FAIL to WARN for NAME",
    )
    parser.add_argument(
        "--list-redundant",
        action="store_true",
        help="list registered flags in .env that equal code_default (names only)",
    )
    parser.add_argument(
        "--registry",
        type=Path,
        default=REGISTRY_PATH,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--dotenv",
        type=Path,
        default=REPO_ROOT / ".env",
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args(argv)

    try:
        entries = load_registry(args.registry)
    except Exception as e:  # noqa: BLE001
        print(f"error: failed to load registry: {e}", file=sys.stderr)
        return 2

    if args.list_redundant:
        for name in find_redundant_dotenv_flags(entries, args.dotenv):
            print(name)
        return 0

    allowed = frozenset(e.name for e in entries)
    try:
        generated_ok = _check_generated()
        next_envs = _read_compose_service_envs(allowed)
        running_envs = _read_running_service_envs(entries)
    except Exception as e:  # noqa: BLE001
        print(f"error: cannot evaluate flags: {e}", file=sys.stderr)
        return 2

    items = evaluate_flags(
        entries,
        next_envs=next_envs,
        running_envs=running_envs,
        generated_ok=generated_ok,
        allow_overdue=frozenset(args.allow_overdue),
    )
    fail_n = sum(1 for i in items if i.level == "FAIL")
    warn_n = sum(1 for i in items if i.level == "WARN")

    if args.as_json:
        payload = {
            "fail": fail_n,
            "warn": warn_n,
            "items": [
                {"level": i.level, "kind": i.kind, "name": i.name, "message": i.message}
                for i in items
            ],
        }
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(format_report(items))

    if args.strict and fail_n > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
