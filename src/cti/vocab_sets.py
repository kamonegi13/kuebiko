"""注視国と重要インフラ (CI) 分野の正規語彙集合 (M9(d) / AN-16 / AN-07)。

敵性注視国 (4 か国) と CI 被害分野 (8 分野) の唯一の SSoT。
``ADVERSARY_NATION_ORDER`` は ML 特徴量 (``detect_features.py``) の列順を兼ねるため順を変えない。
"""

from __future__ import annotations

#: ML 特徴量の列順 (変えない)。
ADVERSARY_NATION_ORDER: tuple[str, ...] = ("cn", "ru", "kp", "ir")
#: 敵性注視国 (ISO 3166-1 alpha-2 小文字)。
ADVERSARY_NATIONS: frozenset[str] = frozenset(ADVERSARY_NATION_ORDER)
#: 敵性注視国 (ISO 3166-1 alpha-2 大文字)。
WATCHED_NATIONS: frozenset[str] = frozenset(n.upper() for n in ADVERSARY_NATION_ORDER)

#: 重要インフラ (CI) とみなす victim_sector canonical 集合 (AN-07: critical_infra を含む 8 分野)。
CI_VICTIM_SECTORS: tuple[str, ...] = (
    "critical_infra",
    "defense",
    "energy",
    "financial",
    "government",
    "healthcare",
    "national_security",
    "telecom",
)

__all__ = [
    "ADVERSARY_NATIONS",
    "ADVERSARY_NATION_ORDER",
    "CI_VICTIM_SECTORS",
    "WATCHED_NATIONS",
]
