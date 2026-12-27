"""問いの型 (QuestionFrame) — 文型 + スロット + 仮説骨格。

設計: docs/pir_brief_design.md §6c/§6d/§6e。

**型 = 3 つの部品**: ①文型とスロット ②競合仮説の骨格 ③証拠の適格条件。
③ は段B-1 で `PROPERTY_CATALOG` に `intent` / `victim_country` / `involved_country` が
載ったことで match ツリー (データ) として書けるようになったため、ここには持たない。

**穴埋め方式の利点** (§6d): スロットの語彙が照合器と同じ SSoT から来るので、
**穴を埋めた時点で 3 つが同時に決まる** — 問い文 / 証拠条件 / 仮説文。
よってスロットは必ず `domain` を宣言する (複製辞書を作らない)。

**§6e 公開ツールとしての制約**: 本ツールは MIT 公開で、運用者ごとに任務も決心も違う。
- コードが所有するのは**型だけ**。具体的な問い・主語・決心はデータ
- 文型に特定の国名・分野名を焼き込まない (焼き込むと別用途で使えない)
- 決心 (要件 6) は問いのデータに持つ。frame は「要る」と宣言するだけで
  **決心の一覧を持たない**

⚠ 現行の `STANDING_SEEDS` (standing.py) はコード所有の問い 4 件で、この原則に反している。
型が出揃った段階でデータへ移す。それまで問い文は両方に在るため、
``tests/unit/test_question_frame.py`` が二重管理のずれを検知する。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from src.synthesis.grounded.hypotheses import (
    ALIGNMENT_HYPOTHESES,
    ESCALATION_HYPOTHESES,
    POSTURE_HYPOTHESES,
    PROPAGATION_HYPOTHESES,
    THRESHOLD_HYPOTHESES,
    TREND_HYPOTHESES,
    Hypothesis,
)

#: 分野スロットの「全重要インフラ」を表す値。R1-R3 の ``is_ci_sector`` (NISC 全分野) と
#: 同義で、証拠条件では ``victim_sector in <NISC 集合>`` に展開される。
#: 単独分野を選べば ``victim_sector eq <その分野>`` になる。
SCOPE_ALL_CI = "critical_infrastructure"

#: 「業種を問わない組織全般」を表す値 (2026-10-22)。重要インフラ以外の企業・団体も含む。
#: 証拠条件では分野の絞りが無い (対象国の被害そのもの)。
SCOPE_ALL_ORGS = "all_organizations"

#: 語彙に載らない特殊スコープの表示名 (NISC 分野そのものは nisc_sectors が SSoT)。
_SCOPE_LABELS: dict[str, str] = {SCOPE_ALL_CI: "重要インフラ", SCOPE_ALL_ORGS: "組織"}


@dataclass(frozen=True)
class SlotSpec:
    """文型の穴 1 つ。``domain`` は語彙 SSoT の名前 (PROPERTY_CATALOG と同じ名前空間)。"""

    slot_id: str
    label: str
    domain: str


@dataclass(frozen=True)
class QuestionFrame:
    """問いの型。**汎用フレームのみ** — 用途固有の値はデータ側 (§6e)。"""

    frame_id: str
    label: str
    template: str
    slots: tuple[SlotSpec, ...]
    hypotheses: tuple[Hypothesis, ...]
    #: 要件 6 — どの決心を支えるかが言えない問いは常設にしない。
    #: 決心の中身はデータ (運用者ごとに違うため、ここには一覧を置かない)。
    requires_decision: bool = True


def _country_label(value: str) -> str | None:
    """ISO 国コード → 表示名 (SSoT = config/cti/countries.yaml、vocab registry 経由)。"""
    try:
        from src.vocab.registry import get_vocabulary

        vocab = get_vocabulary("country")
    except Exception:  # noqa: BLE001 — 語彙が引けなくても問い文は出す
        return None
    if vocab is None:
        return None
    upper = value.upper()
    return next((i.label for i in vocab.items if i.value.upper() == upper), None)


def _intent_label(value: str) -> str | None:
    """intent → 表示名 (SSoT = src/cti/diamond_model.INTENT_LABELS_JA)。"""
    from src.cti.diamond_model import INTENT_LABELS_JA

    return INTENT_LABELS_JA.get(value)


def _sector_label(value: str) -> str | None:
    """分野 → 表示名。全 CI の特殊値以外は NISC 分野の名前をそのまま使う。"""
    if value in _SCOPE_LABELS:
        return _SCOPE_LABELS[value]
    from src.cti.nisc_sectors import NISC_SECTORS

    return NISC_SECTORS.get(value)


#: 型 X のスロット語彙 (段階)。語彙 SSoT を持たない新概念なので、ここが定義。
ESCALATION_STAGES: dict[str, str] = {
    "military": "直接的な武力行使",
    "proxy": "代理勢力による実力行使",
    "cyber_destructive": "破壊的サイバー作戦",
    "economic": "経済的威圧",
    "information": "情報・世論工作",
}
#: 型 S のスロット語彙 (国家間の支援・連携の種別)。
#: ⚠ **アクターの意図軸 (src/cti/diamond_model.INTENT_LABELS_JA) に足さない** — あちらは
#: 脅威アクターの意図の分類で、国家間の支援・経済政策は入らない (2026-09-19 利用者指摘)。
#: 問いの型が使う語彙としてここが SSoT。
STATE_SUPPORTS: dict[str, str] = {
    "military_support": "軍事支援",
    "technology_transfer": "技術移転",
    "financial_support": "資金支援",
    "diplomatic_cover": "外交的庇護",
    "personnel": "要員の派遣",
}
#: 型 P のスロット語彙 (波及する政策・事象の種別)。
PROPAGATION_KINDS: dict[str, str] = {
    "export_control": "輸出管理・規制",
    "sanction": "制裁",
    "procurement_ban": "調達排除",
    "infrastructure_influence": "インフラ支配の拡大",
    "supply_chain_compromise": "供給網侵害",
}


def _escalation_label(value: str) -> str | None:
    return ESCALATION_STAGES.get(value)


def _propagation_label(value: str) -> str | None:
    return PROPAGATION_KINDS.get(value)


def _support_label(value: str) -> str | None:
    return STATE_SUPPORTS.get(value)


#: domain → 表示名の解決器。既存 SSoT を引くもの (countries/intents/nisc_sectors) と、
#: 新概念でここが SSoT になるもの (escalation_stages/propagation_kinds) が混在する。
_LABEL_RESOLVERS = {
    "countries": _country_label,
    "intents": _intent_label,
    "nisc_sectors": _sector_label,
    "escalation_stages": _escalation_label,
    "propagation_kinds": _propagation_label,
    "state_supports": _support_label,
}


def _slot_label(slot: SlotSpec, value: str) -> str:
    """スロット値 → 表示名。語彙に無ければ生値 (編集途中で画面を壊さない)。"""
    resolver = _LABEL_RESOLVERS.get(slot.domain)
    return (resolver(value) if resolver else None) or value


def render_question(frame: QuestionFrame, values: Mapping[str, str]) -> str:
    """文型にスロット値を差し込んで問い文を作る。

    Raises:
        KeyError: 埋まっていないスロットがあるとき。**穴の空いた問いを黙って作らない**
            — 問いは不変で動くのは答えだけ、という不変条件を入口で守る (§6d)。
    """
    rendered = {s.slot_id: _slot_label(s, values[s.slot_id]) for s in frame.slots}
    return frame.template.format(**rendered)


# ---- 型 A: 存在・進行 (現行の posture 4 問がこの型のインスタンス) ----
FRAME_PRESENCE = QuestionFrame(
    frame_id="presence",
    label="存在・進行",
    template="{subject}の国家アクターは{target_country}の{target_scope}に対する{action}を進めているか",
    slots=(
        SlotSpec("subject", "主体 (国)", "countries"),
        SlotSpec("target_country", "対象国", "countries"),
        SlotSpec("target_scope", "対象分野", "nisc_sectors"),
        SlotSpec("action", "行為", "intents"),
    ),
    hypotheses=POSTURE_HYPOTHESES,
)


# ---- 型 E: 趨勢 (2026-09-16) ----
# 決心「防御の優先順位を変えるか」を支える。判定材料は
# ``src.assessment.composition`` の安定コホート上の構成比 (件数では判定できない)。
FRAME_TREND = QuestionFrame(
    frame_id="trend",
    label="趨勢",
    template="{target_country}の{target_scope}に対する{threat}は悪化しているか",
    slots=(
        SlotSpec("target_country", "対象国", "countries"),
        SlotSpec("target_scope", "対象分野", "nisc_sectors"),
        SlotSpec("threat", "脅威の種別", "intents"),
    ),
    hypotheses=TREND_HYPOTHESES,
)

# ---- 型 H: 閾値・段階 (2026-09-16) ----
# 決心「警報を出すか・監視態勢を上げるか」を支える。E と対 — E は傾き、H は線を越えたか。
# 帰無仮説は「平時の変動内」で、越えたと言うには証拠が要る (fail-closed)。
FRAME_THRESHOLD = QuestionFrame(
    frame_id="threshold",
    label="閾値・段階",
    template="{subject}による{target_country}の{target_scope}への活動は平時の水準を越えたか",
    slots=(
        SlotSpec("subject", "主体 (国)", "countries"),
        SlotSpec("target_country", "対象国", "countries"),
        SlotSpec("target_scope", "対象分野", "nisc_sectors"),
    ),
    hypotheses=THRESHOLD_HYPOTHESES,
)


# ---- 型 X: エスカレーション軌道 (2026-09-19) ----
# 決心「次の段階に備えるか」。H (閾値) が線を越えたかを問うのに対し、X は**応酬が次の段階へ
# 進むか**を問う。積み重ね型の情勢 (米イラン相互攻撃・ロシアの NATO 域内作戦) の受け皿。
# 集約は供給しない — 段階の進行は件数でも構成比でも測れず、質的な新手段の出現で判断する。
FRAME_ESCALATION = QuestionFrame(
    frame_id="escalation",
    label="エスカレーション軌道",
    template="{subject}と{counterpart}の対立は{stage}の段階へ進むか",
    slots=(
        SlotSpec("subject", "主体 (国)", "countries"),
        SlotSpec("counterpart", "相手 (国)", "countries"),
        SlotSpec("stage", "次の段階", "escalation_stages"),
    ),
    hypotheses=ESCALATION_HYPOTHESES,
)

# ---- 型 P: 波及 (2026-09-19) ----
# 決心「自国の産業・供給網に手当てするか」。他国で始まった政策・規制・侵害が日本へ及ぶかを問う。
# **証拠条件の直接腕に対象国の事業者・制度への言及を置くこと** — これが無いと event 経路と同じ
# 「無関係な記事の吸い寄せ」が起きる (s-5c19fbd3fedb は日本言及 0/66 だった)。
FRAME_PROPAGATION = QuestionFrame(
    frame_id="propagation",
    label="波及",
    template="{origin}の{policy}は{target_country}の{target_scope}へ波及するか",
    slots=(
        SlotSpec("origin", "発信元 (国)", "countries"),
        SlotSpec("policy", "政策・事象の種別", "propagation_kinds"),
        SlotSpec("target_country", "対象国", "countries"),
        SlotSpec("target_scope", "対象分野", "nisc_sectors"),
    ),
    hypotheses=PROPAGATION_HYPOTHESES,
)


# ---- 型 S: 支援・連携 (2026-09-19) ----
# 決心「相手国の能力評価を更新するか」。X が対立の段階を問うのに対し、S は連携の有無を問う。
# 主張が先行する領域なので既定の見立ては「未検証」(fail-closed)。
FRAME_ALIGNMENT = QuestionFrame(
    frame_id="alignment",
    label="支援・連携",
    template="{subject}は{counterpart}への{support}を行っているか",
    slots=(
        SlotSpec("subject", "主体 (国)", "countries"),
        SlotSpec("counterpart", "相手 (国)", "countries"),
        SlotSpec("support", "支援の種別", "state_supports"),
    ),
    hypotheses=ALIGNMENT_HYPOTHESES,
)


FRAMES: tuple[QuestionFrame, ...] = (
    FRAME_PRESENCE,
    FRAME_TREND,
    FRAME_THRESHOLD,
    FRAME_ESCALATION,
    FRAME_PROPAGATION,
    FRAME_ALIGNMENT,
)
FRAME_BY_ID: dict[str, QuestionFrame] = {f.frame_id: f for f in FRAMES}


def aggregate_population(frame_id: str, slots: Mapping[str, str]) -> dict[str, Any]:
    """集約シグナルを測る**参照母集団** (段B-3f)。空 = 集約を供給しない。

    ⚠ **問いの証拠条件をそのまま使ってはいけない**。趨勢の証拠条件は脅威 (intent) を
    固定しているので、その母集団で intent の構成比を測ると 100% 固定値のまま
    **動きようがない** (2026-09-16 の実出力が「1.0pt 以上の動きは無い」になった)。

    - trend: 脅威を外した範囲 (対象国 × 対象分野)。その中で脅威の**割合**が動いたかを見る
    - threshold: 主体の全活動。その**性格**が変わったかを見る
    - presence: 空 — 2 本腕の証拠規則で既に蓄積を扱っており、足すと二重に数える

    ⚠ ``target_scope`` は NISC 分類、``victim_sector`` は canonical 分類で**語彙が違う**。
    全 CI なら ``CI_VICTIM_SECTORS`` (``critical_infra`` を含む 8 分野) へ展開できるが、
    単一分野は静かにずれる。直すまでは空を返す (誤った母集団で測るより、測らない方が良い)。
    """
    if frame_id == "threshold":
        subject = str(slots.get("subject") or "")
        return {"property": "actor_nation", "op": "in", "value": [subject]} if subject else {}
    if frame_id != "trend":
        return {}
    country = str(slots.get("target_country") or "")
    scope = str(slots.get("target_scope") or "")
    if scope == SCOPE_ALL_ORGS and country:
        return {"property": "victim_country", "op": "eq", "value": country}
    if scope != SCOPE_ALL_CI or not country:
        return {}
    from src.cti.vocab_sets import CI_VICTIM_SECTORS

    return {
        "any": [
            {"property": "victim_country", "op": "eq", "value": country},
            {"property": "victim_sector", "op": "in", "value": sorted(CI_VICTIM_SECTORS)},
        ]
    }
