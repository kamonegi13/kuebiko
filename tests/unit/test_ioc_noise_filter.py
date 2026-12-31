"""Phase 1: IOC 誤抽出ノイズフィルタ (ファイル名誤認・大手共有基盤除外) 単体テスト。"""

from __future__ import annotations

import pytest

from src.cti.ioc_noise_filter import (
    is_benign_shared_infra,
    is_filename_misparsed_as_domain,
    is_noisy_ioc_host,
)
from src.cti.ioc_source_filter import is_source_reference


@pytest.mark.parametrize("sample", ["tpcp.tar.gz", "payload.zip", "dropper.exe", "run.ps1"])
def test_filename_extensions_detected(sample: str) -> None:
    assert is_filename_misparsed_as_domain(sample) is True
    assert is_noisy_ioc_host(sample, kind="ioc_domain") is True
    assert is_source_reference(sample, hosts=frozenset()) is True


@pytest.mark.parametrize("domain", ["office.com", "workers.dev", "sub.workers.dev", "github.com"])
def test_benign_shared_infra_filtered_for_bare_domain(domain: str) -> None:
    assert is_benign_shared_infra(domain) is True
    assert is_noisy_ioc_host(domain, kind="ioc_domain") is True


def test_real_attacker_c2_domain_is_preserved() -> None:
    assert is_noisy_ioc_host("c2-evil-payload.xyz", kind="ioc_domain") is False
    assert is_source_reference("c2-evil-payload.xyz", hosts=frozenset()) is False
    # 具体パス付きの共有基盤 URL (攻撃者ホストの個別サブドメイン URL) は ioc_url で残せる
    assert is_noisy_ioc_host("https://evil-stage.workers.dev/drop", kind="ioc_url") is False
