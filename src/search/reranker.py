"""C: LLM リランク。候補を query との真の関連度で採点・並べ替え (精度の決定打)。

embedding の限界 (テーマ一致止まり) を、LLM が query 意図と記事内容を突き合わせて補正する。
1 LLM call で候補一括採点 (batched)。fail-safe (LLM 不調→None、呼び出し側は融合順を維持)。
"""

from __future__ import annotations

from src.logging_config import get_logger
from src.prompts.envelope import PromptEnvelope, assemble_prompt
from src.search.models import RerankItem, RerankOutput
from src.storage.run_history import ArticleRecord
from src.tools import env
from src.tools.citation_contract import DataBlock, sanitize_untrusted_text
from src.tools.llm_client import LLMClient
from src.tools.text_budget import InputBudget, cut_at_sentence

_log = get_logger(__name__)

SEARCH_ENVELOPE_V2_ENV = "SEARCH_ENVELOPE_V2"
SEARCH_RERANK_CHUNKED_ENV = "SEARCH_RERANK_CHUNKED"
_ON_VALUES = frozenset({"1", "true", "yes", "on"})

_SUMMARY_MAX = 240
_SUMMARY_MAX_CHUNKED = 400
_CHUNK_SIZE = 20
_TOP_PER_CHUNK = 8
_RERANK_MAX_TOKENS = 2000

_RERANK_POLICY_V2 = (
    "あなたは CTI アナリストの検索を支援する。検索クエリに対し、各候補記事が\n"
    "**本当に関連するか** を 0-10 で採点せよ (テーマが被るだけは低め、クエリの\n"
    "核心に合致するほど高く)。\n\n"
    "JSON のみ出力 (純粋な JSON):\n"
    '{"items": [{"index": 1, "score": 9, "reason": "20字程度で根拠"}, ...]}\n'
    "番号は候補の 1-based 番号 ([1]..[N]) をそのまま返す。全候補を採点する。\n"
    "score は 0 (無関係) - 10 (完全一致)。"
)


def _flag_on(name: str) -> bool:
    return env.flag(name, "0").strip().lower() in _ON_VALUES


def _build_prompt(
    query: str,
    candidates: list[ArticleRecord],
    *,
    summary_max: int = _SUMMARY_MAX,
    one_based: bool = False,
) -> str:
    lines: list[str] = []
    start = 1 if one_based else 0
    for i, a in enumerate(candidates, start=start):
        meta = " / ".join(
            x for x in [a.importance or "", a.category or "", a.feed_title or ""] if x
        )
        summary = (
            cut_at_sentence(a.summary or "", summary_max)
            if one_based
            else (a.summary or "")[:summary_max]
        )
        lines.append(f"[{i}] {a.title}\n    ({meta})\n    {summary}".rstrip())
    body = "\n".join(lines)
    idx_ex = 1 if one_based else 0
    return (
        "あなたは CTI アナリストの検索を支援する。検索クエリに対し、各候補記事が\n"
        "**本当に関連するか** を 0-10 で採点せよ (テーマが被るだけは低め、クエリの\n"
        "核心に合致するほど高く)。\n\n"
        f"検索クエリ: {query}\n\n"
        f"候補 (番号付き):\n{body}\n\n"
        "JSON のみ出力 (純粋な JSON):\n"
        f'{{"items": [{{"index": {idx_ex}, "score": 9, "reason": "20字程度で根拠"}}, ...]}}\n'
        "全候補を採点する。score は 0 (無関係) - 10 (完全一致)。\n"
    )


def _build_prompt_v2(
    query: str,
    candidates: list[ArticleRecord],
    *,
    summary_max: int,
) -> tuple[str, InputBudget]:
    blocks: list[DataBlock] = []
    orig_chars = 0
    emitted_chars = 0
    truncated = 0
    for idx, a in enumerate(candidates, start=1):
        meta = " / ".join(
            x for x in [a.importance or "", a.category or "", a.feed_title or ""] if x
        )
        raw_sum = a.summary or ""
        orig_chars += len(raw_sum) + len(a.title)
        clipped = cut_at_sentence(raw_sum, summary_max)
        if len(clipped) < len(raw_sum):
            truncated += 1
        safe_title = sanitize_untrusted_text(a.title)
        header = f"[{idx}] {safe_title}"
        body_text = f"    ({meta})\n    {clipped}".rstrip()
        emitted_chars += len(header) + 1 + len(body_text)
        blocks.append(
            DataBlock(
                label=header,
                raw_text=body_text,
                is_untrusted=True,
                citation_index=idx,
                article_id=a.article_id,
                view_level="L1",
            )
        )
    budget = InputBudget(
        step="precise_search",
        total_items=len(candidates),
        included_items=len(candidates),
        omitted_items=0,
        original_chars=orig_chars,
        emitted_chars=emitted_chars,
        truncated_items=truncated,
    )
    env_obj = PromptEnvelope(
        prompt_id="precise_search_rerank",
        step="precise_search",
        layout="five_slot",
        policy_text=_RERANK_POLICY_V2,
        policy_ref="envelope:v1|precise_search_rerank",
        shared_blocks=(DataBlock(label="# 検索クエリ", raw_text=query, is_untrusted=True),),
        variable_blocks=tuple(blocks),
        input_budget=budget,
    )
    assembled = assemble_prompt(env_obj)
    return assembled.user, assembled.input_budget


async def _rerank_batch(
    llm: LLMClient,
    query: str,
    batch: list[ArticleRecord],
    *,
    use_env_v2: bool,
    summary_max: int,
) -> RerankOutput:
    from src.tools.provenance import budget_scope, prompt_scope

    if use_env_v2:
        prompt, budget = _build_prompt_v2(query, batch, summary_max=summary_max)
        with prompt_scope("envelope:precise_search_rerank"), budget_scope(budget):
            out = await llm.generate_structured(
                prompt,
                schema=RerankOutput,
                think=False,
                max_tokens=_RERANK_MAX_TOKENS,
                temperature=0.0,
            )
        # 1-based LLM 応答 index を service.py:150 互換の 0-based へ変換 (H-3・M-5)
        converted = [
            RerankItem(index=it.index - 1, score=it.score, reason=it.reason)
            for it in out.items
            if 1 <= it.index <= len(batch)
        ]
        return RerankOutput(items=converted)

    with prompt_scope("inline:search_reranker"):
        return await llm.generate_structured(
            _build_prompt(query, batch, summary_max=summary_max, one_based=False),
            schema=RerankOutput,
            think=False,
            max_tokens=_RERANK_MAX_TOKENS,
            temperature=0.0,
        )


async def rerank(
    llm: LLMClient,
    query: str,
    candidates: list[ArticleRecord],
) -> RerankOutput | None:
    """候補を LLM で採点。失敗時 None (融合順を維持)。"""
    if not candidates:
        return RerankOutput(items=[])
    use_env_v2 = _flag_on(SEARCH_ENVELOPE_V2_ENV)
    use_chunked = _flag_on(SEARCH_RERANK_CHUNKED_ENV)
    summary_max = _SUMMARY_MAX_CHUNKED if use_chunked else _SUMMARY_MAX

    try:
        if not use_chunked or len(candidates) <= _CHUNK_SIZE:
            out = await _rerank_batch(
                llm, query, candidates, use_env_v2=use_env_v2, summary_max=summary_max
            )
            _log.info("rerank_done", candidates=len(candidates), scored=len(out.items))
            return out

        # 2 段分割 rerank (H-3): 20 件チャンク各上位 8 件を抽出し、上位 <=24 件のみ 1 回最終 rerank
        shortlist_orig_indices: list[int] = []
        for offset in range(0, len(candidates), _CHUNK_SIZE):
            chunk = candidates[offset : offset + _CHUNK_SIZE]
            chunk_out = await _rerank_batch(
                llm, query, chunk, use_env_v2=use_env_v2, summary_max=summary_max
            )
            ranked = sorted(
                (it for it in chunk_out.items if 0 <= it.index < len(chunk)),
                key=lambda it: (-it.score, it.index),
            )
            picked = [offset + it.index for it in ranked[:_TOP_PER_CHUNK]]
            if not picked:
                picked = [offset + i for i in range(min(_TOP_PER_CHUNK, len(chunk)))]
            shortlist_orig_indices.extend(picked)

        shortlist_articles = [candidates[i] for i in shortlist_orig_indices]
        final_out = await _rerank_batch(
            llm, query, shortlist_articles, use_env_v2=use_env_v2, summary_max=summary_max
        )
        remapped = [
            RerankItem(
                index=shortlist_orig_indices[it.index],
                score=it.score,
                reason=it.reason,
            )
            for it in final_out.items
            if 0 <= it.index < len(shortlist_orig_indices)
        ]
        _log.info(
            "rerank_chunked_done",
            candidates=len(candidates),
            shortlist=len(shortlist_orig_indices),
            scored=len(remapped),
        )
        return RerankOutput(items=remapped)
    except Exception as e:  # noqa: BLE001
        _log.warning("rerank_failed", error=str(e))
        return None
