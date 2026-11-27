# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""群化の対の判定 v2 の問い (Jev 型、logprob で選択肢の確率を読む、2026-11-27)。

1 組に 2 問: (a) 定義 v2 の要点 + 2 記事の見出しと要約 → 4 択 (同一 / 系統 / 包含 / 別)、
(b) 今の対の判定の問い (``pair_judge.SYSTEM`` + 要約 420 字) → はい / いいえ。
文面は検証 (data/eval/grouping_v2_s1/pair_probe.py、V1 の合格) と**同じ**であること —
変えたら ``QUESTION_VERSION`` を上げ、モデルを学び直す (確率の目盛りが変わる)。
"""

from __future__ import annotations

from src.config_loader import AppConfig
from src.eventnews import pair_judge
from src.eventnews.judge_v2 import DEF_CHOICES, PairProbe
from src.tools.decision_probe import probe_choice
from src.tools.model_tiers import Step

QUESTION_VERSION = "pair-def-v2-1"

DEFINITION = (
    "事象ニュースの「同じ事象」の定義: 1 つの事象 = 同じ行為者 (または原因) による同じ対象への、ひとまとまりの出来事の報道の束。"
    "同じ事案の別媒体の報道・第 n 報 (被害の確認・調査結果・当局の帰属や警告) は同じ事象。"
    "脆弱性の修正 ⇔ その悪用・KEV 追加、事案を受けた別の主体の動き (行政の処分・否定声明・対策の発表) は別の事象で系統。"
    "片方が別々の複数の事案を並べた記事 (日報・まとめ・一括の勧告) で、もう片方がその 1 件なら包含。それ以外は別。"
)
_ASK = "記事A と記事B の関係はどれか。同一=同じ事象 / 系統=別の事象だが系統 / 包含=まとめと 1 件 / 別=別の事象"


def _art(title: str, summary: str, label: str) -> str:
    return f"記事{label}: 見出し: {title}\n要約: {summary}"


def definition_question(a: tuple[str, str], b: tuple[str, str]) -> str:
    """(見出し, 要約) の組 2 つ → 定義 v2 の 4 択の問い。"""
    return f"{DEFINITION}\n\n{_art(a[0], a[1], 'A')}\n\n{_art(b[0], b[1], 'B')}\n\n{_ASK}"


def current_question(a: tuple[str, str, str], b: tuple[str, str, str]) -> str:
    """(見出し, 要約, 媒体) の組 2 つ → 今の対の判定の問い。"""
    return f"{pair_judge.SYSTEM}\n\n{pair_judge.build_prompt(a[0], a[1], a[2], b[0], b[1], b[2])}"


async def probe_pair(
    a: tuple[str, str, str], b: tuple[str, str, str], *, config: AppConfig, model: str | None = None
) -> PairProbe:
    """2 問を当てる。失敗した問いは None (特徴量では中立 0.5 として扱う)。"""
    p_def = await probe_choice(
        Step.PAIR_JUDGE, definition_question(a[:2], b[:2]), DEF_CHOICES, config=config, model=model
    )
    p_cur = await probe_choice(
        Step.PAIR_JUDGE, current_question(a, b), ("はい", "いいえ"), config=config, model=model
    )
    return PairProbe(p_def=p_def, p_cur=None if p_cur is None else p_cur.get("はい"))
