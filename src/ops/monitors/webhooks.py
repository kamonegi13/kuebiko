"""Discord webhook 欠落および .env 消失の M3 監視 (JB-18 変更 3/3b)。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from src.ops.findings import Finding
from src.storage.run_history import RunHistoryRepository

DEFAULT_CONTAINER_ENV_PATH = Path("/app/.env")


def _env_file_missing(env_path: Path | None) -> bool:
    if env_path is not None:
        return not env_path.is_file()
    # コンテナ外 (ホストテスト等) で /app が無い場合は誤検知しない
    if not DEFAULT_CONTAINER_ENV_PATH.parent.is_dir():
        return False
    return not DEFAULT_CONTAINER_ENV_PATH.is_file()


def check_webhooks(
    repo: RunHistoryRepository,
    now: datetime,
    *,
    env_path: Path | None = None,
) -> list[Finding]:
    """push=True の有効チャンネルに webhook が欠けていれば host.webhook_missing を返す。"""
    _ = repo, now
    from src.config_loader import load_app_config
    from src.tools.channel_registry import load_channels, resolve_webhooks

    cfg = load_app_config()
    resolved = resolve_webhooks(cfg.discord_webhooks)
    missing = sorted(
        ch.id for ch in load_channels() if ch.enabled and ch.push and not resolved.get(ch.id)
    )
    env_missing = _env_file_missing(env_path)
    if not missing and not env_missing:
        return []
    detail: dict[str, str | int | float] = {"channels": ",".join(missing)}
    if env_missing:
        detail["env_file"] = "missing"
    title = (
        f"Discord webhook 欠落: {', '.join(missing)}"
        if missing
        else "/app/.env が読めません (コンテナ再作成が必要)"
    )
    if env_missing and missing:
        title += " (/app/.env 不在)"
    return [
        Finding(
            key="host.webhook_missing",
            severity="critical",
            title=title[:200],
            detail=detail,
        )
    ]
