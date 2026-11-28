"""CVSS の版 (3.0 / 3.1 / 4.0) をスコアの識別子として登録しない (2026-11-28 教師監査)。"""

from __future__ import annotations

import pytest

from src.tools.identifier_match import extract_identifiers


def _cvss(text: str) -> list[str]:
    return [i.normalized for i in extract_identifiers(text) if i.kind == "cvss"]


@pytest.mark.parametrize(
    "text",
    [
        "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",
        "CVSS v4.0 で評価された",
        "CVSS version 3.1 is used",
        "CVSSv3.1 metrics",
    ],
)
def test_version_tokens_are_not_scores(text: str) -> None:
    values = _cvss(text)
    assert "3.1" not in values and "4.0" not in values and "3.0" not in values
    assert all("/" not in v or v.startswith("cvss:") for v in values)


def test_score_after_bare_version_is_kept() -> None:
    assert _cvss("CVSS 3.1 base score 9.8") == ["9.8"]


def test_score_after_explicit_version_is_kept() -> None:
    assert _cvss("CVSS v3.1 score: 7.5") == ["7.5"]
    assert _cvss("CVSSv3.1: 7.5") == ["7.5"]


def test_vector_does_not_leak_version_as_score() -> None:
    values = _cvss("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H, CVSS score 9.8")
    assert "3.1" not in values
    assert "9.8" in values


def test_plain_score_still_extracted() -> None:
    assert _cvss("CVSS スコアは 9.8") == ["9.8"]
    assert _cvss("CVSS 10.0") == ["10.0"]
