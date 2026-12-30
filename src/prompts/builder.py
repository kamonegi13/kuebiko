"""WF-3-01a: 本番・教師生成共用の単一 ``build_envelope()`` と最終送信バイト一致ヘルパ。

設計: docs/design/workflow_prompt_optimization/02b_scope_matrix_and_system_interfaces.md §2 J-8
- 全 35 稼働ステップ (全 48 ``prompt_id``) の ``EnvelopeSpec`` を一括登録する。
- 本番推論・``scripts/training/`` 教師生成・``generation_inputs`` 再生のすべてが
  ``build_envelope(prompt_id, inputs, as_of=..., release_id=...)`` を共有し、
  ``render_for_send()`` で ``TaskPrefixClient`` の印まで含めた最終送信バイト完全一致を保証する。
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from src.prompts.envelope import (
    AssembledPrompt,
    EnvelopeSpec,
    KBPlacement,
    PromptEnvelope,
    all_envelope_specs,
    assemble_prompt,
    get_envelope_spec,
)
from src.prompts.policies_v2 import (
    SLOT4_REMINDERS,
    SPOTLIGHT_STAGE_QUERIES,
    default_policy_text,
    register_static_five_slot_specs,
)
from src.prompts.v2_policy import (
    compute_policy_sha,
    load_v2_policy,
    register_db_envelope_specs,
)
from src.prompts.verbatim_registry import register_non_db_verbatim_specs
from src.storage.config_schema_v2 import PolicyDocumentV2
from src.tools.article_views import (
    ArticleViewInput,
    render_l1_citation_pool,
    render_l2_citation_pool,
)
from src.tools.citation_contract import DataBlock
from src.tools.model_tiers import Step
from src.tools.release_manifest import (
    ReleaseManifest,
    active_release_manifest,
    resolve_policy_schema_version,
)
from src.tools.task_prefix import prefix_for
from src.tools.text_budget import InputBudget


def register_all_envelope_specs() -> dict[str, EnvelopeSpec]:
    """全 48 prompt_id (Wave 0b 6 + 非 DB verbatim 20 + DB 15 + 非 DB five_slot 7) を登録する。"""
    register_non_db_verbatim_specs()
    register_db_envelope_specs()
    register_static_five_slot_specs()
    return {s.prompt_id: s for s in all_envelope_specs()}


def _resolve_manifest(release_id: str | None) -> ReleaseManifest:
    manifest = active_release_manifest()
    if release_id is None or release_id == manifest.release_id:
        return manifest
    return manifest.model_copy(update={"release_id": release_id})


def _resolve_policy_text(
    spec: EnvelopeSpec,
    *,
    manifest: ReleaseManifest,
    policy_override: str | None,
    policy_ref_override: str | None,
) -> tuple[str, str]:
    if policy_override is not None:
        sha = compute_policy_sha(policy_override)
        ref = policy_ref_override or f"envelope:{manifest.release_id}|{spec.prompt_id}:{sha}"
        return policy_override, ref

    if spec.policy_config_key and resolve_policy_schema_version(manifest) == 2:
        try:
            loaded = load_v2_policy(spec.prompt_id)
        except Exception:  # noqa: BLE001 — DB 未初期化環境は既定ポリシーへフォールバック
            loaded = None
        if isinstance(loaded, PolicyDocumentV2) and loaded.policy_text.strip():
            sha = compute_policy_sha(loaded.model_dump())
            ref = policy_ref_override or f"envelope:{manifest.release_id}|{spec.prompt_id}:{sha}"
            return loaded.policy_text, ref

    text = default_policy_text(spec.prompt_id)
    sha = compute_policy_sha(text)
    ref = policy_ref_override or f"envelope:{manifest.release_id}|{spec.prompt_id}:{sha}"
    return text, ref


def _article_view_from_mapping(row: Mapping[str, Any]) -> ArticleViewInput:
    return ArticleViewInput(
        article_id=str(row.get("article_id", "")),
        title=str(row.get("title", "")),
        summary=str(row.get("summary", "")),
        body=str(row.get("body", "")),
        anchor_ts=str(row.get("anchor_ts") or row.get("created_at_jst") or row.get("anchor") or ""),
        importance=str(row.get("importance", "")),
        source=str(row.get("source") or row.get("feed_title") or row.get("outlet") or ""),
        tags=tuple(str(t) for t in (row.get("tags") or row.get("ttps") or ())),
    )


def _blocks_for_five_slot(
    spec: EnvelopeSpec,
    inputs: Mapping[str, Any],
    *,
    as_of: str | None,
) -> tuple[tuple[DataBlock, ...], tuple[DataBlock, ...], str, InputBudget | None]:
    """prompt_id 別の Slot 2 (shared) / Slot 3 (variable) / Slot 4 (query) を決定論で組む。"""
    pid = spec.prompt_id
    shared: list[DataBlock] = []
    variable: list[DataBlock] = []
    budget: InputBudget | None = None
    query = str(inputs.get("ephemeral_query", "")).strip()

    if pid == "severity_axes":
        title = str(inputs.get("title", "")).strip()
        published = str(inputs.get("published") or as_of or "不明")[:10] or "不明"
        body = str(inputs.get("body") or inputs.get("summary") or "")
        aid = str(inputs.get("article_id", ""))
        cut_note = "\n(本文はここで切れています)" if len(body) > 12_000 else ""
        shown = body[:12_000]
        raw = f"タイトル: {title}\n公開日: {published}\n本文:\n{shown}{cut_note}"
        variable.append(
            DataBlock(
                label="## 記事",
                raw_text=raw,
                is_untrusted=True,
                article_id=aid,
                view_level="L2",
            )
        )
        budget = InputBudget(
            step=spec.step,
            total_items=1,
            included_items=1,
            omitted_items=0,
            original_chars=len(body),
            emitted_chars=len(shown),
            truncated_items=1 if len(body) > 12_000 else 0,
        )
        query = query or SLOT4_REMINDERS[pid]

    elif pid == "judgment_classifier":
        title = str(inputs.get("title", "")).strip()
        category = str(inputs.get("category") or "?").strip() or "?"
        published = str(inputs.get("published") or as_of or "?")[:10] or "?"
        body = str(inputs.get("body", "")).strip()
        aid = str(inputs.get("article_id", ""))
        candidates = inputs.get("candidates") or ()
        cand_str = (
            ", ".join(str(c) for c in candidates) if not isinstance(candidates, str) else candidates
        ) or "(候補なし — subject_actor_id は空)"
        shown = body[:8_000]
        raw = (
            f"カテゴリ: {category}\n報道日: {published}\nタイトル: {title}\n"
            f"候補アクター: {cand_str}\n本文:\n{shown}"
        )
        variable.append(
            DataBlock(
                label="## 記事",
                raw_text=raw,
                is_untrusted=True,
                article_id=aid,
                view_level="L2",
            )
        )
        budget = InputBudget(
            step=spec.step,
            total_items=1,
            included_items=1,
            omitted_items=0,
            original_chars=len(body),
            emitted_chars=len(shown),
            truncated_items=1 if len(body) > 8_000 else 0,
        )
        query = query or SLOT4_REMINDERS[pid]

    elif pid == "pir_llm_judge":
        # Slot 2: SIR 定義を共有固定 (同一 SIR × 複数記事で KV キャッシュ共有)
        sir_title = str(inputs.get("sir_title", "")).strip()
        sir_desc = str(inputs.get("sir_description", "")).strip()
        sir_q = str(inputs.get("sir_question", "")).strip()
        sir_lines = [sir_title, sir_desc]
        if sir_q:
            sir_lines.append(f"判定基準: {sir_q}")
        shared.append(
            DataBlock(
                label="## 収集要求 (SIR)",
                raw_text="\n".join(ln for ln in sir_lines if ln),
                is_untrusted=False,
                view_level="RAW",
            )
        )
        aid = str(inputs.get("article_id", ""))
        title = str(inputs.get("title", "")).strip()
        summary = str(inputs.get("summary", "")).strip()
        body = str(inputs.get("body", "")).strip()[:2_000]
        variable.append(
            DataBlock(
                label="## 記事",
                raw_text=f"タイトル: {title}\n概要: {summary}\n本文抜粋: {body}",
                is_untrusted=True,
                article_id=aid,
                view_level="L2",
            )
        )
        query = query or SLOT4_REMINDERS[pid]

    elif pid == "pir_spotlight_staged":
        # Slot 2: SIR＋期間＋18 件有界 L1＋前期/鮮度/台帳を 3 段共通で固定 (prefill -50%+)
        sir_block = str(inputs.get("sir_block", "")).strip()
        period = str(inputs.get("period_label") or as_of or "").strip()
        if sir_block or period:
            shared.append(
                DataBlock(
                    label="## 対象 SIR・期間",
                    raw_text="\n".join(
                        x for x in (sir_block, f"期間: {period}" if period else "") if x
                    ),
                    is_untrusted=False,
                    view_level="RAW",
                )
            )
        raw_cands: Sequence[Mapping[str, Any]] = inputs.get("candidate_articles") or ()
        if raw_cands:
            views = [_article_view_from_mapping(c) for c in raw_cands]
            blocks, budget = render_l1_citation_pool(
                spec.step,
                views,
                total_budget_chars=16_000,
                per_item_max_chars=1_200,
            )
            shared.extend(blocks)
        extra_ctx = str(inputs.get("shared_context", "")).strip()
        if extra_ctx:
            shared.append(
                DataBlock(
                    label="## 前期見立て・鮮度・情勢台帳",
                    raw_text=extra_ctx,
                    is_untrusted=True,
                    view_level="RAW",
                )
            )
        stage_raw = str(inputs.get("stage", "events")).strip().lower()
        stage: Literal["events", "notes", "outlook"] = (
            stage_raw if stage_raw in ("events", "notes", "outlook") else "events"  # type: ignore[assignment]
        )
        chosen_txt = str(inputs.get("chosen_text", "")).strip()
        stage_q = SPOTLIGHT_STAGE_QUERIES[stage]
        query = query or (
            f"## 選ばれた主要事象 (段 1 の結果)\n{chosen_txt}\n\n{stage_q}"
            if chosen_txt
            else stage_q
        )

    elif pid in ("event_news_refine_v9_slim", "discrepancy_check"):
        raw_members: Sequence[Mapping[str, Any]] = inputs.get("members") or ()
        if raw_members:
            views = [_article_view_from_mapping(m) for m in raw_members]
            per_cap = 1_800 if pid == "discrepancy_check" else 3_200
            tot_cap = 18_000 if pid == "discrepancy_check" else 28_000
            blocks, budget = render_l2_citation_pool(
                spec.step,
                views,
                total_budget_chars=tot_cap,
                per_item_max_chars=per_cap,
            )
            variable.extend(blocks)
        extra = str(inputs.get("allowed_identifiers") or inputs.get("diff_lines") or "").strip()
        if extra:
            lbl = "## 許可識別子" if pid == "event_news_refine_v9_slim" else "## 差異候補"
            shared.append(
                DataBlock(label=lbl, raw_text=extra, is_untrusted=False, view_level="RAW")
            )

    elif pid == "weekly_recap_v3":
        period = str(inputs.get("period_label") or as_of or "").strip()
        if period:
            shared.append(
                DataBlock(
                    label="## 対象期間", raw_text=period, is_untrusted=False, view_level="RAW"
                )
            )
        raw_items: Sequence[Mapping[str, Any]] = inputs.get("candidates") or ()
        if raw_items:
            views = [_article_view_from_mapping(c) for c in raw_items]
            blocks, budget = render_l1_citation_pool(
                spec.step,
                views,
                total_budget_chars=24_000,
                per_item_max_chars=600,
            )
            variable.extend(blocks)

    elif pid == "detect_cluster_claim":
        active_titles = inputs.get("active_titles") or ()
        if active_titles:
            lines = "\n".join(f"- {t}" for t in active_titles)
            shared.append(
                DataBlock(
                    label="## 既に追跡中の情勢",
                    raw_text=lines,
                    is_untrusted=False,
                    view_level="RAW",
                )
            )
        raw_arts: Sequence[Mapping[str, Any]] = inputs.get("articles") or ()
        for art in raw_arts:
            variable.append(
                DataBlock(
                    label="## クラスタ記事",
                    raw_text=f"見出し: {art.get('title', '')}\n要約: {art.get('summary', '')}",
                    is_untrusted=True,
                    article_id=str(art.get("article_id", "")),
                    view_level="L1",
                )
            )

    else:
        # 汎用 five_slot 構造 (summarizer / triage / pir_daily_focus / ground_ach /
        # ground_incremental / adversarial / overall_assessment / render_patterns / Wave 0b)
        for blk in inputs.get("shared_blocks") or ():
            if isinstance(blk, DataBlock):
                shared.append(blk)
        shared_text = str(inputs.get("shared_text", "")).strip()
        if shared_text:
            shared.append(
                DataBlock(
                    label=str(inputs.get("shared_label", "## 共有文脈")),
                    raw_text=shared_text,
                    is_untrusted=bool(inputs.get("shared_untrusted", False)),
                    view_level="RAW",
                )
            )
        for blk in inputs.get("variable_blocks") or ():
            if isinstance(blk, DataBlock):
                variable.append(blk)
        data_text = str(
            inputs.get("data_text") or inputs.get("body") or inputs.get("summary") or ""
        ).strip()
        if data_text:
            variable.append(
                DataBlock(
                    label=str(inputs.get("data_label", "## 入力データ")),
                    raw_text=data_text,
                    is_untrusted=True,
                    article_id=str(inputs.get("article_id", "")),
                    view_level="L2",
                )
            )

    return tuple(shared), tuple(variable), query, budget


def build_envelope(
    prompt_id: str,
    inputs: Mapping[str, Any],
    *,
    as_of: str | None = None,
    release_id: str | None = None,
    kb_fact_card: str = "",
    kb_placement: KBPlacement = "inline",
    kb_snapshot_id: str | None = None,
    policy_override: str | None = None,
    policy_ref_override: str | None = None,
) -> PromptEnvelope:
    """本番・教師生成共用の単一プロンプト組立入口 (WF-3-01a)。

    - ``layout == "verbatim"`` は ``inputs["rendered_text"]`` (または ``verbatim_segments``)
      を無加工のまま ``PromptEnvelope`` へ包含し、既存プロンプトと 100% バイト完全一致を保つ。
    - ``layout == "five_slot"`` は Slot 1 (Policy) → Slot 2 (Shared) → Slot 3 (Variable) →
      Slot 4 (KB ``inline`` 既定 + 末尾設問) を決定論で組み立てる。
    """
    specs = register_all_envelope_specs()
    spec = specs.get(prompt_id) or get_envelope_spec(prompt_id)
    if spec is None:
        raise KeyError(f"unregistered prompt_id={prompt_id!r}")

    manifest = _resolve_manifest(release_id)
    system_text = inputs.get("system_text")
    sys_str = str(system_text) if system_text is not None else None

    if spec.layout == "verbatim":
        segs_in = inputs.get("verbatim_segments")
        if segs_in is not None:
            segments = tuple(str(s) for s in segs_in)
        else:
            segments = (str(inputs.get("rendered_text", "")),)
        ref = policy_ref_override or f"verbatim:{manifest.release_id}|{spec.prompt_id}"
        return PromptEnvelope(
            prompt_id=spec.prompt_id,
            step=spec.step,
            layout="verbatim",
            policy_text="",
            policy_ref=ref,
            system_text=sys_str,
            verbatim_segments=segments,
        )

    policy_text, policy_ref = _resolve_policy_text(
        spec,
        manifest=manifest,
        policy_override=policy_override,
        policy_ref_override=policy_ref_override,
    )
    shared, variable, query, budget = _blocks_for_five_slot(spec, inputs, as_of=as_of)
    return PromptEnvelope(
        prompt_id=spec.prompt_id,
        step=spec.step,
        layout="five_slot",
        policy_text=policy_text,
        policy_ref=policy_ref,
        system_text=sys_str,
        shared_blocks=shared,
        variable_blocks=variable,
        kb_fact_card=kb_fact_card,
        kb_placement=kb_placement,
        kb_snapshot_id=kb_snapshot_id,
        ephemeral_query=query,
        ephemeral_untrusted=bool(inputs.get("ephemeral_untrusted", False)),
        input_budget=budget,
    )


def render_for_send(
    envelope: PromptEnvelope,
    *,
    model: str = "",
    step: Step | None = None,
) -> tuple[str | None, str, AssembledPrompt]:
    """``assemble_prompt`` 後に ``TaskPrefixClient`` 相当の課題印を付与した最終文字列を返す。"""
    assembled = assemble_prompt(envelope)
    resolved_step = step
    if resolved_step is None:
        try:
            resolved_step = Step(envelope.step)
        except ValueError:
            resolved_step = None
    marker = prefix_for(resolved_step, model) if (resolved_step is not None and model) else ""
    final_user = (
        assembled.user
        if (not marker or assembled.user.startswith(marker))
        else f"{marker}{assembled.user}"
    )
    return assembled.system, final_user, assembled


def final_send_sha256(system: str | None, user: str) -> str:
    """``generation_inputs.prompt_sha256`` / golden test 用の最終送信バイト SHA-256。"""
    combined = f"{system}\n\n{user}" if system else user
    return hashlib.sha256(combined.encode("utf-8")).hexdigest()


__all__ = [
    "build_envelope",
    "final_send_sha256",
    "register_all_envelope_specs",
    "render_for_send",
]
