"""block 方式プロンプト (status_synthesis 以降) の REST API (層分けの一般化、2026-08-20)。

summarizer 専用の ``prompt_rubric.py`` と同じ責務の spec 汎用版。**新しい path prefix は
作らない** — ``/api/v1/prompts`` 配下に置く (``PUBLIC_GET_ALLOWLIST`` 外 = default-deny で
匿名の公開面には出ない、AGENTS.md §12)。保存は config_store のみ (.j2 へ書き戻さない、I8)。

endpoint:
- GET  /api/v1/prompts/managed                     … 管理対象プロンプトの一覧 (UI メニュー)
- GET  /api/v1/prompts/{prompt_id}/blocks          … 現行 blocks + slots + runtime
- PUT  /api/v1/prompts/{prompt_id}/blocks          … 検証して版保存 (エラーは 400 で拒否)
- POST /api/v1/prompts/{prompt_id}/blocks/preview  … 検証 + 合成原文 + サンプル render
"""

from __future__ import annotations

import contextlib
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from src.logging_config import get_logger
from src.prompts.block_composer import compose_blocks, skeleton_slots
from src.prompts.prompt_store import (
    build_prompt_template,
    build_python_block_source,
    compose_python_block,
    fallback_reason,
    invalidate_prompt_cache,
    is_prompt_composer_enabled,
    load_prompt_rubric,
    load_skeleton,
    python_block_sample_targets,
    python_block_slot_ids,
    validate_block_rubric,
)
from src.prompts.registry import PromptSpec, all_specs, get_spec
from src.prompts.rubric_model import SummarizerRubric
from src.prompts.sample_context import sample_context_for
from src.storage import config_store

_log = get_logger(__name__)

prompt_blocks_api = APIRouter(prefix="/api/v1/prompts", tags=["prompts"])

_PREVIEW_CHAR_CAP = 80_000
_MAX_ERRORS_IN_DETAIL = 10


def _spec_or_404(prompt_id: str) -> PromptSpec:
    spec = get_spec(prompt_id)
    if spec is None or spec.kind not in ("block", "python_block"):
        raise HTTPException(
            status_code=404, detail=f"管理対象の block プロンプトではありません: {prompt_id}"
        )
    return spec


def _is_active(spec: PromptSpec) -> bool:
    """build を実際に呼んで判定する (表示と実体を一致させる — summarizer と同じ作法)。

    python_block kind は Jinja Template を持たないため、対応する runtime 合成関数を呼ぶ。
    """
    if spec.kind == "python_block":
        return build_python_block_source(spec, python_block_sample_targets(spec)) is not None
    return build_prompt_template(spec, spec.legacy_path) is not None


def _runtime_payload(spec: PromptSpec) -> dict[str, Any]:
    active = _is_active(spec)
    history = config_store.list_history(spec.config_key, limit=1)
    return {
        "composer_enabled": is_prompt_composer_enabled(spec),
        "active_source": "composed" if active else "legacy_file",
        "fallback_reason": fallback_reason(spec.prompt_id),
        "legacy_path": str(spec.legacy_path),
        "env_flag": spec.env_flag or "",
        "version": history[0].version if history else None,
        "saved_at": history[0].created_at if history else "",
    }


@prompt_blocks_api.get("/managed")
def managed_prompts() -> dict[str, Any]:
    """管理対象プロンプトの一覧 (summarizer 含む — UI のプロンプト選択メニュー用)。"""
    items: list[dict[str, Any]] = []
    for spec in all_specs():
        history = config_store.list_history(spec.config_key, limit=1)
        items.append(
            {
                "prompt_id": spec.prompt_id,
                "title": spec.title,
                "kind": spec.kind,
                "config_key": spec.config_key,
                # UI が raw ファイル一覧の legacy .j2 と突合し「rollback 用の据置 —
                # 編集はカードから」のバナーを出すための対応付け。
                "legacy_path": str(spec.legacy_path),
                "version": history[0].version if history else None,
                "saved_at": history[0].created_at if history else "",
            }
        )
    return {"prompts": items}


@prompt_blocks_api.get("/{prompt_id}/blocks")
def get_blocks(prompt_id: str) -> dict[str, Any]:
    """現行 blocks (編集層) + skeleton slots (順序) + runtime 状態を返す。"""
    spec = _spec_or_404(prompt_id)
    rubric = load_prompt_rubric(spec)
    if rubric is None:
        raise HTTPException(status_code=500, detail="編集層が見つかりません (seed 未投入)")
    if spec.kind == "python_block":
        # skeleton が無いため slot 順は対象モジュールの固定表 (SLOT_IDS) から取る。
        slots = list(python_block_slot_ids(spec))
    else:
        skeleton = load_skeleton(spec)
        slots = skeleton_slots(skeleton) if skeleton else []
    return {
        "prompt_id": spec.prompt_id,
        "title": spec.title,
        "kind": spec.kind,
        "rubric": rubric.model_dump(),
        # slot 順 = プロンプト内の出現順。UI はこの順でカードを描く (DB の配列順でなく)。
        "slots": slots,
        "runtime": _runtime_payload(spec),
    }


class SaveBlocksRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rubric: SummarizerRubric
    note: str = Field(default="", max_length=200)


@prompt_blocks_api.put("/{prompt_id}/blocks")
def put_blocks(prompt_id: str, req: SaveBlocksRequest) -> dict[str, Any]:
    """blocks を検証して DB に版保存する。エラーがあれば 400 で保存を拒否する。

    検証は slot/block 1:1 → Jinja 構文 → サンプル context での render まで
    (保存経路自身に最後の砦を置く — summarizer WP2 の教訓)。
    """
    spec = _spec_or_404(prompt_id)
    errors = validate_block_rubric(spec, req.rubric)
    if errors:
        raise HTTPException(status_code=400, detail="; ".join(errors[:_MAX_ERRORS_IN_DETAIL]))
    version = config_store.save_config(
        spec.config_key,
        req.rubric.model_dump(),
        note=req.note.strip() or "UI 編集",
    )
    invalidate_prompt_cache(spec.prompt_id)
    _log.info(
        "prompt_blocks_saved",
        prompt=spec.prompt_id,
        version=version,
        block_count=len(req.rubric.sections),
    )
    return {"saved": True, "version": version}


class PreviewBlocksRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rubric: SummarizerRubric | None = None


@prompt_blocks_api.post("/{prompt_id}/blocks/preview")
def preview_blocks(prompt_id: str, req: PreviewBlocksRequest) -> dict[str, Any]:
    """検証結果 + 合成原文 + サンプル context での render 結果を返す (常に 200)。"""
    spec = _spec_or_404(prompt_id)
    rubric = req.rubric or load_prompt_rubric(spec)
    if rubric is None:
        raise HTTPException(status_code=500, detail="編集層が見つかりません (seed 未投入)")
    errors = validate_block_rubric(spec, rubric)
    if spec.kind == "python_block":
        # python_block は Jinja render 段が無い — サンプル候補での合成結果自体が
        # 「展開後プロンプト」に相当する (rendered_sample = composed)。
        composed = ""
        if not errors:
            with contextlib.suppress(Exception):
                composed = compose_python_block(spec, rubric, python_block_sample_targets(spec))
        return {
            "valid": not errors,
            "errors": errors,
            "composed": composed[:_PREVIEW_CHAR_CAP],
            "composed_chars": len(composed),
            "rendered_sample": composed[:_PREVIEW_CHAR_CAP],
        }
    skeleton = load_skeleton(spec)
    composed = compose_blocks(skeleton, rubric) if skeleton and not errors else ""
    rendered_sample = ""
    if not errors and composed:
        from src.prompts.prompt_store import build_prompt_environment

        context = sample_context_for(spec.prompt_id) or {}
        # 失敗理由は errors 側の検証 (validate_block_rubric) が持つため握って空にする
        with contextlib.suppress(Exception):
            rendered_sample = (
                build_prompt_environment(spec, spec.legacy_path)
                .from_string(composed)
                .render(**context)
            )
    return {
        "valid": not errors,
        "errors": errors,
        "composed": composed[:_PREVIEW_CHAR_CAP],
        "composed_chars": len(composed),
        "rendered_sample": rendered_sample[:_PREVIEW_CHAR_CAP],
    }


class SavePolicyV2Request(BaseModel):
    """PolicyDocumentV2 保存リクエスト (WF-3-00b2)。"""

    model_config = ConfigDict(extra="forbid")

    policy_text: str = Field(min_length=1)
    note: str = Field(default="", max_length=200)


@prompt_blocks_api.get("/{prompt_id}/policy-v2")
def get_policy_v2(prompt_id: str) -> dict[str, Any]:
    """DB 登録済み EnvelopeSpec の schema_version=2 ポリシーを返す (WF-3-00b2)。"""
    from src.prompts.envelope import get_envelope_spec
    from src.prompts.v2_policy import (
        compute_policy_sha,
        load_v2_policy,
        register_db_envelope_specs,
    )

    register_db_envelope_specs()
    spec = get_envelope_spec(prompt_id)
    if spec is None or not spec.policy_config_key:
        raise HTTPException(
            status_code=404, detail=f"DB 管理 v2 プロンプトではありません: {prompt_id}"
        )
    from src.storage.config_schema_v2 import PolicyDocumentV2

    doc = load_v2_policy(prompt_id)
    history = config_store.list_history(spec.policy_config_key, limit=1, schema_version=2)
    payload: dict[str, Any] | None = doc.model_dump() if isinstance(doc, PolicyDocumentV2) else doc
    return {
        "prompt_id": spec.prompt_id,
        "layout": spec.layout,
        "policy_format": spec.policy_format,
        "config_key": spec.policy_config_key,
        "policy": payload,
        "sha": compute_policy_sha(payload) if payload is not None else None,
        "version": history[0].version if history else None,
        "saved_at": history[0].created_at if history else "",
    }


@prompt_blocks_api.put("/{prompt_id}/policy-v2")
def save_policy_v2_route(prompt_id: str, req: SavePolicyV2Request) -> dict[str, Any]:
    """PolicyDocumentV2 を変数検査つきで schema_version=2 として保存する (local_only)。"""
    from src.prompts.v2_policy import save_v2_policy

    try:
        version = save_v2_policy(prompt_id, req.policy_text, note=req.note)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    invalidate_prompt_cache(prompt_id)
    return {"saved": True, "version": version, "schema_version": 2}
