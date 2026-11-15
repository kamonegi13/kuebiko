"""事象ニュース eventnews-v8 の行ごとの ``subject`` (言う・する・受ける主体) の関門 (step 2)。

旗 ``EVENTNEWS_SUBJECT_SCHEMA`` (FACT_ANCHOR=on のときだけ効く)。設計は
docs/eventnews_attribution_gate.md §2。LLM は呼ばない・純粋関数。

v8 は facts・caveats・discrepancies の各行に ``subject`` を書かせる。中身は anchor と同じ箇所の
主体を**原文の表記のまま** (``"John Doe (Mandiant)"``・``"Acme Corp"``)、記事・媒体自身の解説・
助言・報道なら固定の ``"[記事]"``、主体が無い行 (製品の性質・出典 0 の不在の主張) は ``""``。
宣言された主体を、推測した主語ではなく照合の錨にする:

1. ``subject_unsupported``: subject (括弧の添え書きを除いた主名) が出典 [N] の見せた本文に無い。
   ``detail`` = ``other_source`` (別の [M] には在る = 出典ずれの型) / ``nowhere``。discrepancies と
   出典 0 は見せた本文のどれか。照合は ``entity_grounding`` (英字・カタカナの名前・識別子・辞書の
   アクターの別名を畳む) + 正規化した字面の包含 (漢字の組織名用)。
2. ``subject_far_from_anchor``: subject が [N] に字面で在るのに、anchor から
   ``SUBJECT_ANCHOR_WINDOW_CHARS`` (正規化後の字数) より離れた所にしか無い。step 1 の 300 字より
   広い — 原文は主体を冒頭で名乗り以後は「he」「the company」で受けるので、300 字では正しい教師の
   行の 13.8% (530/3,840) が違反になった。1,500 字で 2.6% (100 行、11-16 の n21 教師)。
3. ``subject_mismatch``: text の主語が subject と食い違う。
   - ``detail=article``: subject が ``[記事]`` なのに text が報道の型 (記事・報道・報じ・伝え・
     媒体名 等) を持たない。**報道側の助言を被害組織の告知として書いた型** (「同社は…を呼びかけて
     いる」) はここで止まる。
   - ``detail=other_name``: 主語の区切り (は・が・によると 等) より前に名前があるのに、subject の
     主名も照応語 (同社・同氏 等) も無い。アナリストの発言を勤務先の発言にした型
     (subject ``"John Doe (Mandiant)"``・text 「Mandiant は…」) はここで止まる (括弧の添え書きは
     主名に数えない)。区切りが無い・区切りの前に名前が無い行は判定しない。カタカナだけの語は
     名前に数えない (一般語の訳と区別できない。カタカナの社名を主語にした付け替えは漏れる)。

subject が ``""`` の行は検査しない (主体の無い行)。⚠ モデルが名前のある主体を ``""`` と書いて
逃れる経路は塞いでいない (dev 集合で ``""`` の率を見る)。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from src.assessment.claim_grounding import GroundingSources, check_grounding, extract_terms
from src.assessment.evidence_verify import normalize_for_match
from src.eventnews.entity_grounding import (
    EntityGate,
    LineEntity,
    entity_support,
    far_from_anchor,
    line_entities,
)

#: 記事・媒体自身が主体の行の固定値
SUBJECT_ARTICLE = "[記事]"
SUBJECT_UNSUPPORTED = "subject_unsupported"
SUBJECT_FAR_FROM_ANCHOR = "subject_far_from_anchor"
SUBJECT_MISMATCH = "subject_mismatch"
SUBJECT_KINDS: frozenset[str] = frozenset(
    {SUBJECT_UNSUPPORTED, SUBJECT_FAR_FROM_ANCHOR, SUBJECT_MISMATCH}
)

#: 括弧の添え書き (勤務先・所属・別名)。主名に数えない
_PAREN = re.compile(r"\s*[（(][^()（）]*[)）]")
#: 照応語 (指す名前は subject に書かれている前提で、主語の位置にあれば一致とみなす)。
#: 「同様」「同時」「同日」等を拾わないよう列挙する
_ANAPHORS: tuple[str, ...] = (
    "同社",
    "同氏",
    "同庁",
    "同省",
    "同局",
    "同署",
    "同部隊",
    "同機関",
    "同組織",
    "同団体",
    "同グループ",
    "同チーム",
    "同研究所",
    "同研究者",
    "同大学",
    "同政府",
    "同当局",
    "同国",
    "同市",
    "同病院",
    "同センター",
    "同協会",
    "同財団",
    "同ベンダー",
    "同プロジェクト",
)
#: ``[記事]`` の行の text が持つべき報道の型の語
_ARTICLE_MARKERS: tuple[str, ...] = (
    "記事",
    "原文",
    "報道",
    "報じ",
    "伝えて",
    "伝えた",
    "伝えら",
    "媒体",
    "同紙",
    "同誌",
    "同メディア",
)

#: 主語の区切り。step 1 の推測 (``entity_grounding._SUBJECT_MARKER``) より狭い — 「X の研究者
#: Y 氏は」の「の研究者」で切ると勤務先 X が主語に見えるため、は・が・によると だけで切る
_HEAD_MARKER = re.compile(r"は|が|によると|によれば")
#: カタカナだけの語 (「ベンダー」「マルウェア」等の一般語の訳と区別できない — 主語の別名に数えない)
_KATAKANA_ONLY = re.compile(r"[ァ-ヴー・]+")
#: 識別子カタログの番号 ({I3})。名前として数えない
_ID_TOKEN = re.compile(r"\{I\d+\}")

#: 法人格・組織の種類の語。主名の一部として照合するが、それだけの一致は主名の一致とみなさない
#: (「Acme Corp」と「Globex Corp」を Corp で同一視しない)
_ORG_SUFFIXES: frozenset[str] = frozenset(
    {
        "inc",
        "corp",
        "corporation",
        "co",
        "ltd",
        "llc",
        "plc",
        "gmbh",
        "ag",
        "sa",
        "group",
        "company",
        "holdings",
        "technologies",
        "labs",
        "team",
    }
)

#: 発言・助言・告知の述語 (``[記事]`` の行で、名前のある主語にこれを言わせていれば付け替えの型)
_SPEECH_PREDICATES: tuple[str, ...] = (
    "呼びかけ",
    "推奨",
    "促し",
    "促して",
    "勧告",
    "勧め",
    "助言",
    "求めて",
    "求めた",
    "警告",
    "注意を",
    "述べ",
    "説明",
    "発表",
    "公表",
    "明らかに",
    "指摘",
    "強調",
    "としている",
    "とした",
    "と主張",
)
#: 人の役割の語。主語の位置に在れば「組織の人」の文 (「Google の広報担当者は」) で、
#: subject が個人名でも食い違いとはみなさない (勤務先そのものを主語にした型だけを止める)
_PERSON_ROLES: tuple[str, ...] = (
    "研究者",
    "担当者",
    "広報",
    "幹部",
    "報道官",
    "長官",
    "大臣",
    "外相",
    "首相",
    "大統領",
    "知事",
    "市長",
    "議員",
    "党首",
    "教授",
    "職員",
    "当局者",
    "関係者",
    "責任者",
    "専門家",
    "アナリスト",
    "創業者",
    "創設者",
    "社長",
    "代表",
    "CEO",
    "CTO",
    "CISO",
    "氏",
)
#: 主語の区切りの直前に名前があるとみなす残り (「Acme 社は」「Doe 氏が」「当局側は」)
_IMMEDIATE_TAIL = re.compile(r"\s*(?:社|氏|側|さん)?\s*")

#: subject と anchor の許容距離 (``normalize_for_match`` 後の字数)。教師 3,840 行で決めた事前値
#: (300→13.8%・600→6.3%・1,000→3.9%・1,500→2.6%・2,500→1.5% が違反)。dev 集合で見直す
SUBJECT_ANCHOR_WINDOW_CHARS = 1500

#: 頭字語を作るときに飛ばす語 (「The Punjab Land Records Authority」→ PLRA)
_ACRONYM_SKIP: frozenset[str] = frozenset({"the", "of", "and", "for", "a", "an", "&"})
_ACRONYM_MIN_LEN = 2

Found = Literal["here", "sound", ""]


@dataclass(frozen=True)
class SubjectFinding:
    """1 行の違反 1 件。``detail`` は分類だけ (本文・名前は持たない — log に出すため)。"""

    kind: str
    detail: str


def _nfkc(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "")


def primary_name(subject: str) -> str:
    """括弧の添え書きを除いた主名 (``"John Doe (Mandiant)"`` → ``"John Doe"``)。"""
    stripped = _PAREN.sub("", _nfkc(subject)).strip()
    return stripped or _nfkc(subject).strip()


def _literal(name: str, source: str) -> bool:
    key = normalize_for_match(name)
    return bool(key) and key in normalize_for_match(source)


def _found_in(primary: str, source: str, gate: EntityGate) -> Found:
    """主名が ``source`` に在るか: 字面 (here) / 名前ごとの照合 (音の類似・別名を含む) / 無い。"""
    if _literal(primary, source):
        return "here"
    ents = line_entities(primary, gate.actors)
    if not ents:
        return ""
    support = [entity_support(e, source, (), gate) for e in ents]
    if any(s == "nowhere" for s in support):
        return ""
    return "here" if all(s == "here" for s in support) else "sound"


def _support(primary: str, own: str, others: Sequence[str], gate: EntityGate) -> str:
    found = _found_in(primary, own, gate)
    if found:
        return found
    if any(_found_in(primary, o, gate) for o in others):
        return "other_source"
    return "nowhere"


def _far(primary: str, subject: str, anchor: str, own: str, gate: EntityGate) -> bool:
    names = [subject, primary]
    names += [n for e in line_entities(primary, gate.actors) for n in e.names]
    entity = LineEntity(primary, "term", 0, tuple(dict.fromkeys(names)))
    return bool(far_from_anchor(entity, anchor, own, SUBJECT_ANCHOR_WINDOW_CHARS))


def has_article_marker(text: str, attribution: str) -> bool:
    """text が報道の型 (記事・報道・報じ 等、または媒体名) を持つか。"""
    line = _nfkc(text)
    if any(m in line for m in _ARTICLE_MARKERS):
        return True
    return any(_literal(name, line) for name in attribution.splitlines() if name.strip())


def subject_head(text: str) -> str | None:
    """行の主語の区切り (は・が・によると) の最初の出現より前。区切りが無ければ None。"""
    line = _ID_TOKEN.sub(" ", _nfkc(text))
    m = _HEAD_MARKER.search(line)
    return None if m is None else line[: m.start()]


def _head_names_subject(head: str, primary: str, gate: EntityGate) -> bool:
    """主語の位置に subject の主名 (字面・語のどれか 1 つ・辞書の別名) か照応語があるか。

    語は 1 つで足りる (「Acme Corp」→「Acme は」・「John Doe」→「Doe 氏は」) が、法人格の語
    (Corp・Inc 等) だけの一致は数えない。
    """
    if _literal(primary, head) or any(a in head for a in _ANAPHORS):
        return True
    actors = [e for e in line_entities(primary, gate.actors) if e.kind == "actor"]
    if any(entity_support(e, head, (), gate) == "here" for e in actors):
        return True
    words = [t for t in extract_terms(primary) if t.lower().strip(".") not in _ORG_SUFFIXES]
    sources = GroundingSources(text=head)
    if any(not check_grounding(t, sources).violations for t in words):
        return True
    return _acronym_in(primary, head)


def _acronym_in(primary: str, head: str) -> bool:
    """主名の頭字語 (大文字始まりの語の頭文字) が head に語として在るか。"""
    initials = "".join(
        w[0] for w in primary.split() if w.lower() not in _ACRONYM_SKIP and w[:1].isupper()
    )
    if len(initials) < _ACRONYM_MIN_LEN:
        return False
    return re.search(rf"(?<![A-Za-z]){re.escape(initials)}(?![A-Za-z])", head) is not None


def immediate_subject(head: str, gate: EntityGate) -> LineEntity | None:
    """主語の区切りの直前にある名前 (カタカナだけの語は除く)。無ければ None。

    「MacSync の窃取対象には」のように名前が修飾語の位置にあるときは主語とみなさない。
    """
    named = [e for e in line_entities(head, gate.actors) if not _KATAKANA_ONLY.fullmatch(e.surface)]
    if not named:
        return None
    last = max(named, key=lambda e: e.pos + len(e.surface))
    tail = head[last.pos + len(last.surface) :]
    return last if _IMMEDIATE_TAIL.fullmatch(tail) else None


def _article_mismatch(text: str, gate: EntityGate) -> str:
    """``[記事]`` の行: 報道の型が無く、名前・照応語を主語にして発言・助言をさせていれば違反。"""
    if has_article_marker(text, gate.attribution):
        return ""
    head = subject_head(text)
    if head is None or not any(p in text for p in _SPEECH_PREDICATES):
        return ""
    if any(a in head for a in _ANAPHORS) or immediate_subject(head, gate) is not None:
        return "article"
    return ""


def mismatch_detail(text: str, subject: str, gate: EntityGate) -> str:
    """text の主語と subject の食い違いの分類 (空 = 食い違いなし・判定できない)。

    名前のある subject: 主語の区切りの直前に別の名前があり、subject の主名・照応語が text の
    どこにも無く、主語の位置に人の役割の語も無いときだけ ``other_name`` (適合率優先)。
    """
    if subject == SUBJECT_ARTICLE:
        return _article_mismatch(text, gate)
    head = subject_head(text)
    primary = primary_name(subject)
    if head is None or _head_names_subject(head, primary, gate):
        return ""
    if any(r in head for r in _PERSON_ROLES) or immediate_subject(head, gate) is None:
        return ""
    return "" if _head_names_subject(_nfkc(text), primary, gate) else "other_name"


def subject_findings(
    text: str,
    anchor: str,
    subject: str,
    source_index: int,
    texts: Mapping[int, str],
    gate: EntityGate,
    *,
    section: str = "facts",
) -> list[SubjectFinding]:
    """1 行の主体の違反 (§2.2 の 1〜4)。subject が空なら検査しない。"""
    subject = _nfkc(subject).strip()
    if not subject:
        return []
    out: list[SubjectFinding] = []
    if subject != SUBJECT_ARTICLE:
        out.extend(_grounding_findings(subject, anchor, source_index, texts, gate, section))
    detail = mismatch_detail(text, subject, gate)
    if detail:
        out.append(SubjectFinding(SUBJECT_MISMATCH, detail))
    return out


def _grounding_findings(
    subject: str,
    anchor: str,
    source_index: int,
    texts: Mapping[int, str],
    gate: EntityGate,
    section: str,
) -> list[SubjectFinding]:
    """§2.2 の 1・2・4: subject が [N] に在るか (無ければ別の [M] か)、anchor の近くか。"""
    primary = primary_name(subject)
    any_source = section == "discrepancies" or source_index == 0
    if any_source:
        own, others = "\n".join(texts.values()), []
    else:
        own = texts.get(source_index, "")
        others = [t for i, t in texts.items() if i != source_index]
    support = _support(primary, own, others, gate)
    if support in ("other_source", "nowhere"):
        return [SubjectFinding(SUBJECT_UNSUPPORTED, support)]
    near_checkable = support == "here" and not any_source and bool(anchor.strip())
    if near_checkable and _far(primary, subject, anchor, own, gate):
        return [SubjectFinding(SUBJECT_FAR_FROM_ANCHOR, "")]
    return []
