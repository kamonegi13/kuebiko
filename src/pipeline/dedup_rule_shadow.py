"""配信直前の重複判定の規則変更案 (I-4) の影の記録 (11-19 監査 D3)。

重複で抑止した記事について、案が入っていれば抑止が外れたかをログ ``dedup_rule_shadow`` に
残すだけ。**判定は一切変えない** (旗 ``DEDUP_RULE_SHADOW``、既定 0 = 計算しない)。
ログは id・一致の層・規則名だけで、題・本文は出さない。例外は握る (型名のみ)。

- I-4 ``high_override``: 新しい記事が high で根が high でないなら外れる (記録のみ。
  同じ run の根の対応が直るまで二重配信になるため shadow のまま)

I-2 ``cve_focal`` / I-3 ``victim_focal`` は **2026-11-28 に撤去**
(docs/replay_prereg/dedup_rule_i2_i4.md の裁定で不合格: I-2 は外す抑止の 14/17 が正しい、
I-3 は Wilson 下限 0.59)。再現はコミット b7aaf153 の版で。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from src.logging_config import get_logger

_log = get_logger(__name__)

DEDUP_RULE_SHADOW_ENV = "DEDUP_RULE_SHADOW"

LAYER_CVE = "cve"
LAYER_VICTIM_ORG = "victim_org"
LAYER_OTHER = "other"

RULE_HIGH_OVERRIDE = "I-4:high_override"

_HIGH = "high"

#: 一致の層の判別 (``DedupGateResult.failure_reason`` の接頭辞)
_LAYER_PREFIXES: tuple[tuple[str, str], ...] = (
    ("cve dedup", LAYER_CVE),
    ("victim_org dedup", LAYER_VICTIM_ORG),
)


@dataclass(frozen=True)
class DedupMatchFacts:
    """抑止が起きた一致の事実。不明な欄は None / 空。"""

    layer: str
    new_kind: str | None = None
    root_kind: str | None = None
    new_importance: str | None = None
    root_importance: str | None = None


@dataclass(frozen=True)
class ShadowVerdict:
    """抑止を外す規則の名前と理由。``lifted_by`` が空なら案は何も外さない。"""

    lifted_by: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()


def layer_of_reason(failure_reason: str) -> str:
    for prefix, layer in _LAYER_PREFIXES:
        if failure_reason.startswith(prefix):
            return layer
    return LAYER_OTHER


def _high_override_reason(f: DedupMatchFacts) -> str | None:
    if f.new_importance == _HIGH and f.root_importance != _HIGH:
        return "high_over_non_high_root"
    return None


def evaluate_shadow_rules(facts: DedupMatchFacts) -> ShadowVerdict:
    """案のうち、この一致の抑止を外すものを返す (純粋関数)。"""
    checks = ((RULE_HIGH_OVERRIDE, _high_override_reason(facts)),)
    hit = [(rule, why) for rule, why in checks if why is not None]
    return ShadowVerdict(
        lifted_by=tuple(r for r, _ in hit),
        reasons=tuple(f"{r}={w}" for r, w in hit),
    )


def dedup_rule_shadow_enabled() -> bool:
    return os.environ.get(DEDUP_RULE_SHADOW_ENV, "0").strip() == "1"


def _importance_str(value: Any) -> str | None:
    if value is None:
        return None
    return str(getattr(value, "value", value)).lower() or None


def build_facts(
    repo: Any, *, msg: Any, art_id: str, prior_article_id: str | None, failure_reason: str
) -> DedupMatchFacts:
    """DB から根の事実を集める (照会は kinds 1・articles 1 の最大 2 本)。

    新しい記事の種別は直前の ``involves_roundup`` が ``article_kinds`` へ保存済みのものを読む。
    """
    layer = layer_of_reason(failure_reason)
    ids = [art_id] + ([prior_article_id] if prior_article_id else [])
    kinds = repo.get_article_kinds(ids)
    root_importance: str | None = None
    if prior_article_id:
        rec = repo.get_articles_by_ids([prior_article_id]).get(prior_article_id)
        root_importance = _importance_str(getattr(rec, "importance", None))
    return DedupMatchFacts(
        layer=layer,
        new_kind=kinds.get(art_id),
        root_kind=kinds.get(prior_article_id) if prior_article_id else None,
        new_importance=_importance_str(getattr(msg, "importance", None)),
        root_importance=root_importance,
    )


def record_dedup_rule_shadow(
    repo: Any, *, msg: Any, art_id: str, prior_article_id: str | None, failure_reason: str
) -> None:
    """抑止 1 件の影の記録。旗 0 なら何もしない。例外は握り、判定には影響しない。"""
    if repo is None or not dedup_rule_shadow_enabled():
        return
    try:
        facts = build_facts(
            repo,
            msg=msg,
            art_id=art_id,
            prior_article_id=prior_article_id,
            failure_reason=failure_reason,
        )
        verdict = evaluate_shadow_rules(facts)
        _log.info(
            "dedup_rule_shadow",
            article_id=art_id,
            prior_article_id=prior_article_id,
            layer=facts.layer,
            lifted_by=list(verdict.lifted_by),
            reasons=list(verdict.reasons),
            new_kind=facts.new_kind,
            root_kind=facts.root_kind,
        )
    except Exception as e:  # noqa: BLE001 — 影の記録は判定に影響させない
        _log.warning("dedup_rule_shadow_failed", error_type=type(e).__name__)


__all__ = [
    "DedupMatchFacts",
    "ShadowVerdict",
    "build_facts",
    "dedup_rule_shadow_enabled",
    "evaluate_shadow_rules",
    "layer_of_reason",
    "record_dedup_rule_shadow",
]
