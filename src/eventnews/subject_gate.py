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
   さらに、subject が anchor より前に在り、別の話者の発言が挟まらない・anchor の周りが照応語で
   つながる行は免除する (docs §2.0.3。教師の同じ標本で調整したので dev 集合で確かめ直す)。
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
from src.cti.malware_normalizer import load_malware_normalizer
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
SUBJECT_ANAPHOR = "subject_is_anaphor"
SUBJECT_KINDS: frozenset[str] = frozenset(
    {SUBJECT_UNSUPPORTED, SUBJECT_FAR_FROM_ANCHOR, SUBJECT_MISMATCH, SUBJECT_ANAPHOR}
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
    "次長",
    "副長官",
    "報道担当",
    "広報官",
    "代表者",
    "研究チーム",
    "研究員",
    "調査員",
    "捜査官",
    "検事",
    "弁護士",
    "筆者",
    "著者",
    "記者",
    "司令官",
    "国防相",
    "高官",
    "議長",
    "総裁",
    "会長",
    "取締役",
    "従業員",
    "読者",
    "利用者",
    "投稿者",
    "当事者",
    "代理人",
    "弁護人",
)
#: 主語の区切りの直前に名前があるとみなす残り (「Acme 社は」「Doe 氏が」「当局側は」)
_IMMEDIATE_TAIL = re.compile(r"\s*(?:社|氏|側|さん)?\s*")

#: 従属節・条件・引用の中の名前 (「…でなければ」「…かどうかは」「…という点は」)。
#: 主語の位置の名前とは言えないので、text の最初の文にあれば食い違いを判定しない
_SUBORDINATE = re.compile(
    r"なければ|ならば|であれば|すれば|ないかぎり|場合|かどうか|か否か|という点|という見方|との見方|との主張"
)
#: 受け身・否定の発言述語 (「公表されておらず」)。主体が書かれない文なので発言の付け替えに数えない
_PASSIVE_SPEECH = re.compile(
    r"(?:公表|発表|報告|説明|指摘|明らかに|勧告|推奨|警告|強調)(?:され|さ(?:れ|ない|ず))"
)
#: 出典の本文側の照応語 (he/she/the company 等・同社・同氏・報告書は 等)。主体を冒頭で名乗り、
#: 以後はこれで受ける原文の型
_SOURCE_ANAPHOR = re.compile(
    r"\b(?:he|she|they|his|her|we|our)\b"
    r"|\bthe\s+(?:company|firm|group|researchers?|agency|vendor|organi[sz]ation|ministry|"
    r"department|authority|authorities|team|bureau|operators?|spokes\w+|attackers?|actors?|"
    r"center|centre|institute|committee|report|guidance|advisory|study|post|blog|paper|"
    r"analysts?|authors?|writers?|commander|minister|president|official|officials)\b"
    r"|同[社氏庁省局署部隊機関組織団体グループチーム研究者大学政府当局国市病院センター協会財団ベンダー]"
    r"|彼女?|当社|当局|当団体|我々|われわれ|報告書|ガイダンス|声明|指針|同報告|同レポート|同研究"
)
#: 別の話者への切り替わりを示す発言の手掛かり (subject の最後の言及から anchor までに在れば、同じ
#: 主体が話し続けているとは言えない)
_SPEAKER_CHANGE = re.compile(
    r"\b(?:said|says|stated|states|told|tells|according to|warned|warns|noted|notes|explained|"
    r"explains|added|adds|wrote|writes|argued|argues|claimed|claims|announced|quoted|"
    r"commented|stressed|emphasi[sz]ed)\b|述べ|語っ|話し|によると|によれば|と説明|と指摘"
)
#: 発言の手掛かりの直前を見る字数 / 固有名とみなさない語 (文頭の接続語・役職語)
_CUE_LOOKBEHIND_CHARS = 100
_NOT_NAMES = frozenset(
    {
        "the",
        "this",
        "that",
        "these",
        "however",
        "but",
        "also",
        "then",
        "in",
        "on",
        "he",
        "she",
        "they",
    }
)
#: anchor の前後で照応語を探す範囲 (原文の字数)
_ANAPHOR_BEFORE_CHARS = 300
_ANAPHOR_AFTER_CHARS = 20
#: text 側の人物の照応語 (「同氏は」「研究者は」)。subject が主語を受け継いでいる印
_TEXT_PERSON_ANAPHORS: tuple[str, ...] = (
    "同氏",
    "同研究者",
    "研究者",
    "担当者",
    "同人",
    "彼女",
    "彼",
    "筆者",
    "著者",
    "寄稿者",
    "同記者",
)
#: 製品・マルウェア・ツールの種類を表す末尾の語 (主語の位置に在っても発言者ではない)
_THING_SUFFIX = re.compile(
    r"(?i)(?:ware|bot|botnet|rat|loader|stealer|ransomware|backdoor|trojan|malware|worm|miner|"
    r"wiper|dropper|implant|rootkit|exploit|framework|toolkit|software|series|server|client|"
    r"agent|service|platform|plugin|library|app|kernel|os|linux|studio|manager|gateway|"
    r"firewall|router|extension|module|driver|script|protocol|api|sdk|vpn|cms|ui|lister|locker|"
    r"vulnerability|flaw|bug|campaign|operation|payload|repository)$"
)
#: 製品名の語尾の和語 (「…ゲート」等は扱わない)。数字を含む語 (YJ-20・3130 Series) も製品とみなす
_HAS_DIGIT = re.compile(r"\d")
#: 敬称・肩書 (別名の照合のために外す)
_TITLE_PREFIX = re.compile(r"^(?:mr|ms|mrs|dr|prof|sir)\.?\s+", re.I)
_TITLE_SUFFIX = re.compile(
    r"(?:氏|さん|博士|教授|報道官|長官|大統領|首相|大臣|社長|代表|CEO|CTO|CISO)$"
)
#: ハンドルの末尾の語 (@ESETresearch → ESET)
_HANDLE_SUFFIX = re.compile(
    r"(?i)(?:research|labs?|team|threatintel|intel|cti|security|sec|official)$"
)
#: ラテン文字もかなも含まない名前 (漢字だけ・ハングル等)。text 側の綴りが違っても同じ主体でありうる
_LATIN_OR_KANA = re.compile(r"[A-Za-z\u3040-\u30ff]")
#: 大文字の略称 (FSB・CERT-FR)。括弧の中身を別名に数える条件
_ABBREVIATION = re.compile(r"[A-Z][A-Z0-9\-]{1,11}")
#: 個人名の形 (大文字始まりの 2〜3 語・組織の語を含まない)
_PERSON_SHAPE = re.compile(r"[A-Z][a-z'.\-]+(?: [A-Z][a-z'.\-]+){1,2}")
_ORG_WORDS = re.compile(
    r"(?i)\b(?:service|agency|ministry|office|commission|command|corp|inc|group|team|labs?|"
    r"department|bureau|authority|council|forces|army|union|university|institute|center|"
    r"centre|committee|government|police|force|company|foundation|association)\b"
)
#: 「…と報じた」の型 (先頭の名前は報じた側)
_REPORTING = re.compile(r"と(?:報じ|伝え)")
#: 句点で切った最初の文
_FIRST_SENTENCE = re.compile(r"^[^。]*")

#: subject と anchor の許容距離 (``normalize_for_match`` 後の字数)。教師 3,840 行で決めた事前値
#: (300→13.8%・600→6.3%・1,000→3.9%・1,500→2.6%・2,500→1.5% が違反)。dev 集合で見直す
SUBJECT_ANCHOR_WINDOW_CHARS = 1500

#: 頭字語を作るときに飛ばす語 (「The Punjab Land Records Authority」→ PLRA)
_ACRONYM_SKIP: frozenset[str] = frozenset({"the", "of", "and", "for", "a", "an", "&"})
_ACRONYM_MIN_LEN = 2
#: 別名として採る最短の字数 (「氏」だけ等の残りを拾わない)
_MIN_ALIAS_LEN = 2
#: 略称 (CENTCOM 等) と照らす主名の最少の語数
_ABBREV_MIN_WORDS = 2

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


def _norm_index(raw: str) -> tuple[str, list[int]]:
    """``normalize_for_match`` 後の文字列と、各文字の ``raw`` 上の位置。"""
    chars: list[str] = []
    index: list[int] = []
    for i, ch in enumerate(raw):
        for c in normalize_for_match(ch):
            chars.append(c)
            index.append(i)
    return "".join(chars), index


def _speaker_changes(stretch: str, subject_names: Sequence[str]) -> bool:
    """subject の言及から anchor までの間に、別の話者の発言 (X said…) が挟まるか。

    発言の手掛かりの直前に、subject の名前でも代名詞でもない固有名 (大文字始まりの語) が在れば
    別の話者とみなす。「he said」「the company said」は同じ主体の続き。
    """
    known = {w.casefold() for n in subject_names for w in re.findall(r"[A-Za-z0-9]+", n)}
    for m in _SPEAKER_CHANGE.finditer(stretch.casefold()):
        if not m.group(0).isascii():
            return True
        before = stretch[max(0, m.start() - _CUE_LOOKBEHIND_CHARS) : m.start()]
        sentence = re.split(r"[.!?。]\s+", before)[-1]
        names = re.findall(r"\b[A-Z][\w'\-]+", sentence)
        if any(w.casefold() not in known and w.casefold() not in _NOT_NAMES for w in names):
            return True
    return False


def _anaphor_before_subject_chain(
    subject_names: Sequence[str], anchor: str, own: str, text_head: str
) -> bool:
    """subject が anchor より前に在り、anchor の周りか text の主語の位置に照応語があるか。

    原文は主体を冒頭で名乗り、以後は「he」「the company」「同社」で受ける。字面の距離だけでは
    止まるので、主体が前に在り照応語でつながっているなら近いものとして扱う。
    """
    raw = _nfkc(own)
    hay, index = _norm_index(raw)
    key = normalize_for_match(anchor)
    at = hay.find(key) if key else -1
    if at < 0:
        return False
    starts = [hay.find(k) for k in map(normalize_for_match, subject_names) if k and k in hay]
    if not starts or min(starts) >= at:
        return False
    a0, a1 = index[at], index[min(at + len(key), len(index)) - 1] + 1
    keys = [k for k in map(normalize_for_match, subject_names) if k]
    last = max((hay.rfind(k, 0, at) for k in keys), default=-1)
    if last >= 0 and not _speaker_changes(raw[index[last] : a0], subject_names):
        return True
    region = raw[max(0, a0 - _ANAPHOR_BEFORE_CHARS) : min(a1, a0 + _ANAPHOR_AFTER_CHARS)]
    if _SOURCE_ANAPHOR.search(region.casefold()):
        return True
    return any(w in text_head for w in _TEXT_PERSON_ANAPHORS)


def _far(
    primary: str, subject: str, anchor: str, own: str, gate: EntityGate, text: str = ""
) -> bool:
    names = [subject, primary]
    names += [n for e in line_entities(primary, gate.actors) for n in e.names]
    names += _alias_names(subject)
    unique = tuple(dict.fromkeys(n for n in names if n))
    entity = LineEntity(primary, "term", 0, unique)
    if not far_from_anchor(entity, anchor, own, SUBJECT_ANCHOR_WINDOW_CHARS):
        return False
    head = _first_head(text)
    return not _anaphor_before_subject_chain(unique, anchor, own, head)


def _first_head(text: str) -> str:
    head = subject_head(text)
    return head or ""


def _is_person_shaped(name: str) -> bool:
    return bool(_PERSON_SHAPE.fullmatch(name.strip())) and not _ORG_WORDS.search(name)


def _alias_names(subject: str) -> list[str]:
    """subject の別の書き方: 括弧の中身・「/」区切り・敬称を外した形・ハンドルの @ と末尾の語。"""
    line = _nfkc(subject).strip()
    base = primary_name(line)
    parts: list[str] = []
    if not _is_person_shaped(base):
        # 括弧は組織の略称 (FSB) として数える。個人名の括弧は勤務先なので別名ではない
        parts += [
            m.strip()
            for m in re.findall(r"[（(]([^()（）]*)[)）]", line)
            if _ABBREVIATION.fullmatch(m.strip())
        ]
    parts += [p.strip() for p in re.split(r"[/／、,]", base)]
    out: list[str] = []
    for part in parts:
        name = part.lstrip("@").strip()
        name = _TITLE_PREFIX.sub("", name)
        name = _TITLE_SUFFIX.sub("", name).strip()
        if part.startswith("@"):
            handle = _HANDLE_SUFFIX.sub("", name)
            out.extend([handle] if len(handle) >= _MIN_ALIAS_LEN else [])
        if len(name) >= _MIN_ALIAS_LEN:
            out.append(name)
    return list(dict.fromkeys(out))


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


def _head_names_subject(head: str, subject: str, gate: EntityGate) -> bool:
    """主語の位置に subject の主名 (字面・語のどれか 1 つ・辞書の別名) か照応語があるか。

    語は 1 つで足りる (「Acme Corp」→「Acme は」・「John Doe」→「Doe 氏は」) が、法人格の語
    (Corp・Inc 等) だけの一致は数えない。括弧の中身・ハンドル・敬称を外した形も別名として数える。
    """
    if any(a in head for a in _ANAPHORS):
        return True
    names = [primary_name(subject), *_alias_names(subject)]
    return any(_head_names(head, name, gate) for name in dict.fromkeys(names))


def _head_names(head: str, primary: str, gate: EntityGate) -> bool:
    if _literal(primary, head):
        return True
    actors = [e for e in line_entities(primary, gate.actors) if e.kind == "actor"]
    if any(entity_support(e, head, (), gate) == "here" for e in actors):
        return True
    words = [t for t in extract_terms(primary) if t.lower().strip(".") not in _ORG_SUFFIXES]
    sources = GroundingSources(text=head)
    if any(not check_grounding(t, sources).violations for t in words):
        return True
    return _acronym_in(primary, head)


def _abbreviates(token: str, words: Sequence[str]) -> bool:
    """大文字の略称 ``token`` が ``words`` の頭の綴りを順に繋いだものか (CENTCOM = CENT + COM)。"""
    low = [w.lower() for w in words if w.lower() not in _ACRONYM_SKIP]
    key = token.lower()

    def walk(pos: int, w: int) -> bool:
        if pos == len(key):
            return True
        for j in range(w, len(low)):
            word = low[j]
            for size in range(min(len(word), len(key) - pos), 0, -1):
                if word.startswith(key[pos : pos + size]) and walk(pos + size, j + 1):
                    return True
        return False

    return walk(0, 0)


def _acronym_in(primary: str, head: str) -> bool:
    """主名の頭字語 (大文字始まりの語の頭文字) が head に語として在るか。"""
    words = re.findall(r"[A-Za-z]+", primary)
    for token in re.findall(r"(?<![A-Za-z])[A-Z]{3,10}(?![A-Za-z])", head):
        if len(words) >= _ABBREV_MIN_WORDS and _abbreviates(token, words):
            return True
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


def is_thing_name(surface: str) -> bool:
    """製品・マルウェア・ツール・脆弱性の名前らしいか (主語の位置に在っても発言者ではない)。"""
    name = _nfkc(surface).strip()
    if not name:
        return False
    if _HAS_DIGIT.search(name) or _THING_SUFFIX.search(name):
        return True
    normalizer = load_malware_normalizer()
    return normalizer.knows_name(name) or normalizer.is_ai_platform(name)


def _is_subordinate(text: str) -> bool:
    """最初の文に条件・疑問・引用の従属節があるか (名前が主語の位置に在るとは言えない)。"""
    first = _FIRST_SENTENCE.match(_nfkc(text))
    return bool(first and _SUBORDINATE.search(first.group(0)))


#: 「<出典> によると」の区切り。直前は主語ではなく情報源 (媒体・機関)
_SOURCE_MARKERS = ("によると", "によれば")


def effective_head(text: str, gate: EntityGate) -> str | None:
    """主語の区切りより前。先頭が「<出典> によると」か媒体名なら、次の区切りまでを返す。"""
    line = _ID_TOKEN.sub(" ", _nfkc(text))
    m = _HEAD_MARKER.search(line)
    if m is None:
        return None
    lead = line[: m.start()]
    if m.group(0) in _SOURCE_MARKERS or _is_outlet(lead, gate.attribution):
        rest = line[m.end() :]
        nxt = _HEAD_MARKER.search(rest)
        return None if nxt is None else rest[: nxt.start()]
    return lead


def _reported_head(text: str) -> str | None:
    """「X は … Y が … と報じた」の Y。X は報じた側 (媒体) で、実際の主体は埋め込みの主語。"""
    line = _ID_TOKEN.sub(" ", _nfkc(text))
    first = _FIRST_SENTENCE.match(line)
    sentence = first.group(0) if first else ""
    if not _REPORTING.search(sentence):
        return None
    m = _HEAD_MARKER.search(sentence)
    if m is None:
        return None
    rest = sentence[m.end() :]
    nxt = _HEAD_MARKER.search(rest)
    return None if nxt is None else rest[: nxt.start()]


def _is_outlet(name: str, attribution: str) -> bool:
    key = normalize_for_match(name)
    if not key:
        return False
    return any(
        normalize_for_match(a) == key for a in attribution.splitlines() if normalize_for_match(a)
    )


def _article_mismatch(text: str, gate: EntityGate) -> str:
    """``[記事]`` の行: 報道の型が無く、名前・照応語を主語にして発言・助言をさせていれば違反。"""
    if has_article_marker(text, gate.attribution) or _is_subordinate(text):
        return ""
    head = subject_head(text)
    line = _PASSIVE_SPEECH.sub("", _nfkc(text))
    if head is None or not any(p in line for p in _SPEECH_PREDICATES):
        return ""
    if any(a in head for a in _ANAPHORS):
        return "article"
    named = immediate_subject(head, gate)
    return "article" if named is not None and not is_thing_name(named.surface) else ""


def _script_differs(subject: str, entity: LineEntity) -> bool:
    """subject がラテン文字もかなも含まず (漢字・ハングル等)、text の名前はラテン文字か。

    綴りの違う同じ主体 (「西門子」と Siemens) は決定論で結べない — 判定しない。
    """
    return not _LATIN_OR_KANA.search(subject) and bool(re.search(r"[A-Za-z]", entity.surface))


def mismatch_detail(text: str, subject: str, gate: EntityGate) -> str:
    """text の主語と subject の食い違いの分類 (空 = 食い違いなし・判定できない)。

    名前のある subject: 主語の区切りの直前に別の名前があり、subject の主名・照応語が text の
    どこにも無く、主語の位置に人の役割の語も無いときだけ ``other_name`` (適合率優先)。
    先頭が「<出典> によると、」なら、出典そのものを主語とみなす読みと、その次の主語とみなす読みの
    どちらかで食い違わなければ違反にしない。製品・マルウェア名や条件節の中の名前、綴りの違う
    主体 (漢字だけの subject ⇔ 英字の名前) は発言者の付け替えとはみなさない。
    """
    if subject == SUBJECT_ARTICLE:
        return _article_mismatch(text, gate)
    if _is_subordinate(text):
        return ""
    heads = [
        h
        for h in (subject_head(text), effective_head(text, gate), _reported_head(text))
        if h is not None
    ]
    if not heads:
        return ""
    for head in dict.fromkeys(heads):
        if not _head_mismatch(head, text, subject, gate):
            return ""
    return "other_name"


def _head_mismatch(head: str, text: str, subject: str, gate: EntityGate) -> bool:
    """1 つの読みの主語 ``head`` が subject の付け替えに見えるか。"""
    if _head_names_subject(head, subject, gate) or any(r in head for r in _PERSON_ROLES):
        return False
    named = immediate_subject(head, gate)
    if named is None or is_thing_name(named.surface) or _script_differs(subject, named):
        return False
    return not _head_names_subject(_nfkc(text), subject, gate)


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
        if primary_name(subject) in _ANAPHORS:
            return [SubjectFinding(SUBJECT_ANAPHOR, "")]
        out.extend(_grounding_findings(subject, text, anchor, source_index, texts, gate, section))
    skip = subject == SUBJECT_ARTICLE and section == "discrepancies"
    detail = "" if skip else mismatch_detail(text, subject, gate)
    if detail:
        out.append(SubjectFinding(SUBJECT_MISMATCH, detail))
    return out


def _grounding_findings(
    subject: str,
    text: str,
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
    if near_checkable and _far(primary, subject, anchor, own, gate, text):
        return [SubjectFinding(SUBJECT_FAR_FROM_ANCHOR, "")]
    return []
