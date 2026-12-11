# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""主題の組織自身の被害の問い (``SUBJECT_HARM_GATE``、2026-12-11、つなぎの関門)。

日本の緊急の alert (``ALERT_JP_URGENT``) の足は軸と本文の件数で決まり、「誰の被害か」を見ない。
委託先・提供元の侵害を報じた記事で、主題の組織 (利用者側) 自身には被害が無いのに alert に入る型が
あった (docs/design/per_org_record.md §1)。本対処 (被害組織ごとの記録、§6.2) までのつなぎとして、
jp_urgent の足が立った記事にだけ「主題の組織自身の被害が記事で確認されているか」を logprob で 1 回問う。

- 選択肢: はい / いいえ / 分からない。較正する選択肢は「いいえ」(``probe_thresholds.json`` の
  ``subject_harm_judge`` の項。無ければ argmax を未較正の印で記録 = 他の関門と同じ)
- 入力: 見出し + 要約 + 本文の先頭 (段落で区切って ``BODY_HEAD_CHARS`` 字まで)。主題の組織の名前は
  渡さない (``victim_orgs`` の先頭が誤っている可能性があるため、モデルに読ませる)
- LLM が使えないときは fail_open (alert のまま)

配信の経路への差し込みは ``src/pipeline/subject_harm_routing.py``。旗 ``SUBJECT_HARM_GATE``
(``0`` / ``shadow`` / ``1``、コードの既定 0)。**``1`` の適用はこの関門だけ実装** (他の関門の
``gate_mode`` の挙動は不変)。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.semantic_gates.runner import decide
from src.semantic_gates.spec import GateDecision, GateSpec
from src.tools.decision_probe import probe_choice
from src.tools.model_tiers import Step

if TYPE_CHECKING:
    from src.config_loader import AppConfig
    from src.semantic_gates.runner import Probe
    from src.semantic_gates.store import DecisionStore

SUBJECT_HARM_STEP = Step.SUBJECT_HARM_JUDGE
MODE_ENV = "SUBJECT_HARM_GATE"
SHADOW_EVENT = "subject_harm_gate_shadow"
YES = "はい"
NO = "いいえ"
UNKNOWN = "分からない"
#: 本文の先頭の上限 (段落の途中で切らない。最初の段落だけで超えるときはその段落を切る)
BODY_HEAD_CHARS = 4000

_TEMPLATE = (
    "次の記事について答えてください。この記事の主題の組織自身 (委託先・提供元・取引先など別の組織ではなく) に、"
    "不正アクセス・情報の漏えい・業務の停止などの被害が起きたことが、記事で確認されていますか。\n"
    f"{YES}: 主題の組織自身の被害が確認されている\n"
    f"{NO}: 主題の組織自身には被害がない・確認されていないと書かれている、または被害は別の組織のもの\n"
    f"{UNKNOWN}: 記事からは決められない\n\n"
    "見出し: {title}\n要約: {summary}\n本文の先頭:\n{body_head}"
)

SUBJECT_HARM = GateSpec(
    name="subject_harm",
    step=SUBJECT_HARM_STEP,
    template=_TEMPLATE,
    input_fields=("title", "summary", "body_head"),
    choices=(YES, NO, UNKNOWN),
    positive=NO,
    mode_env=MODE_ENV,
    on_unavailable="fail_open",
    unavailable_reason=(
        "つなぎは誤報を減らすためのもの。問いが使えないことを理由に alert を落とさない"
        " (alert のまま配信する)"
    ),
)


def body_head(body: str, limit: int = BODY_HEAD_CHARS) -> str:
    """本文の先頭を段落 (行) の境界で ``limit`` 字まで。空行は詰める。

    最初の段落だけで ``limit`` を超えるときは、その段落を ``limit`` 字で切る (空を返さない)。
    """
    paragraphs = [p.strip() for p in (body or "").splitlines() if p.strip()]
    kept: list[str] = []
    used = 0
    for p in paragraphs:
        extra = len(p) + (1 if kept else 0)
        if used + extra > limit:
            break
        kept.append(p)
        used += extra
    if not kept and paragraphs:
        return paragraphs[0][:limit]
    return "\n".join(kept)


def subject_harm_inputs(title: str, summary: str, body: str) -> dict[str, str]:
    """問いの入力 (見出し・要約・本文の先頭)。"""
    return {"title": title or "", "summary": summary or "", "body_head": body_head(body)}


def p_no(decision: GateDecision) -> float:
    """P(いいえ)。"""
    return float(decision.probs.get(NO, 0.0))


def is_denied(decision: GateDecision) -> bool:
    """否 (主題の組織自身の被害は確認されていない) か。"""
    return decision.label == NO


async def judge_subject_harm(
    article_id: str,
    title: str,
    summary: str,
    body: str,
    *,
    config: AppConfig,
    store: DecisionStore,
    model: str | None = None,
    probe: Probe | None = None,
) -> GateDecision | None:
    """記録があれば使い回し、無ければ 1 回問う。LLM が使えなければ ``None``。"""
    return await decide(
        SUBJECT_HARM,
        article_id,
        subject_harm_inputs(title, summary, body),
        config=config,
        store=store,
        model=model,
        probe=probe or probe_choice,
    )


__all__ = [
    "BODY_HEAD_CHARS",
    "MODE_ENV",
    "NO",
    "SHADOW_EVENT",
    "SUBJECT_HARM",
    "SUBJECT_HARM_STEP",
    "UNKNOWN",
    "YES",
    "body_head",
    "is_denied",
    "judge_subject_harm",
    "p_no",
    "subject_harm_inputs",
]
