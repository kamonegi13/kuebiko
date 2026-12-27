"""サイト側の障害が続く間は待ち、記事の再取得回数を使わない (2026-12-26)。

再取得は 1 記事 3 回で打ち切る。サイト全体が取れない間 (GBHackers の 520 が 2 か月、SCMP の
確認画面が 3 週間) も記事ごとに回数を数えていたため、直っても記事は戻らなかった
(直近 90 日で上限に達した約 1,000 件の 8 割)。

別々の記事が ``OPEN_AFTER_FAILURES`` 回続けて失敗したら待機に入り、間隔を倍にしながら
1 記事だけ取りに行って回復を確かめる。1 件でも取れれば数え直すので、一部だけ取れるサイトは
待機に入りにくい。回復したサイトは再取得ジョブが最近の記事の回数を戻す
(``body_refetch_backlog.release_recovered_sites``)。

明示の拒否 (「Sorry, you have been blocked」) は ``host_block`` が扱う。

旗 ``HOST_WAIT``: ``0`` = 何もしない / ``shadow`` = 取得は変えず、待っていたらどうなったかを
イベント ``host_wait`` に残す / ``1`` = 適用。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, ValidationError

from src.logging_config import get_logger
from src.tools import env
from src.tools.host_block import Admission, host_of, write_state_file

_log = get_logger(__name__)

HOST_WAIT_REASON = "host_wait"
OPEN_AFTER_FAILURES = 5
PROBE_INTERVAL = timedelta(hours=3)
MAX_INTERVAL = timedelta(hours=24)
DEFAULT_STATE_PATH = Path("data/host_wait_state.json")

_HTTP_ERROR_PREFIX = "http_error_"
# ブラウザで取り直せることがある失敗。ブラウザを試していなければサイトの障害とは言えない
_BROWSER_RECOVERABLE = frozenset(
    {"js_challenge", *(f"{_HTTP_ERROR_PREFIX}{s}" for s in (202, 403, 406, 429, 503))}
)

Mode = Literal["0", "shadow", "1"]


def wait_mode() -> Mode:
    value = env.flag("HOST_WAIT", "shadow").strip()
    if value == "1":
        return "1"
    return "shadow" if value == "shadow" else "0"


def is_site_failure(reason: str | None, *, browser_tried: bool) -> bool:
    """サイト側の障害とみなす失敗か。

    timeout・接続エラーは、こちらの回線が切れたときに全サイトで起きるので含めない。
    """
    if reason is None:
        return False
    if reason in _BROWSER_RECOVERABLE:
        return browser_tried
    status = reason.removeprefix(_HTTP_ERROR_PREFIX)
    return status != reason and status.isdigit() and int(status) >= 500


class _HostState(BaseModel):
    model_config = ConfigDict(frozen=True)

    failures: int
    last_failed_url: str = ""
    # 待機中のときだけ入る。次に確かめてよい時刻と、そのときの間隔
    next_probe_at: AwareDatetime | None = None
    interval_seconds: float = 0.0


class _State(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    hosts: dict[str, _HostState] = {}
    recovered: tuple[str, ...] = ()


class HostWaitTracker:
    """host ごとの連続失敗と待機。収集 (subprocess) と再取得 (常駐側) がファイルで共有する。"""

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
        state = self._load()
        host = host_of(url)
        current = state.hosts.get(host)
        if current is None or current.next_probe_at is None:
            return "normal"
        now = self._clock()
        if now < current.next_probe_at or not can_probe:
            return "skip"
        next_probe_at = now + timedelta(seconds=current.interval_seconds)
        self._put(state, host, current.model_copy(update={"next_probe_at": next_probe_at}))
        return "probe"

    def record_failure(self, url: str, *, probing: bool = False) -> bool:
        """失敗を数え、待機中 (いま入った場合を含む) なら True を返す。

        確認間隔を延ばすのは確認の取得 (``probing``) が失敗したときだけ。待機に入る前から
        並列に取得中だった記事の失敗では延ばさない。
        """
        state = self._load()
        host = host_of(url)
        current = state.hosts.get(host) or _HostState(failures=0)
        if current.next_probe_at is not None:
            if not probing:
                return True
            interval = min(timedelta(seconds=current.interval_seconds) * 2, MAX_INTERVAL)
            self._put(state, host, self._waiting(current.failures + 1, url, interval))
            return True
        if current.last_failed_url == url:
            return False
        failures = current.failures + 1
        if failures >= OPEN_AFTER_FAILURES:
            self._put(state, host, self._waiting(failures, url, PROBE_INTERVAL))
            return True
        self._put(state, host, _HostState(failures=failures, last_failed_url=url))
        return False

    def record_success(self, url: str) -> bool:
        """数え直す。待機が解けたら True を返し、回復したサイトとして残す。"""
        state = self._load()
        host = host_of(url)
        current = state.hosts.get(host)
        if current is None:
            return False
        was_waiting = current.next_probe_at is not None
        recovered = {*state.recovered, host} if was_waiting else set(state.recovered)
        hosts = {h: s for h, s in state.hosts.items() if h != host}
        self._save(hosts, tuple(sorted(recovered)))
        return was_waiting

    def recovered_hosts(self) -> tuple[str, ...]:
        """待機が解け、記事の回数をまだ戻していないサイト。"""
        return self._load().recovered

    def clear_recovered(self, hosts: tuple[str, ...]) -> None:
        state = self._load()
        self._save(state.hosts, tuple(h for h in state.recovered if h not in hosts))

    def _waiting(self, failures: int, url: str, interval: timedelta) -> _HostState:
        return _HostState(
            failures=failures,
            last_failed_url=url,
            next_probe_at=self._clock() + interval,
            interval_seconds=interval.total_seconds(),
        )

    def _put(self, state: _State, host: str, value: _HostState) -> None:
        self._save({**state.hosts, host: value}, state.recovered)

    def _load(self) -> _State:
        try:
            return _State.model_validate_json(self._path.read_bytes())
        except FileNotFoundError:
            return _State()
        except (OSError, ValidationError) as e:
            # 読めないときは通常の取得に倒す (収集を止めない)
            _log.warning("host_wait_state_unreadable", error=type(e).__name__)
            return _State()

    def _save(self, hosts: Mapping[str, _HostState], recovered: tuple[str, ...]) -> None:
        state = _State(hosts=dict(hosts), recovered=recovered)
        write_state_file(self._path, state.model_dump_json(indent=1))
