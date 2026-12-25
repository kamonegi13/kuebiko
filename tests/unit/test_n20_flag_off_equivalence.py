"""n20 T5 の純粋な等価性テスト (旗 4 本は常時 ON に焼き込み済み)。"""

from __future__ import annotations


def test_dedup_items_matches_legacy_implementation() -> None:
    from collections.abc import Sequence

    from src.eventnews.list_dedup import _is_near_dup, _key, dedup_items
    from src.eventnews.models import FactItem

    def legacy[T: (str, FactItem)](items: Sequence[T]) -> list[T]:
        kept_keys: list[str] = []
        kept: list[T] = []
        for item in items:
            key = _key(item)
            if key in kept_keys or _is_near_dup(key, kept_keys):
                continue
            kept_keys.append(key)
            kept.append(item)
        return kept

    long_a = "The vendor confirmed that the intrusion affected the VPN appliance in the field."
    long_b = "The vendor confirmed that the intrusion affected the VPN appliances in the field."
    strs = ["a  b", "a b", "c", long_a, long_b, "被害は 80 組織", "被害は 80 組織超"]
    assert dedup_items(strs) == legacy(strs)
    facts = [FactItem(text=t, source_index=1) for t in strs]
    assert dedup_items(facts) == legacy(facts)
