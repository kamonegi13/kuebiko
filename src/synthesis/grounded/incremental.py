"""段B: 増分 ACH (継続 Situation の判定更新) + 新規開設判断 (detect-new)。

増分 ACH は「前回判定 + 台帳の主要証拠抜粋 + 新着ソースのみ」を入力に対称再評価する —
毎 run ゼロから再導出することによる仮説フリップ不安定 (台帳蓄積で実測) を解消しつつ、
アンカリングは prompt の対称再評価指示 + adversarial 検証で防ぐ。台帳が何年育っても
prompt は有界 (既存証拠は上位抜粋のみ)。

detect-new は旧 nominate の後継: **未割当の残余のみ**を対象に、PIR と使命序列を明示注入して
「追跡を開く価値」を判断し、開かなかった high 記事には理由を残す (選定の監査可能性)。
設計: docs/synthesis_situation_ledger_design.md §3.2-3.3。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pydantic import BaseModel, Field

from src.logging_config import get_logger
from src.synthesis.grounded.estimate import HypothesisScore
from src.synthesis.grounded.hypotheses import (
    Hypothesis,
    hypotheses_for_domain,
    is_known_hypothesis,
)
from src.synthesis.grounded.passes import (
    _ATTRIBUTION_OPTIONS,
    _MAX_TOKENS,
    _TEMPERATURE,
    ClaimAnalysis,
    _norm_conf,
    _render,
    _verdict,
    build_evidence_items,
    norm_claim_type,
)
from src.tools import env
from src.tools.llm_client import LLMClient
from src.tools.provenance import prompt_scope
from src.tools.text_budget import cut_at_sentence

_log = get_logger(__name__)

# 増分 prompt に含める既存証拠抜粋の上限 (prompt 有界化。全証拠は DB にあり UI で参照可)
_PRIOR_EXCERPTS_MAX = 5
# 増分 ACH に再提示する監視指標の上限/Situation (持ち越しの prompt 有界化、2026-08-14)。
# 提示数の上限であると同時に fired_indicators の受理上限でもある (提示した分は
# すべて発火しうる)。active 情勢の open 予測は中央 6 / p90 22 / 最大 90 件で、
# 20 なら 9 割の情勢を全量カバーする。実測負荷は forecast.py の module docstring 参照。
CARRIED_INDICATORS_MAX = 20
# 1 run の新規開設上限 (超過分は log、翌 run に再浮上して回復可能)。
# 5→8 (2026-09-17): ML 前段で候補の質が上がった分、上限が効き始めても取りこぼさない
_DETECT_OPEN_MAX = 8
#: 和集合 (LLM + ML) の 1 run 合計上限 (2026-09-19)。replay 実測 6.2 開設/日 = 3.1/run なので
#: 12 は余裕がある。ACH は 1 件 ~32 秒なので 12 件 ≈ 6.4 分 (pipeline timeout 30 分の内側)。
_DETECT_OPEN_MAX_TOTAL = 12

# claim 改訂の文字化けガード (実測: 31B が改訂 claim に簡体字/拡張漢字を混入し
# 「最高弔导能ンエ异席」のような破損文を生成・保存した)。CJK 拡張 A/B は日本語文で
# 実質使われないため 1 文字でも含めば棄却。ひらがな不在も日本語文として不自然。
_CJK_EXT_RE = re.compile(r"[㐀-䶿\U00020000-\U0002a6df]")
_HIRAGANA_RE = re.compile(r"[ぁ-ん]")

#: 含意の上限 (従来の [:400] と同じ字数。文の境界で切る)
_IMPLICATION_MAX_CHARS = 400
#: 台帳更新で入力に日本の語が無いとき含意を落とす決定論の関門 (IS-10 / V11、既定 0)。
LEDGER_IMPLICATION_GATE_ENV = "LEDGER_IMPLICATION_GATE"
_JAPAN_EVIDENCE_RE = re.compile(r"日本|国内|邦人|Japan|JPCERT|IPA|NISC", re.IGNORECASE)


def ledger_implication_gate_on() -> bool:
    """``LEDGER_IMPLICATION_GATE=1`` か (IS-10)。既定 0 = 従来どおり全件を残す。"""
    return env.flag(LEDGER_IMPLICATION_GATE_ENV, "0").strip().lower() in {"1", "on", "true"}


def has_japan_evidence(
    prior: PriorJudgmentView,
    sources: Sequence[Mapping[str, str]],
) -> bool:
    """新着ソースまたは前回主要証拠抜粋に日本の語 (J) が含まれるか (IS-10 / V11)。"""
    for src in sources:
        for val in src.values():
            if val and _JAPAN_EVIDENCE_RE.search(val):
                return True
    for ex in prior.key_excerpts:
        txt = ex.get("excerpt", "")
        if txt and _JAPAN_EVIDENCE_RE.search(txt):
            return True
    return False


def is_sane_japanese_claim(text: str) -> bool:
    """改訂 claim が日本語文として健全か (文字化け棄却の決定論ヒューリスティック)。"""
    if not text.strip():
        return False
    if _CJK_EXT_RE.search(text):
        return False
    return bool(_HIRAGANA_RE.search(text))


# ---------- 増分 ACH ----------

#: 日本との接点が無い情勢の含意に日本への影響を書かせない注意 (LEDGER_JP_IMPLICATION=1 のときだけ)。
#: 本体の指示は DB 合成テンプレート (rubric) 側が SSoT で .j2 を直しても届かないため、
#: 両経路に届く決定論の事実ブロック (aggregate_signal) の末尾へ足す。旗が 0 / shadow の間は
#: 呼ばれず、プロンプトは従来とバイト一致。
NO_JAPAN_NOTICE = (
    "【日本との接点】この情勢の証拠には日本との接点 "
    "(日本の組織・日本国内の被害・日本の標的化) が無い。"
    "implication に「日本を含む」「国内」「日本の組織」等、日本への影響を断定する文を書かない"
    "(接点が無いなら一般的な防護上の示唆だけを述べる)。"
)


def with_no_japan_notice(aggregate_signal: str) -> str:
    """``aggregate_signal`` の末尾に日本接点なしの注意を足す (空なら注意だけ)。"""
    return f"{aggregate_signal}\n\n{NO_JAPAN_NOTICE}" if aggregate_signal else NO_JAPAN_NOTICE


class _WireIncEvidence(BaseModel):
    model_config = {"extra": "ignore"}
    # 候補一覧の [N] 番号 (1-based、0 = 未指定)。ground_ach と同じ番号参照方式
    # (長い id を写させると転記が壊れる — 2026-08-22 実測)。
    index: int = 0
    article_id: str = ""
    attribution_basis: str = "unattributed"
    excerpt: str = ""
    polarity: str = "neutral"


class _WireIncHypothesis(BaseModel):
    model_config = {"extra": "ignore"}
    hypothesis: str = ""
    consistent: int = 0
    inconsistent: int = 0


class _WireIncremental(BaseModel):
    model_config = {"extra": "ignore"}
    evidence: list[_WireIncEvidence] = Field(default_factory=list)
    hypotheses: list[_WireIncHypothesis] = Field(default_factory=list)
    leading_hypothesis: str = ""
    confidence: str = "low"
    claim: str = ""
    claim_type: str = ""
    implication: str = ""
    fired_indicators: list[str] = Field(default_factory=list)
    scope_expanded: bool = False
    key_assumptions: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    indicators: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class PriorJudgmentView:
    """増分 prompt に渡す前回判定の要約 (台帳の latest revision から構築)。"""

    claim: str
    claim_type: str
    leading_hypothesis: str
    confidence: str
    hypotheses: tuple[dict[str, object], ...]  # {hypothesis, consistent, inconsistent}
    indicators: tuple[str, ...]
    key_excerpts: tuple[dict[str, str], ...]  # {polarity, excerpt} 上位のみ


@dataclass(frozen=True)
class IncrementalAnalysis:
    """増分 ACH の結果。ClaimAnalysis + 段B 固有 (claim 改訂 / 指標発火 / 拡大)。"""

    analysis: ClaimAnalysis
    claim: str
    fired_indicators: tuple[str, ...]
    scope_expanded: bool


async def incremental_ground_and_score(
    *,
    llm: LLMClient,
    situation_title: str,
    prior: PriorJudgmentView,
    domain: str,
    sources: list[dict[str, str]],
    tier_by_id: dict[str, str],
    hypotheses_override: tuple[Hypothesis, ...] | None = None,
    question: str = "",
    aggregate_signal: str = "",
    no_japan_link: bool = False,
) -> IncrementalAnalysis:
    """前回判定 + 新着ソースで判定を増分更新する (対称再評価・ACH 集計は加算)。

    ``question`` を渡すと**常設情報要求 (問い)** としてプロンプトが切り替わり、claim には
    「問いへの答え」を書かせる。既定 (空) は従来どおり事象の判定。

    ``aggregate_signal`` はコードが算出した決定論の事実ブロック (構成比・コホート素性)。
    渡すと「蓄積から組み立てる」側の材料が判定に届く — 渡さないと ACH は新着数本の印象で
    判断することになる (利用者指摘 2026-09-16「一記事で答えてもいいが、それだけではダメ」)。

    背景 (2026-09-15 実測): 常設情報要求でも事象用の指示 (「claim は変えないなら前回のまま
    返す」) が当たっており、**前回 claim が問い文そのものだったため答えが未来永劫オウム返し
    になっていた** (cn は 75 revision すべてが問い文)。指示の上書きでなく、問いがあるときは
    claim 指示そのものを差し替える (散文の追記は読まれない — 2026-08-27 の確立事実)。
    """
    prompt = _render(
        "synthesis/ground_incremental.j2",
        situation_title=situation_title,
        prior=prior,
        sources=sources,
        attribution_options=_ATTRIBUTION_OPTIONS,
        hypotheses=hypotheses_override or hypotheses_for_domain(domain),
        question=question,
        aggregate_signal=with_no_japan_notice(aggregate_signal)
        if no_japan_link
        else aggregate_signal,
    )
    # max_attempts=1: 増分 ACH は 1 呼出が数百秒級で、切断 JSON の同条件リトライは
    # 時間だけ倍加する (2026-07-04 実測: 800s×2 で pipeline timeout)。失敗した Situation は
    # skip され翌 run の新着で再評価される (台帳設計の回復可能性) — リトライより skip が正。
    with prompt_scope("synthesis/ground_incremental.j2", "ground_incremental_rubric"):
        a = await llm.generate_structured(
            prompt,
            _WireIncremental,
            temperature=_TEMPERATURE,
            max_tokens=_MAX_TOKENS,
            think=False,
            max_attempts=1,
        )
    if is_known_hypothesis(a.leading_hypothesis):
        leading = a.leading_hypothesis
    else:
        # parse 欠落は前回 leading を維持 (増分更新で unverified に落とすと flip ノイズになる)
        _log.warning(
            "grounded_incremental_leading_unknown",
            situation=situation_title[:60],
            raw=a.leading_hypothesis[:40],
        )
        leading = prior.leading_hypothesis
    # 組み立ては ACH 共通の口に寄せる (規律を片方の経路にだけ入れる事故を防ぐ)
    evidence = build_evidence_items(
        a.evidence, sources=sources, tier_by_id=tier_by_id, log_context=situation_title
    )
    hyps = tuple(
        HypothesisScore(
            hypothesis=h.hypothesis,
            consistent=max(0, h.consistent),
            inconsistent=max(0, h.inconsistent),
            verdict=_verdict(h, leading),  # type: ignore[arg-type]
        )
        for h in a.hypotheses
        if is_known_hypothesis(h.hypothesis)
    )
    implication = cut_at_sentence(a.implication.strip(), _IMPLICATION_MAX_CHARS)
    if implication and ledger_implication_gate_on() and not has_japan_evidence(prior, sources):
        _log.info(
            "ledger_implication_dropped",
            situation=situation_title[:60],
            chars=len(implication),
        )
        implication = ""
    analysis = ClaimAnalysis(
        evidence=evidence,
        hypotheses=hyps,
        leading_hypothesis=leading,
        llm_confidence=_norm_conf(a.confidence),
        key_assumptions=tuple(s.strip() for s in a.key_assumptions[:3] if s.strip()),
        missing_evidence=tuple(s.strip() for s in a.missing_evidence[:3] if s.strip()),
        indicators=tuple(s.strip() for s in a.indicators[:3] if s.strip()),
        claim_type=norm_claim_type(a.claim_type.strip() or prior.claim_type),
        # 文の途中で切らない (2026-11-20、11-19 監査 D1)
        implication=implication,
    )
    revised = a.claim.strip()
    if revised and revised != prior.claim and not is_sane_japanese_claim(revised):
        _log.warning(
            "grounded_incremental_claim_garbled",
            situation=situation_title[:60],
            raw=revised[:60],
        )
        revised = ""  # 破損した改訂は棄却して前回 claim を維持
    return IncrementalAnalysis(
        analysis=analysis,
        claim=revised or prior.claim,
        # 発火は提示した指標数まで許す。持ち越し導入前は提示が最大 3 件だったため
        # [:3] で足りていたが、そのままだと 4 件目以降の発火を切り捨てて
        # 「照会したのに hit にならない」新たな誤判定を作る (2026-08-14)。
        fired_indicators=tuple(
            s.strip() for s in a.fired_indicators[:CARRIED_INDICATORS_MAX] if s.strip()
        ),
        scope_expanded=bool(a.scope_expanded),
    )


# ---------- 新規開設判断 (detect-new) ----------


# ⚠ **配列に上限が無いと Gemma 4 は閉じられない** (2026-09-20、事象ニュース・spotlight と
#   同じ既知の不具合 ollama#15502)。文法が無限に許すため、モデルは同じ要素を吐き続けて
#   max_tokens で途中切れになり、救済しても 0 件に落ちることがある。
#   本番実測 (直近 14 日): 出力上限到達が 13 回 (朝刊 6 / 夕刊 4 / 週次総括 3)。
#   replay では 3 腕すべてが同じ暴走をし、「開設ゼロ」が**判断ではなく途中切れ**だった。
#   ⭐ Ollama は maxItems を文法へコンパイルするので、続けたくても閉じる。
#   ⚠ 上限は暴走を止めるが**重複は止めない** (別の対処が要る)。
_OPEN_MAX_ITEMS = _DETECT_OPEN_MAX * 2  # 下流の overflow 判定を潰さないよう余裕を持たせる
_REJECTED_MAX_ITEMS = 80  # 候補プールの実測上限 (43-62 件) を覆う
_ARTICLE_IDS_MAX_ITEMS = 12  # 同一事象の複数報道を束ねる正当な群化 (実測最大 7) を通す


class _WireOpenClaim(BaseModel):
    model_config = {"extra": "ignore"}
    claim: str = ""
    domain: str = ""
    article_ids: list[str] = Field(
        default_factory=list, json_schema_extra={"maxItems": _ARTICLE_IDS_MAX_ITEMS}
    )


class _WireRejected(BaseModel):
    model_config = {"extra": "ignore"}
    article_id: str = ""
    reason: str = ""


class _WireDetectResult(BaseModel):
    model_config = {"extra": "ignore"}
    open: list[_WireOpenClaim] = Field(
        default_factory=list, json_schema_extra={"maxItems": _OPEN_MAX_ITEMS}
    )
    rejected: list[_WireRejected] = Field(
        default_factory=list, json_schema_extra={"maxItems": _REJECTED_MAX_ITEMS}
    )


@dataclass(frozen=True)
class DetectedClaim:
    claim: str
    domain: str
    article_ids: tuple[str, ...]


@dataclass(frozen=True)
class DetectResult:
    open: tuple[DetectedClaim, ...]
    rejected: tuple[tuple[str, str], ...]  # (article_id, reason)
    overflow: int  # 上限で切った開設候補数 (no-silent-caps: 必ず log される)


def merge_union_claims(base: DetectResult, extra: DetectResult, *, cap: int) -> DetectResult:
    """LLM の開設に ML 側の claim を足す (和集合、SYNTHESIS §51、純粋関数)。

    - **同じ記事を使う claim は足さない** (LLM 側を残す。claim 文の質は LLM 側が上)
    - 合計が cap を超える分は落とし、``overflow`` に数える (no-silent-caps)
    - rejected は両者を連結 (監査台帳は落選理由を全部残す)
    """
    used = {a for c in base.open for a in c.article_ids}
    added: list[DetectedClaim] = []
    dropped = 0
    for c in extra.open:
        if any(a in used for a in c.article_ids):
            continue
        if len(base.open) + len(added) >= cap:
            dropped += 1
            continue
        added.append(c)
        used.update(c.article_ids)
    return DetectResult(
        open=(*base.open, *added),
        rejected=(*base.rejected, *extra.rejected),
        overflow=base.overflow + extra.overflow + dropped,
    )


async def detect_new_claims(
    *,
    llm: LLMClient,
    articles: list[dict[str, object]],
    active_titles: list[str],
    pir_context: list[dict[str, str]],
    period_label: str,
    template: str = "synthesis/detect_new.j2",
) -> DetectResult:
    """未割当残余から新規追跡を開く価値のある claim を選ぶ (PIR + 使命序列を明示注入)。

    ``template`` は A/B 実験用の seam (既定は本番 = 層分けされた合成プロンプト)。
    別ファイルを渡すと合成を経由せずその .j2 をそのまま使う (プロンプト = 可動部)。
    """
    if not articles:
        return DetectResult(open=(), rejected=(), overflow=0)
    prompt = _render(
        template,
        articles=articles,
        active_titles=active_titles,
        pir_context=pir_context,
        period_label=period_label,
    )
    rubric_key = "detect_new_rubric" if template == "synthesis/detect_new.j2" else None
    with prompt_scope(template, rubric_key):
        r = await llm.generate_structured(
            prompt, _WireDetectResult, temperature=_TEMPERATURE, max_tokens=_MAX_TOKENS, think=False
        )
    valid_ids = {str(a.get("article_id", "")) for a in articles}
    opened: list[DetectedClaim] = []
    # ⚠ **候補に無い article_id を挙げた claim は捨てるしかないが、黙って捨てない**
    #   (2026-09-20)。replay で「開設 0 かつ棄却 0 なのに 5,000 トークン出力」という
    #   日が 2 回あり、判断だと読みかけた。実体は全 claim がこの関門で消えていた。
    #   no-silent-caps は overflow だけに掛かっていて、この経路が漏れていた。
    dropped_claims = 0
    for c in r.open:
        claim = c.claim.strip()
        ids = tuple(i for i in c.article_ids if i in valid_ids)
        if claim and ids:
            opened.append(
                DetectedClaim(
                    claim=claim, domain=c.domain.strip() or "unclassified", article_ids=ids
                )
            )
        elif claim:
            dropped_claims += 1
    if dropped_claims:
        _log.warning(
            "grounded_detect_claims_dropped_unknown_article",
            dropped=dropped_claims,
            proposed=len(r.open),
            candidates=len(valid_ids),
        )
    overflow = max(0, len(opened) - _DETECT_OPEN_MAX)
    if overflow:
        _log.warning("grounded_detect_new_overflow", proposed=len(opened), cap=_DETECT_OPEN_MAX)
    rejected = tuple(
        (x.article_id, x.reason.strip()[:200]) for x in r.rejected if x.article_id in valid_ids
    )
    if len(rejected) != len(r.rejected):
        _log.warning(
            "grounded_detect_rejections_dropped_unknown_article",
            dropped=len(r.rejected) - len(rejected),
            proposed=len(r.rejected),
        )
    return DetectResult(open=tuple(opened[:_DETECT_OPEN_MAX]), rejected=rejected, overflow=overflow)
