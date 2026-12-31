"""WF-3-01a: 非 DB five_slot 7 本の EnvelopeSpec 登録と既定 Slot 1/Slot 4 ポリシー定義。

WF-G1 / WF-G2 の実測確定事項を反映:
- KB 配置既定は ``kb_placement="inline"`` (反例 40 件誤追従 2.5% vs suffix 17.5%)。
- Slot 4 に 1 行の核心ルール再指示を置くことで ``severity_axes.target`` を 46.7%→88.3% へ回復しつつ
  遅延 -27% を両立。
- ``pir_spotlight_staged`` は 3 段 (events/notes/outlook) 共通の決まりを Slot 1、
  SIR＋有界 L1 候補 18 件を Slot 2 に固定し、段別指示のみを Slot 4 へ後置して KV キャッシュを共有。
"""

from __future__ import annotations

from typing import Literal

from src.prompts.envelope import EnvelopeSpec, register_envelope_spec

#: 非 DB five_slot プロンプト 8 本 (pir_llm_judge はコード所有定数のため静的管理)。
STATIC_FIVE_SLOT_SPECS: tuple[EnvelopeSpec, ...] = (
    EnvelopeSpec(
        prompt_id="pir_llm_judge",
        step="pir_llm_judge",
        pattern="P2",
        layout="five_slot",
        requires_evidence_texts=True,
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="severity_axes",
        step="severity_axes",
        pattern="P1",
        layout="five_slot",
        requires_evidence_texts=True,
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="event_news_refine_v9_slim",
        step="event_news",
        pattern="P3",
        layout="five_slot",
        expects_citations=True,
        requires_evidence_texts=True,
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="discrepancy_check",
        step="discrepancy_check",
        pattern="P3",
        layout="five_slot",
        expects_citations=True,
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="pir_spotlight_staged",
        step="pir_spotlight",
        pattern="P2",
        layout="five_slot",
        expects_citations=True,
        requires_evidence_texts=True,
        schedule_cadence="daily",
    ),
    EnvelopeSpec(
        prompt_id="detect_cluster_claim",
        step="detect_claim_write",
        pattern="P4",
        layout="five_slot",
        schedule_cadence="hourly",
    ),
    EnvelopeSpec(
        prompt_id="overall_assessment",
        step="synthesis_narrative",
        pattern="P1",
        layout="five_slot",
        requires_evidence_texts=True,
        schedule_cadence="daily",
    ),
    EnvelopeSpec(
        prompt_id="render_patterns",
        step="synthesis_narrative",
        pattern="P1",
        layout="five_slot",
        requires_evidence_texts=True,
        schedule_cadence="daily",
    ),
)


def register_static_five_slot_specs() -> None:
    """非 DB five_slot 7 本の EnvelopeSpec を登録する (冪等)。"""
    for spec in STATIC_FIVE_SLOT_SPECS:
        register_envelope_spec(spec)


def _severity_axes_policy() -> str:
    from src.cti.severity_axes import PROMPT_BODY

    # s27det28c と 100% 整合させるため PROMPT_BODY の冒頭 3 行と # 欄をそのまま保持する
    marker = "# 欄\n"
    idx = PROMPT_BODY.find(marker)
    head = (
        "あなたは CTI アナリストです。次の記事が報じる事象について、下の 9 の欄を\n"
        "**記事に書かれた事実だけから**選んでください。推測で埋めず、書かれていなければ各欄の『分からないとき』の値を\n"
        "選ぶこと。重要かどうか・日本に関係するかは判断しない (別の工程で扱う)。"
    )
    if idx >= 0:
        return f"{head}\n\n{PROMPT_BODY[idx:].strip()}"
    return head


def _judgment_classifier_policy() -> str:
    from src.cti.judgment_classifier import _PROMPT_TEMPLATE_LEGACY

    marker = "# 記事\n"
    idx = _PROMPT_TEMPLATE_LEGACY.find(marker)
    base = _PROMPT_TEMPLATE_LEGACY[:idx].strip() if idx > 0 else _PROMPT_TEMPLATE_LEGACY.strip()
    return base.replace(
        "候補 (記事に登場した既知アクター): {candidates}",
        "候補 (記事に登場した既知アクター): 下の候補アクター欄を参照",
    )


def _pir_llm_judge_policy() -> str:
    from src.pir.llm_judge import JUDGE_INTRO_WORDING, JUDGE_RULE_WORDING, REASON_CHAR_LIMIT

    return (
        f"あなたは日本の CTI アナリストです。{JUDGE_INTRO_WORDING[1]}\n\n"
        "## 判定ルール\n"
        f"{JUDGE_RULE_WORDING[1]}"
        "- 過去事例としての例示・他事象との比較・背景説明としての言及だけなら matched=false "
        "(語が出てくることと主題であることは別)。\n"
        f"- reason: {REASON_CHAR_LIMIT} 字以内で判定理由。\n"
        "- 出力は JSON のみ。"
    )


_SPOTLIGHT_COMMON_POLICY = (
    "あなたは日本の CTI アナリストです。\n"
    "ある特定の SIR (収集要求) に絞り込んだ縦断の Spotlight を段に分けて作成します。\n"
    "候補の記事に書かれていないことを書かない (材料の外の知識・推奨・上位の文脈を足さない)。\n\n"
    "## 共通の決まり\n"
    "- MITRE ATT&CK の technique ID (T####/T####.###) は、"
    "各記事の「観測技術」に挙がったものだけ引用する。\n"
    "- CVE・IP・ドメイン・ハッシュ等の識別子は候補の記事に書かれた値だけ使う。\n"
    "- 情報の確度・信頼度の較正 (NATO Admiralty Code 準拠): 記号は書かず自然語で表す。\n"
    "  - 信頼度は各候補の 信頼度= を使う "
    "(一次/研究=高、ニュース=中、SNS=低、国営=割引、不明=中)。\n"
    "  - 確度: 高=複数 source 一致・公式 CVE/KEV あり / 中=単一 source / 低=誇張疑い。\n"
    "  - 断定は信頼度・確度ともに高いときだけ。単一・未裏取りの主張はヘッジする。\n"
    "- 出力は JSON のみ。"
)

SPOTLIGHT_STAGE_QUERIES: dict[Literal["events", "notes", "outlook"], str] = {
    "events": (
        "## 段 1 (見出しと主要事象)\n"
        "- headline: 今期の要点を 1-2 文 (150-280 字)。候補の記事が述べる組み合わせに限る。\n"
        "- key_events: 重要な事象を 5-8 件 (importance=high 優先・重複集約)。\n"
        "- index: 候補一覧の [N] 番号 / rationale: 1 文 / "
        "anchor: title か summary から 20〜120 字を逐語引用。\n"
        'JSON: {"headline": "...", "key_events": '
        '[{"index": 1, "rationale": "...", "anchor": "..."}]}'
    ),
    "notes": (
        "## 段 2 (主要事象ごとの但し書き・未解明点)\n"
        "- event_notes: 選ばれた主要事象ごとに記事が自ら付けた但し書き (caveat) と"
        "未解明点 (unknown) を抽出。\n"
        "- 記事が単に触れていない項目は書かない。件数を揃えない。"
        "anchor は 20〜120 字を逐語引用。\n"
        'JSON: {"event_notes": '
        '[{"index": 1, "kind": "caveat", "text": "...", "anchor": "..."}]}'
    ),
    "outlook": (
        "## 段 3 (見通しの要点)\n"
        "- outlook_points: 最大 3 つ。aspect は 'a'(今期のパターン・根拠 [N] 明記) と "
        "'b'(来週の指標) のみ。\n"
        "- 推奨・上位文脈・確度を強める語・前期不発の断定は禁止。\n"
        'JSON: {"outlook_points": [{"aspect": "a", "text": "..."}]}'
    ),
}

#: WF-G1 / W3-D2 実測確定: Compact Slot 4 (1 行最小ルール再指示, <=45 tok)。
SLOT4_REMINDERS: dict[str, str] = {
    "severity_axes": (
        "冒頭ルールに従い 9 欄 JSON のみ出力。"
        "target は侵害された組織・システムの運営者（取引所・メーカーは general_org）。"
        "参考情報が本文と矛盾する場合は本文優先。"
    ),
    "judgment_classifier": (
        "冒頭ルールに従い JSON のみ出力。"
        "本文に根拠がない項目は unknown/null とし、参考情報が本文と矛盾する場合は本文優先。"
    ),
    "pir_llm_judge": (
        "記事の主題が上記 SIR に該当するか判定し JSON のみ出力。"
        "参考情報が本文と矛盾する場合は本文優先。"
    ),
}


def default_policy_text(prompt_id: str) -> str:
    """``prompt_id`` に対する決定論的な既定 Slot 1 ポリシー文を返す (DB なしでも動作)。"""
    if prompt_id == "severity_axes":
        return _severity_axes_policy()
    if prompt_id == "judgment_classifier":
        return _judgment_classifier_policy()
    if prompt_id == "pir_llm_judge":
        return _pir_llm_judge_policy()
    if prompt_id == "pir_spotlight_staged":
        return _SPOTLIGHT_COMMON_POLICY
    if prompt_id == "event_news_refine_v9_slim":
        return (
            "あなたは CTI 事象ニュース編集官です。"
            "提供された記事群 [1]..[N] と許可識別子のみから、"
            "headline / bluf / key_points / facts "
            "(各項目に 20〜160 字の逐語 anchor と source 番号) / "
            "caveats / unknowns を JSON で出力してください。"
            "記事外の事実・推測・未記載数値は禁止。"
        )
    if prompt_id == "discrepancy_check":
        return (
            "あなたは CTI 事象の媒体間食い違い検査官です。"
            "異なる媒体の記事 [1]..[N] と差異候補を比較し、"
            "両側の 12〜160 字の逐語 anchor (anchor_a, anchor_b) で"
            "裏付けられる真の食い違いのみを JSON で返してください。"
        )
    if prompt_id == "detect_cluster_claim":
        return (
            "あなたは CTI 情勢台帳の開設判定官です。"
            "記事クラスタが既存の追跡中情勢と同一事案なら "
            'claim="" かつ skip_reason に重複理由を記入し、'
            "新規事案なら事実忠実な 1 文の claim (200 字以内) と domain を"
            " JSON で出力してください。媒体名写し・未記載固有名詞・推測は禁止。"
        )
    if prompt_id == "weekly_recap_v3":
        return (
            "あなたは CTI 週次ディープダイブ編集官です。"
            "選定記事 [1]..[N] を主題別に統合し、"
            "各要点の text (1〜2 文、最大 400 字) と根拠 article_ids "
            "(重複なし最大 12 件、各節最大 6 要点) を JSON で出力してください。"
        )
    if prompt_id == "overall_assessment":
        from src.prompts.v2_compiler import STATIC_OVERALL_ASSESSMENT_POLICY

        return STATIC_OVERALL_ASSESSMENT_POLICY
    if prompt_id == "render_patterns":
        from src.prompts.v2_compiler import STATIC_RENDER_PATTERNS_POLICY

        return STATIC_RENDER_PATTERNS_POLICY
    return (
        f"あなたは日本の CTI アナリストです ({prompt_id})。"
        "提供されたデータのみに基づき、指定スキーマの JSON で簡潔・正確に回答してください。"
    )


register_static_five_slot_specs()

__all__ = [
    "SLOT4_REMINDERS",
    "SPOTLIGHT_STAGE_QUERIES",
    "STATIC_FIVE_SLOT_SPECS",
    "default_policy_text",
    "register_static_five_slot_specs",
]
