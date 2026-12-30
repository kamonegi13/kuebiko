"""上限を超えた文を途中で切らずに縮める (2026-11-20、11-19 監査 P0-2)。

週次の状況総括が 9 週続けて節の上限 (6,000 字) の途中で切れたまま投稿されていた。
縮めるときは **行の境界 → 文の境界** の順で切り、省いた分を必ず明示する
(黙って捨てると読み手は欠けに気付けない)。境界が無いときだけ字数で切る。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from src.logging_config import get_logger
from src.tools import env
from src.tools.sentences import last_cut_position

_log = get_logger(__name__)

OMITTED_NOTE = "(ほか {n} 件は省略)"
SUMMARY_TRIM_BOUNDARY_ENV = "SUMMARY_TRIM_BOUNDARY"
PROMPT_BUDGET_LOG_ENV = "PROMPT_BUDGET_LOG"
SINGLE_ARTICLE_PRIORITY_BODY_ENV = "SINGLE_ARTICLE_PRIORITY_BODY"
_OFF_VALUES = frozenset({"0", "false", "off", "no", ""})
_ON_VALUES = frozenset({"1", "true", "yes", "on"})
#: IS-05 (V15 合格分のみ。event_kind は V15t -2.0pt 不合格のため除外)。
DEFAULT_SUMMARY_TRIM_STEPS = "llm_digest,deep_dive_select,pair,detect_cluster_claim"


def _note(n: int) -> str:
    return OMITTED_NOTE.format(n=n)


def _cut_at_sentence(text: str, limit: int) -> str:
    head = text[:limit]
    pos = last_cut_position(head)
    return head[: pos + 1] if pos >= 0 else head


def trim_to_boundary(text: str, cap: int) -> tuple[str, int]:
    """``cap`` 字以内に縮めた文と、省いた行 (または文の塊) の数を返す。"""
    if len(text) <= cap:
        return text, 0
    lines = text.split("\n")
    # 注記の字数を先に確保する (省く件数の桁は行数を超えない)
    budget = cap - len(_note(len(lines))) - 1
    kept: list[str] = []
    used = 0
    for line in lines:
        extra = len(line) + (1 if kept else 0)
        if used + extra > budget:
            break
        kept.append(line)
        used += extra
    if kept:
        omitted = len(lines) - len(kept)
        return "\n".join(kept) + "\n" + _note(omitted), omitted
    # 1 行目だけで上限を超える: 文の境界で切る
    body = _cut_at_sentence(lines[0], max(budget, 0))
    omitted = len(lines)  # 1 行目の残りと後続の行
    return body + "\n" + _note(omitted), omitted


def cut_at_sentence(text: str, cap: int) -> str:
    """``cap`` 字以内の最後の文末で切る (注記は付けない)。文末が無ければ字数で切る。"""
    if len(text) <= cap:
        return text
    return _cut_at_sentence(text, cap)


def summary_trim_steps() -> frozenset[str]:
    """``SUMMARY_TRIM_BOUNDARY`` で文末切りを有効にする step 名の集合 (IS-05)。"""
    raw = env.flag(SUMMARY_TRIM_BOUNDARY_ENV, DEFAULT_SUMMARY_TRIM_STEPS).strip()
    if raw.lower() in {"", "0", "off", "none"}:
        return frozenset()
    return frozenset(part.strip() for part in raw.split(",") if part.strip())


def trim_summary_for_step(step: str, text: str, limit: int) -> str:
    """対象 step が旗に含まれるなら文の境界で切り、含まれなければ字数で切る (IS-05)。"""
    if not text:
        return ""
    if step in summary_trim_steps():
        return trim_to_boundary(text, limit)[0]
    return text[:limit]


@dataclass(frozen=True)
class InputBudget:
    """組立時 (LLM 呼出前) に純関数で確定する入力予算統計 (WF-1-01a)。"""

    step: str
    total_items: int
    included_items: int
    omitted_items: int
    original_chars: int
    emitted_chars: int
    truncated_items: int


@dataclass(frozen=True)
class CallOutcome:
    """LLM 呼出後にクライアント層で確定する実行結果 (WF-1-01a / R-1)。"""

    call_id: str
    step: str
    prompt_sha: str
    prompt_ref: str
    hit_output_cap: bool = False
    salvage_used: bool = False


def prompt_budget_log_enabled() -> bool:
    """``PROMPT_BUDGET_LOG`` が有効かを返す (既定 1、テスト・教師生成では 0)。"""
    return env.flag(PROMPT_BUDGET_LOG_ENV, "1").strip().lower() not in _OFF_VALUES


def single_article_priority_body_enabled() -> bool:
    """``SINGLE_ARTICLE_PRIORITY_BODY=1`` 時のみ長文優先段落抽出を有効化 (既定 0、WF-2-11)。"""
    return env.flag(SINGLE_ARTICLE_PRIORITY_BODY_ENV, "0").strip().lower() in _ON_VALUES


def record_prompt_budget(
    budget: InputBudget | None,
    outcome: CallOutcome,
    *,
    repo: Any | None = None,
    enabled: bool | None = None,
) -> None:
    """クライアント層から prompt_budget_log へ 1 行記録する (DB 障害時は Fail-Open)。"""
    is_on = prompt_budget_log_enabled() if enabled is None else enabled
    if not is_on:
        return
    try:
        target = repo
        if target is None:
            from src.storage.run_history import RunHistoryRepository

            target = RunHistoryRepository()
        target.insert_prompt_budget(budget, outcome)
    except Exception as exc:  # noqa: BLE001 — Fail-Open (記録失敗で LLM 呼出を止めない)
        _log.warning(
            "prompt_budget_log_failed",
            step=outcome.step,
            error_type=type(exc).__name__,
            error=str(exc)[:120],
        )


def cut_at_sentence_with_report(text: str, max_chars: int) -> tuple[str, bool]:
    """文末境界で切り、(結果テキスト, 切断発生か) を返す。"""
    if max_chars <= 0:
        return "", bool(text)
    if len(text) <= max_chars:
        return text, False
    return _cut_at_sentence(text, max_chars), True


def cut_at_paragraph(text: str, max_chars: int) -> tuple[str, bool]:
    """段落境界 (\\n\\n) → 行境界 (\\n) → 文末境界の順で切り、(結果, 切断有無) を返す。"""
    if max_chars <= 0:
        return "", bool(text)
    if len(text) <= max_chars:
        return text, False
    head = text[:max_chars]
    min_keep = max_chars // 2
    for sep in ("\n\n", "\n"):
        pos = head.rfind(sep)
        if pos >= min_keep:
            return head[:pos].rstrip(), True
    return _cut_at_sentence(text, max_chars), True


def _merge_spans(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not spans:
        return []
    ordered = sorted(spans)
    merged: list[tuple[int, int]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_s, prev_e = merged[-1]
        if start <= prev_e:
            merged[-1] = (prev_s, max(prev_e, end))
        else:
            merged.append((start, end))
    return merged


def excerpt_head_plus_windows(
    text: str,
    head_chars: int,
    needles: Sequence[str],
    *,
    max_windows: int = 3,
    window_radius: int = 220,
    max_total_chars: int = 3600,
) -> tuple[str, list[str], list[str]]:
    """先頭 head_chars を一切削らず維持し、以降の needle 周辺窓を最大 max_windows 個追加する。

    Returns:
        (抜粋テキスト, 収録された needle 一覧, 本文に存在するが収まらなかった needle 一覧)
    """
    if not text:
        return "", [], []
    head = text[:head_chars]
    tail = text[head_chars:]
    clean_needles = [n for n in needles if n]
    if not tail or not clean_needles or max_windows <= 0 or max_total_chars <= len(head):
        head_l = head.lower()
        tail_l = tail.lower()
        matched = [n for n in clean_needles if n.lower() in head_l]
        dropped = [n for n in clean_needles if n.lower() not in head_l and n.lower() in tail_l]
        return head, matched, dropped

    head_l = head.lower()
    tail_l = tail.lower()
    raw_spans: list[tuple[int, int]] = []
    tail_only_needles: list[str] = []
    for needle in clean_needles:
        nl = needle.lower()
        if nl in head_l:
            continue
        pos = tail_l.find(nl)
        if pos >= 0:
            tail_only_needles.append(needle)
            s = max(0, pos - window_radius)
            e = min(len(tail), pos + len(nl) + window_radius)
            raw_spans.append((s, e))

    spans = _merge_spans(raw_spans)[:max_windows]
    parts = [head]
    used = len(head)
    sep = "\n...\n"
    for s, e in spans:
        chunk = tail[s:e].strip()
        if not chunk:
            continue
        avail = max_total_chars - used - len(sep)
        if avail <= 0:
            break
        if len(chunk) > avail:
            chunk = _cut_at_sentence(chunk, avail)
        parts.append(sep + chunk)
        used += len(sep) + len(chunk)

    excerpt = "".join(parts)
    exc_l = excerpt.lower()
    matched = [n for n in clean_needles if n.lower() in exc_l]
    dropped = [n for n in tail_only_needles if n.lower() not in exc_l]
    return excerpt, matched, dropped


_BOILERPLATE_HEAD_RE = re.compile(
    r"^\s*(?:#{1,4}\s*)?"
    r"(?:related\s+(?:articles|posts|stories|news)|read\s+more|about\s+the\s+author|"
    r"recommended\s+reading|more\s+from|follow\s+us|subscribe\b|copyright\s*©|"
    r"関連記事|おすすめ記事|あわせて読みたい|著者について|編集部おすすめ)",
    re.IGNORECASE,
)
_ANCHOR_TOKEN_RE = re.compile(
    r"CVE-\d{4}-\d{4,7}|[A-Z][A-Za-z0-9_.-]{2,}|[ァ-ヶー]{3,}|[一-龥]{2,}"
)
_CONCRETE_SIGNAL_RE = re.compile(
    r"CVE-\d{4}-\d{4,7}|\d+(?:[.,]\d+)?\s*(?:%|億|万|件|名|人|社|GB|TB|MB|million|thousand)"
)
_STOP_ANCHORS = frozenset({"The", "This", "That", "With", "From", "Into", "Also", "More", "News"})


def _strip_trailing_boilerplate(paragraphs: list[str]) -> list[str]:
    for idx, para in enumerate(paragraphs):
        if idx >= 2 and _BOILERPLATE_HEAD_RE.match(para):
            return paragraphs[:idx]
    return paragraphs


def _anchor_tokens(text: str) -> set[str]:
    return {
        tok.lower()
        for tok in _ANCHOR_TOKEN_RE.findall(text)
        if tok not in _STOP_ANCHORS and len(tok) >= 2
    }


def extract_priority_paragraphs(
    text: str,
    max_chars: int,
    *,
    title: str = "",
    marker: str = "\n[...中略...]\n",
) -> tuple[str, bool, bool]:
    """定型末尾を除去し、見出し＋先頭 2 段落の固有名詞と共起する重要段落を優先抽出する (M-5)。

    Returns:
        (抽出テキスト, 切断発生か, 中略マーカを含むか)
    """
    if max_chars <= 0:
        return "", bool(text), False
    if len(text) <= max_chars:
        return text, False, False

    raw_paras = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    join_sep = "\n\n"
    if len(raw_paras) <= 2:
        line_paras = [p.strip() for p in text.split("\n") if p.strip()]
        if len(line_paras) >= 4:
            raw_paras = line_paras
            join_sep = "\n"
    paras = _strip_trailing_boilerplate(raw_paras)
    if len(paras) <= 2:
        cut, trunc = cut_at_paragraph(join_sep.join(paras) if paras else text, max_chars)
        return cut, trunc, False

    anchor_paras = paras[: min(4, len(paras))] if join_sep == "\n" else paras[:2]
    anchors = _anchor_tokens(title + "\n" + "\n".join(anchor_paras))
    lead_budget = (max_chars * 6) // 10 if join_sep == "\n" else max_chars // 2
    max_lead_paras = len(paras) if join_sep == "\n" else min(2, len(paras))
    selected: dict[int, str] = {}
    used = 0
    for i in range(max_lead_paras):
        p = paras[i]
        sep_len = len(join_sep) if selected else 0
        if i == 0 or (used + sep_len + len(p) <= lead_budget):
            if used + sep_len + len(p) > max_chars:
                p = _cut_at_sentence(p, max(0, max_chars - used - sep_len))
            selected[i] = p
            used += sep_len + len(p)
        else:
            break

    lead_end = len(selected)
    scored: list[tuple[int, int, str]] = []
    for i in range(lead_end, len(paras)):
        p = paras[i]
        toks = _anchor_tokens(p)
        overlap = len(toks & anchors)
        if overlap == 0:
            continue
        concrete = len(_CONCRETE_SIGNAL_RE.findall(p))
        scored.append((overlap * 3 + concrete * 4, i, p))
    scored.sort(key=lambda item: (-item[0], item[1]))

    for _score, idx, p in scored:
        extra = len(p) + max(len(marker), len(join_sep))
        if used + extra > max_chars:
            continue
        selected[idx] = p
        used += extra

    ordered_indices = sorted(selected)
    out_parts: list[str] = []
    used_marker = False
    for pos, idx in enumerate(ordered_indices):
        if pos > 0:
            if idx - ordered_indices[pos - 1] > 1:
                out_parts.append(marker)
                used_marker = True
            else:
                out_parts.append(join_sep)
        out_parts.append(selected[idx])
    result = "".join(out_parts)
    if len(result) > max_chars:
        result = _cut_at_sentence(result, max_chars)
    return result, True, used_marker


__all__ = [
    "CallOutcome",
    "DEFAULT_SUMMARY_TRIM_STEPS",
    "InputBudget",
    "OMITTED_NOTE",
    "PROMPT_BUDGET_LOG_ENV",
    "SINGLE_ARTICLE_PRIORITY_BODY_ENV",
    "SUMMARY_TRIM_BOUNDARY_ENV",
    "cut_at_paragraph",
    "cut_at_sentence",
    "cut_at_sentence_with_report",
    "excerpt_head_plus_windows",
    "extract_priority_paragraphs",
    "prompt_budget_log_enabled",
    "record_prompt_budget",
    "single_article_priority_body_enabled",
    "summary_trim_steps",
    "trim_summary_for_step",
    "trim_to_boundary",
]
