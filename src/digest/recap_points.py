"""深掘りの本文を「節ごとの要点の構造 → 文はコードが組む」形で作る。

n20 T5、旗 ``DEEP_DIVE_SLOT_RENDER`` (既定 off)。

契約 (data/eval/n20_contract_2026_11_02.md §1): RecapOutput の本文 (自由な散文) を
``{heading, points[{text, article_ids}]}`` に。要点ごとに根拠の記事 id を持たせるので、
「どの文がどの記事に拠るか」を検査できる (旧は節単位でしか分からない)。
本文はコードが要点を順に繋いで組み、以降 (網羅・出典の照合・Markdown の体裁) は
``recap_render`` の既存の関門をそのまま通す (``to_recap`` で旧の形へ写す)。
"""

from __future__ import annotations

import re
from collections import Counter

from pydantic import BaseModel, ConfigDict, Field, GetJsonSchemaHandler
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema

from src.digest.recap_render import SECTION_ARTICLES_MAX, SECTIONS_MAX, RecapOutput, RecapSection
from src.pipeline.summary_repetition import SENTENCE_REPEAT_MIN
from src.tools import env
from src.tools.llm_schema import require_all_properties

#: 旗が効くのは深掘り (weekly_recap) だけ — 他のテンプレートが来たら旧の経路のまま
TEMPLATE_V2 = "digest/weekly_recap.j2"
TEMPLATE_V3 = "digest/weekly_recap_v3.j2"
POINTS_MAX = 8
HEADING_MAX_CHARS = 40  # 学習の関門 (DEEP_DIVE_HEADING_MAX) と同じ

DIGEST_DEEP_DIVE_CAP_GUARD_ENV = "DIGEST_DEEP_DIVE_CAP_GUARD"
_ON_VALUES = frozenset({"1", "true", "yes", "on"})
GUARDED_POINTS_MAX = 6
GUARDED_POINT_TEXT_MAX_CHARS = 400
GUARDED_POINT_ARTICLES_MAX = 12
GUARDED_HEADING_MAX_CHARS = 60
CAP_GUARD_PROMPT_NOTE = (
    "\n\n※出力上限保護: 各要点の text は 1〜2 文 (250 字目安・最大 400 字)、"
    "1 要点の article_ids は重複なしで最大 12 件、各主題の要点は最大 6 件に収めてください。"
)


def digest_deep_dive_cap_guard_enabled() -> bool:
    """``DIGEST_DEEP_DIVE_CAP_GUARD=1`` 時のみ 12k hit_cap 防止ガードを有効化 (既定 0)。"""
    return env.flag(DIGEST_DEEP_DIVE_CAP_GUARD_ENV, "0").strip().lower() in _ON_VALUES


class _AllRequired(BaseModel):
    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        return require_all_properties(dict(handler(core_schema)))


class RecapPoint(_AllRequired):
    model_config = ConfigDict(extra="ignore")
    text: str = ""
    article_ids: list[str] = Field(
        default_factory=list, json_schema_extra={"maxItems": SECTION_ARTICLES_MAX}
    )


class RecapPointSection(_AllRequired):
    model_config = ConfigDict(extra="ignore")
    heading: str = ""
    points: list[RecapPoint] = Field(
        default_factory=list, json_schema_extra={"maxItems": POINTS_MAX}
    )


class RecapPointsOutput(_AllRequired):
    """weekly_recap v3 の LLM 出力 (n20 の学習の形と同じ)。"""

    model_config = ConfigDict(extra="ignore")
    sections: list[RecapPointSection] = Field(
        default_factory=list, json_schema_extra={"maxItems": SECTIONS_MAX}
    )


class GuardedRecapPoint(_AllRequired):
    """WF-2-08a: 12k hit_cap 暴走（過密要点・article_id 反復ループ）をスキーマ制約で抑制。"""

    model_config = ConfigDict(extra="ignore")
    text: str = Field(default="", max_length=GUARDED_POINT_TEXT_MAX_CHARS)
    article_ids: list[str] = Field(
        default_factory=list, json_schema_extra={"maxItems": GUARDED_POINT_ARTICLES_MAX}
    )


class GuardedRecapPointSection(_AllRequired):
    model_config = ConfigDict(extra="ignore")
    heading: str = Field(default="", max_length=GUARDED_HEADING_MAX_CHARS)
    points: list[GuardedRecapPoint] = Field(
        default_factory=list, json_schema_extra={"maxItems": GUARDED_POINTS_MAX}
    )


class GuardedRecapPointsOutput(_AllRequired):
    model_config = ConfigDict(extra="ignore")
    sections: list[GuardedRecapPointSection] = Field(
        default_factory=list, json_schema_extra={"maxItems": SECTIONS_MAX}
    )


def to_recap_points(guarded: GuardedRecapPointsOutput) -> RecapPointsOutput:
    """GuardedRecapPointsOutput を既存下流互換の RecapPointsOutput へ正規化変換する。"""
    return RecapPointsOutput(
        sections=[
            RecapPointSection(
                heading=sec.heading,
                points=[
                    RecapPoint(
                        text=p.text,
                        article_ids=list(dict.fromkeys(a for a in p.article_ids if a)),
                    )
                    for p in sec.points
                ],
            )
            for sec in guarded.sections
        ]
    )


def _sentence(text: str) -> str:
    t = text.strip()
    if not t:
        return ""
    return t if t.endswith(("。", "！", "？", ".")) else t + "。"


def to_recap(out: RecapPointsOutput, *, known_ids: frozenset[str]) -> RecapOutput:
    """要点を繋いで旧の形 (節の本文 + 扱った記事 id) へ写す (純粋関数)。

    入力に無い記事 id は落とす (作った id を出典にしない)。根拠の id が 1 つも残らない要点は
    本文に入れない (要点ごとに根拠を持つのがこの形の意味)。見出しは 40 字で切る。
    """
    sections: list[RecapSection] = []
    for sec in out.sections:
        texts: list[str] = []
        ids: list[str] = []
        for p in sec.points:
            valid = [a for a in p.article_ids if a in known_ids]
            if not valid or not p.text.strip():
                continue
            texts.append(_sentence(p.text))
            ids.extend(a for a in valid if a not in ids)
        if texts:
            sections.append(
                RecapSection(
                    heading=sec.heading.strip()[:HEADING_MAX_CHARS],
                    body="".join(texts),
                    article_ids=ids[:SECTION_ARTICLES_MAX],
                )
            )
    return RecapOutput(sections=sections)


def repeated_article_id_points(
    out: RecapPointsOutput, *, min_repeat: int = SENTENCE_REPEAT_MIN
) -> int:
    """1 つの要点の中で同じ ``article_id`` が ``min_repeat`` 回以上出た要点の数。"""
    total = 0
    for sec in out.sections:
        for p in sec.points:
            counts = Counter(a for a in p.article_ids if a)
            if counts and counts.most_common(1)[0][1] >= min_repeat:
                total += 1
    return total


def _excess_repetitions(out: RecapPointsOutput, *, min_repeat: int = SENTENCE_REPEAT_MIN) -> int:
    excess = 0
    text_counts: Counter[str] = Counter()
    for sec in out.sections:
        for p in sec.points:
            id_counts = Counter(a for a in p.article_ids if a)
            excess += sum(n - 1 for n in id_counts.values() if n >= min_repeat)
            norm = " ".join(p.text.split())
            if norm:
                text_counts[norm] += 1
    excess += sum(n - 1 for n in text_counts.values() if n >= min_repeat)
    return excess


def has_point_repetition(out: RecapPointsOutput, *, min_repeat: int = SENTENCE_REPEAT_MIN) -> bool:
    """同じ要点内の ``article_id`` 反復、または全節を通した要点文の反復があるか。"""
    return _excess_repetitions(out, min_repeat=min_repeat) > 0


def repetition_rank(out: RecapPointsOutput) -> tuple[int, int]:
    """小さいほど良い: 反復の超過件数を優先し、同率なら有効な節が多い方を採る。"""
    nonempty = sum(1 for sec in out.sections if any(p.text.strip() for p in sec.points))
    return (_excess_repetitions(out), -nonempty)


def dropped_points(out: RecapPointsOutput, *, known_ids: frozenset[str]) -> int:
    """根拠の記事 id が入力に 1 つも無いため本文に入れなかった要点の数 (log 用)。"""
    return sum(
        1
        for sec in out.sections
        for p in sec.points
        if not p.text.strip() or not any(a in known_ids for a in p.article_ids)
    )


_PROMPT_ARTICLE_ID = re.compile(r"^- article_id: (\S+)\s*$", re.M)


def prompt_article_ids(prompt: str) -> list[str]:
    """描画済みの v3 のプロンプトから入力記事の id を順に読み戻す (= 本番の ``selected_ids``)。

    プロンプトしか持たない学習の形の検査が ``uncited_articles`` に同じ母集団を渡すため。
    """
    return list(dict.fromkeys(_PROMPT_ARTICLE_ID.findall(prompt)))
