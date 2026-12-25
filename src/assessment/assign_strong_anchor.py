"""サイバー事案の情勢への「国・話題語だけ」の割当を落とす。

docs/ledger_upstream_fixes_2026_11_17.md §3。``assignment._score`` の ``nation`` / ``token`` 規則は
強い手がかり (cve / 被害組織 / アクター等) の共通なしに記事を情勢へ付ける。サイバー事案の情勢では
標本の大半が無関係だったため、強い手がかりの共通を必須にする。地政学・軍事・政治等の情勢は
強い手がかりが無いので従来どおり (対象外)。
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from typing import TYPE_CHECKING

from src.assessment.assignment import ArticleKeys, SituationKeys
from src.assessment.name_relevance import (
    article_names,
    is_relevant,
    is_usable_name,
    normalize_name,
)
from src.cti.org_normalizer import org_match_key, org_names_compatible
from src.logging_config import get_logger
from src.synthesis.grounded.hypotheses import is_cyber_domain

if TYPE_CHECKING:
    from src.assessment.situation_store import SituationStore

_log = get_logger(__name__)

#: 強い手がかり無しで付きうる規則 (anchor 規則は被害組織の食い違いのみ別判定)
_WEAK_RULES: frozenset[str] = frozenset({"nation", "token"})
#: これ自体が事案を特定する強 anchor (actor / malware のみ一致で別被害者を吸うのを防ぐ)
_SPECIFIC_ANCHOR_PREFIXES: tuple[str, ...] = ("cve:", "victim_org:", "campaign:")


def _victim_orgs(keys: Collection[str]) -> tuple[str, ...]:
    return tuple(p[2] for k in keys if (p := k.partition(":"))[0] == "victim_org" and p[2].strip())


def _normalized_usable(names: Iterable[str]) -> tuple[str, ...]:
    return tuple(n for raw in names if is_usable_name(n := normalize_name(raw)))


def _is_victim_org_mismatch(
    *,
    rule: str,
    domain: str,
    art: ArticleKeys,
    sit: SituationKeys,
    run: StrongAnchorRun,
) -> bool:
    """個別被害のサイバー状況に、actor/malware 共通だけで別被害組織の記事を付けない。

    ``s-b1a795d4efcc`` (Thermalex, Inc.) が ``actor:safepay`` 一致だけで世界中の別被害者を
    吸い込んだ事象 (2026-12-25) の構造対策。状況の題に ``victim_org`` が現れる個別被害状況
    だけを対象とし、ランサム集団全体の動向状況は落とさない。
    """
    if not is_cyber_domain(domain) or rule != "anchor":
        return False
    shared = art.strong & sit.strong
    if any(k.startswith(_SPECIFIC_ANCHOR_PREFIXES) for k in shared):
        return False
    art_orgs = _victim_orgs(art.strong)
    sit_orgs = _victim_orgs(sit.strong)
    if not art_orgs or not sit_orgs:
        return False
    if any(
        org_names_compatible(org_match_key(a), org_match_key(s)) for a in art_orgs for s in sit_orgs
    ):
        return False
    sit_norm = _normalized_usable(sit_orgs)
    if not sit_norm or not is_relevant(sit_norm, sit.row.title):
        return False
    art_norm = _normalized_usable(art_orgs)
    return not (
        art_norm
        and (
            is_relevant(art_norm, sit.row.title)
            or is_relevant(art_norm, run.claim(sit.row.situation_id))
        )
    )


def should_drop_assignment(
    *,
    rule: str,
    domain: str,
    shared_strong: Collection[str],
) -> bool:
    """この割当を落とすか (純粋関数)。サイバー事案 ∧ nation/token 規則 ∧ 強い手がかりの共通なし。

    サイバー事案の判定は ``hypotheses.is_cyber_domain`` (SSoT)。
    """
    return is_cyber_domain(domain) and rule in _WEAK_RULES and not shared_strong


class StrongAnchorRun:
    """1 run の状態: 判定文の cache (N+1 回避)。"""

    def __init__(
        self,
        store: SituationStore | None = None,
        claim_by_sid: Mapping[str, str] | None = None,
    ) -> None:
        self._store = store
        self._claims: dict[str, str] = dict(claim_by_sid or {})

    def claim(self, situation_id: str) -> str:
        if situation_id not in self._claims:
            rev = self._store.latest_revision(situation_id) if self._store is not None else None
            self._claims[situation_id] = rev.claim if rev is not None else ""
        return self._claims[situation_id]


def strong_anchor_blocks(
    matched: tuple[SituationKeys, str] | None,
    art: ArticleKeys,
    *,
    entity_keys: Iterable[str] = (),
    store: SituationStore | None = None,
    run: StrongAnchorRun | None = None,
) -> bool:
    """``match_situation`` の結果を落とすか判定する。

    強い手がかりの共有が無くても、記事の固有の名前 (entity + 題の固有語、漢字名を含む) が
    状況の題・最新の判定文に出れば関係ありとして落とさない (§8、2 回目)。
    失敗は握り、従来どおり (落とさない) に倒す。
    """
    if matched is None:
        return False
    run = run if run is not None else StrongAnchorRun(store)
    sit, rule = matched
    reason = ""
    try:
        if _is_victim_org_mismatch(rule=rule, domain=sit.row.domain, art=art, sit=sit, run=run):
            reason = "victim_org_mismatch"
        elif should_drop_assignment(
            rule=rule, domain=sit.row.domain, shared_strong=art.strong & sit.strong
        ):
            if _is_relevant_to_situation(art, sit, entity_keys, run):
                return False
            reason = "weak_rule"
        else:
            return False
    except Exception as e:  # noqa: BLE001 — 判定の失敗で台帳の run を止めない
        _log.warning("ledger_assign_strong_anchor_failed", error=type(e).__name__)
        return False
    _log.info(
        "ledger_assign_strong_anchor_dropped",
        situation_id=sit.row.situation_id,
        article_id=art.article_id,
        rule=rule,
        reason=reason,
    )
    return True


def _is_relevant_to_situation(
    art: ArticleKeys,
    sit: SituationKeys,
    entity_keys: Iterable[str],
    run: StrongAnchorRun,
) -> bool:
    """記事の固有の名前が状況の題・最新の判定文に出るか (判定文は必要になった時だけ引く)。"""
    names = article_names(art.title, [*entity_keys, *art.strong])
    if is_relevant(names, sit.row.title):
        return True
    return is_relevant(names, run.claim(sit.row.situation_id))
