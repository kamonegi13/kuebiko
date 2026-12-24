"""台帳の claim に対する決定論の関門と、反転確定時の claim 書き直し。

2 つの不具合の再発防止 (2026-10):

1. 見立て (hypothesis) が反転確定しても claim が前回のまま残る — 増分 ACH は「答えが変わらない
   なら前回をそのまま返してよい」と指示されており、見立てだけ動いて結論文が追従しなかった
   (delta_note に「結論文は未改訂」と注記されるだけだった)。反転が確定し claim が同一なら、
   新しい見立てのラベルを渡して claim だけを書き直す LLM 呼出しを 1 回足す。
2. 問いの主語 (例: 日本) を落とし、他国の事例を答えにする — 問いが対象国を持つのに新 claim が
   その国に言及しないなら、新 claim を採らず前回 claim を保持する。

国の判定は既存の SSoT を使う (日本 = ``japan_claim_relevance``、国 = ``nations_in_text``
= config/cti/countries.yaml)。複製辞書は持たない。LLM 失敗は例外にせず従来どおり保存させる。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from pydantic import BaseModel

from src.logging_config import get_logger

if TYPE_CHECKING:
    from src.assessment.situation_store import RevisionRow
    from src.synthesis.grounded.estimate import KeyJudgment
    from src.tools.llm_client import LLMClient

_log = get_logger(__name__)

REWRITE_FLAG_ENV = "LEDGER_CLAIM_REWRITE_ON_FLIP"
SUBJECT_GATE_ENV = "LEDGER_CLAIM_SUBJECT_GATE"
DIRECTION_GATE_ENV = "LEDGER_CLAIM_DIRECTION_GATE"
_TEMPERATURE = 0.2
_MAX_TOKENS = 600
_MAX_EVIDENCE_SHOWN = 4
_EXCERPT_CHARS = 120
_JAPAN = "JP"


# claim に混ざる台帳内部の文 (新着・期間・記事・ソースへの言及)。答えは問いの主語について
# 述べるもので、評価の根拠は implication / missing_evidence に書く。「直接証拠は観測されて
# いない」等の正当な表現は含まない語だけで組む (広い「証拠は」は使わない)。
_INTERNAL_CLAIM_RE = re.compile(
    r"今回の新着|新着ソース|新着の|新着で|新着証拠|新着記事|本期間|今期|今回の観測|記事は|ソースは|経験談"
)


def internal_claim_text(claim: str) -> str:
    """claim に台帳内部の文の語が含まれれば最初の一致語、無ければ空文字。"""
    m = _INTERNAL_CLAIM_RE.search(claim)
    return m.group(0) if m else ""


CLAIM_RESET_PLACEHOLDER = "(前回の答えは破棄済み。問いへの答えを新たに 1 文で書く)"
RESET_FLAG_ENV = "LEDGER_CLAIM_INTERNAL_RESET"


def claim_reset_enabled() -> bool:
    """常設の問いの claim に内部の文が混ざっていたら前回の claim を渡さない (既定 on、0 で無効)。"""
    return os.environ.get(RESET_FLAG_ENV, "1").strip() != "0"


def log_internal_claim(j: KeyJudgment) -> None:
    """記録だけの検査 (shadow)。保存は止めない。混入率を見て関門化を判断する。"""
    term = internal_claim_text(j.claim)
    if term:
        _log.warning("claim_internal_text", situation=j.id, term=term)


class _WireClaim(BaseModel):
    model_config = {"extra": "ignore"}
    claim: str = ""


@dataclass(frozen=True)
class GuardResult:
    """関門・書き直しを通した判定と、delta_note に足す注記 (無ければ空)。"""

    judgment: KeyJudgment
    notes: tuple[str, ...] = ()


def rewrite_enabled() -> bool:
    """flag ``LEDGER_CLAIM_REWRITE_ON_FLIP`` (既定 on、0 で従来どおり)。"""
    return os.environ.get(REWRITE_FLAG_ENV, "1").strip() != "0"


def subject_gate_mode() -> str:
    """``LEDGER_CLAIM_SUBJECT_GATE`` (既定 shadow)。未知の値は shadow として扱う。

    shadow = 発火を注記とログに残すだけで新 claim を採る。既定を shadow にした理由: 導入時
    (2026-10-12) の過去 30 日で、昇格した閾値型の問いは改訂の 6〜8 割が日本を明記していなかった
    (事象用のプロンプトで評価されていた期間)。問い用のプロンプトに切り替えた後の発火率を
    見てから on にする — いきなり on だと結論の文が長期間固まる。
    """
    mode = os.environ.get(SUBJECT_GATE_ENV, "shadow").strip().lower()
    return mode if mode in ("on", "shadow", "off") else "shadow"


def question_subject_nations(question: str) -> frozenset[str]:
    """問いが明示する対象国 (ISO2)。日本が出てくる問いは日本を対象とする (運用の守る側)。

    対象国を持たない問いは空集合 = 関門は何もしない。
    """
    from src.cti.nation_gazetteer import nations_in_text

    nations = nations_in_text(question)
    return frozenset({_JAPAN}) if _JAPAN in nations else nations


def claim_mentions_subject(claim: str, subjects: frozenset[str]) -> bool:
    """claim が対象国のいずれかに言及するか (日本は japan_relevance の SSoT)。"""
    from src.cti.japan_relevance import japan_claim_relevance
    from src.cti.nation_gazetteer import nations_in_text

    if _JAPAN in subjects and japan_claim_relevance(claim, ()) == "party":
        return True
    return bool(subjects - {_JAPAN} & nations_in_text(claim))


def apply_subject_gate(
    j: KeyJudgment, prev: RevisionRow | None, question: str
) -> tuple[KeyJudgment, str]:
    """問いの主語を落とした新 claim は採らず前回 claim を保持する。返り値 = (判定, 注記)。"""
    mode = subject_gate_mode()
    subjects = question_subject_nations(question) if question and mode != "off" else frozenset()
    if not subjects or claim_mentions_subject(j.claim, subjects):
        return j, ""
    if prev is None:
        return j, "claim が問いの対象国に言及しない (初回のため採用)"
    if j.claim.strip() == prev.claim.strip():
        return j, ""
    if mode == "shadow":
        _log.warning("claim_subject_gate_shadow", situation=j.id, subjects=sorted(subjects))
        return j, "claim が問いの対象国に言及しない (記録のみ)"
    _log.warning("claim_subject_gate_held", situation=j.id, subjects=sorted(subjects))
    return replace(j, claim=prev.claim), "claim が問いの対象国に言及せず前回を保持"


# ---- 見立ての向きの関門 (2026-11) ----
# 反転確定した新しい見立てが「変化があった」側 (悪化・改善・段階が上がった) なのに、claim が
# 「証拠は乏しい・観測されていない・据え置き」とその見立てを否定する文になる不具合の検出。
# 仮説 id は ``synthesis.grounded.hypotheses`` の SSoT (TREND_CORE / THRESHOLD_CORE) を参照する
# (tests が id の実在を固定)。「変化なし」側 (trend_flat 等) と原因を問う仮説は対象外。
_DENY_COMMON = (
    r"証拠(?:は|が|も)(?:乏しい|乏しく|ない|なく|不足|見られ|確認でき|得られ)"
    r"|観測(?:されて(?:い)?(?:ない|おらず)|されなかった|されず)"
    r"|確認(?:されて(?:い)?(?:ない|おらず)|されなかった|されず)"
    r"|追加されていない|据え置(?:き|く)|据置|変わらない|変化(?:は|が)?(?:ない|なし|見られ)"
)
# 否定の文脈に包まれた「と判断する直接的な証拠は乏しい」型。肯定語の判定から外す。
# 「悪化していることを示す直接的な証拠は乏しい」(出力監査 11-28 P15、見立て悪化と食い違う
# 据え置きの文を見落としていた) も同じ型。
_DENIED_ASSERTION_RE = re.compile(
    r"[^、。]{0,25}(?:と判断する|と言える|と評価する|と見る|ことを示す)(?:だけの|に足る)?"
    r"(?:直接的な|確かな|十分な|明確な)?(?:証拠|根拠)(?:は|も)(?:乏しい|乏しく|ない|なく|不足)"
)


@dataclass(frozen=True)
class _Direction:
    """見立ての向き 1 つ分: 否定語 (共通の語に足す) と肯定語、再試行で渡す一文。"""

    deny_extra: str
    affirm: str
    hint: str


_DIRECTIONS: dict[str, _Direction] = {
    "trend_worsening": _Direction(
        deny_extra=r"横ばい|変動の範囲内|悪化(?:して(?:い)?ない|とは言えない|を示す[^、。]{0,20}(?:ない|乏しい))",
        affirm=r"悪化(?:の傾向|傾向)?(?:にある|している|しつつある|が(?:進|続|確認))"
        r"|悪化と(?:判断|評価)|強まって|拡大して|増加(?:して|傾向)",
        hint="悪化していると読める文にする (据え置き・証拠不足の文にしない)",
    ),
    "trend_improving": _Direction(
        deny_extra=r"横ばい|変動の範囲内|改善(?:して(?:い)?ない|とは言えない)",
        affirm=r"改善(?:の傾向|傾向)?(?:にある|している|しつつある|が(?:進|続|確認))"
        r"|改善と(?:判断|評価)|弱まって|低下して|減少(?:して|傾向)",
        hint="改善している (弱まっている) と読める文にする (据え置き・証拠不足の文にしない)",
    ),
    "threshold_crossed": _Direction(
        deny_extra=r"平時の(?:変動|水準|範囲)(?:内|の内側|にとどま|の範囲)|変動の範囲内|"
        r"[越超]えて(?:い)?ない|上がったとは言えない|段階(?:は|に)(?:変わら|達し)ない",
        affirm=r"段階が上がっ|(?:水準|閾値)を(?:遥かに)?[越超]え|質的に(?:異なる|新しい)段階|質的変化"
        r"|(?:新たな|次の)段階(?:に入|へ)",
        hint="平時の水準を越えた (段階が上がった) と読める文にする (平時内・据え置きの文にしない)",
    ),
}


def direction_gate_mode() -> str:
    """``LEDGER_CLAIM_DIRECTION_GATE`` (既定 shadow)。未知の値は shadow として扱う。

    shadow = 食い違いをログと注記に残すだけで新 claim を採る。on = 1 回だけ向きを渡して書き直し、
    なお食い違えば前回 claim を保持する。off = 何もしない。
    """
    mode = os.environ.get(DIRECTION_GATE_ENV, "shadow").strip().lower()
    return mode if mode in ("on", "shadow", "off") else "shadow"


@dataclass(frozen=True)
class _NullDirection:
    """「変化なし」側の見立て: claim が変化を肯定する語 (contra) を含み、変化なしを保つ語 (keep)
    を含まないとき食い違い。"""

    contra: str
    keep: str
    hint: str


_NOT_ASSERTED_RE = re.compile(r"[^、。]{0,25}とは(?:言えない|いえない|認められない|判断できない)")

_NULL_DIRECTIONS: dict[str, _NullDirection] = {
    "trend_flat": _NullDirection(
        contra=r"悪化(?:の傾向|傾向)?(?:は維持|にある|している|しており|しつつある|が(?:進|続|確認))|悪化と(?:判断|評価)",
        keep=r"横ばい|変動の範囲内|大きな変化は|趨勢(?:と呼べる)?[^、。]{0,6}ない",
        hint="横ばい (変動の範囲内で趨勢と呼べる変化はない) と読める文にする (悪化と断定しない)",
    ),
    "threshold_within_normal": _NullDirection(
        contra=r"段階が上がっ|(?:水準|閾値)を(?:遥かに)?[越超]え(?:た|て(?:い)?る)|質的に(?:異なる|新しい)段階",
        keep=r"平時の(?:変動|水準|範囲)|変動の範囲内|[越超]えて(?:い)?ない",
        hint="平時の変動内 (水準を越えていない) と読める文にする (段階が上がったと断定しない)",
    ),
}


def direction_conflict(hypothesis_id: str, claim: str) -> str:
    """claim が見立ての向きと食い違うなら最初の該当語、さもなくば空文字。

    変化側の見立て = 否定語を含み肯定語を含まない / 変化なし側の見立て = 変化を肯定する語を含み
    変化なしを保つ語を含まない。
    """
    if not claim.strip():
        return ""
    stripped = _DENIED_ASSERTION_RE.sub("", claim)
    n = _NULL_DIRECTIONS.get(hypothesis_id)
    if n is not None:
        stripped = _NOT_ASSERTED_RE.sub("", stripped)
        hit = re.search(n.contra, stripped)
        return hit.group(0) if hit and not re.search(n.keep, stripped) else ""
    d = _DIRECTIONS.get(hypothesis_id)
    if d is None:
        return ""
    denial = re.search(f"{_DENY_COMMON}|{d.deny_extra}", claim)
    if denial is None or re.search(d.affirm, stripped):
        return ""
    return denial.group(0)


def direction_hint(hypothesis_id: str) -> str:
    """書き直しのプロンプトへ渡す、見立ての向きの一文 (対象外の見立ては空)。"""
    d = _DIRECTIONS.get(hypothesis_id)
    if d is not None:
        return d.hint
    n = _NULL_DIRECTIONS.get(hypothesis_id)
    return n.hint if n else ""


_logged_stuck: dict[str, str] = {}


def _log_stuck_once_a_day(situation: str, hypothesis: str, term: str) -> None:
    """固着の記録は situation ごとに 1 日 1 回 (プロセス内。日付が変われば再び出す)。"""
    today = datetime.now(UTC).date().isoformat()
    if _logged_stuck.get(situation) == today:
        return
    _logged_stuck[situation] = today
    _log.warning(
        "claim_direction_gate_nonflip", situation=situation, hypothesis=hypothesis, term=term
    )


async def rewrite_claim_for_direction(
    *, llm: LLMClient, j: KeyJudgment, title: str, question: str
) -> str:
    """動いていない見立てと食い違う固着 claim を 1 回書き直す。失敗・空・不正は空文字。"""
    from src.synthesis.grounded.incremental import is_sane_japanese_claim
    from src.synthesis.grounded.passes import _render

    prompt = _render(
        "synthesis/claim_direction_rewrite.j2",
        situation_title=title,
        question=question,
        label=_label(j.leading_hypothesis),
        direction_hint=direction_hint(j.leading_hypothesis),
        confidence=j.confidence,
        current_claim=j.claim,
        evidence=_supporting_excerpts(j),
    )
    try:
        wire = await llm.generate_structured(
            prompt,
            _WireClaim,
            temperature=_TEMPERATURE,
            max_tokens=_MAX_TOKENS,
            think=False,
            max_attempts=1,
        )
    except Exception as e:  # noqa: BLE001 — 台帳更新を止めない
        _log.warning("claim_direction_rewrite_failed", situation=j.id, error=type(e).__name__)
        return ""
    revised = wire.claim.strip()
    if not revised or revised == j.claim.strip() or not is_sane_japanese_claim(revised):
        return ""
    return revised


def _supporting_excerpts(j: KeyJudgment) -> list[str]:
    """見立てを支える証拠の抜粋 (supports・抜粋あり・先頭 4 件)。

    supports が 0 件のときは contradicts (さらに無ければ全抜粋) にフォールバックし、
    claim_rewrite が証拠ゼロで呼ばれて事実補完・留保衝突を起こすのを防ぐ。
    抜粋は ACH が本文から引いた引用なので、向きを渡す書き直し (固着・旗 on の反転) では字数で
    切らずに渡す (途中で切ると引用の意味が変わる)。旗 off の反転の書き直しはプロンプトを
    変えないため従来どおり ``_EXCERPT_CHARS`` で切る。
    """
    supports = [e.excerpt for e in j.evidence if e.polarity == "supports" and e.excerpt]
    if supports:
        return supports[:_MAX_EVIDENCE_SHOWN]
    contras = [e.excerpt for e in j.evidence if e.polarity == "contradicts" and e.excerpt]
    if contras:
        return contras[:_MAX_EVIDENCE_SHOWN]
    return [e.excerpt for e in j.evidence if e.excerpt][:_MAX_EVIDENCE_SHOWN]


def _label(hypothesis_id: str) -> str:
    from src.synthesis.grounded.hypotheses import get_hypothesis

    hyp = get_hypothesis(hypothesis_id)
    return hyp.label if hyp else hypothesis_id


def _render_prompt(
    j: KeyJudgment, prev: RevisionRow, title: str, question: str, *, with_direction: bool = False
) -> str:
    from src.synthesis.grounded.passes import _render

    return _render(
        "synthesis/claim_rewrite.j2",
        situation_title=title,
        question=question,
        prev_label=_label(prev.leading_hypothesis),
        new_label=_label(j.leading_hypothesis),
        direction_hint=direction_hint(j.leading_hypothesis) if with_direction else "",
        confidence=j.confidence,
        prev_claim=prev.claim,
        # 旗 on (向きを渡す) は抜粋を切らない (固着の書き直しと同じ)。旗 off は従来どおり切る
        evidence=_supporting_excerpts(j)
        if with_direction
        else [e[:_EXCERPT_CHARS] for e in _supporting_excerpts(j)],
    )


async def rewrite_claim_on_flip(
    *,
    llm: LLMClient,
    j: KeyJudgment,
    prev: RevisionRow,
    title: str,
    question: str,
    with_direction: bool = False,
) -> str:
    """反転確定後の claim を書き直す。失敗・空・不正・無変化は空文字 (= 従来どおり保存)。"""
    from src.synthesis.grounded.incremental import is_sane_japanese_claim

    try:
        wire = await llm.generate_structured(
            _render_prompt(j, prev, title, question, with_direction=with_direction),
            _WireClaim,
            temperature=_TEMPERATURE,
            max_tokens=_MAX_TOKENS,
            think=False,
            max_attempts=1,
        )
    except Exception as e:  # noqa: BLE001 — 台帳更新を止めない
        _log.warning("claim_rewrite_failed", situation=j.id, error=type(e).__name__)
        return ""
    revised = wire.claim.strip()
    if not revised or revised == prev.claim.strip() or not is_sane_japanese_claim(revised):
        _log.warning("claim_rewrite_rejected", situation=j.id)
        return ""
    return revised


async def apply_direction_gate(
    *,
    llm: LLMClient,
    j: KeyJudgment,
    prev: RevisionRow | None,
    question: str,
    title: str,
    flip_confirmed: bool,
) -> tuple[KeyJudgment, str]:
    """claim が見立ての向きと食い違っていたら (on) 1 回だけ書き直し、なお食い違えば前回 claim を
    保持する (反転・固着の両方)。返り値 = (判定, 注記)。shadow は記録のみ (固着は 1 日 1 回)。"""
    mode = direction_gate_mode()
    if mode == "off" or prev is None:
        return j, ""
    term = direction_conflict(j.leading_hypothesis, j.claim)
    if not term:
        return j, ""
    if mode == "shadow":
        if flip_confirmed:
            _log.warning(
                "claim_direction_gate_shadow",
                situation=j.id,
                hypothesis=j.leading_hypothesis,
                term=term,
            )
            return j, "claim が新しい見立ての向きと食い違う (記録のみ)"
        _log_stuck_once_a_day(j.id, j.leading_hypothesis, term)
        return j, ""
    if flip_confirmed:
        revised = await rewrite_claim_on_flip(
            llm=llm, j=j, prev=prev, title=title, question=question, with_direction=True
        )
    else:  # 見立ては動いていない: 反転用でない専用プロンプトで 1 回
        revised = await rewrite_claim_for_direction(llm=llm, j=j, title=title, question=question)
    if revised and not direction_conflict(j.leading_hypothesis, revised):
        candidate, _ = apply_subject_gate(replace(j, claim=revised), prev, question)
        if candidate.claim == revised:
            _log.warning("claim_direction_gate_retried", situation=j.id, term=term)
            return candidate, "claim が見立ての向きと食い違い、向きを渡して書き直し"
    _log.warning("claim_direction_gate_held", situation=j.id, hypothesis=j.leading_hypothesis)
    return replace(j, claim=prev.claim), "claim が見立ての向きと食い違い前回を保持"


async def guard_claim(
    *,
    llm: LLMClient,
    j: KeyJudgment,
    prev: RevisionRow | None,
    question: str,
    title: str,
    flip_confirmed: bool,
) -> GuardResult:
    """主語の関門 → (反転確定かつ claim 同一なら) 書き直し → 書き直し結果にも関門 → 向きの関門。"""
    result = await _guard_subject_and_rewrite(
        llm=llm, j=j, prev=prev, question=question, title=title, flip_confirmed=flip_confirmed
    )
    j2, note = await apply_direction_gate(
        llm=llm,
        j=result.judgment,
        prev=prev,
        question=question,
        title=title,
        flip_confirmed=flip_confirmed,
    )
    return GuardResult(j2, (*result.notes, note) if note else result.notes)


async def _guard_subject_and_rewrite(
    *,
    llm: LLMClient,
    j: KeyJudgment,
    prev: RevisionRow | None,
    question: str,
    title: str,
    flip_confirmed: bool,
) -> GuardResult:
    """主語の関門 → (反転確定かつ claim 同一なら) 書き直し → 書き直し結果にも関門。"""
    notes: list[str] = []
    j, gate_note = apply_subject_gate(j, prev, question)
    if gate_note:
        notes.append(gate_note)
    log_internal_claim(j)
    if (
        prev is None
        or not flip_confirmed
        or not rewrite_enabled()
        or j.claim.strip() != prev.claim.strip()
    ):
        return GuardResult(j, tuple(notes))
    revised = await rewrite_claim_on_flip(
        llm=llm,
        j=j,
        prev=prev,
        title=title,
        question=question,
        with_direction=direction_gate_mode() == "on",
    )
    if not revised:
        return GuardResult(j, tuple(notes))
    candidate, rewrite_gate = apply_subject_gate(replace(j, claim=revised), prev, question)
    if rewrite_gate:
        notes.append(rewrite_gate)
    if candidate.claim != revised:  # 関門 (on) が書き直しを退けた
        return GuardResult(j, tuple(notes))
    return GuardResult(candidate, (*notes, "結論文を見立て反転に合わせて書き直し"))
