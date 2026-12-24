"""事象ニュースの生成 (docs/event_news_design.md §9)。

メンバー選抜 → prompt 組み立て → structured 生成、の 3 段。識別子関門
(``src/tools/identifier_match.py`` 予定、別 worktree 分担) はここで呼ばない —
runner が ``generate_draft`` の戻り値に対して関門を適用し ``GateResult`` を組む。
"""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from pathlib import Path

import jinja2
import structlog

from src.cti.source_basis import classify_source_tier
from src.eventnews.draft_fixes import apply_draft_fixes
from src.eventnews.list_dedup import dedup_draft
from src.eventnews.models import PROMPT_MEMBER_CAP, EventNewsDraft, MemberArticle
from src.eventnews.tail_gate import MAX_RESAMPLES, looks_truncated, tail_all_empty, tail_score
from src.eventnews.tail_gate import gate_enabled as tail_gate_enabled
from src.eventnews.unit_swap import apply_unit_swap_fix
from src.eventnews.zh_terms import apply_zh_terms
from src.tools.llm_client import LLMClient

_log = structlog.get_logger(__name__)

# 30 層 SFT モデルは 3,000 字超を書き、既定の 4,096 tok に到達した呼出を実測 (2026-09-14)。
# spotlight と同じ 6,144 に揃える。
EVENT_NEWS_MAX_TOKENS = 6144

_PROMPT_TEMPLATE = "eventnews/refine.j2"
#: n20 T5 (旗 FACT_ANCHOR=on): facts・caveats・discrepancies に anchor を足した版
_PROMPT_TEMPLATE_V7 = "eventnews/refine_v7.j2"
#: 帰属の関門 step 2 (旗 EVENTNEWS_SUBJECT_SCHEMA=1 かつ FACT_ANCHOR=on): v7 + 行ごとの subject
_PROMPT_TEMPLATE_V8 = "eventnews/refine_v8.j2"
#: eventnews-v9-slim (旗 EVENTNEWS_SPLIT_DISCREPANCY=1 + SUBJECT_SCHEMA=1 + FACT_ANCHOR=on)
_PROMPT_TEMPLATE_V9_SLIM = "eventnews/refine_v9_slim.j2"
_PROMPTS_DIR = Path("prompts")

# member 1 件あたり title/feed_title の切詰め上限
_MEMBER_FIELD_CHAR_CAP = 1400
# 本文の切詰め上限 (2026-08-23 の A/B 実測で決定)。
# **入力は per-article 要約でなく記事本文**。要約は本文の 1/12.8 (336 字 vs 4,313 字) まで
# 圧縮済みで、事象統合の段階では失われた情報を回復できない。本文入力で情報量 +48% /
# facts +26% (4 事象・同一プロンプト同一モデルでの実測)。プロンプト側で分量を要求する
# 案 (v2) は +10% にとどまり、梃子は入力側だった。費用は 14 秒/件で要約入力と同等。
_MEMBER_BODY_CHAR_MIN = 2600
# 1 事象ぶんの本文の総量。members が増えても prompt が線形に膨らまないよう総量で持つ。
_PROMPT_BODY_BUDGET = 20000
# 単独報の長い調査レポートを最後まで載せるための 1 記事あたり上限。
_MEMBER_BODY_CHAR_MAX = 12000


def body_cap(member_count: int) -> int:
    """1 記事に割り当てる本文の文字数。

    2026-08-26 実測: 固定 2,600 字は**単独報の 8,721 字の記事を 30% しか見せて
    おらず**、後半にあった被害規模 (「1,000 万件」「2,000 件超流出」) を落とした上、
    それを unknowns へ「不明」と書いていた — モデルの選抜ミスではなく、渡していない
    範囲を正直に「不明」と答えていた。生成が到達した位置の実測 (27% / 57%) は、
    cap による可視率 (30% / 61%) とほぼ一致した。**指示ではなく入力で直す**。
    """
    if member_count <= 0:
        return _MEMBER_BODY_CHAR_MIN
    share = _PROMPT_BODY_BUDGET // member_count
    return max(_MEMBER_BODY_CHAR_MIN, min(_MEMBER_BODY_CHAR_MAX, share))


# 本文抽出をすり抜けた媒体側の定型見出し。LLM がこれを事実の一部として写す実害が
# 出た (The Register の "MORE CONTEXT" が「CONTEXT の文脈として」という本文になった)。
# 指示で止めず入力側で断つ (禁止は指示では止まらない、2026-08-19 の規約)。
_BOILERPLATE_MARKERS: tuple[str, ...] = (
    "MORE CONTEXT",
    "MORE ON THIS",
    "READ MORE",
    "RELATED STORIES",
    "SPONSORED",
    "ADVERTISEMENT",
)


def _strip_boilerplate(text: str) -> str:
    out = text
    for marker in _BOILERPLATE_MARKERS:
        out = out.replace(marker, " ")
    return out


# select_members の tier 優先度 (official > research > その他)。未列挙 (news/social/
# state_media/unknown) はすべて同格の「その他」— tier 内での序列は anchor_ts のみで決める。
_SELECT_TIER_RANK: dict[str, int] = {"official": 0, "research": 1}
_SELECT_TIER_OTHER = 2
# 続報を入れる選抜 (2026-09-26、既定 OFF)。旧来の「tier → 古い順」は上限を超える事象で
# **最新の続報を生成に渡さない** (統合で 12 件超の事象が 24 件・最大 51 記事)。
# ON のとき、先頭 (tier 順の第一報) を _SELECT_FIRST 件残し、残り枠を新しい順で埋める。
# 生成の入力が変わるので、凍結窓で比べてから ON にする (CLAUDE.md の運用規約)
_SELECT_RECENT_ENV = "EVENTNEWS_SELECT_RECENT"
_SELECT_FIRST = 2


def select_members(
    members: Sequence[MemberArticle],
) -> tuple[list[MemberArticle], int]:
    """prompt へ渡すメンバーを選抜する (§9)。

    序列は tier (official > research > その他) → anchor_ts 昇順。上限 ``PROMPT_MEMBER_CAP``。
    戻り値は (選抜されたメンバー, 省略件数)。

    **本文も要約も持たないメンバーは選抜しない** (2026-08-23)。重複判定で落ちた記事
    (``status='skipped_duplicate'``) は要約前に落ちるため 241/245 が本文・要約とも空で、
    タイトルだけを [N] 枠として提示すると LLM が「その記事に書かれた事実」を創作する
    (実測: 要約なしメンバーのみの 4 事象すべてで CVE 番号の捏造)。裏取り媒体としては
    ``compute_source_breakdown`` が別途数えるので、独立媒体数は減らない。
    """

    def _sort_key(m: MemberArticle) -> tuple[int, object]:
        tier = classify_source_tier(m.feed_title, m.feed_url)
        return (_SELECT_TIER_RANK.get(tier, _SELECT_TIER_OTHER), m.anchor_ts)

    textual = [m for m in members if (m.body or m.summary).strip()]
    ordered = sorted(textual, key=_sort_key)
    if os.environ.get(_SELECT_RECENT_ENV, "0") == "1" and len(ordered) > PROMPT_MEMBER_CAP:
        head = ordered[:_SELECT_FIRST]
        rest = sorted(ordered[_SELECT_FIRST:], key=lambda m: m.anchor_ts, reverse=True)
        chosen = {m.article_id for m in head + rest[: PROMPT_MEMBER_CAP - _SELECT_FIRST]}
        selected = [m for m in ordered if m.article_id in chosen]  # 提示順は従来どおり
    else:
        selected = ordered[:PROMPT_MEMBER_CAP]
    omitted = len(members) - len(selected)
    return selected, omitted


def _prompt_env() -> jinja2.Environment:
    # spotlight/generator.py の直接組み立て fallback 経路と同じ流儀 (composer 非統合、§9)。
    return jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(_PROMPTS_DIR)),
        autoescape=False,
        keep_trailing_newline=True,
    )


def _numbered_members(selected: Sequence[MemberArticle]) -> list[dict[str, object]]:
    cap = body_cap(len(selected))
    return [
        {
            "index": i,
            "title": m.title[:_MEMBER_FIELD_CHAR_CAP],
            "feed_title": m.feed_title[:_MEMBER_FIELD_CHAR_CAP],
            "anchor": m.anchor_ts.isoformat(),
            "summary": _strip_boilerplate(m.body or m.summary)[:cap],
        }
        for i, m in enumerate(selected, start=1)
    ]


def prompt_member_texts(selected: Sequence[MemberArticle]) -> dict[int, str]:
    """[N] → プロンプトで見せた本文 (anchor の照合範囲。見せていない部分は照合しない)。"""
    return {int(str(m["index"])): str(m["summary"]) for m in _numbered_members(selected)}


_PROMPT_MEMBER_HEAD = re.compile(r"^\[(\d+)\] \*\*.*$", re.M)
_PROMPT_MEMBERS_END = "\n## 識別子カタログ"


def parse_prompt_member_texts(prompt: str) -> dict[int, str]:
    """描画済みのプロンプト (v6/v7) から [N] → 見せた本文を読み戻す (``prompt_member_texts`` の逆)。

    プロンプトしか持たない学習の形の検査 (scripts/sft_gate_n20_schemas.py) が、本番の
    anchor の関門 (``fact_anchor.line_issues``) に同じ照合範囲を渡すために使う。
    """
    body = prompt.split(_PROMPT_MEMBERS_END, 1)[0]
    heads = list(_PROMPT_MEMBER_HEAD.finditer(body))
    out: dict[int, str] = {}
    for k, h in enumerate(heads):
        end = heads[k + 1].start() if k + 1 < len(heads) else len(body)
        out[int(h.group(1))] = body[h.end() : end].strip()
    return out


def _template_name() -> str:
    """旗 ``FACT_ANCHOR=on`` のときだけ eventnews-v7 (anchor つき)。既定は v6 (refine.j2)。

    さらに ``EVENTNEWS_SUBJECT_SCHEMA=1`` なら eventnews-v8 (行ごとの subject)、
    ``EVENTNEWS_SPLIT_DISCREPANCY=1`` も on なら eventnews-v9-slim。
    """
    from src.tools.n20_flags import (
        eventnews_split_discrepancy_on,
        eventnews_subject_schema_on,
        fact_anchor_mode,
    )

    if fact_anchor_mode() != "on":
        return _PROMPT_TEMPLATE
    if eventnews_split_discrepancy_on():
        return _PROMPT_TEMPLATE_V9_SLIM
    return _PROMPT_TEMPLATE_V8 if eventnews_subject_schema_on() else _PROMPT_TEMPLATE_V7


def build_prompt(
    members: Sequence[MemberArticle],
    allowed_identifiers_text: str,
    *,
    rewrite_hint: str = "",
    template: str | None = None,
) -> str:
    """``prompts/eventnews/refine.j2`` を render する (§9)。

    渡すコンテキスト: 番号付きメンバー (title/feed_title/anchor/**本文** ``body_cap``
    字で切詰め、本文が無ければ要約) / 省略件数 / 使ってよい識別子一覧 (呼び手が整形済み)。
    ``template`` 未指定は旗に従う (既定 refine.j2 = eventnews-v6)。
    """
    selected, omitted = select_members(members)
    numbered = _numbered_members(selected)
    tmpl = _prompt_env().get_template(template or _template_name())
    return tmpl.render(
        members=numbered,
        omitted=omitted,
        # 単独報は「統合」ではなく 1 記事の再構成。節ごとの要約で読み物にする
        # (文単位の [N] は出典が 1 つしかないので情報を持たない)。
        solo=len(selected) == 1,
        # 書き直しの理由 (runner が組み立てる。空なら通常生成)。
        rewrite_hint=rewrite_hint,
        allowed_identifiers_text=allowed_identifiers_text,
    )


async def generate_draft(
    members: Sequence[MemberArticle],
    allowed_identifiers_text: str,
    llm: LLMClient,
    *,
    rewrite_hint: str = "",
) -> EventNewsDraft:
    """事象ニュースの structured 出力を生成する (§9、Step.EVENT_NEWS / narrative tier)。

    識別子関門・[N] 関門はここで呼ばない (runner が ``GateResult`` として統合する)。
    ``llm`` は呼出側が ``model_tiers.build_llm_for(Step.EVENT_NEWS, config)`` 等で
    組み立てて渡す — モデル名をここでハードコードしない。
    """
    from src.tools.n20_flags import fact_anchor_mode

    if fact_anchor_mode() == "on":
        from src.eventnews.anchored_generator import generate_anchored_draft

        anchored = await generate_anchored_draft(
            members, allowed_identifiers_text, llm, rewrite_hint=rewrite_hint
        )
        return apply_zh_terms(apply_unit_swap_fix(apply_draft_fixes(anchored)[0], members)[0])[0]
    prompt = build_prompt(members, allowed_identifiers_text, rewrite_hint=rewrite_hint)
    draft: EventNewsDraft = await llm.generate_structured(
        prompt=prompt,
        schema=EventNewsDraft,
        temperature=0.2,
        max_tokens=EVENT_NEWS_MAX_TOKENS,
        think=False,
    )
    # 契約正規化 (2026-09-11): リスト欄の同文反復を畳む (SFT の反復ループ対策、教師に重複は無い)。
    # 関門 (識別子・[N]) は runner が統合する方針のままだが、これは生成物の契約整形なので
    # 通常生成と書き直しの両方に効くようここで行う。
    draft, removed = dedup_draft(draft)
    if removed:
        _log.warning("eventnews_list_dedup", removed=removed)
    # 尾部全空関門 (2026-09-13): 相違点・注意点・未解明点が 3 欄とも空なら同一プロンプトで
    # 再サンプルし、尾部が最も充足した候補を採る (教師 0/39・N1 0/39 に対し是正レシピは 3/39)。
    # ⚠ 切り詰めで尾部が空になったものは再サンプルしない — 同じ所で切れるだけで、
    #   1 事象の所要が 3 倍になる (2026-09-21 実測: 3 回とも上限到達、8 分/件)。
    if tail_gate_enabled() and tail_all_empty(draft) and looks_truncated(draft):
        _log.warning("eventnews_tail_empty_truncated", facts=len(draft.facts))
    elif tail_gate_enabled() and tail_all_empty(draft):
        best = draft
        for attempt in range(MAX_RESAMPLES):
            _log.warning("eventnews_tail_resample", attempt=attempt + 1)
            candidate: EventNewsDraft = await llm.generate_structured(
                prompt=prompt,
                schema=EventNewsDraft,
                temperature=0.2,
                max_tokens=EVENT_NEWS_MAX_TOKENS,
                think=False,
            )
            candidate, _ = dedup_draft(candidate)
            if tail_score(candidate) > tail_score(best):
                best = candidate
            if not tail_all_empty(best):
                break
        if tail_all_empty(best):
            _log.warning("eventnews_tail_unmet")
        draft = best
    # 金額の単位の取り違え (「$27.66M in ETH」→「2,766 万 ETH」) を原文と照合して直す (11-28)
    # 台湾の媒体の語 (蜜罐・網銀 等) を日本語に置き換える (11-28)
    return apply_zh_terms(apply_unit_swap_fix(apply_draft_fixes(draft)[0], members)[0])[0]
