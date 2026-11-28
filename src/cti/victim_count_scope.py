"""被害の件数を「この記事の被害組織自身の漏えい」に絞る (2026-11-28、配信面の監査 P10)。

``importance_v2.stated_victim_count`` は被害の語のある文の最大の数を取るため、委託先・運営元の
全体の件数 (配信先リスト約 11 万件・宛先アドレス約 100 万件) や会員の総数 (会員数は 150 万人) を
拾い、小規模の漏えいを S3 (large_magnitude → alert) にしていた (alert の国内漏えい 28 件中 3 件)。

旗 ``VICTIM_COUNT_SCOPED`` (``0`` / ``shadow`` / ``1``、コードの既定 0 = 従来と同一):

- 規模の語 (会員数・利用者数・登録者数・顧客数) の直後の数は数えない (「漏えいした会員数は…」の
  ように直前に被害の語があれば数える)。
- 第三者の範囲の文 (運営元・提供元・全体・利用企業・配信先リスト・合算など) の数は、
  他の文に件数があるときは数えない (件数がその文にしか無ければ従来どおり数える —
  運営元自身が被害組織の記事を落とさない)。

``shadow`` は従来の値を返し、違いをログ ``victim_count_scoped`` に出す。
"""

from __future__ import annotations

import os
import re

FLAG = "VICTIM_COUNT_SCOPED"
MODE_OFF = "0"
MODE_SHADOW = "shadow"
MODE_ON = "1"

#: 数の直前 (同じ文の中、この字数まで) に規模の語があれば被害の件数ではない
SCALE_LOOKBACK_CHARS = 12
#: 規模の語の直前のこの字数に被害の語があれば被害の件数 (「漏えいした会員数は…」)
HARM_BEFORE_SCALE_CHARS = 8
_SCALE_BEFORE = re.compile(
    r"(?:会員数|利用者数|登録者数|ユーザー数|顧客数|会員規模|総会員数)"
    r"\s*(?:は|が|:|：|で|約|およそ|最大|、|\s)*$"
)
_HARM_BEFORE_SCALE = re.compile(r"流出|漏えい|漏洩|被害|対象|影響|閲覧|窃取|盗")
#: 第三者 (委託先・運営元) の範囲や全体の件数を述べる文の語
_THIRD_PARTY = re.compile(
    r"運営元|運営会社|提供元|全体|合算|利用企業|導入企業|利用する企業|"
    r"配信先リスト|顧客企業|"
    r"operator of|provider said|across all customers|in total across",
    re.IGNORECASE,
)


def mode() -> str:
    raw = os.environ.get(FLAG, MODE_OFF).strip().lower()
    if raw in ("1", "on", "true"):
        return MODE_ON
    return MODE_SHADOW if raw == MODE_SHADOW else MODE_OFF


def is_scale_count(sentence: str, start: int) -> bool:
    """``start`` の位置の数が規模の語 (会員数は…) の直後か。"""
    head_start = max(0, start - SCALE_LOOKBACK_CHARS)
    m = _SCALE_BEFORE.search(sentence[head_start:start])
    if m is None:
        return False
    scale_at = head_start + m.start()
    before = sentence[max(0, scale_at - HARM_BEFORE_SCALE_CHARS) : scale_at]
    return not _HARM_BEFORE_SCALE.search(before)


def is_third_party_sentence(sentence: str) -> bool:
    return bool(_THIRD_PARTY.search(sentence))


def scoped_best(own_counts: list[int], third_party_counts: list[int]) -> int:
    """被害組織自身の文の数を優先し、無ければ第三者の範囲の文の数に戻る。"""
    if own_counts:
        return max(own_counts)
    return max(third_party_counts, default=0)


__all__ = [
    "FLAG",
    "MODE_OFF",
    "MODE_ON",
    "MODE_SHADOW",
    "is_scale_count",
    "is_third_party_sentence",
    "mode",
    "scoped_best",
]
