"""docker-compose.yml / cloudflared/Dockerfile の権限・網分離の回帰テスト (HO-10/11/19)。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_PATH = REPO_ROOT / "docker-compose.yml"

EXPECTED_READONLY_VOLUMES: list[str] = [
    "./data/mobile_tunnel:/app/data/mobile_tunnel:ro",
    "./data/host_watchdog:/app/data/host_watchdog:ro",
    "./data/cti:/app/data/cti:ro",
    "./data/cache:/app/data/cache:ro",
    "./config:/app/config:ro",
    "./prompts:/app/prompts:ro",
    "./.env:/app/.env:ro",
]


def _load_compose() -> dict[str, Any]:
    raw = yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    return raw


def test_readonly_mounts_are_read_only_and_allowlisted() -> None:
    """HO-10: readonly の bind mount は許可済みの 7 行のみで、すべて :ro であること。"""
    compose = _load_compose()
    volumes = compose["services"]["readonly"]["volumes"]
    assert volumes == EXPECTED_READONLY_VOLUMES
    assert all(isinstance(v, str) and v.endswith(":ro") for v in volumes)
