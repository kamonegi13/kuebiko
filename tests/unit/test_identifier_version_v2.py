# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""版の抽出器 v2 (EVENTNEWS_VERSION_EXTRACT_V2、2026-11-28 監査 P6)。

実例の型: 原文「Firmware before 4.2 (CVE-A) and 3.3 or earlier (CVE-B)」「addressed the
vulnerability in software version 4.2.」で 4.2 がカタログに無く、番号参照しか書けない
事象ニュースが CVE-A の修正版をカタログに在った 3.3 と書いた。
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from src.eventnews import identifier_gate as ig
from src.eventnews.models import MemberArticle
from src.tools.identifier_catalog import build_catalog, resolve_text
from src.tools.identifier_match import extract_identifiers

_SRC = (
    "- Vendor controller series: Firmware before 4.2 (CVE-2025-41450) and 3.3 or earlier "
    "(CVE-2023-25914, CVE-2023-25915).\n"
    "The vendor addressed the issue in software version 3.3.\n"
    "The vendor addressed the vulnerability in software version 4.2."
)


def _versions(text: str, *, v2: bool) -> set[str]:
    return {i.raw for i in extract_identifiers(text, version_v2=v2) if i.kind == "version"}


def test_v1_misses_sentence_final_and_before_versions() -> None:
    # 既定 (v1) は従来どおり — 4.2 を拾わない (回帰の固定: 既定の挙動を変えていない)
    assert "4.2" not in _versions(_SRC, v2=False)


def test_v2_reads_sentence_final_version() -> None:
    assert _versions("Fixed in software version 4.2.", v2=True) == {"4.2"}


def test_v2_reads_version_after_before() -> None:
    assert "4.2" in _versions("Firmware before 4.2 (CVE-2025-41450)", v2=True)
    assert _versions(_SRC, v2=True) >= {"4.2", "3.3"}


@pytest.mark.parametrize(
    "text",
    [
        "Versions 1.2.3.4.5 are odd.",  # 5 部の連結の内部は拾わない
        "約1.9万件が流出した。",  # 数量 (v1 と同じ除外)
        "The rate rose 4.2 percent.",  # 2 部で文脈語なし
        "see 4.2.x branch",  # 後ろが「.x」(英字) は版の途中
    ],
)
def test_v2_keeps_existing_exclusions(text: str) -> None:
    assert _versions(text, v2=True) == set()


def test_v2_three_part_sentence_final() -> None:
    assert _versions("upgrade to 10.3.0.", v2=True) == {"10.3.0"}


def test_catalog_v2_contains_fix_version_and_resolves_symmetrically() -> None:
    cat = build_catalog([_SRC], version_v2=True)
    values = {e.identifier.raw for e in cat.entries if e.identifier.kind == "version"}
    assert {"4.2", "3.3"} <= values
    token = next(e.token for e in cat.entries if e.identifier.raw == "4.2")
    out, st = resolve_text(f"CVE-2025-41450 は {{{token}}} で修正された。", cat)
    assert "4.2 で修正" in out and st.resolved == 1
    # 実値の直書きも v2 で読む (照合は対称) → カタログに在るので ok
    _, st2 = resolve_text("CVE-2025-41450 は version 4.2. で修正", cat)
    assert st2.literal_ok >= 1 and st2.literal_flagged == 0


def _member(body: str) -> MemberArticle:
    return MemberArticle(
        article_id="a1",
        title="t",
        url="https://kuebiko.example/a",
        feed_title="f",
        feed_url="https://kuebiko.example/feed",
        host="kuebiko.example",
        importance="high",
        category="vulnerability",
        status="posted",
        anchor_ts=datetime(2026, 11, 25, tzinfo=UTC),
        summary="",
        body=body,
        entities=frozenset(),
    )


def test_member_catalog_uses_v2_extractor() -> None:
    cat = ig.build_member_catalog([_member(_SRC)])
    assert cat.version_v2 is True
    assert "4.2" in ig.render_allowed_identifiers([_member(_SRC)])


def test_v2_sentence_final_ip_is_ip_not_version() -> None:
    idents = extract_identifiers("Attacks came from 192.0.2.10.", version_v2=True)
    assert {(i.kind, i.raw) for i in idents} == {("ip", "192.0.2.10")}


def test_build_suffix_is_kept() -> None:
    text = "Fixed in 7.8.9-04052, 12.1.2-90sv, 7.8.9-rc1, and 1.2.3-hotfix2."
    assert _versions(text, v2=True) == {
        "7.8.9-04052",
        "12.1.2-90sv",
        "7.8.9-rc1",
        "1.2.3-hotfix2",
    }


def test_range_is_split() -> None:
    assert _versions("Affected versions 1.2.3-4.5.6.", v2=True) == {"1.2.3", "4.5.6"}
    assert _versions("Affected versions 1.2-1.5 and version 3.1-3.4.", v2=True) == {
        "1.2",
        "1.5",
        "3.1",
        "3.4",
    }


def test_word_suffix_is_dropped() -> None:
    assert _versions("Release 2.0.1-beta and version 5.10-based.", v2=True) == {"2.0.1", "5.10"}


def test_two_part_version_has_no_suffix() -> None:
    assert _versions("Fixed in version 5.10-rc1 and version 3.1-3.4.", v2=True) == {
        "5.10",
        "3.1",
        "3.4",
    }


def test_v1_unchanged() -> None:
    assert _versions("Fixed in 7.8.9-04052 and 12.1.2-90sv.", v2=False) == {"7.8.9", "12.1.2"}
    assert _versions("IP 10.20.30.40 is unchanged.", v2=True) == set()


def test_catalog_keeps_full_build_version() -> None:
    cat = build_catalog(["The vendor fixed the flaw in build 7.8.9-04052."], version_v2=True)
    values = {e.identifier.raw for e in cat.entries if e.identifier.kind == "version"}
    assert "7.8.9-04052" in values
    assert "7.8.9" not in values
