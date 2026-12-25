"""SIR ロールアップの番号参照化 (常時 ON) — 既出の判定は id だけ、未掲載は claim を残す。"""

from __future__ import annotations

from src.synthesis.grounded.estimate import KeyJudgment
from src.synthesis.grounded.render import _pir_rollup


def _j(jid: str, claim: str, *, pir: str = "pir_x", implication: str = "含意") -> KeyJudgment:
    return KeyJudgment(
        id=jid,
        claim=claim,
        domain="cyber",
        leading_hypothesis="h",
        confidence="high",
        confidence_basis="b",
        hypotheses=(),
        evidence=(),
        pir_ids=(pir,),
        implication=implication,
    )


def test_reference_mode_keeps_claim_only_for_unshown_judgments() -> None:
    js = (_j("s-aaa", "本文に載る判定"), _j("s-bbb", "本文に載らない判定"))

    out = _pir_rollup(js, shown_ids=frozenset({"s-aaa"}))

    entries = out[0]["entries"]
    assert entries[0] == {"id": "s-aaa", "claim": "", "confidence_ja": "高確度", "implication": ""}
    assert entries[1]["id"] == "s-bbb" and entries[1]["claim"] == "本文に載らない判定"
    assert all(e["implication"] == "" for e in entries)
