"""M14: step ごとのプロンプト再構成 (rebuild) と機械採点 (score) のレジストリ。"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, ValidationError

from src.eventnews import generator as eventnews_gen
from src.eventnews import v8_gate, v8_rows
from src.eventnews.identifier_gate import member_text
from src.eventnews.models import MemberArticle
from src.tools.identifier_catalog import build_catalog, render_catalog
from src.tools.model_tiers import Step


@dataclass(frozen=True)
class ReplayStep:
    """再生対象の 1 step の定義 (M14 インターフェース仕様)。"""

    step: Step
    product_kind: str
    rebuild: Callable[[Mapping[str, Any]], str]
    schema: type[BaseModel]
    score: Callable[[str, str], Mapping[str, float]]


_PROMPT_HEADER_RE = re.compile(
    r"^\[(\d+)\] \*\*(.+?)\*\* \(([^)]*)\)(?: \[([^\]]*)\])?$",
    re.M,
)


def _parse_ts(raw: Any) -> datetime:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=UTC)
    if isinstance(raw, str) and raw.strip():
        text = raw.strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(text)
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
        except ValueError:
            pass
    return datetime(2026, 12, 1, 0, 0, tzinfo=UTC)


def parse_members_from_prompt(prompt_text: str) -> list[MemberArticle]:
    """保存済み ``prompt_text`` の ``[N] **title** (source)`` 節からメンバーを復元する。"""
    body_section = prompt_text.split("\n## 識別子カタログ", 1)[0]
    headers = list(_PROMPT_HEADER_RE.finditer(body_section))
    members: list[MemberArticle] = []
    for idx, m in enumerate(headers):
        end = headers[idx + 1].start() if idx + 1 < len(headers) else len(body_section)
        num = m.group(1)
        title = m.group(2).strip()
        feed_title = m.group(3).strip()
        ts = _parse_ts(m.group(4))
        content = body_section[m.end() : end].strip()
        members.append(
            MemberArticle(
                article_id=f"prompt-member-{num}",
                title=title,
                url=f"https://example.invalid/{num}",
                feed_title=feed_title,
                feed_url="",
                host="example.invalid",
                importance="medium",
                category="incident",
                status="posted",
                anchor_ts=ts,
                summary=content,
                body=content,
                entities=frozenset(),
            )
        )
    return members


def _member_from_dict(raw: Mapping[str, Any]) -> MemberArticle:
    url = str(raw.get("url") or "")
    host = str(raw.get("host") or (urlparse(url).hostname or ""))
    ts = _parse_ts(raw.get("anchor_ts") or raw.get("published_at") or raw.get("created_at"))
    return MemberArticle(
        article_id=str(raw.get("article_id") or ""),
        title=str(raw.get("title") or ""),
        url=url,
        feed_title=str(raw.get("feed_title") or ""),
        feed_url=str(raw.get("feed_url") or ""),
        host=host,
        importance=str(raw.get("importance") or "medium"),
        category=str(raw.get("category") or "incident"),
        status=str(raw.get("status") or "posted"),
        anchor_ts=ts,
        summary=str(raw.get("summary") or ""),
        body=str(raw.get("body") or ""),
        entities=frozenset(),
    )


def _rebuild_event_news(input_json: Mapping[str, Any]) -> str:
    raw_members = input_json.get("members")
    if isinstance(raw_members, list) and raw_members:
        members = [_member_from_dict(m) for m in raw_members if isinstance(m, Mapping)]
    elif isinstance(input_json.get("prompt_text"), str):
        members = parse_members_from_prompt(str(input_json["prompt_text"]))
    else:
        raise ValueError("event_news input_json requires 'members' or 'prompt_text'")

    allowed_text = input_json.get("allowed_identifiers_text")
    if not isinstance(allowed_text, str):
        selected, _ = eventnews_gen.select_members(members)
        catalog = build_catalog([member_text(m) for m in selected])
        allowed_text = render_catalog(catalog)

    rewrite_hint = str(input_json.get("rewrite_hint") or "")
    template = input_json.get("template")
    return eventnews_gen.build_prompt(
        members,
        allowed_text,
        rewrite_hint=rewrite_hint,
        template=str(template) if template else None,
    )


def _score_event_news(prompt: str, output: str) -> Mapping[str, float]:
    metrics: dict[str, float] = {
        "parsed_ok": 0.0,
        "output_chars": float(len(output)),
        "facts_count": 0.0,
        "caveats_count": 0.0,
        "unknowns_count": 0.0,
        "unknowns_empty": 0.0,
        "caveats_empty": 0.0,
        "gate_issues": 0.0,
    }
    try:
        data = json.loads(output)
        draft = v8_rows.EventNewsDraftV9Slim.model_validate(data)
    except (ValueError, ValidationError):
        return metrics

    metrics["parsed_ok"] = 1.0
    metrics["facts_count"] = float(len(draft.facts))
    metrics["caveats_count"] = float(len(draft.caveats))
    metrics["unknowns_count"] = float(len(draft.unknowns))
    metrics["unknowns_empty"] = 1.0 if not draft.unknowns else 0.0
    metrics["caveats_empty"] = 1.0 if not draft.caveats else 0.0
    try:
        members = v8_gate.prompt_members(prompt)
        issues = v8_gate.v9_slim_issues(draft, members, None)
        metrics["gate_issues"] = float(len(issues))
    except Exception:  # noqa: BLE001
        metrics["gate_issues"] = -1.0
    return metrics


REPLAY_STEPS: dict[str, ReplayStep] = {
    "event_news": ReplayStep(
        step=Step.EVENT_NEWS,
        product_kind="eventnews",
        rebuild=_rebuild_event_news,
        schema=v8_rows.EventNewsDraftV9Slim,
        score=_score_event_news,
    ),
}
