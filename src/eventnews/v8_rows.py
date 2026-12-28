"""事象ニュース eventnews-v8 (n21) の行の形 (設計 docs/eventnews_n21_v8_schema.md §2)。

v8 = 行ごとの ``subject`` (枝 feat/eventnews-v8-subject) に、(B) 相違の行の両側の出典と
(C) facts・caveats の行の日付とその役割を足した形。

- facts / caveats の行 (``FactRowV8``) = ``SubjectFactItem`` + ``date`` + ``date_role``
- discrepancies の行 (``DiscrepancyV8``) = text, kind, source_a, anchor_a, source_b, anchor_b,
  subject, paragraph, section
- unknowns は ``list[str]`` のまま

保存の形 (``EventNewsDraft`` / ``FactItem``) は変えない: ``to_plain_draft`` が date・date_role・
subject・anchor・source_b を捨てる (§5)。LLM は呼ばない・純粋関数。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, GetJsonSchemaHandler
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema

from src.eventnews.fact_anchor import SubjectFactItem
from src.eventnews.models import (
    CAVEATS_MAX,
    DISCREPANCIES_MAX,
    FACTS_MAX,
    KEY_POINTS_MAX,
    UNKNOWNS_MAX,
    EventNewsDraft,
    StoredFactItem,
)
from src.tools.llm_schema import require_all_properties

DateRole = Literal["event", "report", "plan", ""]
DiscrepancyKind = Literal["conflict", "absence"]

#: v8 のプロンプトの印 (出力例の行に date_role 欄がある)。学習の関門が v8 の行を見分ける
V8_PROMPT_MARKER = '"date_role":'
#: 相違の行の印 (出力例の行に source_b 欄がある)
V8_DISCREPANCY_MARKER = '"source_b":'

#: eventnews-v9-slim (n21b): 本体生成をスリム化し discrepancies を別ステップへ分離。
#: 既存 v6/v7/v8 の定数・挙動は変えない (旗 EVENTNEWS_SPLIT_DISCREPANCY=1 のみ使用)。
SLIM_FACTS_MAX = 25
SLIM_UNKNOWNS_MAX = 10
SLIM_ANCHOR_MIN_CHARS = 12
SLIM_ANCHOR_MAX_CHARS = 160
SLIM_EVENT_NEWS_MAX_TOKENS = 8192


class FactRowV8(SubjectFactItem):
    """facts・caveats の行。``date`` = text が述べる日付 (``YYYY-MM-DD`` / ``YYYY-MM`` / ``""``)、
    ``date_role`` = その日付の役割 (event 行為・発生・確認 / report 公表・報告・報道 / plan 予定 /
    date が空なら ``""``)。"""

    date: str
    date_role: DateRole

    def to_plain(self) -> StoredFactItem:
        return StoredFactItem(
            text=self.text,
            source_index=self.source_index,
            paragraph=self.paragraph,
            section=self.section,
            date=self.date,
            date_role=self.date_role,
        )


class DiscrepancyV8(BaseModel):
    """相違の行。conflict = 2 つの記事 (別の媒体) が食い違う、absence = どの記事も特定していない。

    conflict は ``source_a`` / ``source_b`` に 1-based の両側の出典と各側の逐語 anchor。
    absence は両方 0、``anchor_a`` はいずれかの記事の逐語、``anchor_b`` は ``""``。
    ``subject`` は a 側だけ。``paragraph`` / ``section`` は表示に使わない (常に 1 / "what")。
    """

    model_config = ConfigDict(frozen=True)

    text: str
    kind: DiscrepancyKind
    source_a: int
    anchor_a: str
    source_b: int
    anchor_b: str
    subject: str
    paragraph: int
    section: str

    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        return require_all_properties(dict(handler(core_schema)))

    def as_subject_row(self) -> SubjectFactItem:
        """a 側を v8 (subject) の行として見る (anchor・主体の関門を再利用するため)。"""
        return SubjectFactItem(
            text=self.text,
            source_index=self.source_a,
            paragraph=self.paragraph,
            section=self.section,
            anchor=self.anchor_a,
            subject=self.subject,
        )

    def to_plain(self) -> StoredFactItem:
        source = self.source_a if self.kind == "conflict" else 0
        source_b = self.source_b if self.kind == "conflict" else 0
        return StoredFactItem(
            text=self.text,
            source_index=source,
            paragraph=1,
            section="what",
            kind=self.kind,
            source_b=source_b,
        )


class EventNewsDraftV8(BaseModel):
    """eventnews-v8 (n21) の構造化出力。"""

    model_config = ConfigDict(frozen=True)

    headline: str
    bluf: str
    key_points: list[str] = Field(
        default_factory=list, json_schema_extra={"maxItems": KEY_POINTS_MAX}
    )
    facts: list[FactRowV8] = Field(default_factory=list, json_schema_extra={"maxItems": FACTS_MAX})
    discrepancies: list[DiscrepancyV8] = Field(
        default_factory=list, json_schema_extra={"maxItems": DISCREPANCIES_MAX}
    )
    caveats: list[FactRowV8] = Field(
        default_factory=list, json_schema_extra={"maxItems": CAVEATS_MAX}
    )
    unknowns: list[str] = Field(default_factory=list, json_schema_extra={"maxItems": UNKNOWNS_MAX})

    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        return require_all_properties(dict(handler(core_schema)))


def completion_json(draft: EventNewsDraftV8) -> str:
    """教師の completion の正規形 (``fact_anchor.completion_json`` と同じ流儀)。"""
    return draft.model_dump_json()


def to_plain_draft(draft: EventNewsDraftV8) -> EventNewsDraft:
    """保存の形へ (date・date_role・subject・anchor・source_b を捨てる)。"""
    return EventNewsDraft(
        headline=draft.headline,
        bluf=draft.bluf,
        key_points=list(draft.key_points),
        facts=[f.to_plain() for f in draft.facts],
        discrepancies=[d.to_plain() for d in draft.discrepancies],
        caveats=[f.to_plain() for f in draft.caveats],
        unknowns=list(draft.unknowns),
    )


class EventNewsDraftV9Slim(BaseModel):
    """eventnews-v9-slim (n21b) の本体構造化出力 (discrepancies を分離済み)。"""

    model_config = ConfigDict(frozen=True)

    headline: str
    bluf: str
    key_points: list[str] = Field(
        default_factory=list, json_schema_extra={"maxItems": KEY_POINTS_MAX}
    )
    facts: list[FactRowV8] = Field(
        default_factory=list, json_schema_extra={"maxItems": SLIM_FACTS_MAX}
    )
    caveats: list[FactRowV8] = Field(
        default_factory=list, json_schema_extra={"maxItems": CAVEATS_MAX}
    )
    unknowns: list[str] = Field(
        default_factory=list, json_schema_extra={"maxItems": SLIM_UNKNOWNS_MAX}
    )

    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        return require_all_properties(dict(handler(core_schema)))


def to_plain_slim_draft(draft: EventNewsDraftV9Slim) -> EventNewsDraft:
    """スリム本体の保存形へ変換 (discrepancies は別ステップ discrepancy_check が埋める)。"""
    return EventNewsDraft(
        headline=draft.headline,
        bluf=draft.bluf,
        key_points=list(draft.key_points),
        facts=[f.to_plain() for f in draft.facts],
        discrepancies=[],
        caveats=[f.to_plain() for f in draft.caveats],
        unknowns=list(draft.unknowns),
    )


class FactRowV8Speaker(FactRowV8):
    """facts の行 + 発言者欄 ``speaker`` (IN-17 / 旗 EVENTNEWS_SPEAKER_COLUMN=1)。"""

    speaker: str

    def to_base(self) -> FactRowV8:
        return FactRowV8(
            text=self.text,
            source_index=self.source_index,
            paragraph=self.paragraph,
            section=self.section,
            anchor=self.anchor,
            subject=self.subject,
            date=self.date,
            date_role=self.date_role,
        )


class EventNewsDraftV9SlimSpeaker(BaseModel):
    """eventnews-v9-slim + facts.speaker 欄の構造化出力 (IN-17 / V22、旗既定 0)。"""

    model_config = ConfigDict(frozen=True)

    headline: str
    bluf: str
    key_points: list[str] = Field(
        default_factory=list, json_schema_extra={"maxItems": KEY_POINTS_MAX}
    )
    facts: list[FactRowV8Speaker] = Field(
        default_factory=list, json_schema_extra={"maxItems": SLIM_FACTS_MAX}
    )
    caveats: list[FactRowV8] = Field(
        default_factory=list, json_schema_extra={"maxItems": CAVEATS_MAX}
    )
    unknowns: list[str] = Field(
        default_factory=list, json_schema_extra={"maxItems": SLIM_UNKNOWNS_MAX}
    )

    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        return require_all_properties(dict(handler(core_schema)))

    def to_base_slim(self) -> EventNewsDraftV9Slim:
        """表示・保存用の既存 v9-slim 形へ戻す (speaker 欄は表示しない)。"""
        return EventNewsDraftV9Slim(
            headline=self.headline,
            bluf=self.bluf,
            key_points=list(self.key_points),
            facts=[f.to_base() for f in self.facts],
            caveats=list(self.caveats),
            unknowns=list(self.unknowns),
        )
