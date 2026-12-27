"""IN-12: ハイフン後ろにドットを含む版番号 (例: 7.8-90.1 型) を 1 版として読む。"""

from __future__ import annotations

from src.tools.identifier_match import extract_identifiers


def test_hyphenated_version_is_not_split() -> None:
    got = {
        i.raw
        for i in extract_identifiers("Upgrade to version 7.8-90.1 or 14.1-51.80.", version_v2=True)
        if i.kind == "version"
    }
    assert got == {"7.8-90.1", "14.1-51.80"}
