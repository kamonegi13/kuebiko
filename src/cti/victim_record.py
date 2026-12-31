"""被害組織ごとの記録 (課題 ``Step.VICTIM_RECORD``、docs/design/per_org_record.md §4・§6.2 b0)。

1 記事 1 記録。記事に出る被害組織を行として列挙し、主題 (subject) を role で示す。
定義は凍結した第 5.1 版の指示 (``victim_record_instruction.txt``、sha256 は
``INSTRUCTION_SHA256``) をそのまま使う。第 5.1 版は第 5 版から size の 1 行だけを
「記事に書かれた規模の根拠だけを読む」に変えたもの。

このモジュールは**課題の定義だけ**を持つ (指示・入力の描画・出力のスキーマ・決定論の確かめ)。
呼び手はまだ無い (消費者の切替は b3)。教師の組み立てと本番の呼び出しは、
``render_victim_record_input`` / ``build_victim_record_prompt`` の同じ関数を使う
(入力のバイト一致が s27 計画 §11 の関門)。
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

INSTRUCTION_PATH = Path(__file__).with_name("victim_record_instruction.txt")
INSTRUCTION_SHA256 = "c301095ec95f65135f5f13f094bf83136f6bd169580cc0c03c03a8cb8b70c097"

#: 入力の本文の上限 (字)
BODY_MAX_CHARS = 12_000
#: 1 記録の行の上限
MAX_VICTIM_ROWS = 6

Role = Literal["subject", "supplier", "customer", "other"]
Impact = Literal[
    "none", "attempted", "unauthorized_access", "data_exposure", "disruption", "destructive"
]
Confirmation = Literal[
    "confirmed", "claimed_only", "possible", "no_impact_stated", "not_applicable"
]
CountScope = Literal["own", "provider_total", "population", "other_incident", "none"]
Size = Literal["large", "medium", "small", "unknown"]

SUBJECT_ROLE: Role = "subject"
#: 被害ありの impact (none / attempted 以外)
HARM_IMPACTS = frozenset({"unauthorized_access", "data_exposure", "disruption", "destructive"})
#: 被害に触れない confirmation
NO_HARM_CONFIRMATIONS = frozenset({"no_impact_stated", "not_applicable"})
#: 「<国または地域>の<組織の種類>」の形 (名前の無い被害者) は名前の照合から除く
_UNNAMED = re.compile(r"^.{1,12}の.{1,20}$")


class Victim(BaseModel, frozen=True):
    name: str
    role: Role
    impact: Impact
    confirmation: Confirmation
    count_expr: str | None = None
    count_scope: CountScope
    country: str | None = None
    sector: str | None = None
    size: Size
    #: その組織自身への侵入・不正アクセス・侵害が本文で確認されているか (第 5 版)。
    #: 出力の鍵順は教師 (victim_record_v5.jsonl) とバイト一致させるため末尾に置く。
    access_confirmed: bool


class VictimRecord(BaseModel, frozen=True):
    """課題の出力 (凍結した判定 ``label_gold.Out`` と同じ形)。"""

    victims: list[Victim] = Field(max_length=MAX_VICTIM_ROWS)
    other_victim_count: int = 0
    reason: str


def victim_record_instruction() -> str:
    """凍結した指示を返す (内容が変わっていれば例外 = 学習と本番の食い違いを止める)。"""
    raw = INSTRUCTION_PATH.read_bytes()
    if hashlib.sha256(raw).hexdigest() != INSTRUCTION_SHA256:
        raise RuntimeError("victim_record_instruction.txt が凍結した版と違う")
    return raw.decode("utf-8")


def render_victim_record_input(title: str, feed_title: str, date: str, body: str) -> str:
    """入力 (見出し・媒体・日付・本文) の描画。教師と本番で唯一の入口。

    日付は先頭 10 字 (YYYY-MM-DD) に切る。本文は ``BODY_MAX_CHARS`` 字まで。
    """
    return (
        "## 記事\n"
        f"見出し: {title}\n"
        f"媒体: {feed_title}\n"
        f"日付: {str(date)[:10]}\n"
        f"本文:\n{(body or '')[:BODY_MAX_CHARS]}"
    )


def build_victim_record_prompt(title: str, feed_title: str, date: str, body: str) -> str:
    """指示 + 入力 (課題の印は ``with_task_prefix`` が先頭へ付ける)。"""
    rendered = render_victim_record_input(title, feed_title, date, body)
    return f"{victim_record_instruction()}\n\n{rendered}"


# --- 決定論の確かめ (§4.2。判定の集計 data/eval/per_org_gold_1212/aggregate.py と同じ規則) ---


def normalize_name(s: str) -> str:
    """NFKC・小文字・空白と記号を除く。"""
    return re.sub(r"[\s\W_]+", "", unicodedata.normalize("NFKC", s).lower())


def name_head(s: str) -> str:
    """括弧の前の部分。"""
    return re.split(r"[(（]", s, maxsplit=1)[0]


def same_name(a: str, b: str) -> bool:
    """全体、または括弧の前の部分が、どちらかを含むか。"""
    for x, y in ((a, b), (name_head(a), name_head(b))):
        nx, ny = normalize_name(x), normalize_name(y)
        if nx and ny and (nx in ny or ny in nx):
            return True
    return False


def text_has(text: str, needle: str) -> bool:
    return bool(needle) and normalize_name(needle) in normalize_name(text)


@dataclass(frozen=True)
class Violation:
    kind: Literal["name_missing", "count_missing", "subject_inconsistent"]
    name: str
    detail: str = ""


def check_record(record: VictimRecord, title: str, body: str) -> list[Violation]:
    """記録の決定論の確かめ。違反の一覧 (空なら通過)。

    - name_missing: 名前 (括弧の前) が題・本文に出ない (「<国>の<種類>」の形は除く)
    - count_missing: count_expr が本文に逐語で出ない
    - subject_inconsistent: 主題の行で、被害ありの impact なのに被害に触れない confirmation、
      または count_expr があるのに count_scope=none
    """
    text = f"{title}\n{body or ''}"
    found: list[Violation] = []
    for v in record.victims:
        if not _UNNAMED.match(v.name) and not text_has(text, name_head(v.name)):
            found.append(Violation("name_missing", v.name))
        if v.count_expr and not text_has(body or "", v.count_expr):
            found.append(Violation("count_missing", v.name, v.count_expr))
        if v.role != SUBJECT_ROLE:
            continue
        if v.impact in HARM_IMPACTS and v.confirmation in NO_HARM_CONFIRMATIONS:
            found.append(Violation("subject_inconsistent", v.name, f"{v.impact}/{v.confirmation}"))
        elif v.count_expr and v.count_scope == "none":
            found.append(Violation("subject_inconsistent", v.name, "count_expr/none"))
    return found


def subject_rows(record: VictimRecord) -> list[Victim]:
    return [v for v in record.victims if v.role == SUBJECT_ROLE]


def is_harm_confirmed_fields(
    *,
    access_confirmed: bool,
    confirmation: str,
    impact: str,
) -> bool:
    """確認済みの被害判定 SSoT (併用式、docs/design/per_org_record.md §12 / Opus M1 統一)。

    ``access_confirmed ∨ (confirmation == confirmed ∧ impact == data_exposure)``。
    """
    return bool(access_confirmed) or (
        confirmation.strip().lower() == "confirmed" and impact.strip().lower() == "data_exposure"
    )


def is_harm_confirmed(victim: Victim) -> bool:
    """確認済みの被害の見方 (``is_harm_confirmed_fields`` へ委譲)。"""
    return is_harm_confirmed_fields(
        access_confirmed=victim.access_confirmed,
        confirmation=victim.confirmation,
        impact=victim.impact,
    )
