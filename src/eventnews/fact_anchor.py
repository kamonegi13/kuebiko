"""事象ニュースの anchor (原文の逐語の抜き書き) と、その関門 (n20 T5、旗 ``FACT_ANCHOR``)。

設計: data/eval/n20_s26_design_2026_10_29.md §2.2「事象ニュース」。facts・caveats・discrepancies の
各行に、出典 [N] の原文から 20〜120 字の逐語 ``anchor`` を書かせ、コードで検査する:

1. anchor が [N] の本文 (プロンプトで見せた範囲) に実在する — 無ければ行を落とす (出典ずれ)
2. anchor に留保語があれば text にも留保・帰属の語がある — 無ければ 1 回作り直し、だめなら落とす
3. text の数値 (2 桁以上・小数・版番号・桁の語つき) が同じ [N] の本文 (見せた範囲) に在る —
   無ければ落とす (版の上限・件数の取り違えの捕捉)。月名・数詞・桁の語は正規化してから照合
   (H3 (a)、11-05 利用者判断で anchor 内から本文へ緩めた)。discrepancies は反対側の記事の数値も通す

anchor は**表示しない・保存しない** (関門を通した後に ``to_plain`` で捨てる)。教師の
completion だけは anchor つきの形 (``AnchorGateResult.anchored``、``anchored_completion``)。
転載を防ぐ関門
(``verbatim.py``) は text にだけ当たり、anchor には当たらない (anchor はここで消えるため)。
純粋関数のみ (LLM を呼ばない)。

固有名詞の照合 (設計の ③ の後半) は ``entity_grounding`` (旗 ``EVENTNEWS_ENTITY_GATE``) が担う:
``entity_gate`` を渡したときだけ ``entity_unsupported`` / ``entity_far_from_anchor`` を足す
(渡さなければ従来と同一。教師の completion の経路 ``anchored_completion`` は渡さない)。

eventnews-v8 (旗 ``EVENTNEWS_SUBJECT_SCHEMA``) は行ごとに ``subject`` を持つ形
(``SubjectFactItem`` / ``SubjectEventNewsDraft``) で、``subject_gate`` を渡したときだけ
``subject_gate.subject_findings`` の違反 (subject_unsupported / subject_far_from_anchor /
subject_mismatch) を足す。subject も anchor と同じく表示・保存しない (``to_plain`` で捨てる)。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field, GetJsonSchemaHandler
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema

from src.assessment.evidence_verify import normalize_for_match
from src.eventnews.entity_grounding import EntityGate, entity_findings
from src.eventnews.models import (
    CAVEATS_MAX,
    DISCREPANCIES_MAX,
    FACTS_MAX,
    KEY_POINTS_MAX,
    UNKNOWNS_MAX,
    EventNewsDraft,
    FactItem,
)
from src.eventnews.subject_gate import SUBJECT_KINDS, subject_findings
from src.tools.llm_schema import require_all_properties

#: anchor の長さ (字)。学習の関門 (scripts/sft_gate_n20_schemas.py) と同じ値。
ANCHOR_MIN_CHARS = 20
ANCHOR_MAX_CHARS = 120
ANCHORED_SECTIONS: tuple[str, ...] = ("facts", "caveats", "discrepancies")

#: 原文側の留保語 (anchor に在れば text に留保・帰属が要る)。英語は語の境界で照合する。
#: may / might / could は小文字だけ (月名の May を拾わない)。
_HEDGE_EN = re.compile(
    r"\b(?:(?i:allegedly|reportedly|purportedly|claim(?:s|ed)?|suspected|believed|likely|"
    r"possibly|appears?|unconfirmed|not (?:been )?confirmed|according to)|may|might|could)\b"
)
_HEDGE_JA: tuple[str, ...] = (
    "とされ",
    "とみられ",
    "見られ",
    "可能性",
    "疑い",
    "主張",
    "によると",
    "未確認",
    "推定",
    "恐れ",
    "報じ",
)
#: text 側で留保・帰属とみなす語 (日本語の生成文 + 英語の生成文の両方)
_CARRY_JA: tuple[str, ...] = (
    *_HEDGE_JA,
    "としている",
    "と述べ",
    "伝え",
    "指摘",
    "確認されていない",
    "示唆",
    "模様",
    "見込み",
    "という",
)
_ID_TOKEN = re.compile(r"\{I\d+\}")
#: 数値 (桁区切り・小数・版番号) + 任意の桁の語。数詞・桁の語は照合の前に数値へ畳む。
_SCALED_NUMBER = re.compile(
    r"(\d+(?:[.,]\d+)*)(?:\s*(thousand|million|billion|trillion|[千万億兆百]))?",
    re.IGNORECASE,
)
_SCALES: dict[str, int] = {
    "thousand": 10**3,
    "million": 10**6,
    "billion": 10**9,
    "trillion": 10**12,
    "百": 10**2,
    "千": 10**3,
    "万": 10**4,
    "億": 10**8,
    "兆": 10**12,
}
_MONTHS: dict[str, int] = {
    name: i
    for i, names in enumerate(
        (
            ("january", "jan"),
            ("february", "feb"),
            ("march", "mar"),
            ("april", "apr"),
            ("may",),
            ("june", "jun"),
            ("july", "jul"),
            ("august", "aug"),
            ("september", "sept", "sep"),
            ("october", "oct"),
            ("november", "nov"),
            ("december", "dec"),
        ),
        start=1,
    )
    for name in names
}
_MONTH_RE = re.compile(
    r"\b(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\b\.?", re.IGNORECASE
)
_NUMBER_WORDS: dict[str, int] = {
    w: i
    for i, w in enumerate(
        [
            "zero",
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
            "thirteen",
            "fourteen",
            "fifteen",
            "sixteen",
            "seventeen",
            "eighteen",
            "nineteen",
            "twenty",
        ]
    )
} | {
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
    "hundred": 100,
    "dozen": 12,
}
_TENS_WORDS = "twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
_ONES_WORDS = "one|two|three|four|five|six|seven|eight|nine"
#: 複合 (twenty-five / three hundred / two hundred and fifty) を単語より先に畳む
_COMPOUND_NUMBER_RE = re.compile(
    rf"\b(?:(?P<tens>{_TENS_WORDS})[-\s](?P<ones>{_ONES_WORDS})"
    rf"|(?P<mult>{_ONES_WORDS}|ten|eleven|twelve)\s+hundred(?:\s+(?:and\s+)?(?P<rest>(?:{_TENS_WORDS})(?:[-\s](?:{_ONES_WORDS}))?|{_ONES_WORDS}|ten|eleven|twelve))?)\b",
    re.IGNORECASE,
)
_NUMBER_WORD_RE = re.compile(r"\b(" + "|".join(_NUMBER_WORDS) + r")\b", re.IGNORECASE)


def _word_value(phrase: str) -> int:
    return sum(_NUMBER_WORDS[w.lower()] for w in re.split(r"[-\s]+", phrase.strip()) if w)


def _fold_compound(m: re.Match[str]) -> str:
    if m.group("tens"):
        return str(_NUMBER_WORDS[m.group("tens").lower()] + _NUMBER_WORDS[m.group("ones").lower()])
    value = _NUMBER_WORDS[m.group("mult").lower()] * 100
    if m.group("rest"):
        value += _word_value(m.group("rest"))
    return str(value)


#: これ未満の桁の整数は照合しない (「3 件」「5 日」は表記の揺れが大きく照合に向かない)
_NUMBER_MIN_DIGITS = 2


#: 日本語の桁の語を重ねた数 (1万6000 / 2億1,770万 / 3 億 5000 万 2000)。上位の桁から順に並ぶものだけ
_JA_COMPOUND_RE = re.compile(
    r"(?<![\d.,])((?:\d[\d,]*(?:\.\d+)?\s?[兆億万]\s?){1,3}\d[\d,]*(?:\.\d+)?(?:\s?[兆億万千])?)"
)
_JA_PART_RE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s?([兆億万千]?)")
_JA_ORDER = {"兆": 4, "億": 3, "万": 2, "千": 1, "": 0}
#: 桁の語を後ろの数だけに付けた範囲 (3 to 7 million / 3-7 million / 3〜7 億)。
#: 原文の側で前の数にも桁の語を掛けた値を足す
_SHARED_SCALE_RANGE_RE = re.compile(
    r"(\d+(?:[.,]\d+)*)\s*(?:to|-|–|—|~|〜|～|and|or)\s*\d+(?:[.,]\d+)*\s*"
    r"(thousand|million|billion|trillion|[千万億兆])",
    re.IGNORECASE,
)


def _fold_ja_compound(m: re.Match[str]) -> str:
    parts = _JA_PART_RE.findall(m.group(1))
    orders = [_JA_ORDER[u] for _, u in parts]
    if len(parts) < 2 or any(a <= b for a, b in zip(orders, orders[1:], strict=False)):
        return m.group(0)
    total = Decimal(0)
    for num, unit in parts:
        try:
            total += Decimal(num.replace(",", "")) * _SCALES.get(unit, 1)
        except InvalidOperation:
            return m.group(0)
    last_num, last_unit = parts[-1]
    if not last_unit and Decimal(last_num.replace(",", "")) >= _SCALES[parts[-2][1]]:
        return m.group(0)
    return f" {int(total) if total == total.to_integral_value() else total} "


def _fold_number_text(text: str) -> str:
    """照合の前の正規化: NFKC・識別子の番号を除く・英語の月名と数詞を数字へ・日本語の桁の語を
    重ねた数を 1 つの数へ (1万6000 → 16000)。"""
    folded = unicodedata.normalize("NFKC", _ID_TOKEN.sub(" ", text or ""))
    folded = _MONTH_RE.sub(lambda m: f" {_MONTHS[m.group(1).lower()]} ", folded)
    folded = _COMPOUND_NUMBER_RE.sub(_fold_compound, folded)
    folded = _NUMBER_WORD_RE.sub(lambda m: str(_NUMBER_WORDS[m.group(1).lower()]), folded)
    return _JA_COMPOUND_RE.sub(_fold_ja_compound, folded)


def _canonical(token: str, scale: int) -> str | None:
    """数値の正規形 (桁の語を掛けた値)。版番号 (点が 2 つ以上) はそのままの字面。"""
    if token.count(".") > 1:
        return token if scale == 1 else None
    try:
        value = Decimal(token) * scale
    except InvalidOperation:
        return None
    if value == value.to_integral_value():
        return str(int(value))
    return format(value.normalize(), "f")


def numeric_values(text: str, *, checked_only: bool) -> set[str]:
    """text の数値の正規形の集合。

    ``checked_only`` (text 側) は照合の対象 (2 桁以上・小数・版番号・桁の語つき) だけを返す。
    原文側 (``False``) は桁の語を掛けた値と掛けない字面の両方を返す (寛容側)。
    """
    out: set[str] = set()
    for m in _SCALED_NUMBER.finditer(_fold_number_text(text)):
        token = m.group(1).replace(",", "")
        word = (m.group(2) or "").lower()
        scale = _SCALES.get(word, 1)
        digits = token.replace(".", "")
        if checked_only and not ("." in token or len(digits) >= _NUMBER_MIN_DIGITS or scale > 1):
            continue
        canon = _canonical(token, scale)
        if canon is not None:
            out.add(canon)
        if not checked_only and scale > 1:
            raw = _canonical(token, 1)
            if raw is not None:
                out.add(raw)
    if not checked_only:
        for m in _SHARED_SCALE_RANGE_RE.finditer(_fold_number_text(text)):
            canon = _canonical(m.group(1).replace(",", ""), _SCALES[m.group(2).lower()])
            if canon is not None:
                out.add(canon)
    return out


class AnchoredFactItem(BaseModel):
    """``FactItem`` + ``anchor``。欄の並びと意味は ``FactItem`` と同じ (anchor を最後に足す)。

    全欄必須 (既定値なし): 構造化出力の schema も全欄 required で、教師の completion の
    正規形 (``completion_json``) は常に 5 欄を持つ。caveats・discrepancies の
    ``paragraph`` / ``section`` は表示に使わないが、v6 の保存形 (FactItem の既定) と同じ
    ``1`` / ``"what"`` を書く (テンプレートの例も同じ)。
    """

    model_config = ConfigDict(frozen=True)

    text: str
    source_index: int
    paragraph: int
    section: str
    anchor: str

    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        return require_all_properties(dict(handler(core_schema)))

    def to_plain(self) -> FactItem:
        return FactItem(
            text=self.text,
            source_index=self.source_index,
            paragraph=self.paragraph,
            section=self.section,
        )


class SubjectFactItem(AnchoredFactItem):
    """eventnews-v8 の行: ``AnchoredFactItem`` + ``subject`` (anchor の後に置く)。

    ``subject`` = その行で言う・する・受ける主体の原文の表記 / ``"[記事]"`` (記事・媒体自身) /
    ``""`` (主体なし)。表示・保存しない (``to_plain`` は ``FactItem`` を返し subject を捨てる)。
    """

    subject: str


class AnchoredEventNewsDraft(BaseModel):
    """eventnews-v7 の構造化出力。``EventNewsDraft`` と同じ欄 + 行ごとの anchor。"""

    model_config = ConfigDict(frozen=True)

    headline: str
    bluf: str
    key_points: list[str] = Field(
        default_factory=list, json_schema_extra={"maxItems": KEY_POINTS_MAX}
    )
    facts: list[AnchoredFactItem] = Field(
        default_factory=list, json_schema_extra={"maxItems": FACTS_MAX}
    )
    discrepancies: list[AnchoredFactItem] = Field(
        default_factory=list, json_schema_extra={"maxItems": DISCREPANCIES_MAX}
    )
    caveats: list[AnchoredFactItem] = Field(
        default_factory=list, json_schema_extra={"maxItems": CAVEATS_MAX}
    )
    unknowns: list[str] = Field(default_factory=list, json_schema_extra={"maxItems": UNKNOWNS_MAX})

    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        return require_all_properties(dict(handler(core_schema)))


class SubjectEventNewsDraft(AnchoredEventNewsDraft):
    """eventnews-v8 の構造化出力。v7 と同じ欄で、3 欄の行が ``SubjectFactItem``。"""

    # 欄の型を v8 の行に絞る (list は不変なので mypy は上書きを不整合とみなすが、pydantic の
    # 欄の再宣言としては正しい。読み手は基底の AnchoredFactItem として扱ってよい)
    facts: list[SubjectFactItem] = Field(  # type: ignore[assignment]
        default_factory=list, json_schema_extra={"maxItems": FACTS_MAX}
    )
    discrepancies: list[SubjectFactItem] = Field(  # type: ignore[assignment]
        default_factory=list, json_schema_extra={"maxItems": DISCREPANCIES_MAX}
    )
    caveats: list[SubjectFactItem] = Field(  # type: ignore[assignment]
        default_factory=list, json_schema_extra={"maxItems": CAVEATS_MAX}
    )


def completion_json(draft: AnchoredEventNewsDraft) -> str:
    """教師の completion の正規形 (1 つに固定): ``model_dump_json`` (欄はモデルの定義順・
    非 ASCII はそのまま)。本番の body_json (``EventNewsDraft.model_dump_json``) と同じ流儀。"""
    return draft.model_dump_json()


@dataclass(frozen=True)
class AnchorIssue:
    """1 行の違反。kind = anchor_length / anchor_not_found / hedge_dropped / number_unsupported /
    entity_unsupported / entity_far_from_anchor / subject_unsupported / subject_far_from_anchor /
    subject_mismatch。``detail`` は帰属・主体の違反の分類だけ (本文なし)。"""

    section: str
    position: int
    kind: str
    detail: str = ""


@dataclass(frozen=True)
class AnchorGateResult:
    """関門を通した後の draft (anchor を捨てた本番の形)、anchor つきの同じ行、見つけた違反。"""

    draft: EventNewsDraft
    anchored: AnchoredEventNewsDraft
    issues: tuple[AnchorIssue, ...]
    dropped: int

    @property
    def hedge_issues(self) -> int:
        return sum(1 for i in self.issues if i.kind == "hedge_dropped")


def _anchor_found(anchor: str, source_index: int, texts: Mapping[int, str]) -> bool:
    """anchor が出典 [N] の見せた本文に在るか。出典 0 (不在の主張) はいずれかの本文。"""
    needle = normalize_for_match(anchor)
    if not needle:
        return False
    if source_index in texts:
        return needle in normalize_for_match(texts[source_index])
    if source_index == 0:
        return any(needle in normalize_for_match(t) for t in texts.values())
    return False


def has_hedge(text: str) -> bool:
    """原文側の留保語を含むか (anchor に当てる)。"""
    return bool(_HEDGE_EN.search(text)) or any(m in text for m in _HEDGE_JA)


def carries_hedge(text: str) -> bool:
    """生成文が留保・帰属の語を持つか (text に当てる)。"""
    return bool(_HEDGE_EN.search(text)) or any(m in text for m in _CARRY_JA)


def unsupported_numbers(text: str, source: str) -> set[str]:
    """text の数値 (2 桁以上・小数・版番号・桁の語つき) のうち原文 ``source`` に無いもの。

    照合は正規化の後 (NFKC・桁区切り・英語の月名と数詞・thousand/million/万/億 等の桁の語を
    数値に畳む)。識別子の番号 ``{In}`` は除く。
    """
    return numeric_values(text, checked_only=True) - numeric_values(source, checked_only=False)


def number_source_text(section: str, source_index: int, texts: Mapping[int, str]) -> str:
    """数値の照合範囲。facts・caveats は同じ ``source_index`` の記事の本文 (0 はいずれか)。

    discrepancies はソース間の相違を書く欄なので、反対側の数値も同じ規則で
    (提示したいずれかの記事の本文に在れば通す)。
    """
    if section == "discrepancies" or source_index == 0:
        return "\n".join(texts.values())
    return texts.get(source_index, "")


def line_issues(
    item: AnchoredFactItem,
    texts: Mapping[int, str],
    *,
    section: str = "facts",
    entity_gate: EntityGate | None = None,
    subject_gate: EntityGate | None = None,
    min_anchor: int = ANCHOR_MIN_CHARS,
    max_anchor: int = ANCHOR_MAX_CHARS,
) -> list[str]:
    """1 行の違反の種類 (空 = 通過)。anchor が不正なら他の検査はしない。"""
    return [
        kind
        for kind, _ in _line_findings(
            item,
            texts,
            section,
            entity_gate,
            subject_gate,
            min_anchor=min_anchor,
            max_anchor=max_anchor,
        )
    ]


def _line_findings(
    item: AnchoredFactItem,
    texts: Mapping[int, str],
    section: str,
    entity_gate: EntityGate | None,
    subject_gate: EntityGate | None = None,
    *,
    min_anchor: int = ANCHOR_MIN_CHARS,
    max_anchor: int = ANCHOR_MAX_CHARS,
) -> list[tuple[str, str]]:
    """(kind, detail) の並び。帰属の検査は ``entity_gate``、主体の検査は ``subject_gate``
    (かつ行が ``SubjectFactItem``) を渡したときだけ。"""
    anchor = item.anchor.strip()
    if not min_anchor <= len(anchor) <= max_anchor:
        return [("anchor_length", "")]
    if not _anchor_found(anchor, item.source_index, texts):
        return [("anchor_not_found", "")]
    out: list[tuple[str, str]] = []
    if has_hedge(anchor) and not carries_hedge(item.text):
        out.append(("hedge_dropped", ""))
    if unsupported_numbers(item.text, number_source_text(section, item.source_index, texts)):
        out.append(("number_unsupported", ""))
    if entity_gate is not None:
        found = entity_findings(
            item.text, anchor, item.source_index, texts, entity_gate, section=section
        )
        # 1 行に同じ種類が複数あっても 1 件 (行を落とす単位で数える)。分類は最初のもの
        firsts: dict[str, str] = {}
        for f in found:
            firsts.setdefault(f.kind, f.detail)
        out.extend(firsts.items())
    if subject_gate is not None and isinstance(item, SubjectFactItem):
        out.extend(_subject_line_findings(item, anchor, texts, section, subject_gate))
    return out


def _subject_line_findings(
    item: SubjectFactItem,
    anchor: str,
    texts: Mapping[int, str],
    section: str,
    gate: EntityGate,
) -> list[tuple[str, str]]:
    """主体の違反 (1 行に同じ種類が複数あっても 1 件)。"""
    firsts: dict[str, str] = {}
    for f in subject_findings(
        item.text, anchor, item.subject, item.source_index, texts, gate, section=section
    ):
        firsts.setdefault(f.kind, f.detail)
    return list(firsts.items())


def apply_anchor_gate(
    draft: AnchoredEventNewsDraft,
    texts: Mapping[int, str],
    *,
    drop: bool,
    entity_gate: EntityGate | None = None,
    subject_gate: EntityGate | None = None,
) -> AnchorGateResult:
    """3 欄の各行を検査する。``drop`` なら違反の行を落とす。

    ``draft`` は anchor を捨てた本番の形 (既存の戻り値)、``anchored`` は同じ行を anchor つきで
    持つ形 (教師の completion 用 — 契約: 関門を通した後で各行に anchor を持つ)。
    ``texts`` は [N] → プロンプトで見せた本文 (``generator.prompt_member_texts``)。
    ``entity_gate`` を渡すと帰属の検査 (``entity_grounding``) も違反に数える (None = 従来と同一)。
    ``subject_gate`` を渡すと v8 の行 (``SubjectFactItem``) の主体の検査も数える。
    """
    issues: list[AnchorIssue] = []
    kept: dict[str, list[AnchoredFactItem]] = {}
    for section in ANCHORED_SECTIONS:
        rows: list[AnchoredFactItem] = getattr(draft, section)
        kept[section] = []
        for pos, item in enumerate(rows):
            kinds = _line_findings(item, texts, section, entity_gate, subject_gate)
            issues.extend(AnchorIssue(section, pos, k, d) for k, d in kinds)
            if kinds and drop:
                continue
            kept[section].append(item)
    anchored = draft.model_copy(update={s: list(v) for s, v in kept.items()})
    dropped = sum(len(getattr(draft, s)) for s in ANCHORED_SECTIONS) - sum(
        len(v) for v in kept.values()
    )
    return AnchorGateResult(
        draft=to_plain_draft(anchored), anchored=anchored, issues=tuple(issues), dropped=dropped
    )


def to_plain_draft(draft: AnchoredEventNewsDraft) -> EventNewsDraft:
    """anchor を捨てた本番の形 (識別子関門は anchor を見ない — anchor は生の CVE・IP を含む)。"""
    return EventNewsDraft(
        headline=draft.headline,
        bluf=draft.bluf,
        key_points=list(draft.key_points),
        facts=[f.to_plain() for f in draft.facts],
        discrepancies=[f.to_plain() for f in draft.discrepancies],
        caveats=[f.to_plain() for f in draft.caveats],
        unknowns=list(draft.unknowns),
    )


def hedge_rewrite_hint(result: AnchorGateResult) -> str:
    """留保語の脱落を名指しする書き直しヒント (②の 1 回だけの作り直し)。"""
    where = [f"{i.section}[{i.position}]" for i in result.issues if i.kind == "hedge_dropped"]
    return (
        "次の行は、anchor (原文) が留保・伝聞の語"
        " (allegedly / reportedly / とされる / 可能性 等) を含むのに、text が断定になっています。"
        "text に留保・帰属の語を残してください: " + ", ".join(where)
    )


ENTITY_KINDS: frozenset[str] = frozenset({"entity_unsupported", "entity_far_from_anchor"})
#: 主体の違反の種類 (``subject_gate`` の SSoT を再公開)
SUBJECT_ISSUE_KINDS: frozenset[str] = SUBJECT_KINDS


def entity_issue_counts(issues: tuple[AnchorIssue, ...]) -> dict[str, int]:
    """帰属・主体の違反の ``kind:detail`` ごとの件数 (log 用。本文・名前は持たない)。"""
    out: dict[str, int] = {}
    for i in issues:
        if i.kind in ENTITY_KINDS or i.kind in SUBJECT_KINDS:
            key = f"{i.kind}:{i.detail}" if i.detail else i.kind
            out[key] = out.get(key, 0) + 1
    return out


def issue_counts(issues: tuple[AnchorIssue, ...]) -> dict[str, int]:
    """違反の種類ごとの件数 (log 用。本文は持たない)。"""
    out: dict[str, int] = {}
    for i in issues:
        out[i.kind] = out.get(i.kind, 0) + 1
    return out
