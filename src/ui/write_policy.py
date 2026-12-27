"""HTTP 書き込み経路 (POST/PUT/PATCH/DELETE) の分類表 (M6 移行5)。

すべての書き込み経路を 3 区分 (``remote_allowed`` / ``credential`` / ``local_only``) に
明示分類し、未登録の経路は常に ``local_only`` へ倒す (default-deny)。
FastAPI の実登録経路との完全一致は ``tests/unit/test_write_policy.py`` で固定する。
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final


class WriteClass(StrEnum):
    """書き込み経路の許可区分。"""

    LOCAL_ONLY = "local_only"
    REMOTE_ALLOWED = "remote_allowed"
    CREDENTIAL = "credential"


_REMOTE_ALLOWED: Final[tuple[tuple[str, str], ...]] = (
    ("POST", "/api/v1/articles/{article_id:path}/translate"),
    ("POST", "/api/v1/assistant/chat"),
    ("POST", "/api/v1/jobs/{job_id}/run"),
)

_CREDENTIAL: Final[tuple[tuple[str, str], ...]] = (
    ("POST", "/api/v1/channels/{channel_id}/webhook"),
    ("POST", "/api/v1/grok-mail"),
    ("POST", "/api/v1/grok/session/verify"),
    ("POST", "/api/v1/model-tiers/anthropic-key"),
    ("POST", "/api/v1/model-tiers/claudecode-token"),
    ("POST", "/api/v1/model-tiers/endpoint-key"),
    ("POST", "/api/v1/model-tiers/ollama-url"),
    ("POST", "/api/v1/config/env"),
    ("POST", "/api/v1/mobile-tunnel/named-config"),
    ("POST", "/api/v1/mobile-tunnel/named-config/clear"),
)

_LOCAL_ONLY: Final[tuple[tuple[str, str], ...]] = (
    ("POST", "/api/v1/actors/sync/proposals/{proposal_id}/approve"),
    ("POST", "/api/v1/actors/sync/proposals/{proposal_id}/reject"),
    ("POST", "/api/v1/actors/{actor_id}"),
    ("POST", "/api/v1/channels"),
    ("POST", "/api/v1/config-history/{key}/revert"),
    ("POST", "/api/v1/config/source-quality"),
    ("POST", "/api/v1/config/system"),
    ("POST", "/api/v1/config/yaml"),
    ("PUT", "/api/v1/dashboard/layout"),
    ("POST", "/api/v1/editorial-quality/review"),
    ("PUT", "/api/v1/event-notes/{item_id}"),
    ("PUT", "/api/v1/grok/tasks"),
    ("POST", "/api/v1/health-findings/ack"),
    ("POST", "/api/v1/health-findings/resolve"),
    ("POST", "/api/v1/history/purge"),
    ("POST", "/api/v1/history/{run_id}/delete"),
    ("POST", "/api/v1/host-watchdog/disable"),
    ("POST", "/api/v1/host-watchdog/enable"),
    ("POST", "/api/v1/jobs/{job_id}/schedule"),
    ("POST", "/api/v1/jobs/{job_id}/toggle"),
    ("POST", "/api/v1/jp-ci-operators"),
    ("POST", "/api/v1/match-lists"),
    ("POST", "/api/v1/mobile-tunnel/disable"),
    ("POST", "/api/v1/mobile-tunnel/enable"),
    ("POST", "/api/v1/model-tiers"),
    ("POST", "/api/v1/model-tiers/claudecode-update"),
    ("POST", "/api/v1/model-tiers/endpoints"),
    ("PUT", "/api/v1/news-views"),
    ("DELETE", "/api/v1/notes/{article_id:path}"),
    ("PUT", "/api/v1/notes/{article_id:path}"),
    ("POST", "/api/v1/pir/compile"),
    ("POST", "/api/v1/pir/preview"),
    ("POST", "/api/v1/pir/save"),
    ("DELETE", "/api/v1/pir/{pir_id}"),
    ("POST", "/api/v1/pir/{pir_id}/approve"),
    ("POST", "/api/v1/pir/{pir_id}/toggle"),
    ("POST", "/api/v1/product-routing"),
    ("POST", "/api/v1/prompts/save"),
    ("PUT", "/api/v1/prompts/summarizer/rubric"),
    ("POST", "/api/v1/prompts/summarizer/rubric/preview"),
    ("POST", "/api/v1/prompts/summarizer/rubric/test"),
    ("PUT", "/api/v1/prompts/{prompt_id}/blocks"),
    ("POST", "/api/v1/prompts/{prompt_id}/blocks/preview"),
    ("POST", "/api/v1/routing-rules"),
    ("POST", "/api/v1/routing-rules/preview"),
    ("POST", "/api/v1/runs/start"),
    ("POST", "/api/v1/schedule/{job_id}/cron"),
    ("POST", "/api/v1/schedule/{job_id}/pause"),
    ("POST", "/api/v1/schedule/{job_id}/resume"),
    ("POST", "/api/v1/schedule/{job_id}/scrapers/{scraper_name}/toggle"),
    ("POST", "/api/v1/schedule/{job_id}/trigger"),
    ("POST", "/api/v1/schedule/{job_id}/update_dedup"),
    ("POST", "/api/v1/schedule/{job_id}/update_schedule"),
    ("POST", "/api/v1/schedule/{job_id}/update_source"),
    ("POST", "/api/v1/schedule/{job_id}/update_think"),
    ("POST", "/api/v1/schedule/{job_id}/update_triage"),
    ("POST", "/api/v1/sources/bulk"),
    ("POST", "/api/v1/sources/delete"),
    ("POST", "/api/v1/sources/discover"),
    ("POST", "/api/v1/sources/live_preview"),
    ("POST", "/api/v1/sources/preview_html_listing"),
    ("POST", "/api/v1/sources/preview_html_listing_explicit"),
    ("POST", "/api/v1/sources/preview_url"),
    ("POST", "/api/v1/sources/register"),
    ("POST", "/api/v1/sources/set_display_name"),
    ("POST", "/api/v1/sources/set_folder"),
    ("POST", "/api/v1/sources/update"),
    ("POST", "/api/v1/spotlight/{pir_id}/regenerate"),
    ("POST", "/api/v1/subscriptions/reliability"),
    ("POST", "/api/v1/taxonomy-review/{proposal_id}/{action}"),
)


def _build_routes() -> Mapping[tuple[str, str], WriteClass]:
    table: dict[tuple[str, str], WriteClass] = {}
    for key in _REMOTE_ALLOWED:
        table[key] = WriteClass.REMOTE_ALLOWED
    for key in _CREDENTIAL:
        table[key] = WriteClass.CREDENTIAL
    for key in _LOCAL_ONLY:
        table[key] = WriteClass.LOCAL_ONLY
    return MappingProxyType(table)


#: (HTTP method, FastAPI route path template) -> WriteClass
WRITE_ROUTES: Final[Mapping[tuple[str, str], WriteClass]] = _build_routes()


def _match_template(template: str, path: str) -> bool:
    """FastAPI path template をセグメント単位で照合する。

    ``{x}`` は 1 セグメント (空不可)、``{x:path}`` は残り全セグメント (1 文字以上) に一致する。
    """
    t_parts = template.strip("/").split("/")
    p_parts = path.strip("/").split("/")
    ti = 0
    pi = 0
    while ti < len(t_parts) and pi < len(p_parts):
        seg = t_parts[ti]
        if seg.startswith("{") and seg.endswith(":path}"):
            # 後ろに静的セグメントが続く形 ({article_id:path}/translate) にも対応する
            tail = t_parts[ti + 1 :]
            if not tail:
                return bool(p_parts[pi])
            if len(p_parts) - pi <= len(tail):
                return False
            tail_start = len(p_parts) - len(tail)
            if p_parts[tail_start:] != tail:
                return False
            return any(bool(x) for x in p_parts[pi:tail_start])
        if seg.startswith("{") and seg.endswith("}"):
            if not p_parts[pi]:
                return False
        elif seg != p_parts[pi]:
            return False
        ti += 1
        pi += 1
    return ti == len(t_parts) and pi == len(p_parts)


def classify(method: str, path: str) -> WriteClass:
    """HTTP メソッドとリクエストパスから書き込み区分を返す。未登録は ``LOCAL_ONLY``。"""
    upper = method.upper()
    clean = path.split("?", 1)[0].rstrip("/") or "/"
    exact = WRITE_ROUTES.get((upper, clean))
    if exact is not None:
        return exact
    for (route_method, template), wclass in WRITE_ROUTES.items():
        if route_method == upper and _match_template(template, clean):
            return wclass
    return WriteClass.LOCAL_ONLY


__all__ = ["WRITE_ROUTES", "WriteClass", "classify"]
