"""src.ui.services.vuln_actor_links の単体テスト (CVE ↔ アクター相関)。"""

from __future__ import annotations

from typing import Any

from src.ui.services.vuln_actor_links import build_actor_links_for_cves, map_jpci_sectors


class _FakeCursor:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._rows


class _FakeConn:
    def __init__(
        self, subject_rows: list[tuple[Any, ...]], mention_rows: list[tuple[Any, ...]]
    ) -> None:
        self._calls = 0
        self._subject = subject_rows
        self._mention = mention_rows

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _FakeCursor:
        self._calls += 1
        if self._calls == 1:
            return _FakeCursor(self._subject)
        return _FakeCursor(self._mention)


def test_prefers_subject_over_mention_and_excludes_defenders() -> None:
    adv = {
        "armory_castle": ("Armory Castle", "cn"),
        "volt_typhoon": ("Volt Typhoon", "cn"),
    }
    con = _FakeConn(
        subject_rows=[
            ("CVE-2026-123903", "armory_castle, us_nsa", "a1"),
            ("CVE-2026-123903", "armory_castle", "a2"),
        ],
        mention_rows=[
            ("CVE-2026-123903", "armory_castle", "a3"),
            ("CVE-2026-123903", "volt_typhoon", "a4"),
            ("CVE-2026-123903", "us_nsa", "a5"),
        ],
    )

    out = build_actor_links_for_cves(
        con, {"cve-2026-123903"}, adversaries={k: (v[0], v[1]) for k, v in adv.items()}
    )
    items = out["CVE-2026-123903"]
    assert [(x["actor_id"], x["basis"], x["count"]) for x in items] == [
        ("armory_castle", "subject", 2),
        ("volt_typhoon", "mention", 1),
    ]


def test_map_jpci_sectors_dedups_and_ignores_non_ci() -> None:
    sectors = [
        ("multi_sector", 30),
        ("telecom", 4),
        ("national_security", 2),
        ("defense", 1),
        ("retail", 2),
        ("financial", 1),
    ]
    assert map_jpci_sectors(sectors) == [
        {"id": "it_telecom", "label": "情報通信"},
        {"id": "defense", "label": "防衛"},
        {"id": "finance", "label": "金融"},
    ]
