"""記事詳細の単記事操作 API (2026-07-25)。

- POST /api/v1/articles/{id}/translate — 本文のオンデマンド日本語訳。
  body_ja にキャッシュし、2 回目以降は DB から即返す。readonly instance でも
  許可 (app.py の READ_ONLY allowlist — モバイル閲覧が翻訳の主用途のため。
  write は body_ja 1 列の upsert のみで他の write 遮断は維持)。
- GET /api/v1/articles/{id}/stix — 単記事の STIX 2.1 bundle export。
  report 中心の STIX 2.1 (src/cti/stix/、docs/stix_export.md)
  (entities には email/IPv6 等が落ちない取りこぼしがあり、body は 90 日
  retention で消えるため、双方を補完し合う)。GET なので readonly でも使える。

route 注意: articles_feed の ``GET /articles/{article_id:path}`` が貪欲 match
するため、本 router は app.py で articles_feed_api より **先に** 登録すること。
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response

from src.config_loader import load_app_config
from src.cti.actor_normalizer import load_actor_aliases
from src.cti.body_translator import (
    TranslationGarbledError,
    is_probably_japanese,
    translate_body_resumable,
)
from src.cti.stix_from_briefing import make_attachment_filename
from src.logging_config import get_logger
from src.tools.llm_client import LLMError, LLMForbiddenModelError
from src.tools.model_tiers import Step, build_llm_for

_log = get_logger(__name__)

article_ops_api = APIRouter(prefix="/api/v1/articles", tags=["article-ops"])

# 翻訳 1 リクエストの時間上限。超えたらチャンク境界で中断して partial を返し、
# frontend が自動で続きを要求する (100k 字 ≈ 20 チャンクの一枚岩リクエスト化を防ぐ)。
_TRANSLATE_REQUEST_DEADLINE_SECONDS = 120.0


@dataclass
class _TranslateJobState:
    status: str  # "running" | "done" | "partial" | "error"
    body_ja: str | None = None
    partial: bool = False
    partial_text: str = ""
    done_chunks: int = 0
    total_chunks: int = 0
    error: str = ""
    error_status: int = 502
    task: asyncio.Task[None] | None = None


_translate_jobs: dict[str, _TranslateJobState] = {}


def reset_translate_jobs() -> None:
    """テスト用: インメモリ非同期翻訳ジョブ状態を初期化する。"""
    for st in list(_translate_jobs.values()):
        if st.task is not None and not st.task.done():
            st.task.cancel()
    _translate_jobs.clear()


async def _run_translate_bg(
    aid: str, body: str, llm: Any, repo: Any, st: _TranslateJobState
) -> None:
    try:
        progress = await translate_body_resumable(
            llm,
            body,
            article_id=aid,
            store=repo,
            deadline_seconds=_TRANSLATE_REQUEST_DEADLINE_SECONDS,
        )
    except TranslationGarbledError as e:
        _log.warning("article_translate_garbled", article_id=aid, error=str(e))
        repo.update_article_body_ja(aid, "")
        repo.clear_body_ja_chunks(aid)
        st.error_status = 422
        st.error = "訳に固有名詞・数字の化けを検出したため、日本語訳は表示しません (原文を参照)"
        st.status = "error"
        return
    except LLMError as e:
        _log.error("article_translate_failed", article_id=aid, error=str(e))
        st.error_status = 502
        st.error = "翻訳に失敗しました。再試行すると続きから再開します"
        st.status = "error"
        return
    except Exception as e:  # noqa: BLE001
        _log.error("article_translate_unexpected_error", article_id=aid, error=str(e))
        st.error_status = 502
        st.error = "翻訳に失敗しました"
        st.status = "error"
        return

    st.done_chunks = progress.done_chunks
    st.total_chunks = progress.total_chunks
    if progress.text is None:
        st.partial = True
        st.partial_text = progress.partial_text
        st.status = "partial"
        return

    repo.update_article_body_ja(aid, progress.text)
    repo.clear_body_ja_chunks(aid)
    st.body_ja = progress.text
    st.partial = False
    st.status = "done"
    # メモリ肥大化防止: 完了ジョブが 200 件を超えたら古い完了済エントリを間引く
    if len(_translate_jobs) > 200:
        for old_aid in [k for k, v in list(_translate_jobs.items()) if v.status != "running"][:50]:
            _translate_jobs.pop(old_aid, None)


@article_ops_api.get("/{article_id:path}/translate/status")
def translate_article_status(request: Request, article_id: str) -> dict[str, Any]:
    """非同期翻訳ジョブ (async_mode=1) の状態・結果を返す (H9 ポーリング先)。"""
    aid = article_id.strip()
    if not aid:
        raise HTTPException(status_code=400, detail="article_id は必須")
    repo = request.app.state.repo
    if repo.get_article(aid) is None:
        raise HTTPException(status_code=404, detail=f"article が見つかりません: {aid}")
    cached = repo.get_article_body_ja(aid)
    if cached:
        return {"status": "done", "body_ja": cached, "cached": True, "partial": False}
    st = _translate_jobs.get(aid)
    if st is None:
        return {"status": "idle", "body_ja": None, "cached": False, "partial": False}
    return {
        "status": st.status,
        "body_ja": st.body_ja,
        "cached": False,
        "partial": st.partial,
        "partial_text": st.partial_text,
        "done_chunks": st.done_chunks,
        "total_chunks": st.total_chunks,
        "error": st.error,
        "error_status": st.error_status if st.status == "error" else None,
    }


@article_ops_api.post("/{article_id:path}/translate")
async def translate_article(
    request: Request,
    article_id: str,
    async_mode: bool = Query(default=False),
) -> Any:
    """本文を日本語に全訳して返す (body_ja キャッシュ、async_mode=1 時は 202 非同期)。"""
    aid = article_id.strip()
    if not aid:
        raise HTTPException(status_code=400, detail="article_id は必須")

    repo = request.app.state.repo
    if repo.get_article(aid) is None:
        raise HTTPException(status_code=404, detail=f"article が見つかりません: {aid}")

    cached = repo.get_article_body_ja(aid)
    if cached:
        return {"body_ja": cached, "cached": True}

    if async_mode:
        existing = _translate_jobs.get(aid)
        if existing is not None and existing.status == "running":
            return JSONResponse(
                status_code=202,
                content={"status": "running", "body_ja": None, "cached": False, "partial": False},
            )

    body = repo.get_article_body(aid)
    if not body or not body.strip():
        raise HTTPException(
            status_code=404,
            detail="本文が保存されていません (90 日 retention で削除済みの可能性)",
        )
    if is_probably_japanese(body):
        # 日本語原文の「翻訳」は LLM が逆方向 (日→英) に訳して壊れるため拒否する。
        raise HTTPException(status_code=400, detail="原文が既に日本語です (翻訳不要)")

    try:
        llm = build_llm_for(Step.ARTICLE_TRANSLATE, load_app_config())
    except LLMForbiddenModelError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001 — LLM 構築失敗はユーザー向けに 503
        _log.error("article_translate_llm_init_failed", error=str(e))
        raise HTTPException(status_code=503, detail="LLM を初期化できません") from e

    if async_mode:
        st = _TranslateJobState(status="running")
        _translate_jobs[aid] = st
        st.task = asyncio.create_task(_run_translate_bg(aid, body, llm, repo, st))
        return JSONResponse(
            status_code=202,
            content={"status": "running", "body_ja": None, "cached": False, "partial": False},
        )

    try:
        progress = await translate_body_resumable(
            llm,
            body,
            article_id=aid,
            store=repo,
            deadline_seconds=_TRANSLATE_REQUEST_DEADLINE_SECONDS,
        )
    except TranslationGarbledError as e:
        # 化けた訳は保存しない。'' = 翻訳なし (バックログの再試行も止める)。画面は原文のまま。
        _log.warning("article_translate_garbled", article_id=aid, error=str(e))
        repo.update_article_body_ja(aid, "")
        repo.clear_body_ja_chunks(aid)
        raise HTTPException(
            status_code=422,
            detail="訳に固有名詞・数字の化けを検出したため、日本語訳は表示しません (原文を参照)",
        ) from e
    except LLMError as e:
        # 訳し終えたチャンクは body_ja_chunks に確定済み。再試行は続きから再開する。
        _log.error("article_translate_failed", article_id=aid, error=str(e))
        raise HTTPException(
            status_code=502,
            detail="翻訳に失敗しました。再試行すると続きから再開します",
        ) from e

    if progress.text is None:
        # 時間上限で中断 (長文)。frontend は partial を見て自動で続きを要求する。
        return {
            "body_ja": None,
            "cached": False,
            "partial": True,
            "partial_text": progress.partial_text,
            "done_chunks": progress.done_chunks,
            "total_chunks": progress.total_chunks,
        }

    repo.update_article_body_ja(aid, progress.text)
    repo.clear_body_ja_chunks(aid)
    return {
        "body_ja": progress.text,
        "cached": False,
        "partial": False,
        "done_chunks": progress.done_chunks,
        "total_chunks": progress.total_chunks,
    }


@article_ops_api.get("/{article_id:path}/stix")
def article_stix(request: Request, article_id: str) -> Response:
    """単記事の STIX 2.1 bundle を download 形式で返す。"""
    aid = article_id.strip()
    if not aid:
        raise HTTPException(status_code=400, detail="article_id は必須")

    # 2026-09-27: report 中心の STIX 2.1 (src/cti/stix/、設計 docs/stix_export.md)。
    # 主題アクターにだけ関係を張り、言及は report に載せるだけ (誤帰属を外に出さない)
    from src.cti.stix.article import build_article_bundle
    from src.cti.stix.facts import facts_from_db

    repo = request.app.state.repo
    facts = facts_from_db(repo, aid)
    if facts is None:
        raise HTTPException(status_code=404, detail=f"article が見つかりません: {aid}")
    bundle = build_article_bundle(facts, load_actor_aliases())
    payload = json.dumps(bundle, ensure_ascii=False, indent=2)
    filename = make_attachment_filename(importance=facts.importance or "na", article_id=aid)
    return Response(
        content=payload,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
