"""テスト全体の共通設定。"""

from __future__ import annotations

import ipaddress
import shutil
import socket
import tempfile
from pathlib import Path
from typing import Any

import pytest

from src.config_loader import AppConfig
from src.storage import db_backend
from src.storage.asset_export import export_eval_assets
from src.storage.run_history import RunHistoryRepository

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_BLOCKED_LOOPBACK_PORTS = frozenset({11434, 5432, 5433, 8001, 8002, 8010})
_SESSION_TMP_DIR: Path | None = None


def pytest_configure(config: pytest.Config) -> None:
    """収集時の import 副作用が git 管理外の data/ に依存しないよう一時ディレクトリへ隔離する。"""
    global _SESSION_TMP_DIR
    _ = config
    tmp_dir = Path(tempfile.mkdtemp(prefix="kuebiko_pytest_"))
    _SESSION_TMP_DIR = tmp_dir
    db_backend._DEFAULT_SQLITE_PATH = tmp_dir / "data" / "run_history.db"


def pytest_unconfigure(config: pytest.Config) -> None:
    global _SESSION_TMP_DIR
    _ = config
    if _SESSION_TMP_DIR is not None:
        shutil.rmtree(_SESSION_TMP_DIR, ignore_errors=True)
        _SESSION_TMP_DIR = None


@pytest.fixture(autouse=True)
def _block_network(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """単体テストからの外部通信および本番ローカルポートへの接続を遮断する。"""
    if request.node.get_closest_marker("pg") is not None:
        return

    orig_getaddrinfo = socket.getaddrinfo
    orig_connect = socket.socket.connect
    orig_connect_ex = socket.socket.connect_ex

    def _safe_getaddrinfo(
        host: Any,
        port: Any,
        family: int = 0,
        type: int = 0,  # noqa: A002
        proto: int = 0,
        flags: int = 0,
    ) -> list[Any]:
        if isinstance(host, bytes):
            host_str = host.decode("ascii", errors="ignore")
        else:
            host_str = str(host) if host is not None else ""
        if host_str in _LOOPBACK_HOSTS:
            return orig_getaddrinfo(host, port, family, type, proto, flags)
        if isinstance(port, int) or (isinstance(port, str) and port.isdigit()):
            port_num = int(port)
        else:
            port_num = 0
        try:
            ip = ipaddress.ip_address(host_str)
        except ValueError:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port_num))]
        fam = socket.AF_INET6 if ip.version == 6 else socket.AF_INET
        sockaddr: tuple[Any, ...] = (
            (str(ip), port_num, 0, 0) if ip.version == 6 else (str(ip), port_num)
        )
        return [(fam, socket.SOCK_STREAM, 6, "", sockaddr)]

    def _check_addr(sock: socket.socket, address: Any) -> None:
        if sock.family not in (socket.AF_INET, socket.AF_INET6):
            return
        if not isinstance(address, tuple) or len(address) < 2:
            return
        host, port = address[0], address[1]
        if host not in _LOOPBACK_HOSTS or port in _BLOCKED_LOOPBACK_PORTS:
            raise ConnectionRefusedError("network blocked in unit tests")

    def _safe_connect(self: socket.socket, address: Any) -> None:
        _check_addr(self, address)
        orig_connect(self, address)

    def _safe_connect_ex(self: socket.socket, address: Any) -> int:
        _check_addr(self, address)
        return orig_connect_ex(self, address)

    monkeypatch.setattr(socket, "getaddrinfo", _safe_getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", _safe_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", _safe_connect_ex)


@pytest.fixture(autouse=True)
def _isolate_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    """テストがホストの .env や DATABASE_URL を読まないように隔離する。"""
    monkeypatch.setitem(AppConfig.model_config, "env_file", None)
    monkeypatch.delenv("DATABASE_URL", raising=False)


@pytest.fixture(autouse=True)
def _isolate_data_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """テストが既定の data/ 配下へ書き込まないように隔離する。"""
    db_file = tmp_path / "data" / "run_history.db"
    monkeypatch.setattr(db_backend, "_DEFAULT_SQLITE_PATH", db_file)
    monkeypatch.setattr(RunHistoryRepository.__init__, "__defaults__", (db_file,))
    monkeypatch.setattr("src.ui.services.jp_ci_board.DEFAULT_DB_PATH", db_file)
    monkeypatch.setattr("src.ui.services.situation.DEFAULT_DB_PATH", db_file)
    monkeypatch.setattr("src.storage.records.DEFAULT_DB_PATH", db_file)
    monkeypatch.setattr("src.storage.seed_guard._TEST_DATA_DIR", tmp_path / "data")
    if export_eval_assets.__kwdefaults__ is not None:
        monkeypatch.setitem(export_eval_assets.__kwdefaults__, "backup_dir", tmp_path / "backups")


@pytest.fixture(autouse=True)
def _disable_local_llm_usage_recording(monkeypatch: pytest.MonkeyPatch) -> None:
    """ローカル LLM の使用量記録 (P0-16) をテストでは止める。

    止めないと、テストの LLM 呼び出し (モック越しを含む) が本番と同じ ``llm_usage`` の
    統計に混ざる。記録そのものを試すテストは自分で ``setenv("LLM_USAGE_LOCAL", "1")`` する。
    """
    monkeypatch.setenv("LLM_USAGE_LOCAL", "0")
    # 生成物の入力 (P0-18) も同様。記録を試すテストは自分で delenv / setenv する
    monkeypatch.setenv("GENERATION_INPUT_RECORD", "0")
    # 影の記録の永続化 (SHADOW_EVENT_SINK) もテストでは止める。試すテストは自分で setenv する
    monkeypatch.setenv("SHADOW_EVENT_SINK", "0")
    # プロンプト予算ログ (WF-1-01c) もテストでは止める。試すテストは自分で setenv する
    monkeypatch.setenv("PROMPT_BUDGET_LOG", "0")


@pytest.fixture(autouse=True)
def _isolate_local_overlay(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """運用者ローカルの上書き層 (config/local/) をテストから切り離す。

    開発機の実ファイル (gitignore) の有無でテストの結果が変わらないよう、存在しない
    一時ディレクトリへ向ける。ローカル層を試すテストはこの env の先にファイルを書く。
    """
    monkeypatch.setenv(
        "KUEBIKO_LOCAL_CONFIG_DIR", str(tmp_path_factory.mktemp("local_overlay") / "local")
    )


@pytest.fixture(autouse=True)
def _isolate_host_block_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """サイトの遮断の状態を、開発機の data/ や他のテストと共有しない。"""
    monkeypatch.setattr(
        "src.tools.host_block.DEFAULT_STATE_PATH",
        tmp_path_factory.mktemp("host_block") / "state.json",
    )
    monkeypatch.setattr(
        "src.tools.host_wait.DEFAULT_STATE_PATH",
        tmp_path_factory.mktemp("host_wait") / "state.json",
    )


@pytest.fixture(autouse=True)
def _reset_module_caches() -> Any:
    """xdist ワーカー間でモジュールキャッシュ (model_tiers 等) の漏れを防ぐ。"""
    from src.tools.model_tiers import invalidate_model_tiers_cache

    invalidate_model_tiers_cache()
    yield
    invalidate_model_tiers_cache()
