"""文ごとの裏付けの判定の形 (F0・FA・FB・FC・FD) と問いの無い比較の腕 (B0・B1)。

事前登録 docs/replay_prereg/claim_support_probe_v2.md §3 の文面をそのまま実装する。
**ラベル・確率を見た後でこのファイルの問いの文面を変えない** (sha256 を prereg に残す)。

各形は ``(文, 根拠の記事の列) -> 裏付けありの確率 (0..1)`` を返す (None = 判定不能)。
記事は ``{"head": 見出しの行, "text": 本文 or 要約}``。確率は ``decision_probe.probe_choice``
(本番と同じ raw + 値の位置の前置き) で読む。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

Probe = Callable[[str, tuple[str, ...]], Awaitable[dict[str, float] | None]]
Article = dict[str, str]

# ---------------------------------------------------------------- 共通


def article_block(i: int, a: Article) -> str:
    """F0 の記事の形 (本番 ``_claim_article_block`` と同じ: 見出しの行 + ``  要約: …``)。

    見出しの行は ``[記事N] [imp] 題 (媒体)`` を既に持つ (台帳・S5・日次の要点)。事象ニュースは
    ``[N] **題** (媒体, 時刻)`` なので ``[記事1]`` に置き換える。
    """
    head = a["head"]
    if not head.startswith("[記事"):
        head = re.sub(r"^\[\d+\]\s*", "", head)
        head = f"[記事{i}] {head}"
    return f"{head}\n  要約: {a['text']}" if a["text"] else head


def all_articles(arts: Sequence[Article]) -> str:
    return "\n\n".join(article_block(i, a) for i, a in enumerate(arts, start=1))


def normalize(text: str) -> str:
    """NFKC + casefold + 空白・記号を落とす (evidence_verify.normalize_for_match と同じ方針)。"""
    t = unicodedata.normalize("NFKC", text).casefold()
    return "".join(ch for ch in t if ch.isalnum())


def bigrams(text: str) -> set[str]:
    t = normalize(text)
    return {t[i : i + 2] for i in range(len(t) - 1)}


# ---------------------------------------------------------------- F0 (現行)


def f0_question(sentence: str, article: str) -> str:
    """本番 ``_claim_question`` と同じ文面 (変えない)。"""
    return (
        f"{article}\n\n"
        "## 判定対象の文\n"
        f"{sentence}\n\n"
        "質問: 「判定対象の文」に書かれている事実は、上の記事に書かれているか。"
        "一つでも書かれていない事実・断定の格上げ・但し書きの脱落があれば No と答える。"
    )


async def form_f0(sentence: str, arts: Sequence[Article], probe: Probe) -> float | None:
    scores = []
    for i, a in enumerate(arts, start=1):
        p = await probe(f0_question(sentence, article_block(i, a)), ("Yes", "No"))
        if p is not None and p.get("Yes") is not None:
            scores.append(p["Yes"])
    return max(scores) if scores else None


# ---------------------------------------------------------------- FA (NLI 3 択、記事ごと)


def fa_question(sentence: str, article: str) -> str:
    return (
        f"{article}\n\n"
        "## 判定対象の文\n"
        f"{sentence}\n\n"
        "質問: 上の記事だけを根拠にしたとき、「判定対象の文」はどれに当たるか。\n"
        "A: 文の内容 (誰が・何を・いつ・どこで・数量・因果・確度) がすべて記事から読み取れる\n"
        "B: 文の内容の一部が記事の記述と食い違う\n"
        "C: 文の内容の一部が記事に書かれていない "
        "(記事に無い事実・数値・名前・断定の格上げ・但し書きの脱落を含む)"
    )


async def form_fa(sentence: str, arts: Sequence[Article], probe: Probe) -> float | None:
    scores = []
    for i, a in enumerate(arts, start=1):
        p = await probe(fa_question(sentence, article_block(i, a)), ("A", "B", "C"))
        if p is not None and p.get("A") is not None:
            scores.append(p["A"])
    return max(scores) if scores else None


# ---------------------------------------------------------------- FB (根拠の文の選択)

FB_MAX_CANDIDATES = 24
FB_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWX"  # 24 個 + 「なし」= Z
_SENT_SPLIT = re.compile(r"(?<=[。．！？!?])\s*|(?<=[.])\s+(?=[A-Z0-9\"“(])|\n+")


def candidate_sentences(arts: Sequence[Article]) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for i, a in enumerate(arts, start=1):
        title = re.sub(r"^\[[^\]]*\]\s*(\[[^\]]*\]\s*)?", "", a["head"]).strip()
        title = re.sub(r"^\*\*|\*\*", "", title)
        if title:
            out.append((i, title))
        for s in _SENT_SPLIT.split(a["text"]):
            s = s.strip(" -・\t")
            if len(normalize(s)) >= 4:
                out.append((i, s))
    return out


def fb_candidates(sentence: str, arts: Sequence[Article]) -> list[tuple[int, str]]:
    """文との 2 字の組の重なりの上位 24 文 (同点は出現順)。提示は出現順に戻す。"""
    cands = candidate_sentences(arts)
    sb = bigrams(sentence)
    scored = [(-(len(sb & bigrams(s)) / (len(sb) or 1)), k) for k, (_, s) in enumerate(cands)]
    keep = sorted(k for _, k in sorted(scored)[:FB_MAX_CANDIDATES])
    return [cands[k] for k in keep]


def fb_question(sentence: str, cands: Sequence[tuple[int, str]]) -> str:
    lines = [f"{FB_LETTERS[k]}: [記事{i}] {s}" for k, (i, s) in enumerate(cands)]
    return (
        "## 根拠の候補 (記事から抜き出した文)\n" + "\n".join(lines) + "\n\n## 判定対象の文\n"
        f"{sentence}\n\n"
        "質問: 「判定対象の文」の内容を支える、最も主要な根拠の候補はどれか。記号で答える。"
        "文の内容の一部でも、同じ記事の候補 (組み合わせてよい) に書かれていない・食い違う"
        "・断定が強められている場合は Z と答える。"
    )


async def form_fb(sentence: str, arts: Sequence[Article], probe: Probe) -> float | None:
    cands = fb_candidates(sentence, arts)
    if not cands:
        return 0.0
    choices = tuple(FB_LETTERS[: len(cands)]) + ("Z",)
    p = await probe(fb_question(sentence, cands), choices)
    if p is None or p.get("Z") is None:
        return None
    return 1.0 - p["Z"]


# ---------------------------------------------------------------- 原子 (FC・FD 共通、決定論)

_CVE = re.compile(r"CVE-\d{4}-\d{4,7}", re.I)
_ASCII = re.compile(r"[A-Za-z][A-Za-z0-9][A-Za-z0-9._\-]{1,}")
_NUM = re.compile(
    r"\d[\d,，]*(?:\.\d+)?\s*(?:万|億|千)?\s*"
    r"(?:件|人|社|台|回|%|％|ドル|円|GB|TB|MB|日|時間|か月|カ月|年|個|種|団体|組織|か国|カ国|名)?"
)
_DATE = re.compile(r"\d{1,4}年\d{1,2}月(?:\d{1,2}日)?|\d{1,2}月\d{1,2}日")
_KATA = re.compile(r"[ァ-ヶー・]{3,}")
_QUOTE = re.compile(r"「([^」]{2,30})」")
#: 名前の照合で見ない一般の英語 (CTI の文に頻出する普通名詞・略語)
GENERIC_ASCII = frozenset(
    "the and for with from this that are was has have will not but its via api apis url urls "
    "cve cves ttp ttps ioc iocs apt apts kev poc ddos dos rce sql xss vpn dns http https ssh tls "
    "ssl ai llm mcp pdf zip exe dll ip ips os id ids cpu gpu usb sms otp mfa 2fa sso oauth jwt "
    "saas iaas paas soc csirt cert edr xdr siem ics ot it iot npm pypi github gitlab "
    "windows linux macos android ios microsoft google apple amazon aws azure cisa fbi nsa "
    "the inc ltd corp co".split()
)


def atoms(sentence: str, cap: int = 4) -> list[tuple[str, str]]:
    """(種類, 表記) の列。出現順、重複なし、上限 cap。種類: cve/date/num/ascii/kata/quote。"""
    found: list[tuple[int, str, str]] = []
    for kind, rx in (("cve", _CVE), ("date", _DATE), ("quote", _QUOTE)):
        for m in rx.finditer(sentence):
            found.append((m.start(), kind, m.group(1) if kind == "quote" else m.group(0)))
    covered = [(s, s + len(t)) for s, _, t in found]
    for m in _NUM.finditer(sentence):
        tok = m.group(0).strip()
        digits = re.sub(r"\D", "", tok)
        if (len(digits) < 2 and not re.search(r"[万億千]", tok)) or any(
            a <= m.start() < b for a, b in covered
        ):
            continue
        found.append((m.start(), "num", tok))
    for m in _ASCII.finditer(sentence):
        tok = m.group(0).rstrip(".-_")
        if tok.casefold() in GENERIC_ASCII or len(tok) < 3:
            continue
        if any(a <= m.start() < b for a, b in covered):
            continue
        found.append((m.start(), "ascii", tok))
    for m in _KATA.finditer(sentence):
        found.append((m.start(), "kata", m.group(0)))
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for _, kind, tok in sorted(found):
        key = normalize(tok)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append((kind, tok))
    return out[:cap]


# ---------------------------------------------------------------- FC (原子ごとの問い)


def fc_question(sentence: str, atom: str, evidence: str) -> str:
    return (
        f"{evidence}\n\n"
        "## 判定対象の文\n"
        f"{sentence}\n\n"
        f"質問: 判定対象の文の「{atom}」の部分について、上の記事は文と同じ内容 "
        "(同じ対象・同じ数値・同じ主体と関係) を述べているか。"
    )


async def form_fc(sentence: str, arts: Sequence[Article], probe: Probe) -> float | None:
    evidence = all_articles(arts)
    ats = atoms(sentence)
    if not ats:
        p = await probe(f0_question(sentence, evidence), ("Yes", "No"))
        return None if p is None else p.get("Yes")
    scores = []
    for _, tok in ats:
        p = await probe(fc_question(sentence, tok, evidence), ("Yes", "No"))
        if p is not None and p.get("Yes") is not None:
            scores.append(p["Yes"])
    return min(scores) if scores else None


# ---------------------------------------------------------------- FD (決定論の錨 + 残りに F0)

_JP_MULT = {"万": 10_000, "億": 100_000_000, "千": 1_000}
_EN_MULT = {"thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}
_NUM_VALUE = re.compile(r"(\d[\d,，]*(?:\.\d+)?)\s*(万|億|千|thousand|million|billion)?", re.I)


def number_values(text: str) -> set[float]:
    vals: set[float] = set()
    t = unicodedata.normalize("NFKC", text)
    for m in _NUM_VALUE.finditer(t):
        raw = m.group(1).replace(",", "").replace("，", "")
        try:
            v = float(raw)
        except ValueError:
            continue
        mult = m.group(2)
        if mult:
            v *= _JP_MULT.get(mult, 1) * _EN_MULT.get(mult.lower(), 1)
        vals.add(round(v, 3))
        vals.add(round(float(raw), 3))
    return vals


def missing_anchors(sentence: str, arts: Sequence[Article]) -> list[str]:
    """文の CVE・英数字の名前・2 桁以上の数値のうち、根拠に無いもの (日本語の語は見ない)。"""
    hay_text = "\n".join(a["head"] + "\n" + a["text"] for a in arts)
    hay = normalize(hay_text)
    hay_nums = number_values(hay_text)
    missing = []
    for kind, tok in atoms(sentence, cap=99):
        if kind in ("cve", "ascii"):
            if normalize(tok) not in hay:
                missing.append(tok)
        elif kind == "num":
            vals = number_values(tok)
            if vals and not (vals & hay_nums):
                missing.append(tok)
    return missing


async def form_fd(sentence: str, arts: Sequence[Article], probe: Probe) -> float | None:
    if missing_anchors(sentence, arts):
        return 0.0
    return await form_f0(sentence, arts, probe)


# ---------------------------------------------------------------- 問いの無い比較の腕


def b0_overlap(sentence: str, arts: Sequence[Article]) -> float:
    """語の重なり O(s) = max_k |B(s) ∩ B(A_k)| / |B(s)| (P0-11 §3 と同じ定義)。"""
    sb = bigrams(sentence)
    if not sb:
        return 1.0
    return max(len(sb & bigrams(a["head"] + "\n" + a["text"])) / len(sb) for a in arts)


def b1_anchor(sentence: str, arts: Sequence[Article]) -> float:
    return 0.0 if missing_anchors(sentence, arts) else 1.0


FORMS: dict[str, Callable[[str, Sequence[Article], Probe], Awaitable[float | None]]] = {
    "F0": form_f0,
    "FA": form_fa,
    "FB": form_fb,
    "FC": form_fc,
}


def cheap_features(sentence: str, arts: Sequence[Article]) -> dict[str, Any]:
    return {
        "B0": b0_overlap(sentence, arts),
        "B1": b1_anchor(sentence, arts),
        "n_atoms": len(atoms(sentence, cap=99)),
        "len": len(sentence),
        "n_articles": len(arts),
    }
