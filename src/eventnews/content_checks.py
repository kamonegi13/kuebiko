"""事象ニュース生成の決定論内容関門ラッパ (CT-03 / M13)。

``runner._generate_version`` の肥大化を抑えるため、書き直し前後の検査と記録をここへまとめる。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from src.content_gates.event_supersede import (
    SPEC_CAVEAT_ASOF,
    SPEC_COUNT_SUPERSEDE,
    DatedText,
    apply_caveat_asof,
    apply_count_supersede_drop,
    caveat_asof_hits,
    count_supersede_hits,
    supersede_rewrite_hints,
)
from src.content_gates.record import record_failure, record_hits
from src.content_gates.spec import check_mode
from src.eventnews.models import GateResult


def before_rewrite(
    gate: GateResult,
    dated: Sequence[DatedText],
    item_id: str,
) -> list[str]:
    """書き直し前に古い人数を検査・記録し、旗 1 のときだけ書き直し指示行を返す。"""
    mode = check_mode(SPEC_COUNT_SUPERSEDE)
    if mode == "0":
        return []
    try:
        hits, hints = supersede_rewrite_hints(gate.draft, dated)
        record_hits(SPEC_COUNT_SUPERSEDE, item_id, hits, applied=mode == "1")
        return hints if mode == "1" else []
    except Exception as exc:  # noqa: BLE001 — 検査器の例外で生成を止めない (M13)
        record_failure(SPEC_COUNT_SUPERSEDE, exc)
        return []


def after_rewrite(
    gate: GateResult,
    dated: Sequence[DatedText],
    item_id: str,
) -> GateResult:
    """書き直し後に残った古い人数を落とす (旗 1 のみ適用、見出しは維持して applied=False)。"""
    mode = check_mode(SPEC_COUNT_SUPERSEDE)
    if mode == "0":
        return gate
    try:
        hits = count_supersede_hits(gate.draft, dated)
        if not hits:
            return gate
        if mode != "1":
            record_hits(SPEC_COUNT_SUPERSEDE, item_id, hits, applied=False)
            return gate
        updated, applied_hits, unapplied_hits = apply_count_supersede_drop(gate.draft, hits)
        record_hits(SPEC_COUNT_SUPERSEDE, item_id, applied_hits, applied=True)
        record_hits(SPEC_COUNT_SUPERSEDE, item_id, unapplied_hits, applied=False)
        return replace(gate, draft=updated)
    except Exception as exc:  # noqa: BLE001 — 検査器の例外で生成を止めない (M13)
        record_failure(SPEC_COUNT_SUPERSEDE, exc)
        return gate


def apply_caveat_asof_gate(
    gate: GateResult,
    dated: Sequence[DatedText],
    item_id: str,
) -> GateResult:
    """古い出典の未確定但し書きを検査・記録し、旗 1 のときだけ日時前置きを付ける。"""
    mode = check_mode(SPEC_CAVEAT_ASOF)
    if mode == "0":
        return gate
    try:
        hits = caveat_asof_hits(gate.draft, dated)
        record_hits(SPEC_CAVEAT_ASOF, item_id, hits, applied=mode == "1")
        if mode == "1" and hits:
            return replace(gate, draft=apply_caveat_asof(gate.draft, hits))
        return gate
    except Exception as exc:  # noqa: BLE001 — 検査器の例外で生成を止めない (M13)
        record_failure(SPEC_CAVEAT_ASOF, exc)
        return gate
