# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""群化の対の問い v3 (Jev 型、logprob、2026-11-28)。docs/eventnews_grouping_redesign.md §3.1。

v2 (``pair_probe``) からの変更 — 変えたら ``QUESTION_VERSION_V3`` を上げ、``pair_judge_v3.json`` を学び直す:

1. 文面を**決め手の順**に並べ直す (docs/eventnews_sameness_cues.md §4 (a)): ① 範囲 (並べた記事 ⇔ その 1 件 = 包含) →
   ② 同一の決め手 (同じ発表元の同じ発表・同じ行為の第 n 報) → ③ 系統の決め手 (同じ識別子で行為が違う・別の主体の動き・
   提供者 ⇔ 利用企業) → ④ 別。11-28 の定義 (§1.1 提供者と下流) と境目 U1〜U3 (§1.2) を含む。
2. **Gemma 4 の書式**で読む (``decision_probe`` に形式を明示)。v2 は Gemma 3 の書式のまま (旧い目盛りの記録を守る)。
3. **新しい記事を先頭** (記事A) に置く。定義の文 + 新しい記事までが同じ新しい記事の候補で共通になり、
   Ollama が先頭の KV を使い回せる (同じ新しい記事の候補は続けて問う)。
4. 記事ごとの**欄の行** (範囲・行為・発表元・日付・識別子) を任意で足す。欄が無ければ行を出さない。
   本文は渡さない。

本番の判断は変えない (呼び手は ``EVENTNEWS_ONE_PATH=shadow`` の影の記録だけ)。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from src.eventnews.article_scope import SCOPE_LABELS_JA, ArticleScope
from src.eventnews.judge_v2 import DEF_CHOICES
from src.tools.decision_probe import probe_choice
from src.tools.model_tiers import Step
from src.tools.probe_format import PROBE_FORMAT_GEMMA4

if TYPE_CHECKING:
    from src.config_loader import AppConfig

#: 問いの版。文面・欄の行の形・書式のどれかを変えたら上げる (確率の使い回しの鍵にもなる)。
QUESTION_VERSION_V3 = "pair-def-v3-g4-1"
#: 欄の行を付けた版の鍵 (同じ組でも欄の有無で確率が違うので別に使い回す)。
QUESTION_VERSION_V3_FIELDS = "pair-def-v3-g4-fields-1"
#: 読む形式 (v3 は Gemma 4 の確率で学習する)。
PROBE_FORMAT_V3 = PROBE_FORMAT_GEMMA4
#: 識別子の行に出す上限 (長い一括の勧告で入力が伸びないように)。
MAX_IDENTIFIERS = 6

DEFINITION_V3 = (
    "事象ニュースの「同じ事象」の定義: 1 つの事象 = 同じ行為者 (または原因) による同じ対象への、ひとまとまりの出来事 (事案) の報道の束。次の順に判断する。\n"
    "(1) 範囲: 片方が別々の事案を並べた記事 (日報・週報・まとめ・流出サイトの複数の被害者の一覧・KEV への一括の追加・複数のベンダーや多数の製品の更新の一覧。"
    "題が 1 件の事案でも中身が別々の事案を並べるなら並べた記事) で、もう片方がその中の 1 件なら包含。\n"
    "(2) 同一: 同じ発表元の同じ発表 (同じ報告・同じ勧告・同じ声明・同じ掲載) を別の媒体・言語・切り口で報じたもの。"
    "または同じ行為者の同じ対象への同じ行為の第 n 報 (被害の確認・件数の確定・帰属・当局の警告・事後分析。数値が更新されていても同じ)。"
    "当局の 1 本の発表に含まれる複数の措置も同一。\n"
    "(3) 系統: 同じ識別子や同じ対象を持つが行為が違うもの (脆弱性の修正 ⇔ その悪用・KEV への追加・PoC や解析の公開・露出の観測)。"
    "事案を受けた別の主体の動き (処分・否定声明・対策の発表・別のベンダーの修正・別々に出た当局の措置)。"
    "提供者・委託先の侵害 ⇔ 利用企業・委託元が公表した自社の被害、別々の利用企業どうしの公表。\n"
    "(4) 別: 同じ名前に触れるだけ (背景・解説・統計)、同じ流出サイト・同じ書式の別の被害者、同じ製品の別の脆弱性、"
    "同じ被害組織の別の侵入、同じ行為者の別の作戦。"
)
_ASK_V3 = "記事A (新しい記事) と記事B の関係はどれか。同一=同じ事象 / 系統=別の事象だが系統 / 包含=まとめと 1 件 / 別=別の事象"


@dataclass(frozen=True)
class ArticleFields:
    """記事ごとの欄 (どれも任意。None・空は行を出さない)。"""

    scope: ArticleScope | None = None
    act: str | None = None
    source: str | None = None
    #: 例 "発生 2026-11-20 (公表日)"。組み立ては呼び手
    date: str | None = None
    identifiers: Sequence[str] = ()


@dataclass(frozen=True)
class ArticleText:
    title: str
    summary: str
    fields: ArticleFields | None = None


def _field_lines(f: ArticleFields | None) -> list[str]:
    if f is None:
        return []
    lines: list[str] = []
    if f.scope is not None and f.scope in SCOPE_LABELS_JA:
        lines.append(f"範囲: {SCOPE_LABELS_JA[f.scope]}")
    if f.act:
        lines.append(f"行為: {f.act}")
    if f.source:
        lines.append(f"発表元: {f.source}")
    if f.date:
        lines.append(f"日付: {f.date}")
    ids = [i for i in dict.fromkeys(f.identifiers) if i][:MAX_IDENTIFIERS]
    if ids:
        lines.append("識別子: " + ", ".join(ids))
    return lines


def article_block(
    art: ArticleText, label: str, *, new: bool = False, with_fields: bool = False
) -> str:
    head = f"記事{label}{' (新しい記事)' if new else ''}: 見出し: {art.title}\n要約: {art.summary}"
    extra = _field_lines(art.fields) if with_fields else []
    return "\n".join([head, *extra])


def definition_question_v3(
    new: ArticleText, other: ArticleText, *, with_fields: bool = False
) -> str:
    """新しい記事を記事A (先頭) に置いた v3 の 4 択の問い。"""
    return (
        f"{DEFINITION_V3}\n\n{article_block(new, 'A', new=True, with_fields=with_fields)}\n\n"
        f"{article_block(other, 'B', with_fields=with_fields)}\n\n{_ASK_V3}"
    )


def question_version(*, with_fields: bool) -> str:
    return QUESTION_VERSION_V3_FIELDS if with_fields else QUESTION_VERSION_V3


async def probe_current_g4(
    a: tuple[str, str, str], b: tuple[str, str, str], *, config: AppConfig, model: str | None = None
) -> float | None:
    """今の対の問い (``pair_probe.current_question``) を Gemma 4 の書式で当てた「はい」の確率。"""
    from src.eventnews.pair_probe import current_question

    got = await probe_choice(
        Step.PAIR_JUDGE,
        current_question(a, b),
        ("はい", "いいえ"),
        config=config,
        model=model,
        probe_format=PROBE_FORMAT_V3,
    )
    return None if got is None else got.get("はい")


async def probe_pair_v3(
    new: ArticleText,
    other: ArticleText,
    *,
    config: AppConfig,
    model: str | None = None,
    with_fields: bool = False,
) -> dict[str, float] | None:
    """v3 の問いを 1 回当てる (Gemma 4 の書式)。失敗は None。"""
    return await probe_choice(
        Step.PAIR_JUDGE,
        definition_question_v3(new, other, with_fields=with_fields),
        DEF_CHOICES,
        config=config,
        model=model,
        probe_format=PROBE_FORMAT_V3,
    )
