"""単体テストのネットワーク遮断 fixture が効くことを固定する。"""

from __future__ import annotations

import socket

import pytest


def test_external_connect_is_refused() -> None:
    """外部アドレスへの connect が ConnectionRefusedError で遮断される。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with pytest.raises(ConnectionRefusedError, match="network blocked"):
            sock.connect(("93.184.216.34", 443))
    finally:
        sock.close()


@pytest.mark.parametrize("port", [11434, 5432, 5433, 8001, 8002, 8010])
def test_prod_loopback_ports_are_refused(port: int) -> None:
    """本番のローカルポート (Ollama / PG / UI / bridge) への接続も遮断される。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with pytest.raises(ConnectionRefusedError):
            sock.connect(("127.0.0.1", port))
    finally:
        sock.close()
