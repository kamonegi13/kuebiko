"""P1-09 (W3-D1/W3-D2): Slot 1 専用 v2 ポリシーを生成する単一コンパイラ。

設計: docs/design/workflow_prompt_optimization/07_wave3_sft_detailed_design.md §1.2
- Phase 1 では shadow/compile 基盤として配備し、現行本番プロンプト経路へは無断接続しない。
- すべての five_slot ポリシーに対して ``sanitize_compiled_policy()`` を Fail-Closed で適用し、
  未展開 Jinja (``{{``/``}}``/``{%``/``{#``) および単独可変プレースホルダ (``{candidates}`` 等)
  の 0 件漏れを保証する (JSON 例 ``{"key": "val"}`` や列挙 ``{high, medium, low}`` は許容)。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml

from src.prompts.rubric_model import SummarizerRubric
from src.prompts.v2_policy import compute_policy_sha

RewriteId = Literal[
    "judgment_candidates_ref",
    "summarizer_drop_editorial_stance",
    "summarizer_compact_importance",
    "ground_ach_slot_refs",
    "ground_incremental_slot_refs",
]

# C-1: JSON 例示 ({"key": ...}) や列挙 ({high, medium, low}) は許容し、単独 {identifier} を拒否
_UNRENDERED_VAR_RE = re.compile(r"(?<![\"'\\])\{[a-zA-Z_][a-zA-Z0-9_]*\}(?![\"':])")
_FORBIDDEN_JINJA_TOKENS: tuple[str, ...] = ("{{", "}}", "{%", "{#")
_MIN_POLICY_CHARS = 20

#: DB v1 seed YAML 写像 (DB 未接続テスト・オフライン評価での決定論フォールバック)
SEED_RUBRIC_PATHS: dict[str, Path] = {
    "summarizer": Path("config/prompts/summarizer_rubric.yaml"),
    "triage": Path("config/prompts/triage_rubric.yaml"),
    "judgment_classifier": Path("config/prompts/judgment_rubric.yaml"),
    "pir_daily_focus": Path("config/prompts/pir_daily_focus_rubric.yaml"),
    "ground_ach": Path("config/prompts/ground_ach_rubric.yaml"),
    "ground_incremental": Path("config/prompts/ground_incremental_rubric.yaml"),
    "adversarial": Path("config/prompts/adversarial_rubric.yaml"),
    "weekly_recap_v3": Path("config/prompts/weekly_recap_rubric.yaml"),
}

_SUMMARIZER_COMPACT_IMPORTANCE = (
    "high / medium / low の 3 段階。確認済みの国内被害・重大脆弱性の実悪用・広域影響・"
    "国家系 APT の具体的侵害は high、それ以外の注目事象・未確認主張は medium、"
    "一般解説・広報・軽微事案は low。"
)

#: 静的 overall_assessment Slot 1 ポリシー (prompts/synthesis/overall_assessment.j2 から Jinja 除去)
STATIC_OVERALL_ASSESSMENT_POLICY = (
    "あなたは日本の CTI シニアアナリストです。\n"
    "状況総括の確定文（件数・比較・順位・確度は別処理が出力済み）の後ろに添える「定性メモ」だけを書きます。\n\n"
    '出力は JSON のみ: {"pattern_note": str, "entity_note": str, "japan_note": str}\n'
    "- pattern_note (1〜2 文): 今期ならではの具体的な動きを書く。\n"
    "  - 1 文目: 主な分類と深刻度 S3 の事案に見られる具体的な手口・攻撃面・標的分野"
    "（目的語を省かず材料にある語を使って書く。毎日言える抽象語だけで終わらせない）。\n"
    "  - 2 文目: とくに重かった代表事案 1〜2 件の具体的な内容（分野・製品・経路・影響）。"
    "言い切りの強さは下の「期間・確度条件」欄の確度に合わせる。\n"
    "- entity_note (0〜1 文): 下に「新規・再出現の主体・手口」欄がある場合のみ、名前を並べ直さず"
    '脅威・攻撃手段の意味づけを一言補足する（欄が無い場合や補足不要時は必ず ""）。\n'
    "- japan_note (0〜1 文): 下に「日本の事案」欄がある場合のみ、"
    "日本の組織が具体的に確認・警戒すべき点を書く"
    '（「日本」の語を必ず入れ、pattern_note と重複させない。欄が無い場合は必ず ""）。\n\n'
    "禁止:\n"
    "- 材料に無い事実・組織名・製品名・因果を足さない。\n"
    "- 件数・順位・前期間比較・増減語（増加/減少/拡大/悪化/傾向等）は書かない。\n"
    "- 確度語（高確度/中確度/低確度等）や断定の言い過ぎ（「確実に」「明らかに」）は書かない。\n"
    "- 事案の名前を出すのは 1 欄に 2 件まで。"
)

#: 静的 render_patterns Slot 1 ポリシー (prompts/synthesis/render_patterns.j2 から Jinja 除去)
STATIC_RENDER_PATTERNS_POLICY = (
    "あなたは日本の CTI シニアアナリストです。\n"
    "下の「対象期間」欄に示す期間の状況総括を書きます。下の「パターン」は、この期間に動いた台帳の判定を、"
    "コードが共通点（地域・種別）でまとめたものです。事案の題は事象ニュースの見出しです。\n\n"
    "書くもの:\n"
    "- 各パターン (P1, P2, …) について、事案を並べ直すのではなく、**共通する構図**と、"
    "**事案どうしの違い**（規模・確度）を 1〜2 文（300 字以内）。\n"
    "- 下に「注目の単独事案」(S1, …) 欄がある場合、各事案が何かを 1〜2 文。\n"
    "- 見出し (headline) は 1〜2 文。最初のパターン（最も重いもの）を軸に"
    "全体で何が起きているかを書く。"
    "下の「見出しで必ず触れる事案」の組織名や事案の名前を見出しに入れる（1 件だけ）。"
    "個々の事案 1 件だけを見出しにしない。\n"
    "- 注視点 (watch) は 1 文。\n\n"
    "厳守:\n"
    "- 入力に無い事実・数値・組織名・因果を足さない。確度は入力の確度語を使う。\n"
    "- パターン見出しの種別語を、個別の事案文に書かれていない事案まで一律に広げない。\n"
    "- 経路語（「委託先」「提供者」「サードパーティ」）や"
    "頻度・規模の評価語（「相次ぐ」「急増」「大規模」等）は、"
    "その事案の文に同じ語がある場合だけ書く。\n"
    "- 「共通の手口」は印が付いているときだけ書き、印の件数 (M/N 件) が N 件未満なら"
    "「一部の事案 (M 件) で」と書き全体へ断定しない。"
    "侵入経路が調査中・非公表の事案に当てはめない。\n"
    "- pattern_id は渡された id（P1, …および存在時は S1, …）だけ。\n"
    '出力は JSON: {"headline": str, "patterns": [{"pattern_id": str, "text": str}], "watch": str}'
)

#: R-3 カップリング契約: Slot 1 が参照する Slot 2/3 見出し
REQUIRED_BLOCK_LABELS_BY_PROMPT: dict[str, tuple[str, ...]] = {
    "judgment_classifier": ("候補アクター",),
    "overall_assessment": ("期間・確度条件", "新規・再出現の主体・手口", "日本の事案"),
    "render_patterns": ("対象期間", "注目の単独事案"),
    "ground_ach": ("対象判定", "帰属根拠の選択肢"),
    "ground_incremental": ("継続追跡中の情勢", "問い", "帰属根拠の選択肢"),
}


@dataclass(frozen=True)
class CompiledPolicy:
    """コンパイル・検証済みの Slot 1 ポリシー不変オブジェクト。"""

    prompt_id: str
    policy_text: str
    policy_sha: str
    source_kind: Literal["db_v1_rubric", "static_code"]
    source_key: str
    required_block_labels: tuple[str, ...] = ()


def sanitize_compiled_policy(prompt_id: str, text: str) -> str:
    """テンプレート残骸検査 (Fail-Closed / C-1)。

    1. ``{{`` / ``}}`` / ``{%`` / ``{#`` の残存を禁止
    2. 単独 ``{identifier}`` プレースホルダの残存を禁止 (JSON 例・列挙は許容)
    3. 空文字または 20 文字未満を禁止
    """
    cleaned = text.strip()
    if len(cleaned) < _MIN_POLICY_CHARS:
        raise ValueError(
            f"compiled policy too short for prompt_id={prompt_id!r}: {len(cleaned)} chars"
        )
    for tok in _FORBIDDEN_JINJA_TOKENS:
        if tok in cleaned:
            raise ValueError(
                f"unrendered Jinja token {tok!r} leaked into compiled policy for {prompt_id!r}"
            )
    m = _UNRENDERED_VAR_RE.search(cleaned)
    if m is not None:
        raise ValueError(
            f"unrendered variable {m.group(0)!r} leaked into compiled policy for {prompt_id!r}"
        )
    return cleaned


def _apply_rewrite(text: str, rewrite_id: RewriteId) -> str:
    if rewrite_id == "judgment_candidates_ref":
        text = text.replace(
            "候補 (記事に登場した既知アクター): {candidates}",
            "候補 (記事に登場した既知アクター): 下の「候補アクター」欄を参照",
        )
        return text.replace("{candidates}", "下の「候補アクター」欄を参照")
    if rewrite_id == "ground_ach_slot_refs":
        return text.replace("{{ claim }}", "下の「対象判定」欄の主張").replace(
            "{{ attribution_options }}", "下の「帰属根拠の選択肢」欄から 1 つ"
        )
    if rewrite_id == "ground_incremental_slot_refs":
        return (
            text.replace("{{ situation_title }}", "下の「継続追跡中の情勢」欄の事案")
            .replace("{{ question }}", "下の「問い」欄の内容")
            .replace("{{ attribution_options }}", "下の「帰属根拠の選択肢」欄から 1 つ")
        )
    # summarizer_* rewrites operate at section level before joining
    return text


def _coerce_rubric(rubric: SummarizerRubric | Mapping[str, Any]) -> SummarizerRubric:
    if isinstance(rubric, SummarizerRubric):
        return rubric
    return SummarizerRubric.model_validate(dict(rubric))


def compile_v1_rubric_to_v2_policy(
    prompt_id: str,
    rubric: SummarizerRubric | Mapping[str, Any],
    *,
    policy_format: Literal["field_rubric", "flat"] = "flat",
    drop_section_ids: frozenset[str] = frozenset(),
    rewrites: tuple[RewriteId, ...] = (),
    include_persona: bool = False,
    source_key: str = "",
) -> CompiledPolicy:
    """v1 DB/seed Rubric を five_slot Slot 1 専用 CompiledPolicy へコンパイルする。"""
    model = _coerce_rubric(rubric)
    effective_drop = set(drop_section_ids)
    if "summarizer_drop_editorial_stance" in rewrites:
        effective_drop.add("editorial_stance")
    compact_importance = "summarizer_compact_importance" in rewrites

    parts: list[str] = []
    if include_persona:
        parts.append("あなたは日本の CTI アナリストです。")

    if policy_format == "field_rubric":
        if model.intro.strip():
            parts.append(model.intro.strip())
        sec_lines: list[str] = []
        for sec in model.sections:
            if sec.field_id in effective_drop or sec.kind == "suppressed":
                continue
            body = (
                _SUMMARIZER_COMPACT_IMPORTANCE
                if (compact_importance and sec.field_id == "importance")
                else sec.body.strip()
            )
            if not body:
                continue
            sec_lines.append(f"- `{sec.field_id}`: {body}")
        if sec_lines:
            parts.append("# フィールド別の判定基準\n" + "\n".join(sec_lines))
        for ex in model.examples:
            ex_txt = ex.json_text.strip()
            if not ex_txt:
                continue
            heading = f"# 出力例 ({ex.label})" if ex.label.strip() else "# 出力例"
            parts.append(f"{heading}\n{ex_txt}")
    else:
        if model.intro.strip():
            parts.append(model.intro.strip())
        for sec in model.sections:
            if sec.field_id in effective_drop or sec.kind == "suppressed":
                continue
            if sec.body.strip():
                parts.append(sec.body.strip())
        for ex in model.examples:
            if ex.json_text.strip():
                heading = f"# 出力例 ({ex.label})" if ex.label.strip() else "# 出力例"
                parts.append(f"{heading}\n{ex.json_text.strip()}")

    raw_text = "\n\n".join(parts)
    for rw in rewrites:
        raw_text = _apply_rewrite(raw_text, rw)

    clean = sanitize_compiled_policy(prompt_id, raw_text)
    return CompiledPolicy(
        prompt_id=prompt_id,
        policy_text=clean,
        policy_sha=compute_policy_sha(clean),
        source_kind="db_v1_rubric",
        source_key=source_key or f"{prompt_id}:v1",
        required_block_labels=REQUIRED_BLOCK_LABELS_BY_PROMPT.get(prompt_id, ()),
    )


def _load_v1_rubric(
    prompt_id: str,
    config_key: str,
    db_v1_rubrics: Mapping[str, SummarizerRubric | Mapping[str, Any]] | None,
) -> tuple[SummarizerRubric | Mapping[str, Any], str]:
    if db_v1_rubrics is not None:
        if prompt_id in db_v1_rubrics:
            return db_v1_rubrics[prompt_id], f"db:{config_key}"
        if config_key in db_v1_rubrics:
            return db_v1_rubrics[config_key], f"db:{config_key}"
    seed_path = SEED_RUBRIC_PATHS.get(prompt_id)
    if seed_path is not None and seed_path.exists():
        raw = yaml.safe_load(seed_path.read_text(encoding="utf-8"))
        if isinstance(raw, Mapping):
            return raw, f"seed:{seed_path}"
    raise FileNotFoundError(
        f"no v1 rubric found for prompt_id={prompt_id!r} (config_key={config_key!r})"
    )


def compile_static_policy(prompt_id: str) -> CompiledPolicy:
    """コード所有の静的 five_slot ポリシーを検証済み CompiledPolicy として返す。"""
    from src.prompts.policies_v2 import default_policy_text

    if prompt_id == "overall_assessment":
        raw = STATIC_OVERALL_ASSESSMENT_POLICY
        source_key = "static:overall_assessment"
    elif prompt_id == "render_patterns":
        raw = STATIC_RENDER_PATTERNS_POLICY
        source_key = "static:render_patterns"
    else:
        raw = default_policy_text(prompt_id)
        source_key = f"static:{prompt_id}"

    clean = sanitize_compiled_policy(prompt_id, raw)
    return CompiledPolicy(
        prompt_id=prompt_id,
        policy_text=clean,
        policy_sha=compute_policy_sha(clean),
        source_kind="static_code",
        source_key=source_key,
        required_block_labels=REQUIRED_BLOCK_LABELS_BY_PROMPT.get(prompt_id, ()),
    )


_DB_FIVE_SLOT_REWRITES: dict[str, tuple[RewriteId, ...]] = {
    "judgment_classifier": ("judgment_candidates_ref",),
    "ground_ach": ("ground_ach_slot_refs",),
    "ground_incremental": ("ground_incremental_slot_refs",),
}


def compile_all_v2_policies(
    *,
    db_v1_rubrics: Mapping[str, SummarizerRubric | Mapping[str, Any]] | None = None,
    summarizer_variant: Literal["b1_v8r8", "b2_compact"] = "b1_v8r8",
) -> dict[str, CompiledPolicy]:
    """全 22 本の five_slot prompt_id を一括コンパイルし 0 漏れ検証する。"""
    from src.prompts.builder import register_all_envelope_specs

    specs = register_all_envelope_specs()
    compiled: dict[str, CompiledPolicy] = {}
    for pid, spec in sorted(specs.items()):
        if spec.layout != "five_slot":
            continue
        if spec.policy_config_key:
            rubric, src_key = _load_v1_rubric(pid, spec.policy_config_key, db_v1_rubrics)
            rewrites = _DB_FIVE_SLOT_REWRITES.get(pid, ())
            if pid == "summarizer":
                rewrites = (
                    ("summarizer_drop_editorial_stance", "summarizer_compact_importance")
                    if summarizer_variant == "b2_compact"
                    else ("summarizer_drop_editorial_stance",)
                )
            fmt: Literal["field_rubric", "flat"] = (
                "field_rubric" if spec.policy_format == "field_rubric" else "flat"
            )
            compiled[pid] = compile_v1_rubric_to_v2_policy(
                pid,
                rubric,
                policy_format=fmt,
                rewrites=rewrites,
                source_key=src_key,
            )
        else:
            compiled[pid] = compile_static_policy(pid)
    return compiled


__all__ = [
    "REQUIRED_BLOCK_LABELS_BY_PROMPT",
    "SEED_RUBRIC_PATHS",
    "STATIC_OVERALL_ASSESSMENT_POLICY",
    "STATIC_RENDER_PATTERNS_POLICY",
    "CompiledPolicy",
    "RewriteId",
    "compile_all_v2_policies",
    "compile_static_policy",
    "compile_v1_rubric_to_v2_policy",
    "sanitize_compiled_policy",
]
