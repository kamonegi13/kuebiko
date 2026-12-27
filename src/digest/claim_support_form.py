"""文ごとの裏付け判定 (PIR 要点の claim gate) の問いの形。

``yesno`` (既定) は従来の Yes/No 1 問 (``pir_daily_focus._claim_question``)。``nli3`` は s27 の教師
(``[task: claim_support]``、docs/claim_support_probe_v2_result.md §5 (ii)) と同じ NLI 3 択
(A = 記事から読み取れる / B = 食い違う / C = 記事に書かれていない) を**記事ごとに** 1 問ずつ当て、
文の裏付け = 記事ごとの P(A) の最大 (仕様の FA の点の定義。B・C はどちらも「裏付けなし」で、
点に使うのは P(A) だけ)。

⚠ ``fa_question`` / ``article_block`` の文面は教師
(scripts/claim_probe_v2/forms.py) と**バイト一致**
でなければならない (tests/unit/test_claim_support_form.py が固定)。変えるときは s27 を学び直す。
"""

from __future__ import annotations

import re
from typing import Literal

from src.tools import env

#: 旗。``yesno`` (既定・従来) / ``nli3``。
PIR_FOCUS_CLAIM_FORM_ENV = "PIR_FOCUS_CLAIM_FORM"
NLI3_CHOICES: tuple[str, str, str] = ("A", "B", "C")
#: 3 択の「裏付けあり」の選択肢 (点 = この確率の最大)
NLI3_SUPPORTED = "A"
#: nli3 のしきい値を ``probe_thresholds.json`` に置くときの問い名
#: (項が無ければ未較正 = 判定を使わず通す)
NLI3_QUESTION = "nli3_a"

ClaimForm = Literal["yesno", "nli3"]


def claim_form() -> ClaimForm:
    """問いの形。``PIR_FOCUS_CLAIM_FORM=nli3`` のときだけ nli3、それ以外は従来の yesno。"""
    raw = env.flag(PIR_FOCUS_CLAIM_FORM_ENV, "yesno").strip().lower()
    return "nli3" if raw == "nli3" else "yesno"


def article_block(i: int, head: str, text: str) -> str:
    """記事 1 件の表示 (教師の ``forms.article_block`` と同一)。

    ``head`` が ``[記事`` で始まらなければ先頭の ``[N]`` を外して ``[記事{i}]`` を付ける。
    """
    if not head.startswith("[記事"):
        head = re.sub(r"^\[\d+\]\s*", "", head)
        head = f"[記事{i}] {head}"
    return f"{head}\n  要約: {text}" if text else head


def fa_question(sentence: str, article: str) -> str:
    """NLI 3 択の問い (教師の ``forms.fa_question`` と同一)。"""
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
