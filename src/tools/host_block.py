"""サイトが明示的にアクセスを拒否している間、触る回数を絞る (2026-12-25)。

記事ページが「Sorry, you have been blocked」を返すサイトに、記事ごとに UA を替えて何度も
当たっていた。JS チャレンジや UA 起因の 403 と違い、これは拒否の意思表示なので突破を試みない。

``OPEN_AFTER_BLOCKS`` 回続けて拒否された host は遮断中とみなし、``PROBE_INTERVAL`` ごとに
1 記事だけ (素の取得、だめならブラウザ取得) で解除を確かめる。取れれば通常に戻る。
遮断中の記事は RSS の概要で要約し (``briefing._resolve_body``)、解除後に再取得 backlog が
全文化する。

収集 (subprocess) と再取得 (常駐側) で状態を共有するためファイルに置く。書き込みは atomic rename。
同時に書いて片方が消えても、確認の取得が 1 回増えるだけなのでロックは取らない。
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import AwareDatetime, BaseModel, ConfigDict, TypeAdapter, ValidationError

from src.logging_config import get_logger

_log = get_logger(__name__)

# サイト全体に拒否されている (遮断中)。再取得の試行回数を使わず解除を待つ
HOST_BLOCKED_REASON = "host_blocked"
# この記事だけが拒否された、または遮断中とみなす前。再取得は通常の上限で止まる
ACCESS_DENIED_REASON = "access_denied"
DENIED_REASONS = frozenset({HOST_BLOCKED_REASON, ACCESS_DENIED_REASON})
OPEN_AFTER_BLOCKS = 3
PROBE_INTERVAL = timedelta(hours=3)
DEFAULT_STATE_PATH = Path("data/host_block_state.json")

_ACCESS_DENIED_RE = re.compile(r"sorry, you have been blocked", re.IGNORECASE)

Admission = Literal["normal", "probe", "skip"]


class _HostState(BaseModel):
    model_config = ConfigDict(frozen=True)

    blocks: int
    # 遮断中のときだけ入る。次に確かめてよい時刻
    next_probe_at: AwareDatetime | None = None


_STATES = TypeAdapter(dict[str, _HostState])


def is_access_denied_page(html: str) -> bool:
    """サイトが明示的に拒否した画面か (待てば通る確認画面は含めない)。"""
    return bool(_ACCESS_DENIED_RE.search(html))


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def write_state_file(path: Path, payload: str) -> None:
    """状態ファイルを差し替える。書けなくても収集は止めない。"""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(payload, encoding="utf-8")
        tmp.replace(path)
    except OSError as e:
        _log.warning("host_state_unwritable", path=path.name, error=type(e).__name__)


class HostBlockTracker:
    """host ごとの遮断の状態。"""

    def __init__(
        self,
        path: Path | None = None,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._path = path or DEFAULT_STATE_PATH
        self._clock = clock

    def admit(self, url: str, *, can_probe: bool = True) -> Admission:
        """この URL を取りに行ってよいか。``probe`` を返した時点で次の確認時刻を進める。"""
        states = self._load()
        state = states.get(host_of(url))
        if state is None or state.next_probe_at is None:
            return "normal"
        now = self._clock()
        if now < state.next_probe_at or not can_probe:
            return "skip"
        claimed = state.model_copy(update={"next_probe_at": now + PROBE_INTERVAL})
        self._save({**states, host_of(url): claimed})
        _log.info("host_block_probe", host=host_of(url))
        return "probe"

    def record_block(self, url: str) -> bool:
        """拒否を 1 回数え、遮断中になった (または遮断中の) ときに True を返す。"""
        host = host_of(url)
        states = self._load()
        previous = states.get(host)
        blocks = (previous.blocks if previous else 0) + 1
        is_open = blocks >= OPEN_AFTER_BLOCKS
        if blocks == OPEN_AFTER_BLOCKS:
            _log.warning("host_block_opened", host=host, blocks=blocks)
        next_probe_at = self._clock() + PROBE_INTERVAL if is_open else None
        self._save({**states, host: _HostState(blocks=blocks, next_probe_at=next_probe_at)})
        return is_open

    def record_success(self, url: str) -> None:
        host = host_of(url)
        states = self._load()
        previous = states.get(host)
        if previous is None:
            return
        if previous.next_probe_at is not None:
            _log.warning("host_block_cleared", host=host, blocks=previous.blocks)
        self._save({h: s for h, s in states.items() if h != host})

    def _load(self) -> dict[str, _HostState]:
        try:
            return _STATES.validate_json(self._path.read_bytes())
        except FileNotFoundError:
            return {}
        except (OSError, ValidationError) as e:
            # 読めないときは通常の取得に倒す (収集を止めない)
            _log.warning("host_block_state_unreadable", error=type(e).__name__)
            return {}

    def _save(self, states: dict[str, _HostState]) -> None:
        payload = {h: s.model_dump(mode="json") for h, s in states.items()}
        write_state_file(self._path, json.dumps(payload, indent=1))
