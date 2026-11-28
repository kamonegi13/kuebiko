# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""記事の範囲の問い (``ARTICLE_SCOPE_GATE``、2026-11-28、**shadow のみ**)。

「この記事は 1 件の事案を報じるか / 1 つの発行元が複数の項目を一括で出したものか / 独立した複数の
事案を並べるか / 特定の事案を報じないか」(4 択、11-28 調整役の決定) を logprob で 1 回だけ問い、記録 (``semantic_gate_decisions``) を消費者が使い回す。置き換える辞書:
``cti/roundup_detector`` (まとめの題)・``eventnews/digest_form`` (日報)・``eventnews/leak_listing``
(掲載の形)・``cti/article_classifier`` の recap、と ``dedup_periodic`` の「定期の束か」の前段。
定義は docs/event_identity_definition.md §1.3。消費者ごとの扱い: 群化は bulletin・multi・none を結合にも錨にも
使わない (bulletin は包含と同じ扱い)、まとめの重要度の上限は multi だけ。

**安定した入口** (群化の担当が使う):
- ``ARTICLE_SCOPE_STEP`` (= ``Step.ARTICLE_SCOPE_JUDGE``)
- ``scope_question(title, summary)`` — 問いの文面
- ``judge_article_scope(...)`` — 記録があれば使い回し、無ければ 1 回問う
- ``lookup_article_scope(article_ids, store=...)`` — 記録だけを読む (LLM を呼ばない)
- ``ScopeCode`` = ``"single" | "bulletin" | "multi" | "none"`` (``GateDecision.label`` は日本語の選択肢、``scope_code`` で変換)

旗 ``ARTICLE_SCOPE_GATE`` (``0`` / ``shadow`` / ``1``、コードの既定 0)。``1`` の適用は未実装 (shadow と同じ)。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from src.cti.article_classifier import detect_article_type
from src.cti.roundup_detector import BASIS_TITLE, is_roundup_article, roundup_basis
from src.eventnews.digest_form import is_digest_article
from src.eventnews.leak_listing import is_leak_form
from src.semantic_gates.runner import decide
from src.semantic_gates.spec import GateDecision, GateSpec
from src.tools.decision_probe import probe_choice
from src.tools.model_tiers import Step, resolve_step_model
from src.tools.probe_format import probe_format_for

if TYPE_CHECKING:
    from src.config_loader import AppConfig
    from src.semantic_gates.runner import Probe
    from src.semantic_gates.store import DecisionStore

ARTICLE_SCOPE_STEP = Step.ARTICLE_SCOPE_JUDGE
MODE_ENV = "ARTICLE_SCOPE_GATE"
SINGLE = "単一"
BULLETIN = "一括"
MULTI = "複数"
NONE = "なし"
ScopeCode = Literal["single", "bulletin", "multi", "none"]
SCOPE_CODES: Mapping[str, ScopeCode] = {
    SINGLE: "single",
    BULLETIN: "bulletin",
    MULTI: "multi",
    NONE: "none",
}
#: 辞書 (正規表現) が「複数」と判定しなかったときの比べる値 (単一 / なしを辞書は区別しない)
BASELINE_NOT_MULTI = "-"

_TEMPLATE = (
    "次の記事が報じている範囲を 1 つ選んでください。\n"
    f"{SINGLE}: 特定の 1 つの事案 (1 つの攻撃・侵害・脆弱性・発表・作戦・事件) を報じる。その事案の続報・詳しい解説・背景を含んでもよい\n"
    f"{BULLETIN}: 1 つの発行元が複数の項目を 1 本にまとめて出したもの (1 つのベンダーの複数の脆弱性の勧告・"
    "当局の悪用済み脆弱性カタログへの複数の追加・複数の勧告の一括の発行・1 つのグループによる複数の被害者の掲載)\n"
    f"{MULTI}: 互いに独立した複数の事案を 1 本に並べる (日報・週次や月次のまとめ・ニュースレター・"
    "複数の発行元の話題や更新を並べた記事)\n"
    f"{NONE}: 特定の事案を報じない (解説・論説・統計や傾向の報告・製品やサービスの紹介・手順の説明)\n\n"
    "見出し: {title}\n要約: {summary}"
)

ARTICLE_SCOPE = GateSpec(
    name="article_scope",
    step=ARTICLE_SCOPE_STEP,
    template=_TEMPLATE,
    input_fields=("title", "summary"),
    choices=(SINGLE, BULLETIN, MULTI, NONE),
    positive=MULTI,
    mode_env=MODE_ENV,
    on_unavailable="fail_open",
    unavailable_reason=(
        "消費者 (まとめの上限・群化の除外) は今の辞書の判定で動いている。問いが使えないときは"
        "辞書の判定に戻す (範囲を誤ると統合・重要度が変わるが、辞書は既に本番の挙動)"
    ),
)


def scope_question(title: str, summary: str) -> str:
    """問いの文面 (群化の担当が対の問いの材料に使うときも同じ文面を使う)。"""
    return ARTICLE_SCOPE.question({"title": title, "summary": summary})


def scope_code(decision: GateDecision) -> ScopeCode:
    """日本語の選択肢 → ``single`` / ``bulletin`` / ``multi`` / ``none`` (未知のラベルは ``single``)。"""
    return SCOPE_CODES.get(decision.label, "single")


@dataclass(frozen=True)
class RegexScope:
    """置き換え対象の辞書 (正規表現) の判定。

    ``multi`` はまとめ・日報・recap の題のどれか。掲載の形 (``leak_form``) は旗として記録するが
    ``multi`` に含めない: ``leak_listing`` は「流出サイトの掲載の形」(1 件の掲載も束も) を見分ける
    関門で、範囲の判定ではない (1 件の掲載は範囲としては「単一」。11-28 の測定で母集団の
    食い違い 285 件のうち 155 件がこの写像の誤り、docs/semantic_gates_v1_result.md)。
    """

    periodical_title: bool
    roundup_article: bool
    digest: bool
    leak_form: bool
    recap_type: bool

    @property
    def multi(self) -> bool:
        return self.roundup_article or self.digest or self.recap_type

    @property
    def label(self) -> str:
        return MULTI if self.multi else BASELINE_NOT_MULTI

    def flags(self) -> dict[str, bool]:
        return {
            "periodical_title": self.periodical_title,
            "roundup_article": self.roundup_article,
            "digest": self.digest,
            "leak_form": self.leak_form,
            "recap_type": self.recap_type,
        }


def regex_scope(
    *,
    article_id: str,
    title: str,
    original_title: str = "",
    url: str = "",
    body: str = "",
    kind: str | None = None,
    category: str | None = None,
) -> RegexScope:
    """今の辞書の判定 (本番と同じ関数を呼ぶ。複製しない)。

    掲載の形はグループ名の照合 (``Group: victim`` の題) を使わない (名前の一覧は渡さない =
    id 接頭辞と題の語の型だけ)。``dedup_periodic`` は 2 記事の比較なので 1 記事の判定に入れない。
    """
    return RegexScope(
        periodical_title=roundup_basis(title) == BASIS_TITLE
        or bool(original_title and roundup_basis(original_title) == BASIS_TITLE),
        roundup_article=is_roundup_article(title, kind=kind, category=category),
        digest=is_digest_article(title, original_title, url, body),
        leak_form=is_leak_form(article_id, title, ()),
        recap_type=detect_article_type(title) == "recap",
    )


async def judge_article_scope(
    article_id: str,
    title: str,
    summary: str,
    *,
    config: AppConfig,
    store: DecisionStore,
    baseline: str | None = None,
    model: str | None = None,
    probe: Probe | None = None,
) -> GateDecision | None:
    """記事の範囲。記録があれば使い回し、無ければ 1 回問う。LLM が使えなければ ``None``。"""
    return await decide(
        ARTICLE_SCOPE,
        article_id,
        {"title": title, "summary": summary},
        config=config,
        store=store,
        baseline=baseline,
        model=model,
        probe=probe or probe_choice,
    )


def lookup_article_scope(
    article_ids: Sequence[str], *, store: DecisionStore, model: str | None = None
) -> dict[str, GateDecision]:
    """記録だけを読む (LLM を呼ばない)。今のモデル・形式・問いの版の記録だけを返す。"""
    resolved = model or resolve_step_model(ARTICLE_SCOPE_STEP)
    return store.latest(
        ARTICLE_SCOPE.name,
        list(article_ids),
        resolved,
        probe_format_for(ARTICLE_SCOPE_STEP.value),
        ARTICLE_SCOPE.question_version,
    )


__all__ = [
    "ARTICLE_SCOPE",
    "ARTICLE_SCOPE_STEP",
    "BASELINE_NOT_MULTI",
    "BULLETIN",
    "MODE_ENV",
    "MULTI",
    "NONE",
    "SCOPE_CODES",
    "SINGLE",
    "RegexScope",
    "ScopeCode",
    "judge_article_scope",
    "lookup_article_scope",
    "regex_scope",
    "scope_code",
    "scope_question",
]
