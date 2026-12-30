"""記事の種別 (event_kind) — LLM による数値化を群化の特徴量に渡す。

⭐ 2026-09-03 の利用者提案「記事を LLM で数値化し特徴に」の採用分。利用者が
裁定してきた境界 —「修正した vs 悪用した」「一括勧告 vs 個別事象」「統計 vs
出来事」— はすべて記事の**種別**の話であり、種別の組を特徴にすればその裁定が
特徴空間に入る。

較正 (2026-09-03・365 組 CV・seed 3 種): v3 91.2±0.7% → +種別対 92.1±0.1%、
ハブ様ペア 87.9% → 89.7%。ハブ度/CVE 数の特徴は種別対への上乗せ効果なしで不採用。

⚠ 分類は 26B (fast ティア)・記事ごとに 1 回・DB にキャッシュする。分類に失敗した
記事は "other" (学習時と同じ退避先 — 欠測の意味を学習と本番で揃える)。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from src.logging_config import get_logger
from src.tools import env
from src.tools.llm_client import LLMClient

_log = get_logger(__name__)

#: 種別の SSoT。並びと綴りを変えるときは学習済みモデルも作り直すこと。
KINDS: tuple[str, ...] = ("advisory", "exploitation", "breach", "stats", "roundup", "other")
FALLBACK_KIND = "other"

#: 派生 (行政指導・処分・当局の命令/摘発など、事案の当事者とは別の行為) — 2026-10-24。
#: ⚠ 語彙と表示だけ。分類の LLM のプロンプト (``SYSTEM`` / ``classify``) は ``KINDS`` のままで
#: 派生を選ばせない (プロンプトの変更は F4 = docs/eventnews_focus_redesign.md §7 まで行わない)。
#: ``article_kinds`` に実値が入るのは F4 以降。焦点 (``eventnews/identity/focus.py``) は、保存済みの
#: 種別を ``focus_kind_of`` で写像して読むので、それまでに派生の語が出ても受けられる。
DERIVATIVE_KIND = "derivative"
#: 焦点の「行為」に数える種別 (other・stats・roundup は数えない)
ACTION_KINDS: tuple[str, ...] = ("advisory", "exploitation", "breach", DERIVATIVE_KIND)
#: 種別の全語彙 (分類の語彙 + 派生)。表示・照合はこちらを参照する
ALL_KINDS: tuple[str, ...] = (*KINDS, DERIVATIVE_KIND)
#: 表示名 (SSoT)
KIND_LABELS_JA: dict[str, str] = {
    "advisory": "勧告・修正",
    "exploitation": "悪用",
    "breach": "被害・侵害",
    "stats": "統計",
    "roundup": "まとめ",
    "other": "その他",
    DERIVATIVE_KIND: "派生 (行政指導・処分)",
}
#: 派生を指す別の綴り (分類の出力に出たら派生へ写像する)
_DERIVATIVE_ALIASES: frozenset[str] = frozenset(
    {
        "derivative",
        "enforcement",
        "sanction",
        "sanctions",
        "regulatory",
        "penalty",
        "administrative",
        "administrative_action",
        "行政指導",
        "行政処分",
        "処分",
    }
)


def focus_kind_of(raw: str) -> str:
    """保存済みの種別 → 焦点で使う種別。派生の別綴りは派生へ、未知・空は ``other``。"""
    key = (raw or "").strip().lower()
    if key in _DERIVATIVE_ALIASES:
        return DERIVATIVE_KIND
    return key if key in ALL_KINDS else FALLBACK_KIND


SYSTEM = "\n".join(
    (
        "あなたは日本の CTI アナリストです。記事を 1 つの種別に分類します。",
        "- advisory: ベンダ/当局の勧告・修正の告知 (一括の脆弱性修正、KEV 追加を含む)",
        "- exploitation: 特定の脆弱性が悪用されている・攻撃が進行しているという報告",
        "- breach: 特定組織の被害・侵害・流出の公表や掲載",
        "- stats: 露出台数・集計・調査統計の報告",
        "- roundup: 週刊/日次のまとめ・ダイジェスト・ニュースレター",
        "- other: 上のどれでもない",
    )
)

#: 10-29 の roundup 版の system (s26r・s27 の教師の文面、dataset_s26* / dataset_s27_rb8_det18 の
#: ``[task: kind]`` の行と同一)。旧文面 (``SYSTEM``) との差は advisory / roundup の定義と
#: 「roundup にしない」型の 1 行。``EVENT_KIND_SYSTEM_V2=1`` で使う (既定 0 = 旧文面)。
SYSTEM_V2 = "\n".join(
    (
        "あなたは日本の CTI アナリストです。記事を 1 つの種別に分類します。",
        "- advisory: ベンダ/当局の勧告・修正の告知 (1 社の 1 回の告知に CVE が複数載るもの、"
        "1 社の製品だけの KEV 追加を含む)",
        "- exploitation: 特定の脆弱性が悪用されている・攻撃が進行しているという報告",
        "- breach: 特定組織の被害・侵害・流出の公表や掲載",
        "- stats: 露出台数・集計・調査統計の報告",
        "- roundup: 別々の事案・別々の製品やベンダーを並べた記事 "
        "(週報・日報・ダイジェスト・ニュースレター、複数ベンダーの KEV 追加、"
        "月例の更新の一覧)",
        "- 1 社の 1 回の告知・リリースに CVE が数件載るだけの記事、"
        "1 つの事案に複数の脆弱性が絡む記事、同じ事案の続報は roundup にしない "
        "(1 社の月例の更新でも別々の製品の修正を多数並べたものは roundup)",
        "- other: 上のどれでもない",
    )
)

#: 旗。``1`` で ``classify`` が ``SYSTEM_V2`` を使う (コード・compose の既定 0)。
EVENT_KIND_SYSTEM_V2_ENV = "EVENT_KIND_SYSTEM_V2"


def system_prompt() -> str:
    """分類の system。旗 ``EVENT_KIND_SYSTEM_V2=1`` なら教師と同じ roundup 版、それ以外は旧文面。"""
    if env.flag(EVENT_KIND_SYSTEM_V2_ENV, "1").strip() == "1":
        return SYSTEM_V2
    return SYSTEM


#: 種別対から作る特徴の名前 (pair_features が FEATURE_NAMES へ連結する)。
KIND_FEATURE_NAMES: tuple[str, ...] = (
    "kind_same",
    "kind_advisory_vs_incident",
    "kind_roundup_one",
    "kind_stats_one",
)


class KindVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str


def kind_pair_features(kind_a: str, kind_b: str) -> list[float]:
    """種別対 → 特徴 4 つ。**学習時とここの定義が一致していること** (SSoT はここ)。"""
    pair = {kind_a, kind_b}
    return [
        float(kind_a == kind_b),
        float("advisory" in pair and bool(pair & {"exploitation", "breach"})),
        float("roundup" in pair and kind_a != kind_b),
        float("stats" in pair and kind_a != kind_b),
    ]


async def classify(llm: LLMClient, title: str, summary: str) -> str:
    """記事 1 本の種別。失敗は FALLBACK_KIND (呼び手を止めない)。"""
    prompt = (
        f"見出し: {title}\n要約: {(summary or '')[:400]}\n\n"
        f"種別を 1 つ選んでください: {', '.join(KINDS)}"
    )
    from src.tools.provenance import prompt_scope

    try:
        with prompt_scope("inline:event_kind"):
            v = await llm.generate_structured(
                prompt,
                KindVerdict,
                system=system_prompt(),
                max_tokens=64,
                max_attempts=2,
                think=False,
            )
        if v.kind not in KINDS:
            _log.warning("event_kind_invalid_value", raw_kind=str(v.kind)[:40])
            return FALLBACK_KIND
        return v.kind
    except Exception as e:  # noqa: BLE001 — 分類の失敗で群化を止めない
        _log.warning("event_kind_classify_failed", error=str(e)[:120])
        return FALLBACK_KIND
