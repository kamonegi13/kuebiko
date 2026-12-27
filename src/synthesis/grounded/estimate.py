"""Grounded synthesis の canonical 状態オブジェクト (Estimate) と決定論ガードレール。

Estimate は「証拠接地 → ACH → 敵対的検証」を経た期間の情勢評価 (state)。narrative はこれの射影。
本モジュールは LLM を呼ばない純粋層: スキーマ + 確度 cap + 過剰帰属ガードレール (テスト容易)。
詳細設計: docs/synthesis_reliability_redesign.md。
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from typing import Any, Literal

AttributionBasis = Literal[
    "govt_confirmed",
    "vendor_confirmed",
    "victim_disclosed",
    "researcher_assessed",
    "tooling_similarity",
    "claimed_by_actor",
    "state_media_claim",
    "unattributed",
    "speculation",
]
Confidence = Literal["high", "moderate", "low"]
Polarity = Literal["supports", "contradicts", "neutral"]

# 「強い帰属根拠」(これが無ければ特定アクターへの帰属を高確度で断定しない)。
STRONG_ATTRIBUTION: frozenset[str] = frozenset(
    {"govt_confirmed", "vendor_confirmed", "researcher_assessed", "victim_disclosed"}
)
WEAK_ATTRIBUTION: frozenset[str] = frozenset(
    {"tooling_similarity", "claimed_by_actor", "state_media_claim", "unattributed", "speculation"}
)
# 特定アクター/主体を帰属する仮説 (= 帰属証拠を要する)。commodity/accidental/reporting/
# unverified は「誰がやったか」を主張しないので帰属上限の対象外。方向に依らず threat 側
# (organized) も benign-but-attributed 側 (criminal/hacktivism) も等しく cap する (対称)。
ATTRIBUTION_SENSITIVE: frozenset[str] = frozenset(
    {"organized_state_op", "criminal_financial", "hacktivism_influence"}
)

_CONF_RANK: dict[str, int] = {"low": 0, "moderate": 1, "high": 2}
# source_basis.confidence (high/medium/low) → Estimate confidence の決定論的上限。
_SB_CEILING: dict[str, Confidence] = {"high": "high", "medium": "moderate", "low": "low"}
# 強帰属 (govt/vendor/研究/被害公表) が leading を支持するとき tier 上限を一段引上げる。
_STEP_UP: dict[Confidence, Confidence] = {"low": "moderate", "moderate": "high", "high": "high"}


@dataclass(frozen=True)
class EvidenceItem:
    """1 件の証拠 (本文抜粋 + 帰属根拠の型 + 出典 tier)。article_id で本文に traceable。"""

    article_id: str
    source_tier: str
    attribution_basis: AttributionBasis
    excerpt: str
    polarity: Polarity = "neutral"


@dataclass(frozen=True)
class HypothesisScore:
    """ACH の 1 仮説の採点。inconsistent (反整合数) が判定の主軸。"""

    hypothesis: str
    consistent: int
    inconsistent: int
    verdict: Literal["leading", "viable", "refuted", "unscored"]


# ---------- 判定整合の不変量 (2026-07-25 ACH 整合監査) ----------
# leading_hypothesis (スカラ) と hypotheses[].verdict (マトリクス) は同じ事実の二重表現で、
# 片方だけの更新 (旧 apply_adversarial の flip 等) が 388 revision 中 21 件の自己矛盾を生んだ。
# SSoT は「verdict は (採点カウント, leading) からの導出値」— 以下がその唯一の導出実装。


def derive_verdict(
    *, hypothesis: str, consistent: int, inconsistent: int, leading: str
) -> Literal["leading", "viable", "refuted", "unscored"]:
    """verdict を (counts, leading) から導出する (verdict の SSoT)。"""
    if hypothesis == leading:
        return "leading"
    if consistent == 0 and inconsistent == 0:
        return "unscored"  # LLM が当該仮説を実質評価しなかった (viable と区別)
    return "refuted" if inconsistent > consistent else "viable"


def is_counts_refuted(h: HypothesisScore) -> bool:
    """採点カウント上「反証」相当か (反整合 > 整合)。"""
    return h.inconsistent > h.consistent


def reconcile_hypotheses(
    hypotheses: tuple[HypothesisScore, ...], leading: str
) -> tuple[HypothesisScore, ...]:
    """マトリクスの verdict を (counts, leading) から導出し直す (整合不変量の強制)。

    leading がマトリクスに無い場合 (増分 parse-fallback で前回見立てを維持した等) は
    0/0 行を追記する — 「今回未採点のまま見立てを維持」を可視化する (カウントは捏造しない)。
    """
    out = tuple(
        HypothesisScore(
            hypothesis=h.hypothesis,
            consistent=h.consistent,
            inconsistent=h.inconsistent,
            verdict=derive_verdict(
                hypothesis=h.hypothesis,
                consistent=h.consistent,
                inconsistent=h.inconsistent,
                leading=leading,
            ),
        )
        for h in hypotheses
    )
    if leading and all(h.hypothesis != leading for h in out):
        out = (
            *out,
            HypothesisScore(hypothesis=leading, consistent=0, inconsistent=0, verdict="leading"),
        )
    return out


@dataclass(frozen=True)
class KeyJudgment:
    """期間の主要判定 1 件 (ACH + 敵対的検証 + 較正確度 + 接地証拠)。"""

    id: str
    claim: str
    domain: str
    leading_hypothesis: str
    confidence: Confidence
    confidence_basis: str
    hypotheses: tuple[HypothesisScore, ...]
    evidence: tuple[EvidenceItem, ...]
    key_assumptions: tuple[str, ...] = ()
    missing_evidence: tuple[str, ...] = ()
    indicators: tuple[str, ...] = ()
    adversarial_refuted: bool = False
    adversarial_note: str = ""
    # 段B (Situation Ledger): 判定の性質 (継続活動/単発事象/構造変化) と証拠接地された含意。
    # 既定は空 = 旧経路互換 (Estimate embed の後方互換のため optional)。
    claim_type: str = ""
    implication: str = ""
    # 段C: delta を estimate の一級データにする (render は射影に徹する = 設計 §4)。
    # delta_type: opened/strengthened/weakened/hypothesis_flip/escalated/claim_revised/
    #             reopened/no_change (台帳 revision と同値、コードの前後比較で決定論付与)。
    delta_type: str = ""
    delta_note: str = ""
    fired_indicators: tuple[str, ...] = ()
    pir_ids: tuple[str, ...] = ()
    japan_related: bool = False
    # 状態分離 (2026-07-16): evidence は ACH 評価済みのみを載せ、割当だけで未評価の
    # 記事は件数で正直に併記する (「中立の証拠」に化けさせない)。0 = 未評価なし。
    unassessed_count: int = 0

    @property
    def occurrence_confidence(self) -> str:
        """発生の確度 (``moderate`` / ``high`` / 空)。列は足さず ``confidence_basis`` の印から導く。

        帰属の確度 (``confidence``) とは別物: 「事案が起きたこと」を被害組織の公表・政府の確認が
        裏付けるとき、ACH の見立て (誰が・何の目的で) が未確認でも発生は確認済みになる。
        """
        return occurrence_from_basis(self.confidence_basis)

    @property
    def occurrence_confirmed(self) -> bool:
        return bool(self.occurrence_confidence)


@dataclass(frozen=True)
class Estimate:
    """期間の canonical 情勢評価。narrative/tradecraft はこれの射影。"""

    period_type: str
    period_start: datetime
    period_end: datetime
    judgments: tuple[KeyJudgment, ...]
    model: str = ""
    # ノミネート時に考慮した記事プールの総数 (接地した実記事数=article_count とは別)。
    # 「接地N / 考慮M」を正直に併記し、少数接地を実態以上に貧弱に見せない (母数の透明化)。
    considered_count: int = 0
    # 段D: 判定間の関係エッジ (a_id, b_id, rel_type, basis)。決定論 (共有 anchor) 由来で
    # 因果は主張しない。chain セクションの供給源。
    relations: tuple[tuple[str, str, str, str], ...] = ()
    # AN-09a: 根拠記事 id → 事象の根 id (件数表示の事象単位併記用。確度計算には使わない)
    event_by_article: Mapping[str, str] = field(default_factory=dict)


def estimate_to_dict(est: Estimate) -> dict[str, Any]:
    """Estimate を JSON シリアライズ可能な dict に (tradecraft 内 grounded_estimate 永続化用)。"""
    d = asdict(est)
    d["period_start"] = est.period_start.isoformat()
    d["period_end"] = est.period_end.isoformat()
    d["event_by_article"] = dict(est.event_by_article)
    return d


def has_strong_attribution(evidence: tuple[EvidenceItem, ...]) -> bool:
    """**leading 仮説を支持する**強い帰属根拠 (公式/ベンダ/研究/被害公表) が最低 1 つあるか。

    polarity は leading 仮説基準で付与される (prompt 修正後)。よって supports + 強 basis =
    「leading の帰属が一次/権威ソースで裏付く」を意味し、帰属系のどの仮説にも同義に効く。
    """
    return any(
        e.attribution_basis in STRONG_ATTRIBUTION and e.polarity == "supports" for e in evidence
    )


def attribution_confidence_cap(
    leading: str, evidence: tuple[EvidenceItem, ...]
) -> Confidence | None:
    """特定アクターを帰属する仮説が強い帰属根拠を欠くときの確度上限を返す (None=上限なし)。

    **方向中立**: threat 側 (organized_state_op) も benign-but-attributed 側
    (criminal_financial / hacktivism_influence) も等しく対象 (ATTRIBUTION_SENSITIVE)。
    「誰がやったか」を主張する以上、見合う帰属証拠 (公式/ベンダ/研究/被害公表) が無ければ
    高確度で断定しない、という evidence-strength 規律 (source_basis cap と同型)。
    **仮説選択は上書きしない** (ACH の証拠駆動判定を尊重)。組織的作戦も禁止せず過確信のみ防ぐ。
    commodity/accidental/reporting/unverified は帰属を主張しないので対象外。
    """
    if leading in ATTRIBUTION_SENSITIVE and not has_strong_attribution(evidence):
        return "low"
    return None


def evidence_ceiling(source_basis_conf: str, evidence: tuple[EvidenceItem, ...]) -> Confidence:
    """確度の上限を「証拠グレード」で決める (方向中立)。

    基本は source_basis (出典 outlet tier) 由来の上限。ただし **leading を支持する強帰属
    (govt/vendor/研究/被害公表) があれば一段引上げる** — news 媒体が政府公告/ベンダ確定帰属を
    *正確に報道* している場合、その事実の証拠グレードは媒体 tier でなく一次/ベンダ相当だから。
    引上げも leading 仮説は変えず確度上限のみ動かす (対称・evidence-strength)。
    """
    tier = _SB_CEILING.get(source_basis_conf, "moderate")
    return _STEP_UP[tier] if has_strong_attribution(evidence) else tier


def final_confidence(
    llm_conf: Confidence,
    source_basis_conf: str,
    leading: str,
    evidence: tuple[EvidenceItem, ...],
) -> tuple[Confidence, str]:
    """LLM の ACH 確度に方向中立な上限を適用する。

    上限 = evidence_ceiling (出典 tier + 強帰属による一段引上げ)。加えて帰属を主張する仮説が
    強帰属を欠くなら low に cap。いずれも「証拠が弱ければ *どの結論でも* 抑える」evidence-strength
    で、leading 仮説は変えない (ACH の証拠駆動判定を尊重)。返り値: (confidence, 理由)。
    """
    ceiling = evidence_ceiling(source_basis_conf, evidence)
    reasons: list[str] = []
    conf = llm_conf
    if _CONF_RANK[llm_conf] > _CONF_RANK[ceiling]:
        boost = "+強帰属" if has_strong_attribution(evidence) else ""
        reasons.append(
            f"証拠上限(source_basis={source_basis_conf}{boost})により{llm_conf}→{ceiling}"
        )
        conf = ceiling
    attr_cap = attribution_confidence_cap(leading, evidence)
    if attr_cap is not None and _CONF_RANK[attr_cap] < _CONF_RANK[conf]:
        reasons.append(f"帰属根拠不足により {conf}→{attr_cap} に抑制")
        conf = attr_cap
    return conf, "; ".join(reasons)


# ---------- 発生の確度 (LEDGER_OCCURRENCE_FLOOR、設計 §5) ----------

#: 発生の一次の根拠 (被害組織の公表・政府の確認)。polarity は問わない — 見立てが反転しても
#: 「事案があった」ことの裏付けは変わらない。
OCCURRENCE_BASES: frozenset[str] = frozenset({"victim_disclosed", "govt_confirmed"})
#: 発生を「確認済」と見なす事案の型 (継続活動・構造は対象外)
OCCURRENCE_CLAIM_TYPES: frozenset[str] = frozenset({"discrete_event"})
#: 発生の確度の上限 (high は付けない: 「可能性」「未確認」の題や当事者 1 本でも付けすぎた)
OCCURRENCE_MAX_CONFIDENCE: Confidence = "moderate"
OCCURRENCE_MARK = "発生: 確認済"
_BASIS_LABEL = {"victim_disclosed": "被害組織の公表", "govt_confirmed": "政府の確認"}


def occurrence_floor(
    claim_type: str,
    evidence: tuple[EvidenceItem, ...],
    *,
    relevant: Collection[str] | None = None,
) -> tuple[Confidence, str] | None:
    """発生の確度の下限 (``OCCURRENCE_MAX_CONFIDENCE`` = moderate が上限) と印。

    discrete_event 以外・一次の根拠なしは None。帰属の確度 (final_confidence) には触れない。
    ``relevant`` を渡すと、その article_id の公表・確認だけを数える (見出しの固有の名前が状況の
    claim と共通し、攻撃者側の主張でない記事だけ)。
    """
    if claim_type not in OCCURRENCE_CLAIM_TYPES:
        return None
    hits = [
        e
        for e in evidence
        if e.attribution_basis in OCCURRENCE_BASES
        and (relevant is None or e.article_id in relevant)
    ]
    if not hits:
        return None
    labels = "・".join(dict.fromkeys(_BASIS_LABEL[e.attribution_basis] for e in hits))
    return OCCURRENCE_MAX_CONFIDENCE, f"{OCCURRENCE_MARK} ({labels})"


def occurrence_from_basis(confidence_basis: str) -> str:
    """``confidence_basis`` の発生の印から発生の確度を復元する (無ければ空)。"""
    if OCCURRENCE_MARK not in confidence_basis:
        return ""
    return OCCURRENCE_MAX_CONFIDENCE


def _dataclass_kwargs(cls: type, data: Mapping[str, Any]) -> dict[str, Any]:
    """dataclass の既知フィールドだけを取り出す (未知キーは捨てる)。"""
    known = {f.name for f in fields(cls)}
    return {k: v for k, v in data.items() if k in known}


def _evidence_from(data: Any) -> tuple[EvidenceItem, ...]:
    if not isinstance(data, list | tuple):
        return ()
    return tuple(
        EvidenceItem(**_dataclass_kwargs(EvidenceItem, d)) for d in data if isinstance(d, dict)
    )


def _hypotheses_from(data: Any) -> tuple[HypothesisScore, ...]:
    if not isinstance(data, list | tuple):
        return ()
    return tuple(
        HypothesisScore(**_dataclass_kwargs(HypothesisScore, d))
        for d in data
        if isinstance(d, dict)
    )


def _judgment_from(data: Mapping[str, Any]) -> KeyJudgment:
    kwargs = _dataclass_kwargs(KeyJudgment, data)
    kwargs["evidence"] = _evidence_from(data.get("evidence"))
    kwargs["hypotheses"] = _hypotheses_from(data.get("hypotheses"))
    for tuple_field in (
        "key_assumptions",
        "missing_evidence",
        "indicators",
        "fired_indicators",
        "pir_ids",
    ):
        value = kwargs.get(tuple_field)
        kwargs[tuple_field] = tuple(value) if isinstance(value, list | tuple) else ()
    return KeyJudgment(**kwargs)


def estimate_from_dict(data: Mapping[str, Any]) -> Estimate:
    """``estimate_to_dict`` の逆 (tradecraft.grounded_estimate → Estimate)。

    過去記録は schema 進化の途中版を含む (optional 欄の後付け) ため、**未知キーは捨て、
    欠落は dataclass の既定値に倒す**。凍結評価では過去窓を 1 件でも読み落とすと母集団が
    変わるので、ここは例外を投げずに読み切れることを優先する (壊れた値は呼出側が検査する)。
    """
    judgments = data.get("judgments")
    relations = data.get("relations")
    kwargs = _dataclass_kwargs(Estimate, data)
    kwargs["period_start"] = datetime.fromisoformat(str(data["period_start"]))
    kwargs["period_end"] = datetime.fromisoformat(str(data["period_end"]))
    kwargs["judgments"] = tuple(
        _judgment_from(j)
        for j in (judgments if isinstance(judgments, list | tuple) else ())
        if isinstance(j, dict)
    )
    kwargs["relations"] = tuple(
        (str(r[0]), str(r[1]), str(r[2]), str(r[3]))
        for r in (relations if isinstance(relations, list | tuple) else ())
        if isinstance(r, list | tuple) and len(r) >= 4
    )
    raw_events = data.get("event_by_article")
    kwargs["event_by_article"] = (
        {str(k): str(v) for k, v in raw_events.items()} if isinstance(raw_events, Mapping) else {}
    )
    return Estimate(**kwargs)
