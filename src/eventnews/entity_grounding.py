"""事象ニュースの行の「誰が・何が」の裏付け (帰属の関門 step 1、旗 ``EVENTNEWS_ENTITY_GATE``)。

EVAL-N20 の Opus 確認 (n20rd・FACT_ANCHOR=1、事象ニュース) で、重い違反の最大の型は
**行為者・対象の誤り** (アナリストの発言 → 勤務先、報道側の助言 → 被害企業の告知、被害組織の
取り違え) と **出典ずれ** (記事 1 の内容を [2] の下に書く) だった。anchor の関門
(``fact_anchor``) は anchor が [N] に在ることと数値の裏付けしか見ず、**誰が**を見ていない。

ここでは行の text の固有名詞 (英字の名前・カタカナの名前・CVE 等の識別子・辞書のアクター名) を
決定論で照合する (LLM は呼ばない・純粋関数):

- ``entity_unsupported``: 名前が出典 [N] の見せた本文に無い (discrepancies と出典 0 は
  見せた本文のどれか)。``detail`` = ``other_source`` (別の [M] には在る = 出典ずれの型) /
  ``nowhere`` (どの記事にも無い)。カタカナだけの名前は ``other_source`` のときだけ数える
  (訳語・音写の揺れが大きく、どこにも無いカタカナ語は判定できない — point_grounding と同じ判断)。
- ``entity_far_from_anchor``: 行の主語らしい名前 (最初の「は・が・によると」等より前の名前、
  無ければ行の最初の名前) が [N] に在るが、anchor の位置から ``ENTITY_ANCHOR_WINDOW_CHARS``
  (正規化後の字数) より離れた所にしか無い。発言・行為の主体を、同じ記事の離れた所の別の組織・人に
  付け替えた型を狙う。discrepancies と出典 0 は見ない (anchor の記事が 1 つに決まらない)。
  音の類似だけで当たった名前は位置が無いので見ない。

照合は ``assessment.claim_grounding`` (正規化・一般語の除外・カタカナ ⇔ 英字の表記ゆれ・
出典名の扱い)、``tools.identifier_match`` (識別子のトークン境界つき照合)、辞書のアクター
(``cti.actor_normalizer``、別名・訳名を同じアクターに畳む) を再利用し、複製しない。

⚠ 漢字の組織名 (「同社」「ロンドン警視庁」等) と代名詞は決定論で拾えない (照合の対象外)。
報道側の助言を被害企業に付け替えた型の多くは「同社は」で書かれ、この関門では止まらない —
step 2 (行ごとの ``subject`` 欄、docs/eventnews_attribution_gate.md) で扱う。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from src.assessment.claim_grounding import GroundingSources, check_grounding, extract_terms
from src.assessment.evidence_verify import normalize_for_match
from src.cti.actor_normalizer import ActorAliasRegistry
from src.tools.identifier_match import contains_identifier, extract_identifiers

ENTITY_UNSUPPORTED = "entity_unsupported"
ENTITY_FAR_FROM_ANCHOR = "entity_far_from_anchor"

#: anchor の位置から名前までの許容距離 (``normalize_for_match`` 後の字数。空白・句読点を落とした
#: 後なので原文ではおよそ 1.2 倍)。事前の既定値で、EVAL-N20 では調整していない (dev 集合で決める)。
ENTITY_ANCHOR_WINDOW_CHARS = 300

#: 識別子のうち名前として照合する種別 (版数・CVSS は数値の関門が担う)
_IDENT_KINDS = frozenset({"cve", "ip", "hash", "domain", "actor_id"})
#: 主語の区切り (この最初の出現より前の名前を「主語らしい」とみなす)
_SUBJECT_MARKER = re.compile(r"は|が|によると|によれば|の発表|の声明|の調査|の分析|の研究者")
_KATAKANA_ONLY = re.compile(r"[ァ-ヴー・]+")

EntityKind = Literal["term", "ident", "actor"]
Support = Literal["here", "here_by_sound", "other_source", "nowhere", "attribution"]


@dataclass(frozen=True)
class LineEntity:
    """行の名前 1 つ。``names`` = 原文側で探す表記 (アクターは辞書の全名)、``pos`` = 行内の位置。"""

    surface: str
    kind: EntityKind
    pos: int
    names: tuple[str, ...]
    actor_id: str = ""


@dataclass(frozen=True)
class EntityFinding:
    """1 行の違反 1 件。``detail`` は分類だけ (本文・名前は持たない — log に出すため)。"""

    kind: str
    detail: str


@dataclass(frozen=True)
class EntityGate:
    """照合の設定。``attribution`` = 媒体名 (出典欄の名前は違反に数えない)。"""

    actors: ActorAliasRegistry | None = None
    attribution: str = ""
    window: int = ENTITY_ANCHOR_WINDOW_CHARS


def _nfkc(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "")


def _find_all(hay: str, needle: str) -> list[tuple[int, int]]:
    """``needle`` の出現の (start, end) (大文字小文字を区別しない)。"""
    if not needle:
        return []
    low, key = hay.lower(), needle.lower()
    spans: list[tuple[int, int]] = []
    at = low.find(key)
    while at >= 0:
        spans.append((at, at + len(key)))
        at = low.find(key, at + 1)
    return spans


def _inside(span: tuple[int, int], covered: Sequence[tuple[int, int]]) -> bool:
    return any(c0 <= span[0] and span[1] <= c1 for c0, c1 in covered)


def _merge_adjacent_terms(line: str, terms: list[LineEntity]) -> list[LineEntity]:
    """空白だけで隔たる英字の語を 1 つの名前に畳む (``Acme Corp`` / ``John Doe``)。"""
    out: list[LineEntity] = []
    for term in terms:
        prev = out[-1] if out else None
        if prev is not None and not _KATAKANA_ONLY.fullmatch(term.surface + prev.surface):
            gap = line[prev.pos + len(prev.surface) : term.pos]
            if gap and not gap.strip():
                merged = line[prev.pos : term.pos + len(term.surface)]
                out[-1] = LineEntity(merged, "term", prev.pos, (merged,))
                continue
        out.append(term)
    return out


def line_entities(text: str, actors: ActorAliasRegistry | None) -> list[LineEntity]:
    """行の名前 (出現順)。アクター・識別子の範囲に含まれる語は語としては数えない。"""
    line = _nfkc(text)
    out: list[LineEntity] = []
    covered: list[tuple[int, int]] = []
    if actors is not None:
        for actor in actors.find_all(line):
            hit = actors.matched_names_for(actor, line) or (actor.canonical,)
            spans = [sp for n in hit for sp in _find_all(line, n)]
            pos = min((sp[0] for sp in spans), default=0)
            out.append(LineEntity(hit[0], "actor", pos, tuple(actor.all_names), actor.id))
            covered.extend(spans)
    for ident in extract_identifiers(line):
        spans = _find_all(line, ident.raw)
        if ident.kind not in _IDENT_KINDS or (spans and _inside(spans[0], covered)):
            continue
        pos = spans[0][0] if spans else 0
        out.append(LineEntity(ident.raw, "ident", pos, (ident.raw,)))
        covered.extend(spans)
    terms: list[LineEntity] = []
    for term in extract_terms(line):
        spans = [sp for sp in _find_all(line, term) if not _inside(sp, covered)]
        if not spans:
            continue
        terms.append(LineEntity(term, "term", spans[0][0], (term,)))
    out.extend(_merge_adjacent_terms(line, sorted(terms, key=lambda e: e.pos)))
    return sorted(out, key=lambda e: e.pos)


def _term_support(term: str, source: str, attribution: str) -> Support:
    report = check_grounding(term, GroundingSources(text=source, attribution=attribution))
    if report.violations:
        return "nowhere"
    if report.attributions:
        return "attribution"
    key = normalize_for_match(term)
    return "here" if key and key in normalize_for_match(source) else "here_by_sound"


def _supported_in(entity: LineEntity, source: str, gate: EntityGate) -> Support:
    if entity.kind == "actor":
        if gate.actors is None:
            return "nowhere"
        ids = {a.id for a in gate.actors.find_all(_nfkc(source))}
        return "here" if entity.actor_id in ids else "nowhere"
    if entity.kind == "ident":
        found = next((i for i in extract_identifiers(entity.surface)), None)
        if found is None:
            return "nowhere"
        return "here" if contains_identifier(source, found) else "nowhere"
    return _term_support(entity.surface, source, gate.attribution)


def _classify(entity: LineEntity, own: str, others: Sequence[str], gate: EntityGate) -> Support:
    """[N] (``own``) に在るか。無ければ別の記事に在るか (出典ずれ) / どこにも無いか。"""
    here = _supported_in(entity, own, gate)
    if here != "nowhere":
        return here
    if any(_supported_in(entity, o, gate) in ("here", "here_by_sound") for o in others):
        return "other_source"
    return "nowhere"


def _counts_as_unsupported(entity: LineEntity, support: Support) -> bool:
    if support == "other_source":
        return True
    if support != "nowhere":
        return False
    # どこにも無いカタカナ語は訳語・音写の揺れと区別できない — 数えない
    return not (entity.kind == "term" and _KATAKANA_ONLY.fullmatch(entity.surface))


def entity_support(
    entity: LineEntity, own: str, others: Sequence[str], gate: EntityGate
) -> Support:
    """名前が ``own`` に在るか (在る・音の類似・出典名だけ) / 別の記事にだけ在る / どこにも無い。"""
    return _classify(entity, own, others, gate)


def subject_entities(text: str, entities: Sequence[LineEntity]) -> list[LineEntity]:
    """主語らしい名前: 最初の主語の区切りより前の名前。区切りが無ければ最初の名前だけ。"""
    if not entities:
        return []
    m = _SUBJECT_MARKER.search(_nfkc(text))
    if m is None:
        return [entities[0]]
    head = [e for e in entities if e.pos < m.start()]
    return head or [entities[0]]


def _positions(names: Sequence[str], hay: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for name in names:
        key = normalize_for_match(name)
        if not key:
            continue
        start = hay.find(key)
        while start >= 0:
            spans.append((start, start + len(key)))
            start = hay.find(key, start + 1)
    return spans


def far_from_anchor(entity: LineEntity, anchor: str, source: str, window: int) -> bool | None:
    """名前が anchor から ``window`` より離れた所にしか無いか。位置が取れなければ None。"""
    hay = normalize_for_match(source)
    needle = normalize_for_match(anchor)
    anchors = _positions((anchor,), hay) if needle else []
    names = _positions(entity.names, hay)
    if not anchors or not names:
        return None
    gap = min(max(0, a0 - n1, n0 - a1) for a0, a1 in anchors for n0, n1 in names)
    return gap > window


def entity_findings(
    text: str,
    anchor: str,
    source_index: int,
    texts: Mapping[int, str],
    gate: EntityGate,
    *,
    section: str = "facts",
) -> list[EntityFinding]:
    """1 行の帰属の違反。anchor が空なら近さの検査はしない (名前の在否だけ)。"""
    entities = line_entities(text, gate.actors)
    if not entities:
        return []
    any_source = section == "discrepancies" or source_index == 0
    if any_source:
        own = "\n".join(texts.values())
        others: list[str] = []
    else:
        own = texts.get(source_index, "")
        others = [t for i, t in texts.items() if i != source_index]
    findings: list[EntityFinding] = []
    supported: dict[int, Support] = {}
    for k, ent in enumerate(entities):
        support = _classify(ent, own, others, gate)
        supported[k] = support
        if _counts_as_unsupported(ent, support):
            findings.append(EntityFinding(ENTITY_UNSUPPORTED, support))
    if any_source or not anchor.strip():
        return findings
    for ent in subject_entities(text, entities):
        if supported[entities.index(ent)] != "here":
            continue
        if far_from_anchor(ent, anchor, own, gate.window):
            findings.append(EntityFinding(ENTITY_FAR_FROM_ANCHOR, ent.kind))
    return findings
