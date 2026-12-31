"""状況総括の「総括」の関門と決定論の文 (旗 SYNTHESIS_OVERALL_ASSESSMENT)。

設計: docs/synthesis_overall_assessment.md §4。LLM の 3 欄 (overall / change / japan) を欄ごとに
次の順で通し、通らなければその欄だけ決定論の文 (``fallback_*``) に置き換える:

1. 空・断定の言い過ぎ (``PATTERN_BANNED``)
2. 長さ (overall・change は 2 文、japan は 1 文、各 240 字。超えたら先頭の文に切る)
3. 固有名詞・数値の裏付け: 文中の名前・数がすべて入力 (``source_corpus``) にあること
4. 増減の語: 「増加・減少」等は、最小件数の決まりを通った比較 (``CountDelta.is_trend``) の向きか、
   常設の問いの答え・理由の文に同じ語があるときだけ。「傾向」は否定 (言えない) と組むときだけ
5. 控えめの語: 増減と呼べる比較が 1 つも無い期間の change は「差は小さい」等の語を必ず含む
6. 確度語を書かない (全体の確度はコードが決め、overall の末尾に付ける — 11-28 の見本で
   n20rd は指示しても確度語を写さず overall が 3/3 で落ちたため、書かせずに付ける形にした)
7. 事案の羅列: 1 欄で事案 (題の主語・固有名) を 3 件以上名指ししたら落とす (総括は並べない)
8. japan は「日本」を含む
9. 役割の分離: overall に前期間との比較 (「前期間」「前週」「前日」) を書いたら落とす (change へ)
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from src.assessment.claim_grounding import extract_terms
from src.assessment.name_relevance import is_usable_name, normalize_name
from src.synthesis.grounded.overall_inputs import CONF_JA, OverallInputs
from src.synthesis.grounded.pattern_gates import grounding_violation, has_banned, split_sentences
from src.synthesis.grounded.patterns import REGION_UNKNOWN

FIELDS = ("overall", "change", "japan")
MAX_SENTENCES: dict[str, int] = {"overall": 2, "change": 2, "japan": 1}
FIELD_MAX_CHARS = 240
#: 1 欄で名指ししてよい事案の数 (これを超えたら羅列として落とす)
MAX_NAMED_CASES = 2
TREND_UP: tuple[str, ...] = ("増加", "増え", "急増", "拡大", "多発", "活発化", "悪化", "高まっ")
TREND_DOWN: tuple[str, ...] = (
    "減少",
    "減っ",
    "減り",
    "減じ",
    "縮小",
    "沈静",
    "鈍化",
    "改善",
    "収ま",
    "低下",
)
TREND_WORD = "傾向"
NEGATION_CUES: tuple[str, ...] = ("言えない", "いえない", "ではない", "見られない", "認められない")
NON_COMPARABLE_HEDGE_WORDS: tuple[str, ...] = (
    "比べない",
    "比較できない",
    "比較しない",
    "長さが違",
    "集計の長さ",
    "記録が無",
    "記録がな",
)
FLAT_COMPARE_WORDS: tuple[str, ...] = ("差は小さ", "同程度", "同数")
HEDGE_WORDS: tuple[str, ...] = (
    *FLAT_COMPARE_WORDS,
    "傾向とは言えない",
    "傾向とはいえない",
    "件数が少な",
    *NON_COMPARABLE_HEDGE_WORDS,
)
JAPAN_WORD = "日本"
#: overall に書かせない前期間との比較の語 (比較は change の役目)
COMPARISON_WORDS: tuple[str, ...] = ("前期間", "前週", "前日")
#: LLM の定性メモに書かせない順位・件数の主張 (件数・順位・比較はコードが確定文で出す)
QUANT_RANK_WORDS: tuple[str, ...] = ("最も多", "最多", "一番多")
_COUNT_RE = re.compile(r"\d+\s*件")
_NOTE_FORBIDDEN_WORDS: tuple[str, ...] = (
    *QUANT_RANK_WORDS,
    *COMPARISON_WORDS,
    *NON_COMPARABLE_HEDGE_WORDS,
    *FLAT_COMPARE_WORDS,
    *TREND_UP,
    *TREND_DOWN,
    TREND_WORD,
)


#: 確度語の言い換え (「後者の確度は低い」など、確度ラベルの完全一致を避けた漏れの抑制)
CONFIDENCE_PARAPHRASE_WORDS: tuple[str, ...] = (
    "確度は高",
    "確度は中",
    "確度は低",
    "確度が高",
    "確度が中",
    "確度が低",
)
#: entity_note のオウム返し判定で取り除く定型語 (主体名の言い換えだけの文を落とす)
_ENTITY_ECHO_BOILERPLATE: tuple[str, ...] = (
    "直近",
    "期間の抽出記録",
    "抽出記録",
    "期間に無かった",
    "期間になかった",
    "に無かった",
    "になかった",
    "無かった",
    "なかった",
    "抽出された",
    "挙がった",
    "挙げられた",
    "出現した",
    "見られた",
    "確認された",
    "今期",
    "主体",
    "手口・製品",
    "手口",
    "製品",
    "新規",
    "再出現",
    "として",
    "などが",
    "等が",
    "など",
    "期間",
    "うち",
)
_ENTITY_ECHO_MIN_REMAIN = 6
_ECHO_PUNCT_RE = re.compile(r"[\s、,・.。()（）「」『』\[\]:：/\-0-9]+")


@dataclass(frozen=True)
class OverallTexts:
    overall: str
    change: str
    japan: str
    #: 全体の確度 (コードが決めた語。overall の末尾に付ける)
    confidence: str = ""
    #: 決定論の文に置き換えた欄と理由 (log・評価用。本文は持たない)
    replaced: dict[str, str] = field(default_factory=dict)
    #: overall の確定文 + 確度ラベルの後ろに添える定性メモ (空可)
    overall_note: str = ""
    #: 構造化 UI 向けに分離保持する検証済み定性メモ (空可)
    entity_note: str = ""
    japan_note: str = ""

    @property
    def overall_with_confidence(self) -> str:
        head = self.overall.strip().rstrip("。")
        base = (
            f"{head} (帰属・見立ての確度中央値: {self.confidence})。"
            if self.confidence
            else _end(head)
        )
        return f"{base}{_end(self.overall_note)}" if self.overall_note.strip() else base

    @property
    def text(self) -> str:
        parts = [self.overall_with_confidence, *(_end(t) for t in (self.change, self.japan))]
        return "".join(p for p in parts if p.strip("。 "))


def _end(text: str) -> str:
    t = text.strip()
    return t if t.endswith("。") else t + "。"


# --- 入力の材料 ---------------------------------------------------------------


def source_corpus(inp: OverallInputs, graph_edge_texts: Sequence[str] = ()) -> list[str]:
    """名前の裏付けに使う入力の文 (事案の題・明細・ラベル・常設の問い・主体と手口・検証済線)。"""
    out = [
        inp.period_label,
        inp.previous_note,
        *inp.s3_cases,
        *inp.japan_cases,
        *inp.s3_details,
        *inp.japan_details,
        *graph_edge_texts,
    ]
    out += [d.label for d in inp.deltas] + [p.label for p in inp.patterns]
    out += [e.label for e in inp.entities]
    for m in inp.standing:
        out += [m.question, m.move, m.reason, m.answer]
    return out


def allowed_numbers(inp: OverallInputs) -> set[int]:
    nums = {inp.standing_total, len(inp.standing), inp.history_windows, inp.japan_s3}
    for d in inp.deltas:
        nums.add(d.current)
        if d.previous is not None:
            nums |= {d.previous, abs(d.current - d.previous)}
    for p in inp.patterns:
        nums |= {p.count, p.s3}
    return nums


# --- 決定論の文 -----------------------------------------------------------------


def fallback_overall(inp: OverallInputs) -> str:
    if inp.total.current == 0:
        return "今期は動いた事案が無かった。"
    known_patterns = [p for p in inp.patterns if p.region != REGION_UNKNOWN]
    if known_patterns:
        max_count = max(p.count for p in known_patterns)
        tops = [p for p in known_patterns if p.count == max_count]
        if len(tops) == 1:
            return (
                f"今期は動いた事案 {inp.total.current} 件のうち、{tops[0].label}が {max_count} 件で"
                "最も多かった。"
            )
        labels = "・".join(p.label for p in tops)
        return (
            f"今期は動いた事案 {inp.total.current} 件のうち、"
            f"{labels}が各 {max_count} 件で多かった。"
        )
    return (
        f"今期は {inp.total.current} 件の事案が動いたが、同じ地域・種別にまとまる動きは無かった。"
    )


def fallback_change(inp: OverallInputs) -> str:
    trends = sorted(
        (d for d in inp.deltas if d.is_trend),
        key=lambda d: -abs(d.current - (d.previous or 0)),
    )[:2]
    if trends:
        parts = [f"{d.label}は {d.previous} 件から {d.current} 件に{d.word}" for d in trends]
        head = "前期間と比べ、" + "、".join(parts) + "した。"
    elif not inp.comparable:
        head = f"{inp.previous_note}。"
    else:
        head = f"前期間 ({inp.total.previous} 件) と比べ件数の差は小さく、傾向とは言えない。"
    # 決定論の文では主体 (アクター・マルウェア・キャンペーン) だけを挙げる。手口・製品の新しさは
    # 7 期間の窓では偶然の出入りが多く (11-28 の見本)、受け皿の文には載せない (LLM の材料には渡す)
    new = [e.label for e in inp.entities if e.status == "new" and e.category == "actor"][:3]
    if new and inp.history_windows:
        names = "・".join(new)
        head += f"直近 {inp.history_windows} 期間の抽出記録に無かった {names} が挙がった。"
    return head


def fallback_japan(inp: OverallInputs) -> str:
    jp_moves = [m for m in inp.standing if m.japan]
    if inp.japan.current:
        text = f"日本では {inp.japan.current} 件の事案が動いた"
        text += f" (うち S3 {inp.japan_s3} 件)" if inp.japan_s3 else ""
    else:
        text = "日本の組織に直接関わる動きは今期の材料に無い"
    if jp_moves:
        m = jp_moves[0]
        conf = f" ({m.confidence})" if m.confidence else ""
        ans = m.answer.strip().rstrip("。")
        head = f"常設の問い「{m.question}」の記録を更新{conf}"
        text += f"。{head}: {ans}" if ans else f"。{head}"
    return text + "。"


FALLBACKS: dict[str, Callable[[OverallInputs], str]] = {
    "overall": fallback_overall,
    "change": fallback_change,
    "japan": fallback_japan,
}


def fallback_texts(inp: OverallInputs, reason: str = "fallback") -> OverallTexts:
    return OverallTexts(
        overall=fallback_overall(inp),
        change=fallback_change(inp),
        japan=fallback_japan(inp),
        confidence="" if inp.total.current == 0 else inp.confidence,
        replaced=dict.fromkeys(FIELDS, reason),
    )


# --- 関門 -----------------------------------------------------------------------


def _trim(text: str, max_sentences: int) -> str:
    sentences = split_sentences(text)
    return "".join(sentences[:max_sentences]) if len(sentences) > max_sentences else text


def trend_violation(text: str, inp: OverallInputs) -> bool:
    """裏付けの無い増減・傾向の語を含めば True。"""
    allowed = inp.trend_directions()
    standing_text = "\n".join(f"{m.answer}\n{m.reason}" for m in inp.standing)
    for words, direction in ((TREND_UP, "up"), (TREND_DOWN, "down")):
        for w in words:
            if w in text and direction not in allowed and w not in standing_text:
                return True
    for sentence in split_sentences(text):
        hedged = any(n in sentence for n in NEGATION_CUES)
        if TREND_WORD in sentence and not inp.has_trend and not hedged:
            return True
    return False


def confidence_violation(text: str) -> bool:
    """確度語 (高確度・中確度・低確度、および「確度は低い」等の言い換え) を含めば True。"""
    return any(c in text for c in CONF_JA.values()) or any(
        w in text for w in CONFIDENCE_PARAPHRASE_WORDS
    )


def _is_redundant_entity_echo(note: str, inp: OverallInputs) -> bool:
    """主体名を列挙して「挙がった」等と繰り返すだけの entity_note なら True。"""
    if not note:
        return False
    rem = note
    for e in sorted(inp.entities, key=lambda x: -len(x.label)):
        if e.label:
            rem = rem.replace(e.label, "")
    for phrase in _ENTITY_ECHO_BOILERPLATE:
        rem = rem.replace(phrase, "")
    rem = _ECHO_PUNCT_RE.sub("", rem)
    return len(rem) < _ENTITY_ECHO_MIN_REMAIN


#: 複数事案の題に共通して出る語を名指しから外す出現題数上限 (point_grounding と同設計)
_GENERIC_TITLE_DF = 3


def _distinct_case_tokens(title: str) -> tuple[str, ...]:
    """題から一般語・国名・複合一般語を除いた固有名詞候補 (重複なし、出現順)。"""
    out: list[str] = []
    for raw in extract_terms(title):
        if len(raw) >= 2 and is_usable_name(normalize_name(raw)):
            out.append(raw)
    return tuple(dict.fromkeys(out))


def named_case_count(text: str, inp: OverallInputs) -> int:
    """文が名指しした事案の数 (一般語と高頻度語を除いた固有語が出る題の数)。"""
    titles = list(dict.fromkeys((*inp.s3_cases, *inp.japan_cases)))
    per_title = [_distinct_case_tokens(t) for t in titles]
    df = Counter(n for ns in per_title for n in ns)
    hit: set[str] = set()
    for names in per_title:
        specific = [n for n in names if df[n] < _GENERIC_TITLE_DF]
        if specific and any(n in text for n in specific):
            hit.add(specific[0])  # 同じ事案の別の題 (S3 と日本の両方に載る) を 1 件に数える
    return len(hit)


def gate_one(
    name: str,
    raw: str,
    inp: OverallInputs,
    *,
    graph_edge_texts: Sequence[str] = (),
) -> tuple[str | None, str]:
    """1 欄を通す。(通った文 or None, 落とした理由)。"""
    text = (raw or "").strip()
    if not text:
        return None, "empty"
    if has_banned(text):
        return None, "banned"
    text = _trim(text, MAX_SENTENCES[name])
    if len(text) > FIELD_MAX_CHARS:
        return None, "length"
    corpus = source_corpus(inp, graph_edge_texts=graph_edge_texts)
    if grounding_violation(text, corpus, {str(n) for n in allowed_numbers(inp)}):
        return None, "grounding"
    if trend_violation(text, inp):
        return None, "trend"
    if name == "change" and not inp.comparable:
        if any(w in text for w in FLAT_COMPARE_WORDS) or not any(
            h in text for h in NON_COMPARABLE_HEDGE_WORDS
        ):
            return None, "hedge"
    elif name == "change" and not inp.has_trend and not any(h in text for h in HEDGE_WORDS):
        return None, "hedge"
    if confidence_violation(text):
        return None, "confidence"
    if named_case_count(text, inp) > MAX_NAMED_CASES:
        return None, "listing"
    if name == "japan" and JAPAN_WORD not in text:
        return None, "japan"
    if name == "overall" and any(w in text for w in COMPARISON_WORDS):
        return None, "comparison_in_overall"
    # AN-13 G8: 状況総括の識別子検査 (SYNTHESIS_IDENTIFIER_CHECK=shadow)
    from src.content_gates.generation_checks import (
        SPEC_SYNTHESIS_IDENTIFIER,
        synthesis_identifier_hits,
    )
    from src.content_gates.record import record_failure, record_hits
    from src.content_gates.spec import check_mode

    _si_mode = check_mode(SPEC_SYNTHESIS_IDENTIFIER)
    if _si_mode != "0":
        try:
            _si_hits = synthesis_identifier_hits(text, "\n".join(corpus), field_name=name)
            record_hits(SPEC_SYNTHESIS_IDENTIFIER, "", _si_hits, applied=_si_mode == "1")
            if _si_mode == "1" and _si_hits:
                return None, "identifier"
        except Exception as _exc:  # noqa: BLE001 — M13
            record_failure(SPEC_SYNTHESIS_IDENTIFIER, _exc)
    return text, ""


NOTE_MAX_SENTENCES: dict[str, int] = {"overall": 2, "change": 1, "japan": 1}
NOTE_MAX_CHARS: dict[str, int] = {"overall": 340, "change": 240, "japan": 240}
_TRAILING_CONF_CLAUSE_RE = re.compile(
    r"(?:だが|が|ものの)?[、,\s]*(?:ただし|なお)?(?:前者|後者|これ|それ|本件|当該)?の?"
    r"確度は(?:高|中|低)い(?:とみられる|とされる|模様|状態)?[。.\s]*$"
)


def _strip_trailing_confidence_clause(text: str) -> str:
    """末尾に添えられただけの確度言い換え節を除去し、有用な含意文全体が消えるのを防ぐ。"""
    cleaned = _TRAILING_CONF_CLAUSE_RE.sub("", text).strip()
    if cleaned and cleaned != text and not cleaned.endswith("。"):
        cleaned += "。"
    return cleaned


def gate_note(
    name: str,
    raw: str,
    inp: OverallInputs,
    *,
    graph_edge_texts: Sequence[str] = (),
) -> tuple[str, str]:
    """定性メモ (コード確定文の後ろに添える 0〜2 文 / change・japan は 0〜1 文) を通す。

    件数・順位・前期間比較・増減語・確度語をすべてコード側へ分離することで、
    5/6 件矛盾 (w3)・比較不能誤記 (w10/w11)・最多誤り (w13) を構造的に防ぐ (2026-12-25)。
    空文字は「添える定性メモなし」として正常に受け入れる。
    """
    text = (raw or "").strip()
    if not text:
        return "", ""
    if has_banned(text):
        return "", "banned"
    text = _trim(text, NOTE_MAX_SENTENCES.get(name, 1))
    if len(text) > NOTE_MAX_CHARS.get(name, FIELD_MAX_CHARS):
        return "", "length"
    if grounding_violation(
        text,
        source_corpus(inp, graph_edge_texts=graph_edge_texts),
        {str(n) for n in allowed_numbers(inp)},
    ):
        return "", "grounding"
    if _COUNT_RE.search(text) or any(w in text for w in _NOTE_FORBIDDEN_WORDS):
        return "", "quant"
    if confidence_violation(text):
        stripped = _strip_trailing_confidence_clause(text)
        if not stripped or confidence_violation(stripped):
            return "", "confidence"
        text = stripped
    if named_case_count(text, inp) > MAX_NAMED_CASES:
        return "", "listing"
    if name == "japan" and JAPAN_WORD not in text:
        return "", "japan"
    if name == "change" and _is_redundant_entity_echo(text, inp):
        return "", "echo"
    return text, ""


def _join_lead_and_note(lead: str, note: str) -> str:
    return f"{_end(lead)}{_end(note)}" if note else lead


def gate_overall(
    overall: str,
    change: str,
    japan: str,
    inp: OverallInputs,
    *,
    graph_edge_texts: Sequence[str] = (),
) -> OverallTexts:
    """コード確定文 (件数・順位・前期間比・日本の件数) + 検証済みの定性メモを組む。"""
    raw = {"overall": overall, "change": change, "japan": japan}
    notes: dict[str, str] = {}
    replaced: dict[str, str] = {}
    for name in FIELDS:
        note, reason = gate_note(name, raw[name], inp, graph_edge_texts=graph_edge_texts)
        notes[name] = note
        if reason:
            replaced[name] = reason
    return OverallTexts(
        overall=fallback_overall(inp),
        change=_join_lead_and_note(fallback_change(inp), notes["change"]),
        japan=_join_lead_and_note(fallback_japan(inp), notes["japan"]),
        confidence="" if inp.total.current == 0 else inp.confidence,
        replaced=replaced,
        overall_note=notes["overall"],
        entity_note=notes["change"],
        japan_note=notes["japan"],
    )


__all__ = [
    "FIELDS",
    "OverallTexts",
    "allowed_numbers",
    "fallback_texts",
    "gate_note",
    "gate_one",
    "gate_overall",
    "source_corpus",
    "trend_violation",
]
