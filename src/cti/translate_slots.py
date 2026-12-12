"""翻訳の枠: 識別子・数量を LLM に渡さず、訳の後にコードが原文のまま (数量は換算して) 戻す。

背景 (docs/replay_prereg/translate_prod_1212.md §7): 重い問題の大半は識別子・版番号・数量の
1 文字単位の崩れ (``CVE-2026-123639`` → ``123963``、``1.31.9`` → ``31.9``、
``100 billion`` → ``100億`` 等)。素通し (``translate_passthrough``) の流儀を散文中の識別子へ
広げる: LLM は文だけを書き、識別子・版・数量はコードが決める。

- ``⟦I{n}⟧`` 識別子 (``TRANSLATE_IDENTIFIER_SLOTS``)。検出は ``tools.identifier_match`` の
  抽出 (CVE・IP・ハッシュ・版・アクター ID。CVSS は枠にしない) + 形で決まる少数の追加規則
  (ハイフン混じりの版・KB・ATT&CK ID・小文字始まりのキャメルケース・パス)。辞書は持たない
- ``⟦Q{n}⟧`` 数量 (``TRANSLATE_QUANTITY_SLOTS``、``translate_quantity``)。復元は換算後の文字列
- 既存の ``⟦K⟧`` ``⟦U⟧`` のトークンの中は触らない。番号は種別ごとに独立
本文・訳文はログに出さない (件数のみ)。
"""

from __future__ import annotations

import os
import re
from bisect import bisect_right
from dataclasses import dataclass

from src.cti.translate_quantity import find_quantity_spans
from src.tools.identifier_match import (
    _VERSION_CONTEXT_RE,
    _VERSION_WINDOW,
    extract_identifiers,
)

IDENTIFIER_ENV = "TRANSLATE_IDENTIFIER_SLOTS"
QUANTITY_ENV = "TRANSLATE_QUANTITY_SLOTS"

#: 枠の説明 (システムプロンプトへの追記。旗 0 のプロンプトは不変)
IDENTIFIER_SYSTEM_SUFFIX = (
    "\n- ⟦I1⟧ のような ⟦I…⟧ のトークンは識別子 (CVE・版番号・属性名・パス等) の置き場所の印。"
    "訳さず・一字も変えず・分解せず、出力の同じ位置へそのまま残す"
)
QUANTITY_SYSTEM_SUFFIX = (
    "\n- ⟦Q1⟧ のような ⟦Q…⟧ のトークンは数量 (数 + 桁) の置き場所の印。"
    "数字や桁の語を書き足さず、一字も変えずに同じ位置へ残す。"
    "単位の語 (ユーロ・件・人 等) はトークンの外に日本語で書く"
)

SLOT_TOKEN_RE = re.compile(r"⟦[KUIQ]\d+⟧")
_PARA_BREAK_RE = re.compile(r"\n\s*\n")
_MANGLED_RE = re.compile(r"[\[【〚⟦<{（(]\s*([IQＩＱ])\s*([0-9０-９]+)\s*[\]】〛⟧>}）)]")
_FULLWIDTH_DIGITS = str.maketrans("０１２３４５６７８９", "0123456789")

_OCTET = r"(?:25[0-5]|2[0-4]\d|1?\d?\d)"
_EXTRA_RES: tuple[re.Pattern[str], ...] = (
    # ハイフン混じりの版 (7.2-64570-4)
    re.compile(r"(?<![A-Za-z0-9_.])\d+\.\d+(?:\.\d+)*(?:-\d+)+(?![A-Za-z0-9_])"),
    # 3〜4 部の版 (文末のピリオドが続いても拾う。抽出器は直後の「.」で捨てる)
    re.compile(r"(?<![A-Za-z0-9_.])\d{1,4}(?:\.\d{1,5}){2,3}(?![A-Za-z0-9_]|\.\d)"),
    # IPv4 (defang・ポート込み)
    re.compile(rf"(?<![\w.]){_OCTET}(?:\[?\.\]?{_OCTET}){{3}}(?::\d{{1,5}})?(?![\w]|\.\d)"),
    re.compile(r"(?<![A-Za-z0-9])KB\d{5,7}(?![0-9])"),
    re.compile(r"(?<![A-Za-z0-9])T\d{4}(?:\.\d{3})?(?![0-9A-Za-z])"),
    # 小文字始まりで内側に大文字が 2 つ以上 (otherWellKnownObjects)
    re.compile(r"(?<![A-Za-z0-9_])[a-z]+(?:[A-Z][a-z0-9]*){2,}(?![A-Za-z0-9_])"),
    # 拡張子つきのパス・2 階層以上のエンドポイント
    re.compile(r"(?<![\w/:.])/(?:[\w.\-]+/)*[\w\-]+\.[A-Za-z]{2,5}(?![\w/])"),
    re.compile(r"(?<![\w/:.])/[A-Za-z0-9_\-]+(?:/[A-Za-z0-9_.\-]+)+"),
)
_EXTRACTED_KINDS = frozenset({"cve", "ip", "hash", "version", "actor_id"})
_TRAILING_STRIP = ".-,"


def _mode(env: str) -> str:
    raw = os.environ.get(env, "0").strip().lower()
    if raw in ("1", "true", "on"):
        return "1"
    return "shadow" if raw == "shadow" else "0"


def identifier_slots_mode() -> str:
    """``TRANSLATE_IDENTIFIER_SLOTS`` (0 / shadow / 1、既定 0)。未知の値は 0。"""
    return _mode(IDENTIFIER_ENV)


def quantity_slots_mode() -> str:
    """``TRANSLATE_QUANTITY_SLOTS`` (0 / shadow / 1、既定 0)。未知の値は 0。"""
    return _mode(QUANTITY_ENV)


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    kind: str  # "I" / "Q"
    original: str
    restored: str


@dataclass(frozen=True)
class Slot:
    kind: str
    index: int
    original: str
    restored: str
    para: int  # 元の段落番号 (落ちたときの足し先)

    @property
    def token(self) -> str:
        return f"⟦{self.kind}{self.index}⟧"


@dataclass(frozen=True)
class SlottedChunk:
    text: str
    slots: tuple[Slot, ...]

    def count(self, kind: str) -> int:
        return sum(1 for s in self.slots if s.kind == kind)


@dataclass(frozen=True)
class SlotRestore:
    text: str
    lost_identifiers: int
    lost_quantities: int


# 数量・割合の語が直後に続く数は版ではない (2.5 million / 2.5 times / 2.5%)
_QUANTITY_FOLLOW_RE = re.compile(
    r"\s*(?:thousand|million|billion|trillion|percent|times|x\b|×|%)", re.IGNORECASE
)
# 欧州式の日付 (12.11.2026) は版ではない
_DATE_RE = re.compile(r"\d{1,2}\.\d{1,2}\.(?:19|20)\d{2}")
_URL_RE = re.compile(r"(?:https?|hxxps?)://[^\s<>\"'「」）)\]]+", re.IGNORECASE)


def _keep_extracted(text: str, kind: str, raw: str, start: int, end: int) -> bool:
    """抽出器が見つけた値の 1 出現を枠にしてよいか (位置ごとに判断する)。"""
    if kind != "version":
        return True
    if _DATE_RE.fullmatch(raw) or _QUANTITY_FOLLOW_RE.match(text, end):
        return False
    if raw.count(".") >= 2:
        return True
    window = text[max(0, start - _VERSION_WINDOW) : end + _VERSION_WINDOW]
    return bool(_VERSION_CONTEXT_RE.search(window))


def _raw_spans(text: str) -> list[tuple[int, int]]:
    raw: list[tuple[int, int]] = []
    for ident in extract_identifiers(text):
        if ident.kind not in _EXTRACTED_KINDS:
            continue
        pattern = re.compile(
            rf"(?<![A-Za-z0-9_])(?<!\d\.){re.escape(ident.raw)}(?![A-Za-z0-9_]|\.\d)",
            re.IGNORECASE,
        )
        raw.extend(
            (m.start(), m.end())
            for m in pattern.finditer(text)
            if _keep_extracted(text, ident.kind, ident.raw, m.start(), m.end())
        )
    for pattern in _EXTRA_RES:
        for m in pattern.finditer(text):
            end = m.end()
            while end > m.start() + 1 and text[end - 1] in _TRAILING_STRIP:
                end -= 1
            if _DATE_RE.fullmatch(text[m.start() : end]) or _QUANTITY_FOLLOW_RE.match(text, end):
                continue
            raw.append((m.start(), end))
    return raw


def find_identifier_spans(text: str) -> list[Span]:
    """識別子の位置を返す (重なりは長い方・先に始まる方)。トークン内かの判定はしない。

    版・IP などは出現ごとに位置で判断する (同じ文字列の別の出現は巻き込まない)。
    URL の中は素通しの担当なので枠にしない。
    """
    urls = [(m.start(), m.end()) for m in _URL_RE.finditer(text)]
    raw = [(b, e) for b, e in _raw_spans(text) if not any(b < ue and e > ub for ub, ue in urls)]
    raw.sort(key=lambda p: (p[0], -(p[1] - p[0])))
    spans: list[Span] = []
    for start, end in raw:
        if not spans or start >= spans[-1].end:
            value = text[start:end]
            spans.append(Span(start, end, "I", value, value))
    return spans


def _quantity_spans(text: str) -> list[Span]:
    return [Span(q.start, q.end, "Q", q.original, q.restored) for q in find_quantity_spans(text)]


def _outside_tokens(spans: list[Span], text: str) -> list[Span]:
    regions = [(m.start(), m.end()) for m in SLOT_TOKEN_RE.finditer(text)]
    return [s for s in spans if not any(s.start < e and s.end > b for b, e in regions)]


def apply_slots(text: str, *, identifiers: bool, quantities: bool) -> SlottedChunk:
    """旗の立った種別だけを枠へ置き換える (純粋関数)。数量は識別子より先に取る。"""
    spans: list[Span] = []
    if quantities:
        spans.extend(_outside_tokens(_quantity_spans(text), text))
    if identifiers:
        taken = [(s.start, s.end) for s in spans]
        spans.extend(
            s
            for s in _outside_tokens(find_identifier_spans(text), text)
            if not any(s.start < e and s.end > b for b, e in taken)
        )
    spans.sort(key=lambda s: s.start)
    breaks = [m.end() for m in _PARA_BREAK_RE.finditer(text)]
    counters = {"I": 0, "Q": 0}
    slots: list[Slot] = []
    pieces: list[str] = []
    cursor = 0
    for span in spans:
        counters[span.kind] += 1
        slot = Slot(
            span.kind,
            counters[span.kind],
            span.original,
            span.restored,
            bisect_right(breaks, span.start),
        )
        slots.append(slot)
        pieces.append(text[cursor : span.start])
        pieces.append(slot.token)
        cursor = span.end
    pieces.append(text[cursor:])
    return SlottedChunk("".join(pieces), tuple(slots))


def normalize_mangled_slot_tokens(
    text: str, identifiers: int, quantities: int, source: str = ""
) -> str:
    """崩れた ``[I1]`` ``【Q2】`` 等を正しい形へ。

    直すのは番号が実在の範囲で、出力に正しい ``⟦…⟧`` がまだ無い番号だけ。
    原文 (``source``) に元からある同じ形 (``(Q1)`` 等) は直さない。
    """

    def repl(m: re.Match[str]) -> str:
        kind = "I" if m.group(1) in "IＩ" else "Q"
        n = int(m.group(2).translate(_FULLWIDTH_DIGITS))
        limit = identifiers if kind == "I" else quantities
        proper = f"⟦{kind}{n}⟧"
        if m.group(0) == proper or not 1 <= n <= limit:
            return m.group(0)
        if proper in text or (source and m.group(0) in source):
            return m.group(0)
        return proper

    return _MANGLED_RE.sub(repl, text)


def _restore_bare_tokens(text: str, slots: tuple[Slot, ...], source: str) -> str:
    """括弧を落とした裸の ``I1`` / ``Q1`` を、本物の枠が無い番号だけ枠へ戻す。

    原文に元からある同じ綴り (``Q1 revenue`` 等) は触らない。
    """
    plain_source = SLOT_TOKEN_RE.sub("", source)
    for slot in slots:
        if slot.token in text:
            continue
        bare = f"{slot.kind}{slot.index}"
        if re.search(rf"(?<![A-Za-z0-9]){bare}(?![A-Za-z0-9])", plain_source):
            continue
        text = re.sub(rf"(?<![A-Za-z0-9⟦]){bare}(?![A-Za-z0-9⟧])", slot.token, text, count=1)
    return text


def _append_missing(text: str, missing: list[Slot]) -> str:
    """落ちた枠のトークンを、元の段落に当たる出力の段落の末尾へ足す。"""
    paras = re.split(r"(\n\s*\n)", text)
    bodies = list(range(0, len(paras), 2))
    for slot in missing:
        pos = bodies[min(slot.para, len(bodies) - 1)]
        paras[pos] = f"{paras[pos].rstrip()} {slot.token}"
    return "".join(paras)


def _swap(text: str, token: str, replacement: str) -> str:
    """最初の 1 つだけを戻し、重複して出たトークンは消す (素通しと同じ規則)。"""
    head, sep, tail = text.partition(token)
    if not sep:
        return text
    return head + replacement + tail.replace(token, "")


def restore_slots(slotted: SlottedChunk, translated: str) -> SlotRestore:
    """訳文の枠を戻す。落ちた枠は元の段落の末尾へ足し、その件数を返す。"""
    text = normalize_mangled_slot_tokens(
        translated, slotted.count("I"), slotted.count("Q"), slotted.text
    )
    text = _restore_bare_tokens(text, slotted.slots, slotted.text)
    missing = [s for s in slotted.slots if s.token not in text]
    if missing:
        text = _append_missing(text, missing)
    for slot in slotted.slots:
        text = _swap(text, slot.token, slot.restored)
    return SlotRestore(
        text,
        sum(1 for s in missing if s.kind == "I"),
        sum(1 for s in missing if s.kind == "Q"),
    )
