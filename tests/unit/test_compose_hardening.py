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
]


def _load_compose() -> dict[str, Any]:
    raw = yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    return raw


def test_readonly_mounts_are_read_only_and_allowlisted() -> None:
    """HO-10 + Step B2b: readonly は許可 6 行のみで .env を含まず、すべて :ro であること。"""
    compose = _load_compose()
    volumes = compose["services"]["readonly"]["volumes"]
    assert volumes == EXPECTED_READONLY_VOLUMES
    assert all(isinstance(v, str) and v.endswith(":ro") for v in volumes)
    assert not any(".env" in v for v in volumes)

    # Step B2b: readonly / write-relay / tunnel / claude-bridge に cap_drop ALL + no-new-privileges
    for svc in ("readonly", "write-relay", "tunnel", "claude-bridge"):
        cfg = compose["services"][svc]
        assert "ALL" in cfg.get("cap_drop", []), f"{svc} missing cap_drop: ALL"
        assert "no-new-privileges:true" in cfg.get("security_opt", []), (
            f"{svc} missing no-new-privileges:true"
        )


def test_tunnel_shares_no_network_with_full_app_or_db() -> None:
    """HO-11 + Step B2a (C4): tunnel は edge のみ、readonly と kuebiko は共有網ゼロ。"""
    compose = _load_compose()
    services = compose["services"]
    networks = compose.get("networks")
    assert isinstance(networks, dict)
    for net in ("edge", "core", "db_ro", "relay_in", "relay_out"):
        assert net in networks

    tunnel_nets = set(services["tunnel"]["networks"])
    readonly_nets = set(services["readonly"]["networks"])
    kuebiko_nets = set(services["kuebiko"]["networks"])
    postgres_nets = set(services["postgres"]["networks"])
    relay_nets = set(services["write-relay"]["networks"])

    assert tunnel_nets == {"edge"}
    assert readonly_nets == {"edge", "db_ro", "relay_in"}
    assert kuebiko_nets == {"core", "relay_out"}
    assert postgres_nets == {"core", "db_ro"}
    assert relay_nets == {"relay_in", "relay_out"}

    # HO-11: tunnel は full/db/backup/bridge/relay のいずれとも網を共有しない
    for svc in ("kuebiko", "postgres", "backup", "claude-bridge", "write-relay"):
        assert tunnel_nets.isdisjoint(set(services[svc]["networks"]))

    # Step B2a (C4): readonly と kuebiko/backup/claude-bridge は共有網ゼロ
    assert readonly_nets.isdisjoint(kuebiko_nets)
    assert readonly_nets.isdisjoint(set(services["backup"]["networks"]))
    assert readonly_nets.isdisjoint(set(services["claude-bridge"]["networks"]))

    # write-relay は最小権限 (read_only / cap_drop ALL / no-new-privileges / volume なし)
    relay = services["write-relay"]
    assert relay.get("read_only") is True
    assert "ALL" in relay.get("cap_drop", [])
    assert "no-new-privileges:true" in relay.get("security_opt", [])
    assert "volumes" not in relay
    assert "DATABASE_URL" not in relay.get("environment", {})


def test_tunnel_runs_as_non_root() -> None:
    """HO-11: tunnel コンテナは非 root (uid 1001) で動き、cloudflared 2026.12.2 以上を使う。"""
    dockerfile = (REPO_ROOT / "cloudflared" / "Dockerfile").read_text(encoding="utf-8")
    user_lines = [
        line.strip() for line in dockerfile.splitlines() if line.strip().upper().startswith("USER ")
    ]
    assert user_lines, "cloudflared/Dockerfile に USER 命令が無い"
    last_user = user_lines[-1].split()[1]
    assert last_user not in ("root", "0")
    assert "CLOUDFLARED_VERSION=2026.12.2" in dockerfile


def test_db_password_has_no_default() -> None:
    """HO-19: compose の DB パスワードは既定値を持たず :? 必須指定であること。"""
    compose = _load_compose()
    services = compose["services"]
    expected = "${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD in .env}"

    assert services["postgres"]["environment"]["POSTGRES_PASSWORD"] == expected
    assert services["backup"]["environment"]["PGPASSWORD"] == expected
    assert (
        services["kuebiko"]["environment"]["DATABASE_URL"]
        == f"postgresql://kuebiko:{expected}@postgres:5432/kuebiko"
    )
    assert (
        services["readonly"]["environment"]["DATABASE_URL"]
        == f"postgresql://${{POSTGRES_RO_USER:-kuebiko}}:${{POSTGRES_RO_PASSWORD:-{expected}}}@postgres:5432/kuebiko"
    )
    raw_text = COMPOSE_PATH.read_text(encoding="utf-8")
    assert "POSTGRES_PASSWORD:-" not in raw_text

    setup_sh = (REPO_ROOT / "scripts" / "setup.sh").read_text(encoding="utf-8")
    assert "openssl rand -hex 24" in setup_sh
    assert "POSTGRES_PASSWORD=" in setup_sh
