"""LLM 呼び出しの来歴 (prompt_sha / prompt_ref / 送信プロンプト捕捉) の文脈管理 (M8 / LM-13)。

すべての生成呼び出しについて、実際に送信した prompt の SHA-256 と出どころ (template + rubric 版)
を 1 か所で記録する。``LLMClient`` の署名は変えず ``ContextVar`` で伝播する。
"""

from __future__ import annotations

import hashlib
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.tools.text_budget import InputBudget

PROMPT_REF_MAX_CHARS = 160
_RUBRIC_CACHE_TTL_SECONDS = 60.0

# rubric_key -> (monotonic_ts, "vN" | "v?")
_RUBRIC_VERSION_CACHE: dict[str, tuple[float, str]] = {}


@dataclass(frozen=True)
class CallProvenance:
    """1 回の LLM 生成呼び出しの来歴。"""

    prompt_sha: str  # sha256(system + "\n\x00\n" + prompt)。system 無しは prompt だけ
    prompt_ref: str | None  # 例: "briefing/summarizer.j2|summarizer_rubric:v8"
    step: str
    call_id: str = field(default_factory=lambda: uuid.uuid4().hex)


@dataclass(frozen=True)
class SentPrompt:
    """実際に送信されたプロンプト (印の付与後) と来歴。"""

    prompt: str
    system: str | None
    model: str
    provenance: CallProvenance


@dataclass(frozen=True)
class ResponseStats:
    """直近の LLM 生応答の数値統計 (summary_output_shape 用。本文は保持しない)。"""

    raw_chars: int
    whitespace_chars: int

    @property
    def ws_ratio(self) -> float:
        if self.raw_chars <= 0:
            return 0.0
        return round(self.whitespace_chars / self.raw_chars, 4)


_REF_VAR: ContextVar[str | None] = ContextVar("kuebiko_prompt_ref", default=None)
_CURRENT_VAR: ContextVar[CallProvenance | None] = ContextVar("kuebiko_current_call", default=None)
_CAPTURE_VAR: ContextVar[list[SentPrompt] | None] = ContextVar("kuebiko_capture_sent", default=None)
_STATS_BOX_VAR: ContextVar[list[ResponseStats] | None] = ContextVar(
    "kuebiko_response_stats_box", default=None
)
_LAST_STATS_VAR: ContextVar[ResponseStats | None] = ContextVar(
    "kuebiko_last_response_stats", default=None
)
_BUDGET_VAR: ContextVar[InputBudget | None] = ContextVar("kuebiko_input_budget", default=None)


def compute_prompt_sha(prompt: str, system: str | None = None) -> str:
    """送信文字列から SHA-256 hex を計算する。system 無しは prompt のみ。"""
    payload = f"{system}\n\x00\n{prompt}" if system else prompt
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def invalidate_rubric_version_cache() -> None:
    """rubric 版キャッシュを空にする (テスト用)。"""
    _RUBRIC_VERSION_CACHE.clear()


def _rubric_version_tag(rubric_key: str) -> str:
    """config_store から rubric の最新 version を引く (60 秒キャッシュ・失敗は v?)。"""
    now = time.monotonic()
    cached = _RUBRIC_VERSION_CACHE.get(rubric_key)
    if cached is not None and now - cached[0] < _RUBRIC_CACHE_TTL_SECONDS:
        return cached[1]
    tag = "v?"
    try:
        from src.storage import config_store

        history = config_store.list_history(rubric_key, limit=1)
        if history:
            tag = f"v{history[0].version}"
    except Exception:  # noqa: BLE001 — 来歴の版照会で本処理を止めない
        tag = "v?"
    _RUBRIC_VERSION_CACHE[rubric_key] = (now, tag)
    return tag


def _format_ref(template: str, rubric_key: str | None) -> str:
    raw = f"{template}|{rubric_key}:{_rubric_version_tag(rubric_key)}" if rubric_key else template
    return raw[:PROMPT_REF_MAX_CHARS]


@contextmanager
def prompt_scope(template: str, rubric_key: str | None = None) -> Iterator[None]:
    """スコープ内の生成呼び出しに ``prompt_ref`` を紐付ける。"""
    token = _REF_VAR.set(_format_ref(template, rubric_key))
    try:
        yield
    finally:
        _REF_VAR.reset(token)


@contextmanager
def capture_sent() -> Iterator[list[SentPrompt]]:
    """スコープ内で実際に送信されたプロンプトを順に集める (gather / wait_for 越しも共有)。"""
    buf: list[SentPrompt] = []
    token = _CAPTURE_VAR.set(buf)
    try:
        yield buf
    finally:
        _CAPTURE_VAR.reset(token)


@contextmanager
def watch_response_stats() -> Iterator[list[ResponseStats]]:
    """スコープ内の生応答統計 (文字数・空白数) を捕捉する (wait_for 越しも共有)。"""
    box: list[ResponseStats] = []
    token = _STATS_BOX_VAR.set(box)
    try:
        yield box
    finally:
        _STATS_BOX_VAR.reset(token)


def record_response_stats(raw_text: str) -> None:
    """生応答の文字数と空白文字数を文脈に記録する (本文は保存しない)。"""
    stats = ResponseStats(
        raw_chars=len(raw_text),
        whitespace_chars=sum(1 for ch in raw_text if ch.isspace()),
    )
    _LAST_STATS_VAR.set(stats)
    box = _STATS_BOX_VAR.get()
    if box is not None:
        box.append(stats)


def last_response_stats() -> ResponseStats | None:
    """直近の応答統計を返す。watch_response_stats 内ならその最後の要素を優先する。"""
    box = _STATS_BOX_VAR.get()
    if box:
        return box[-1]
    return _LAST_STATS_VAR.get()


@contextmanager
def budget_scope(budget: InputBudget) -> Iterator[None]:
    """スコープ内の生成呼び出しに ``InputBudget`` を紐付ける (WF-1-01c)。"""
    token = _BUDGET_VAR.set(budget)
    try:
        yield
    finally:
        _BUDGET_VAR.reset(token)


def current_budget() -> InputBudget | None:
    """現在の budget_scope の InputBudget (スコープ外なら None)。"""
    return _BUDGET_VAR.get()


def measure_prompt_budget(
    step: str,
    emitted_chars: int,
    *,
    total_items: int = 1,
    included_items: int | None = None,
    original_chars: int | None = None,
    truncated_items: int = 0,
) -> InputBudget:
    """既存ステップの計測接続用に InputBudget を構築する純ヘルパ (WF-1-05a)。"""
    from src.tools.text_budget import InputBudget

    inc = total_items if included_items is None else included_items
    orig = emitted_chars if original_chars is None else original_chars
    return InputBudget(
        step=step,
        total_items=total_items,
        included_items=inc,
        omitted_items=max(0, total_items - inc),
        original_chars=orig,
        emitted_chars=emitted_chars,
        truncated_items=truncated_items,
    )


def current_prompt_ref() -> str | None:
    """現在の prompt_scope の ref (スコープ外なら None)。"""
    return _REF_VAR.get()


def current_call() -> CallProvenance | None:
    """現在進行中の LLM 生成呼び出しの来歴 (呼び出し外なら None)。"""
    return _CURRENT_VAR.get()


def enter_call(
    *, prompt: str, system: str | None, model: str, step: str
) -> tuple[CallProvenance, Token[CallProvenance | None]]:
    """ProvenanceClient が内側 client を呼ぶ直前に文脈へ来歴を積む。"""
    prov = CallProvenance(
        prompt_sha=compute_prompt_sha(prompt, system),
        prompt_ref=_REF_VAR.get(),
        step=step,
    )
    token = _CURRENT_VAR.set(prov)
    buf = _CAPTURE_VAR.get()
    if buf is not None:
        buf.append(SentPrompt(prompt=prompt, system=system, model=model, provenance=prov))
    return prov, token


def exit_call(token: Token[CallProvenance | None]) -> None:
    """enter_call で積んだ文脈を戻す。"""
    _CURRENT_VAR.reset(token)
