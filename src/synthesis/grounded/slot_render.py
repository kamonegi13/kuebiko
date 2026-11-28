"""状況総括の節を「LLM の文の部品 + コードの定型文」で組む (n20 T5、旗 ``SLOT_RENDER``)。

利用者判断 U-B (2026-11-02): 確度語・検証の反証・対立仮説はコードが描き、LLM には書かせない。
LLM が書くのは判定ごとの ``world_clause`` (世界側で何が起きたか) と ``implication_clause`` (含意)、
見出しの 1 文 ``headline_clause``、注視点の ``watch_clause`` だけ (``WireJudgmentClauses``)。
節の並び・確度語・反証・対立仮説・連鎖・SIR 対応はコードが決定論で組む。設計 D §2.2「状況総括」。

関門 (決定論): 判定 id の所属と網羅 (書かれなかった判定は claim で埋めて記録) / 確度語・反証・
対立仮説の語を LLM の文に書いていないか (書いていればその文を台帳の値で置き換える) /
delta_note に無い因果の接続語 (「を受けて」等) を書いていないか。
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, GetJsonSchemaHandler
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema

from src.assessment.claim_length import display_claim
from src.logging_config import get_logger
from src.synthesis.grounded.estimate import Estimate, KeyJudgment
from src.synthesis.grounded.length_gate import (
    Mode,
    fit_judgment_lines,
    length_gate_mode,
    should_drop_last_item,
)
from src.synthesis.grounded.occurrence_display import (
    log_shadow,
    occurrence_display_mode,
    occurrence_label,
    split_certainty_sentence,
)
from src.synthesis.grounded.render import (
    _DELTA_JA,
    _MAX_TOKENS,
    _MAX_TOKENS_BY_PERIOD,
    _SECTION_MAX_CHARS,
    _TEMPERATURE,
    RenderPlan,
    _anchor_relations_enabled,
    _counter,
    _hyp_label,
    _pir_rollup,
    _pir_titles,
    _WireSections,
    build_render_plan,
)
from src.synthesis.grounded.slot_render_extras import (
    compact_pir_section,
    first_sentence,
    grouped_chain_text,
    indicator_line,
    is_near_duplicate,
)
from src.tools.llm_client import LLMClient
from src.tools.llm_schema import require_all_properties
from src.tools.llm_truncation import TruncationProbe, watch_truncation
from src.tools.n20_flags import (
    slot_chain_grouping_on,
    slot_pir_compact_on,
    slot_render_dedup_on,
)

_log = get_logger(__name__)

TEMPLATE_V9 = "synthesis/render_v9.j2"
#: weekly の A 層 40 + 継続 12 に余裕を足した上限 (文法に閉じを強制させる)
ITEMS_MAX = 80

#: 確度はコードが描く — LLM の文に入っていたら、その文を台帳の値で置き換える。
#: 学習の関門 (scripts/sft_gate_n20_schemas.py の CERTAINTY_WORDS + 反証・対立仮説・確度) と揃える。
BANNED_IN_CLAUSE: tuple[str, ...] = (
    "確実に",
    "間違いなく",
    "疑いなく",
    "疑いの余地",
    "断言",
    "必ず",
    "明らかに",
    "反証",
    "対立仮説",
    "確度",
    "可能性が高い",
    "可能性がある",
    "否定できない",
    "とみられる",
    "確証",
)
#: 材料 (delta_note) に無ければ因果の創作とみなす接続語
CAUSAL_CONNECTORS: tuple[str, ...] = ("を受けて", "これに対し", "その結果", "これを受け")

#: 確度の定型文 (render.j2 の確度語の対応表と同じ: 高=可能性が高い / 中=可能性がある /
#: 低=確証はなく〜の可能性も否定できない)。{label} は見立て (先頭仮説) の表示名。
CERTAINTY_SENTENCE: Mapping[str, str] = {
    "high": "見立ては{label}で、その可能性が高い。",
    "moderate": "見立ては{label}で、その可能性がある。",
    "low": "見立ては{label}だが、確証はなく、その可能性も否定できない段階にとどまる。",
}
NO_MOVED = "本期間に変化した判定はない。"
NO_STANDING = "継続中の判定はない。"
NO_RELATIONS = "判定間の関係は検出されていない。"
#: 関係を渡さない既定 (SYNTHESIS_ANCHOR_RELATIONS=0) で使う。
#: 「検出されていない」は材料に関係が在るとき事実に反する
#: (EVAL-N20 11-15 の読みで、審判が 6 窓で重い違反に数えた)
RELATIONS_NOT_USED = "判定間の関係はこの総括では扱っていない。"
NO_PIR = "SIR に紐づく判定はない。"
_INDICATORS_MAX = 5


def _no_relations_text() -> str:
    """関係の行が無いときの文。

    関係を渡していない (既定) なら「扱っていない」、渡して 0 件なら「検出されていない」。
    """
    return NO_RELATIONS if _anchor_relations_enabled() else RELATIONS_NOT_USED


class ClauseItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    judgment_id: str = ""
    world_clause: str = ""
    implication_clause: str = ""

    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        return require_all_properties(dict(handler(core_schema)))


class WireJudgmentClauses(BaseModel):
    """v9 の LLM 出力 (n20 の学習の形と同じ: headline_clause / items / watch_clause)。"""

    model_config = ConfigDict(extra="ignore")
    headline_clause: str = ""
    items: list[ClauseItem] = Field(default_factory=list, json_schema_extra={"maxItems": ITEMS_MAX})
    watch_clause: str = ""

    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        return require_all_properties(dict(handler(core_schema)))


@dataclass(frozen=True)
class SlotStats:
    """関門の件数 (log 用。本文は持たない)。"""

    uncovered: int = 0
    unknown_ids: int = 0
    banned_replaced: int = 0
    causal_replaced: int = 0
    #: 長さの関門 (SYNTHESIS_LENGTH_GATE): 簡潔な形に替えた判定 / 行を縮めて省いた数
    compacted: int = 0
    overflow_trimmed: int = 0


def _sentence(text: str) -> str:
    t = text.strip()
    if not t:
        return ""
    return t if t.endswith(("。", "！", "？", ".")) else t + "。"


_PROMPT_SECTION = re.compile(r"【変化した判定】(.*?)【判定間の関係】", re.S)
_PROMPT_JUDGMENT = re.compile(r"^\[([^\]\s]+)\]【[^】]*】", re.M)
_PROMPT_DELTA_NOTE = re.compile(r"^\[([^\]\s]+)\]【[^】]*】.*\n.*?/ 変化の内容: (.*)$", re.M)


def prompt_wanted_ids(prompt: str) -> list[str]:
    """v9 のプロンプトから items に書かせる判定 id (変化した判定 + 継続中の判定) を順に読む。

    ``assemble_sections`` の ``wanted`` (= ``plan.moved_ids + plan.standing_ids``) と同じ列。
    プロンプトしか持たない学習の形の検査 (scripts/sft_gate_n20_schemas.py) が使う。
    「そのほかの動き (一覧)」(``- [id]``) と見出し対象は含まない。
    """
    m = _PROMPT_SECTION.search(prompt)
    return _PROMPT_JUDGMENT.findall(m.group(1)) if m else []


def prompt_delta_notes(prompt: str) -> dict[str, str]:
    """v9 のプロンプトの判定 id → 変化の内容 (delta_note。因果の接続語の照合範囲)。"""
    m = _PROMPT_SECTION.search(prompt)
    return dict(_PROMPT_DELTA_NOTE.findall(m.group(1))) if m else {}


def causal_unsupported(world: str, delta_note: str) -> bool:
    """材料 (delta_note) に無い因果の接続語を world が持つか (``_checked_clauses`` と同じ判定)。"""
    return any(c in world and c not in delta_note for c in CAUSAL_CONNECTORS)


def has_banned(text: str) -> bool:
    return any(w in text for w in BANNED_IN_CLAUSE)


def certainty_sentence(j: KeyJudgment) -> str:
    """判定の確度の定型文 (確度語と見立ての名をコードが付ける)。

    ``SYNTHESIS_OCCURRENCE_DISPLAY=1`` では発生の印のある判定を「発生は…で確認されている」+
    帰属の見立ての文に分ける (出力監査 11-28 P2、``occurrence_display``)。
    """
    label = f"「{_hyp_label(j.leading_hypothesis)}」"
    occ = occurrence_label(j.confidence_basis)
    if occ and occurrence_display_mode() == "1":
        return split_certainty_sentence(j.confidence, j.leading_hypothesis, label, occ)
    tmpl = CERTAINTY_SENTENCE.get(j.confidence, CERTAINTY_SENTENCE["low"])
    return tmpl.format(label=label)


def render_judgment(j: KeyJudgment, world: str, implication: str, *, with_delta: bool) -> str:
    """1 判定 = 世界の文 + 確度の定型文 + (反証) + (対立仮説) + 含意。"""
    delta = _DELTA_JA.get(j.delta_type, j.delta_type) if with_delta else ""
    parts = [(f"【{delta}】" if delta else "") + _sentence(world), certainty_sentence(j)]
    if j.adversarial_refuted:
        note = j.adversarial_note.strip()
        parts.append(
            f"ただし検証では反証が示されている ({note})。"
            if note
            else "ただし検証では反証が示されている。"
        )
    counter = _counter(j)
    if counter:
        parts.append(f"対立仮説として{counter}も残る。")
    if not (slot_render_dedup_on() and is_near_duplicate(world, implication)):
        parts.append(_sentence(implication))
    return "".join(p for p in parts if p)


def render_judgment_compact(j: KeyJudgment, world: str, *, with_delta: bool) -> str:
    """節が上限を超えたときの簡潔な形: 世界の文の第 1 文 + 確度 + 反証の有無。

    対立仮説と含意を落とす (確度と反証は判定の読み方を変えるので残す)。
    """
    delta = _DELTA_JA.get(j.delta_type, j.delta_type) if with_delta else ""
    parts = [(f"【{delta}】" if delta else "") + _sentence(first_sentence(world))]
    parts.append(certainty_sentence(j))
    if j.adversarial_refuted:
        parts.append("ただし検証では反証が示されている。")
    return "".join(parts)


def _checked_clauses(
    j: KeyJudgment, item: ClauseItem | None, counts: dict[str, int]
) -> tuple[str, str]:
    """LLM の文を関門に通す。だめなら台帳の値 (claim / implication) に置き換える。"""
    claim = display_claim(j.claim)  # 長い claim は第 1 文で描く (2026-11-20)
    if item is None:
        counts["uncovered"] += 1
        return claim, j.implication
    world, implication = item.world_clause.strip(), item.implication_clause.strip()
    if not world or has_banned(world):
        counts["banned_replaced"] += bool(world)
        world = claim
    elif causal_unsupported(world, j.delta_note):
        counts["causal_replaced"] += 1
        world = claim
    if not implication or has_banned(implication):
        counts["banned_replaced"] += bool(implication)
        implication = j.implication
    return world, implication


def _listed_paragraph(listed: list[KeyJudgment]) -> str:
    if not listed:
        return ""
    by_delta: dict[str, int] = {}
    for j in listed:
        label = _DELTA_JA.get(j.delta_type, j.delta_type) or "その他"
        by_delta[label] = by_delta.get(label, 0) + 1
    counts = "・".join(f"{k} {v} 件" for k, v in by_delta.items())
    return f"そのほかの動き (根拠は本文で扱わない判定): {counts}。"


def _spillover(watch: str, shown: list[KeyJudgment]) -> str:
    """注視点 + 監視指標。指標は判定ごとに題を付けて並べる (別事案の文の後ろに付けない)。"""
    fired = indicator_line(
        "発火した監視指標",
        [(display_claim(j.claim), j.fired_indicators) for j in shown],
        _INDICATORS_MAX,
    )
    fired_set = {i for j in shown for i in j.fired_indicators}
    open_ = indicator_line(
        "開いている監視指標",
        [
            (display_claim(j.claim), [i for i in j.indicators[:2] if i not in fired_set])
            for j in shown
        ],
        _INDICATORS_MAX,
    )
    parts = [_sentence(watch), fired, open_]
    return "".join(p for p in parts if p) or "特記なし。"


def _chain_section(plan: RenderPlan, shown: list[KeyJudgment]) -> str:
    if plan.relation_lines:
        return "\n".join(f"- {r}" for r in plan.relation_lines)
    if slot_chain_grouping_on():
        grouped = grouped_chain_text(shown, _pir_titles())
        if grouped:
            return grouped
    return _no_relations_text()


def _pir_section(est: Estimate) -> str:
    if slot_pir_compact_on():
        return compact_pir_section(est.judgments, _pir_titles(), empty=NO_PIR)
    lines = [
        f"- {p['pir_title']}: "
        + "、".join(
            f"{display_claim(e['claim']) or e['id']} ({e['confidence_ja']})" for e in p["entries"]
        )
        for p in _pir_rollup(est.judgments)
    ]
    return "\n".join(lines) or NO_PIR


def _judgment_section(
    judgments: list[KeyJudgment],
    worlds: Mapping[str, tuple[str, str]],
    *,
    moved_ids: frozenset[str],
    empty: str,
    tail: str,
    fit: bool,
) -> tuple[str, int, int]:
    """判定の行を並べた節。``fit`` なら上限に収める (末尾から簡潔に)。返り値は (文, 簡潔, 省略)。"""
    log_shadow("slot_render", (occurrence_label(j.confidence_basis) for j in judgments))
    full = [render_judgment(j, *worlds[j.id], with_delta=j.id in moved_ids) for j in judgments]
    if not full:
        return (f"{empty}\n{tail}" if tail else empty), 0, 0
    if not fit:
        body = "\n".join(full)
        return (f"{body}\n{tail}" if tail else body), 0, 0
    compact = [
        render_judgment_compact(j, worlds[j.id][0], with_delta=j.id in moved_ids) for j in judgments
    ]
    out = fit_judgment_lines(full, compact, cap=_SECTION_MAX_CHARS, tail=tail)
    return out.text, out.compacted, out.trimmed


def assemble_sections(
    clauses: WireJudgmentClauses, *, est: Estimate, plan: RenderPlan, fit: bool = False
) -> tuple[_WireSections, SlotStats]:
    """LLM の部品と台帳の値から 6 節を組む (純粋関数)。

    ``fit`` = 長さの関門 (SYNTHESIS_LENGTH_GATE=1): 比重・継続の節を上限に収める。
    """
    by_id = {j.id: j for j in est.judgments}
    wanted = [*plan.moved_ids, *plan.standing_ids]
    got: dict[str, ClauseItem] = {}
    unknown = 0
    for item in clauses.items:
        if item.judgment_id not in wanted:
            unknown += 1
        elif item.judgment_id not in got:
            got[item.judgment_id] = item
    counts = {"uncovered": 0, "banned_replaced": 0, "causal_replaced": 0}
    moved = [by_id[i] for i in plan.moved_ids if i in by_id]
    standing = [by_id[i] for i in plan.standing_ids if i in by_id]
    worlds = {j.id: _checked_clauses(j, got.get(j.id), counts) for j in (*moved, *standing)}
    moved_ids = frozenset(plan.moved_ids)
    listed = _listed_paragraph([by_id[i] for i in plan.listed_ids if i in by_id])
    weight, w_compact, w_trim = _judgment_section(
        moved, worlds, moved_ids=moved_ids, empty=NO_MOVED, tail=listed, fit=fit
    )
    cog, c_compact, c_trim = _judgment_section(
        standing, worlds, moved_ids=moved_ids, empty=NO_STANDING, tail="", fit=fit
    )
    headline = _headline(clauses.headline_clause, plan.head, counts)
    watch = "" if has_banned(clauses.watch_clause) else clauses.watch_clause
    sections = _WireSections(
        headline=headline,
        weight_section=weight,
        chain_section=_chain_section(plan, [*moved, *standing]),
        cog_section=cog,
        spillover_section=_spillover(watch, [*moved, *standing]),
        pir_section=_pir_section(est),
    )
    stats = SlotStats(
        uncovered=counts["uncovered"],
        unknown_ids=unknown,
        banned_replaced=counts["banned_replaced"],
        causal_replaced=counts["causal_replaced"],
        compacted=w_compact + c_compact,
        overflow_trimmed=w_trim + c_trim,
    )
    return sections, stats


def _headline(clause: str, head: KeyJudgment | None, counts: dict[str, int]) -> str:
    """見出し = LLM の 1 文 (世界側) + 指名判定の確度の定型文。空・禁止語なら判定の claim。"""
    if head is None:
        return _sentence(clause) if clause.strip() and not has_banned(clause) else ""
    text = clause.strip()
    if not text or has_banned(text):
        counts["banned_replaced"] += bool(text)
        text = head.claim
    dup = slot_render_dedup_on() and is_near_duplicate(text, head.implication)
    imp = "" if dup else head.implication
    return _sentence(text) + certainty_sentence(head) + _sentence(imp)


async def generate_clauses(
    *, llm: LLMClient, est: Estimate, period_label: str
) -> tuple[WireJudgmentClauses, RenderPlan]:
    from src.synthesis.grounded.slot_chunk import chunk_mode, needs_chunks, write_chunked_clauses

    plan = build_render_plan(
        est=est, period_label=period_label, cot_notes=False, template=TEMPLATE_V9
    )
    if chunk_mode() == "on" and needs_chunks(plan):
        clauses, _ = await write_chunked_clauses(
            llm=llm, est=est, plan=plan, period_label=period_label, template=TEMPLATE_V9
        )
        return clauses, plan
    clauses = await write_clauses(llm=llm, prompt=plan.prompt, est=est, period_label=period_label)
    return clauses, plan


async def write_clauses(
    *, llm: LLMClient, prompt: str, est: Estimate, period_label: str
) -> WireJudgmentClauses:
    """v9 の 1 回の呼び出し。途中切れの最後の項目は捨てる (``_drop_truncated_tail``)。"""
    with watch_truncation() as probe:
        raw: WireJudgmentClauses = await llm.generate_structured(
            prompt,
            WireJudgmentClauses,
            temperature=_TEMPERATURE,
            max_tokens=_MAX_TOKENS_BY_PERIOD.get(est.period_type, _MAX_TOKENS),
            think=False,
        )
    return _drop_truncated_tail(raw, period_label=period_label, probe=probe)


def _drop_truncated_tail(
    raw: WireJudgmentClauses,
    *,
    period_label: str,
    probe: TruncationProbe | None = None,
    mode: Mode | None = None,
) -> WireJudgmentClauses:
    """出力上限で途中まで書かれた最後の項目を使わない (2026-11-20、11-19 監査 P0-2)。

    出力は headline_clause → items → watch_clause の順。上限に当たった JSON は救済で
    括弧を閉じられ、最後の項目の文が途中で終わったまま検証を通る。旗
    ``SYNTHESIS_LENGTH_GATE=1`` ではクライアントの上限到達の信号で判定し、信号の無い
    クライアントと旗 0 / shadow では従来の推測 (**watch_clause が空で items がある**) を使う。
    捨てた判定は台帳の値で描く。
    """
    probe = probe or TruncationProbe()
    mode = mode or length_gate_mode()
    watch_empty = not raw.watch_clause.strip()
    drop = should_drop_last_item(
        has_items=bool(raw.items), watch_empty=watch_empty, probe=probe, mode=mode
    )
    if mode == "shadow" and probe.observed and bool(raw.items) and watch_empty != probe.truncated:
        _log.info(
            "synthesis_length_gate_shadow",
            kind="truncation",
            period=period_label,
            heuristic=watch_empty,
            signal=probe.truncated,
        )
    if not drop:
        return raw
    _log.warning(
        "synthesis_slot_truncated_item_dropped",
        period=period_label,
        basis="signal" if mode == "on" and probe.observed else "heuristic",
    )
    return raw.model_copy(update={"items": raw.items[:-1]})


async def render_slot_sections(
    *, llm: LLMClient, est: Estimate, period_label: str
) -> _WireSections:
    """on: v9 で部品を書かせ、節はコードが組む。"""
    from src.synthesis.grounded.slot_chunk import chunk_mode, shadow_chunked

    clauses, plan = await generate_clauses(llm=llm, est=est, period_label=period_label)
    sections, stats = assemble_with_gate(clauses, est=est, plan=plan, period_label=period_label)
    if chunk_mode() == "shadow":
        await shadow_chunked(
            llm=llm,
            est=est,
            plan=plan,
            period_label=period_label,
            template=TEMPLATE_V9,
            delivered_stats=stats.__dict__,
        )
    return sections


def assemble_with_gate(
    clauses: WireJudgmentClauses, *, est: Estimate, plan: RenderPlan, period_label: str
) -> tuple[_WireSections, SlotStats]:
    """旗 ``SYNTHESIS_LENGTH_GATE`` に従って組む。shadow は収めた場合の件数だけを記録する。"""
    mode = length_gate_mode()
    sections, stats = assemble_sections(clauses, est=est, plan=plan, fit=mode == "on")
    _log.info("synthesis_slot_render", period=period_label, **stats.__dict__)
    if mode == "shadow":
        fitted, fstats = assemble_sections(clauses, est=est, plan=plan, fit=True)
        if fstats.compacted or fstats.overflow_trimmed:
            _log.info(
                "synthesis_length_gate_shadow",
                kind="section_fit",
                period=period_label,
                compacted=fstats.compacted,
                overflow_trimmed=fstats.overflow_trimmed,
                weight_chars=len(sections.weight_section),
                weight_chars_fitted=len(fitted.weight_section),
            )
    return sections, stats


async def choose_sections(
    *,
    llm: LLMClient,
    est: Estimate,
    period_label: str,
    legacy: Callable[[], Awaitable[_WireSections]],
) -> _WireSections:
    """旗 ``SLOT_RENDER`` で節の作り方を選ぶ。off は ``legacy`` (render.j2) だけを呼ぶ。"""
    from src.tools.n20_flags import slot_render_mode

    mode = slot_render_mode()
    if mode == "on":
        return await render_slot_sections(llm=llm, est=est, period_label=period_label)
    sections = await legacy()
    if mode == "shadow":
        await shadow_measure(llm=llm, est=est, period_label=period_label)
    return sections


async def shadow_measure(*, llm: LLMClient, est: Estimate, period_label: str) -> None:
    """shadow: 旧の出力で配信した後に v9 を別に生成し、関門の件数だけ記録する。"""
    try:
        clauses, plan = await generate_clauses(llm=llm, est=est, period_label=period_label)
        _, stats = assemble_sections(clauses, est=est, plan=plan)
    except Exception as e:  # noqa: BLE001 — shadow は配信に影響させない
        _log.warning("synthesis_slot_render_shadow_failed", error=str(e)[:160])
        return
    _log.info(
        "synthesis_slot_render_shadow",
        period=period_label,
        items=len(clauses.items),
        **stats.__dict__,
    )
