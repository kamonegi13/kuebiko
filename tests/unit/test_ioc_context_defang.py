"""IOC 検証の文脈抽出の defang 対応 (IOC_CONTEXT_DEFANG)。教師の find_ctx と同じ結果。"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from src.cti.ioc_llm_verifier import _find_context, compose_from_blocks

BODY = "The loader beacons to evil[.]com over TLS. Contact admin[@]corp.example now."


def test_default_does_not_find_defanged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("IOC_CONTEXT_DEFANG", raising=False)

    assert _find_context(BODY, "evil.com", 10) == "eacons to evil[.]com over TLS."


def test_flag_zero_keeps_legacy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IOC_CONTEXT_DEFANG", "0")

    assert _find_context(BODY, "evil.com", 10) == ""


def test_flag_finds_bracket_dot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IOC_CONTEXT_DEFANG", "1")

    assert _find_context(BODY, "evil.com", 10) == "eacons to evil[.]com over TLS."


@pytest.mark.parametrize(
    ("body", "needle", "expected"),
    [
        ("x (a(.)b) y", "a.b", "x (a(.)b) y"),
        ("x a[dot]b y", "a.b", "x a[dot]b y"),
        ("x a{.}b y", "a.b", "x a{.}b y"),
        ("see admin[@]corp.example.", "admin@corp.example", "see admin[@]corp.example."),
        ("see admin[at]corp.example.", "admin@corp.example", "see admin[at]corp.example."),
        ("ip 10[.]1[.]2[.]3 z", "10.1.2.3", "ip 10[.]1[.]2[.]3 z"),
        ("a[:]b", "a:b", "a[:]b"),
        ("a[://]b", "a:b", "a[://]b"),
        ("EVIL[.]COM", "evil.com", "EVIL[.]COM"),
    ],
)
def test_flag_matches_teacher_patterns(
    monkeypatch: pytest.MonkeyPatch, body: str, needle: str, expected: str
) -> None:
    monkeypatch.setenv("IOC_CONTEXT_DEFANG", "1")

    assert _find_context(body, needle, 80) == expected


def test_flag_prefers_exact_and_strips_newlines(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IOC_CONTEXT_DEFANG", "1")

    assert _find_context("a\nevil.com\nb evil[.]com", "evil.com", 2) == "a evil.com b"


def test_flag_returns_empty_when_absent_or_blank(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IOC_CONTEXT_DEFANG", "1")

    assert _find_context(BODY, "other.org", 10) == ""
    assert _find_context("", "evil.com", 10) == ""
    assert _find_context(BODY, "", 10) == ""


def _blocks(path: Path) -> dict[str, str]:
    data = yaml.safe_load(path.read_text("utf-8"))
    return {s["field_id"]: s["body"] for s in data["sections"]}


def test_rubric_v2_adds_cve_list_line_only() -> None:
    root = Path(__file__).resolve().parents[2] / "config" / "prompts"
    v1 = _blocks(root / "ioc_llm_verifier_rubric.yaml")
    v2 = _blocks(root / "ioc_llm_verifier_rubric_v2.yaml")
    anchor = "  - RFC documentation IP (192.0.2.x / 198.51.100.x / 203.0.113.x)\n"
    line = (
        "  - CVE ID の羅列 (ID と製品名・CVSS・影響版だけを並べた一覧の中の CVE)。"
        "その CVE 個別の説明・悪用・KEV 追加が文脈にあれば keep\n"
    )
    targets = [{"type": "cve", "value": "CVE-2026-1", "context": "c"}]

    p1 = compose_from_blocks(v1, targets)
    p2 = compose_from_blocks(v2, targets)

    assert v1["intro"] == v2["intro"] and v1["rules"] == v2["rules"]
    assert p1.count(anchor) == 1
    assert p2 == p1.replace(anchor, anchor + line, 1)
