"""Claude Code bridge へ OAuth トークンをディレクトリ mount 経由で渡す (HO-05)。

単一ファイルの bind mount (`./.env:/app/.env:ro`) はホスト側での atomic rename による
inode 交代でコンテナ側から参照できなくなる。ディレクトリ mount (`./data/claude-bridge:/data`)
内の 0600 ファイルへ `os.replace` で書くことで、再作成なしで即時反映させる。
"""

from __future__ import annotations

import contextlib
import os
import tempfile
from pathlib import Path

DEFAULT_TOKEN_PATH = Path("data/claude-bridge/oauth_token")


def sync_token_file(token: str, path: Path = DEFAULT_TOKEN_PATH) -> None:
    """トークンを 0600 の一時ファイルへ書いて原子的に ``path`` へ置き換える。

    空文字のときは空ファイルを書き、トークン削除を bridge 側へ伝える。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    content = token.strip()
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        os.chmod(tmp_path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink()
        raise


__all__ = ["DEFAULT_TOKEN_PATH", "sync_token_file"]
