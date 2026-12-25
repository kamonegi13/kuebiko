"""重要度の再設計 — 事象の深刻さと関連性を分けて導く (2026-10-03、記録のみの段 M1・M2)。

設計: docs/importance_relevance_redesign.md。

- **深刻さ** (S3 重大 / S2 注意 / S1 参考): 「何が起きたか」だけで決める。日本・SIR・特定国では
  上げ下げしない。材料は記事の種類ごとに変える (脆弱性 = KEV・悪用・CVSS / 事案 = 深刻度の軸 /
  研究 = 行為者と広がり)。政策・地政学はサイバーの深刻さの対象外 (None) で、代わりに
  **戦略上の重み** を付ける。解説・まとめ・入門は派生記事として深刻さを付けない (元の事象で扱う)
- **関連性**: 日本 (標的 / 被害 / 言及)・注視国・SIR の該当を entity から導く。文の語では決めない。
  SIR の該当は生のまま全部残し、どれを「関連性の核」に数えるかは ``RELEVANCE_CORE_SIRS`` で導く
  (SIR を変えても学習し直さない)

いまの重要度 (high / medium / low) は**置き換えない**。並べて記録し、差を読んでから下流を移す。
決まりごとを変えたら ``RULE_VERSION`` を上げる — 毎時の段が古い版の記録を付け直す。
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from src.cti.nisc_sectors import NON_CI_CANONICALS
from src.logging_config import get_logger

_log = get_logger(__name__)

#: 版の履歴: .1 初版 / .2 正解集 (Opus 裁定 204 件) で直した — 攻撃者の主張だけは S1・
#: 本文に書かれた CVSS も見る・マルウェアの解析は S2 / .3 複数組織への不正アクセスだけは S2
#: / .4 流出「可能性」の侵害は S2・掲載だけ (暗号化と読まれても) は S1
#: / .5 公的な枠組みとの照合: PoC の公開は CVSS によらず S2 (SSVC)・被害額 1 億ドル以上は S3
#: / .6 記事が触れるだけの古い CVE の KEV 掲載は S3 の根拠にしない (``subject_kev``)
#: / .7 規模を本文の被害の件数で直す (``corrected_axes``)・被害額は被害の文の金額だけ (売上・
#: 販売価格・主張を除く)
#: / .8 軸の無い記事 (事案・マルウェア・研究) は深刻さを付けない (``no_axes``)。日本との関係のため
#: 全記事を記録するようにした (2026-10-04)
#: / .9 s23 の本文由来の 5 欄 (``distribution_compromise`` / ``victim_size`` 等) を消費する
#: (2026-10-08、docs/importance_relevance_redesign.md §4.1・§9.3 採用分のみ (a)(b)。(c) は
#: 提案のまま未実装): (a) 配布経路の汚染 (``distribution_compromise``) = S3
#: (b) 確認済みの業務停止・破壊が大規模組織 (``victim_size=large``) に及ぶ = S3
#: (NCSC Significant)。いずれも既にサイバーの深刻さが付く記事だけを S3 へ引き上げる
#: (軸なし・非サイバー・派生記事はそのまま None)。欄が NULL (s21 以前・要約入力) なら
#: 発火しない (``.8`` と同じ結果)
#: / .10 article_type=recap の記事を、見出しがまとめ記事 (``roundup_detector``) と読めるときだけ
#: 派生にする (LLM の recap だけが根拠で、記事の種類の分類が単一の侵害 ``breach`` と読む記事も
#: 派生にしない)。LLM の recap は単一事案の続報・侵害に多く付き (適合率 約 5 割)、侵害の記事が
#: 派生で外れて深刻さを失っていた (正解集で 2 件、直近 30 日で recap 311 件中の約 57 件が該当、
#: 2026-10-22)。見出しが空の入力は従来どおり派生 (後方互換)
#: / .11 ``kev`` 根拠を記事の主題の CVE に限る (``subject_kev``): KEV 掲載の CVE が見出しに
#: 出ているか、要約が名指す CVE がその 1 つだけのときだけ。KEV の更新の告知 (複数追加) や、本文に
#: KEV の CVE が出てくるだけの記事は S3 の根拠にしない (14 日の本番で S3 から外れるのは約 16 件、
#: 正解集の S3 の取りこぼし 0、2026-10-22)。``confirmed_wide_harm`` は正解集で S3 を取りこぼす
#: ため直していない
#: / .12 深刻さ v5 の利用者判断 (2026-10-24、P1〜P7、data/eval/severity_rubric_v5.md §5) を反映:
#: P1 大規模な単一事業者の停止 (``large_org_disruption``) は S3 にしない・P2 提供者/委託先の侵害は
#: 影響を受けた組織の数が本文にあるときだけ S3 (``provider_org_count``)、無ければ S2
#: (``provider_unquantified``)・P5 復旧・再開だけの記事は深刻さなし (``recovery_only``)・
#: P7 重要インフラの停止は NISC の 15 分野で判定 (大学・研究機関など NISC 外の ``critical_infra``
#: は除く。軸が一般組織の記事を業種から引き上げる案は 14 日の本番で誤配置が多く不採用)。
#: P3 (国家系の標的の確認) は軸で区別できず変更なし、P4・P6 は既存の規則と同じ向き
RULE_VERSION = "2026-10-24.12"

Severity = Literal["S3", "S2", "S1"]
StrategicWeight = Literal["heavy", "moderate", "light"]
JapanRelation = Literal["targeted", "affected", "mentioned", "none"]

#: 注視国 (関与国の ISO)。関連性と戦略上の重みの両方で使う
WATCHED_NATIONS: frozenset[str] = frozenset({"CN", "RU", "KP", "IR"})

#: ``derive_severity()`` / ``_vuln_severity()`` / ``_incident_severity()`` が返しうる
#: ``severity_basis`` の全値 (M3b 段1、2026-10-10)。routing の新 property (``severity_basis``)
#: の値域 SSoT。新しい basis 文字列を追加したら必ずここにも 1 行足す
#: (``tests/unit/test_importance_v2.py`` が全網羅を検証する)。
SEVERITY_BASES: frozenset[str] = frozenset(
    {
        "non_cyber",
        "derivative",
        "kev",
        "no_axes",
        "distribution_compromise",
        "malware_state_wide",
        "malware",
        "research_state_or_wide",
        "research",
        "exploited",
        "cvss_critical",
        "poc",
        "vuln",
        "confirmed_wide_harm",
        "provider_org_count",
        "provider_unquantified",
        "recovery_only",
        "state_on_critical",
        "critical_disruption",
        "exploited_product",
        "large_magnitude",
        "large_loss",
        "harm",
        "claimed_disruption",
        "poc_or_state",
        "incident",
    }
)

#: 「誰が・どこで」を表す SIR (設計書 §8.1 の推奨、判断待ち)。「何が起きたか」を表す SIR
#: (新しい PoC の脆弱性・重要インフラ・サプライチェーン・機関の勧告) は深刻さの側の話なので数えない
RELEVANCE_CORE_SIRS: frozenset[str] = frozenset(
    {
        "pir_jp_targeted",
        "pir_china_apt",
        "pir_russia_apt",
        "pir_dprk_apt",
        "pir_state_ransomware",
        "pir_integrated_cyber_ops",
        "pir_apt_leak",
        "pir_emergency_alerts",
    }
)

_JP_TARGETED_SIRS = frozenset({"pir_jp_targeted"})
_JP_AFFECTED_SIRS = frozenset({"pir_jp_company_breach"})

_NON_CYBER = frozenset({"geopolitical", "policy", "other"})
#: 公開版 (他モジュールが再利用する用、例: ``src/cti/importance_v2_inline.py`` の inline
#: 軸取得の対象カテゴリ絞り込み)。値は ``_NON_CYBER`` と同一オブジェクト (SSoT を 1 つに保つ)。
NON_CYBER_CATEGORIES: frozenset[str] = _NON_CYBER
_VULN = frozenset({"vulnerability", "advisory"})
#: 派生記事 (事象そのものを報じない)。深刻さは元の事象で扱う
_DERIVATIVE_TYPES = frozenset({"opinion", "recap", "tutorial"})
#: 記事の種類の分類 (``article_kinds``) で単一の侵害を指す値
_SINGLE_INCIDENT_KIND = "breach"

_WIDE = frozenset({"multi_org_or_provider", "sector_wide", "national"})
_HARMED = frozenset({"unauthorized_access", "data_exposure", "disruption", "destructive"})
#: 公開版 (配信の規則 ``src/cti/vuln_extra_basis.py`` が同じ集合を使う。SSoT は上の 2 つ)
WIDE_SCOPES: frozenset[str] = _WIDE
HARMED_IMPACTS: frozenset[str] = _HARMED
_CRITICAL_TARGETS = frozenset({"government", "critical_infra", "defense"})
_PRODUCT_TARGETS = frozenset({"enterprise_product", "ics_ot_product"})
_LARGE_MAGNITUDE = frozenset({"100k_1m", "ge_1m"})

CVSS_CRITICAL = 9.0
CVSS_HIGH = 7.0
MAX_CVSS = 10.0
#: S3 にする被害額 (米ドル)。NIS2 の「重大なインシデント」の金額基準 (50 万ユーロ) は組織単位の
#: 報告義務の線で、ニュースの「重大」はそれより桁が大きい事案に絞る
LARGE_LOSS_USD = 100_000_000.0
#: 規模の区切り (深刻度の軸の magnitude の値と同じ)
MAGNITUDE_1K = 1_000
MAGNITUDE_100K = 100_000
MAGNITUDE_1M = 1_000_000
#: 円 → 米ドルの換算 (被害額の桁を見るだけなので固定の概算でよい)
JPY_PER_USD = 150.0


@dataclass(frozen=True)
class ImportanceInputs:
    """導出の材料 (すべて保存済みの値から組み立てる)。"""

    category: str
    article_type: str
    axes: Mapping[str, str]
    on_kev: bool
    max_cvss: float
    victim_country: str
    involved_countries: frozenset[str]
    mentioned_countries: frozenset[str]
    sir_ids: frozenset[str]
    #: 本文に書かれた被害額 (米ドル換算の最大値、``stated_loss_usd``)。書かれていなければ 0
    loss_usd: float = 0.0
    #: 見出し。article_type=recap をまとめ記事と読めるか (``roundup_detector``) の判定に使う。
    #: 空なら recap を従来どおり派生として扱う
    title: str = ""
    #: 記事の種類の分類 (``article_kinds.kind``)。遅延分類で未分類なら空
    event_kind: str = ""
    #: 被害組織の業種 (victim_sectors.yaml の canonical)。空なら不明
    victim_sector: str = ""
    #: 本文に書かれた「影響を受けた組織の数」の最大値 (``stated_org_count``)。書かれていなければ 0
    affected_org_count: int = 0
    #: 要約。``IMPORTANCE_RECOVERY_SUMMARY_V2=1`` のとき ``is_recovery_only`` が新規被害を保護する
    summary: str = ""


@dataclass(frozen=True)
class ImportanceV2:
    """導出結果 (1 記事 1 行で記録する)。"""

    severity: Severity | None
    severity_basis: str
    strategic_weight: StrategicWeight | None
    jp: JapanRelation
    nations: tuple[str, ...]
    sir_ids: tuple[str, ...]
    relevant: bool
    rule_version: str = RULE_VERSION

    @property
    def level(self) -> int | None:
        """重要度の 6 段階 (1 が最上位)。``importance_level`` を参照。"""
        return importance_level(self.severity, self.relevant)


def build_inputs(
    *,
    category: str,
    article_type: str,
    axes: Mapping[str, str] | None,
    cves: Iterable[str],
    kev: frozenset[str],
    year: int,
    victim_country: str,
    involved_countries: Iterable[str],
    mentioned_countries: Iterable[str],
    sir_ids: Iterable[str],
    text: str,
    stored_max_cvss: float = 0.0,
    title: str = "",
    event_kind: str = "",
    summary: str = "",
    victim_sector: str = "",
) -> ImportanceInputs:
    """``ImportanceInputs`` の共通組み立て (M3b 段1、2026-10-10)。

    記録済みの値から組み立てる repo 経路 (``repo_importance_v2.pending_importance_inputs``)
    と、routing 時点の値から組み立てる inline 経路 (``src/cti/importance_v2_inline.py``) が
    共有する。本文からの件数・被害額・CVSS 抽出 (``stated_*``) と規模の補正 (``corrected_axes``)
    はここに一元化し、両経路の挙動を一致させる。

    ``stored_max_cvss``: NVD カタログ等から取った既知 CVSS (無ければ 0.0)。本文中の
    記載 (``stated_cvss``) との大きい方を採る (既存の repo 経路と同じ規則)。
    """
    cves_list = list(cves)
    victim_count = stated_victim_count(text)
    corrected = corrected_axes(dict(axes or {}), victim_count)
    return ImportanceInputs(
        category=category,
        article_type=article_type,
        axes=corrected,
        on_kev=subject_kev(cves_list, kev, year, title=title, summary=summary),
        max_cvss=max(stored_max_cvss, stated_cvss(text)),
        victim_country=victim_country.upper(),
        involved_countries=frozenset(c.upper() for c in involved_countries if c),
        mentioned_countries=frozenset(c.upper() for c in mentioned_countries if c),
        sir_ids=frozenset(sir_ids),
        loss_usd=stated_loss_usd(text),
        title=title,
        event_kind=event_kind,
        victim_sector=victim_sector,
        affected_org_count=stated_org_count(text),
        summary=summary,
    )


#: 6 段階の並び = 深刻さを先に見る (案 A、2026-10-04 利用者決定)。関連性ありは記事の約 39% と広く、
#: S3 は絞った判定なので、関連性を先に置くと日本に関わるだけの注意級が悪用中の脆弱性より上に来る
_SEVERITY_RANK: dict[str, int] = {"S3": 0, "S2": 1, "S1": 2}


def importance_level(severity: Severity | None, relevant: bool) -> int | None:
    """深刻さ × 関連性 → 1 (S3・関連あり) 〜 6 (S1・関連なし)。深刻さが無ければ None。

    政策・地政学・派生記事・軸なしは 6 段階に入れない (戦略上の重み・元の事象で扱う)。
    """
    if severity is None:
        return None
    return _SEVERITY_RANK[severity] * 2 + (1 if relevant else 2)


def derive(inp: ImportanceInputs) -> ImportanceV2:
    """深刻さ・戦略上の重み・関連性を導く (副作用なし)。"""
    severity, basis = derive_severity(inp)
    jp = japan_relation(inp)
    nations = tuple(sorted(inp.involved_countries & WATCHED_NATIONS))
    return ImportanceV2(
        severity=severity,
        severity_basis=basis,
        strategic_weight=strategic_weight(inp, nations),
        jp=jp,
        nations=nations,
        sir_ids=tuple(sorted(inp.sir_ids)),
        relevant=is_relevant(jp, nations, inp.sir_ids),
    )


def derive_severity(inp: ImportanceInputs) -> tuple[Severity | None, str]:
    """深刻さと、その根拠の短い名前 (どの決まりごとに当たったか)。"""
    if inp.category in _NON_CYBER:
        return None, "non_cyber"
    if _is_derivative(inp):
        return None, "derivative"
    if inp.on_kev:
        return "S3", "kev"
    # P5 (.12): 復旧・再開だけを伝える続報は新しい被害の事実ではない。KEV の脆弱性より後に置く
    recovery_hit = (
        is_recovery_only(inp.title, summary=inp.summary, axes=inp.axes)
        if recovery_summary_v2_enabled()
        else is_recovery_only(inp.title)
    )
    if inp.category not in _VULN and recovery_hit:
        return None, "recovery_only"
    if inp.category in _VULN:
        return _vuln_severity(inp)
    ax = inp.axes
    # 軸がまだ付いていない記事 (日本との関係のために全記事を記録する — 2026-10-04) は判断しない。
    # 空の軸で導くと事案は S1・マルウェアは S2 になり、「未判断」が「参考」に化ける
    if not ax:
        return None, "no_axes"
    # s23 (a): 配布経路の汚染 (正規の配布経路から悪性版) は、カテゴリを問わず S3
    # (``.9``、本文から付けた記事だけ発火。欄が NULL の記事は .8 と同じ結果)
    # 保存済みの軸は文字列 "true"、配信の時点の inline の軸 (model_dump) は Python の True が来る
    # (文字列とだけ比べて配信の時点で一度も発火していなかった — 11-29 に発見)。inline の dict は
    # そのまま set_severity_axes にも渡る (bool を 1/0 にする) ので、入口で文字列に変えず
    # 両方を受ける
    if ax.get("distribution_compromise") in (True, "true"):
        return "S3", "distribution_compromise"
    # 暴露サイトへの掲載 (攻撃者の主張だけ) は、カテゴリがマルウェアでも事案として扱う
    if inp.category == "malware" and ax.get("confirmation") != "claimed_only":
        if ax.get("scope") in _WIDE and ax.get("actor") == "state":
            return "S3", "malware_state_wide"
        # 新しいマルウェア・キャンペーンの解析は「新しい手口を含む脅威の分析」(正解集で S2)
        return "S2", "malware"
    if inp.category == "research":
        if ax.get("actor") == "state" or ax.get("scope") in _WIDE:
            return "S2", "research_state_or_wide"
        return "S1", "research"
    return _incident_severity(ax, inp.loss_usd, inp)


def _is_derivative(inp: ImportanceInputs) -> bool:
    """派生記事か。recap は見出しがまとめ記事と読めるときだけ (``.10``)。"""
    if inp.article_type not in _DERIVATIVE_TYPES:
        return False
    if inp.article_type != "recap" or not inp.title:
        return True
    from src.cti.roundup_detector import BASIS_LLM, roundup_basis

    basis = roundup_basis(inp.title, llm_article_type=inp.article_type, category=inp.category)
    if basis is None:
        return False
    # LLM の recap だけが根拠で、分類が単一の侵害と読むなら事案として扱う
    return not (basis == BASIS_LLM and inp.event_kind == _SINGLE_INCIDENT_KIND)


def _vuln_severity(inp: ImportanceInputs) -> tuple[Severity, str]:
    exploitation = inp.axes.get("exploitation")
    if exploitation == "exploited_in_wild":
        return "S3", "exploited"
    if inp.max_cvss >= CVSS_CRITICAL:
        return "S2", "cvss_critical"
    # SSVC (CISA/SEI) の悪用状況 none / public PoC / active に合わせ、PoC の公開は CVSS に
    # よらず S2 (新しい脆弱性は公表時点で点数が付いていないことが多い)
    if exploitation == "poc":
        return "S2", "poc"
    return "S1", "vuln"


#: 提供者・委託先の侵害を S3 にする「影響を受けた組織の数」の下限 (P2、複数の組織と読める最小値)
PROVIDER_ORG_MIN = 2


def _is_critical_target(inp: ImportanceInputs) -> bool:
    """標的が重要インフラ (P7 .12: 政府・防衛と NISC の 15 分野) か。

    軸の ``target`` を土台に、``critical_infra`` でも被害業種が大学・研究機関など NISC 外
    (``NON_CI_CANONICALS``) なら除く。軸が一般組織の記事を業種や見出しの語から重要インフラへ
    引き上げることはしない (14 日の本番で ``government`` 業種の誤配置が多く、適合が落ちた)。
    """
    return is_critical_target_value(inp.axes.get("target"), inp.victim_sector)


def is_critical_target_value(target: object, victim_sector: str) -> bool:
    """軸の ``target`` と被害業種から、標的が重要インフラ (P7) か (``_is_critical_target`` の本体)。

    配信の規則 (``src/cti/vuln_extra_basis.py``) が同じ線で判定するために公開する。
    """
    if target in {"government", "defense"}:
        return True
    return target == "critical_infra" and victim_sector not in NON_CI_CANONICALS


def _incident_severity(
    ax: Mapping[str, str], loss_usd: float, inp: ImportanceInputs
) -> tuple[Severity, str]:
    scope, impact, conf = ax.get("scope"), ax.get("impact"), ax.get("confirmation")
    actor = ax.get("actor")
    confirmed = conf == "confirmed"
    critical_target = _is_critical_target(inp)
    # 業界・国規模の確認済みの被害は S3 (複数組織への不正アクセスだけは S2 — 正解集では情報の
    # 漏えい・停止・破壊を伴うか、業界・国規模に及ぶものだけが S3)
    if confirmed and impact in _HARMED and scope in {"sector_wide", "national"}:
        return "S3", "confirmed_wide_harm"
    # P2 (.12): 提供者・委託先の侵害は、影響を受けた組織の数が本文にあるときだけ S3
    is_provider = scope == "multi_org_or_provider"
    if (
        is_provider
        and impact in _HARMED
        and conf in {"confirmed", "possible"}
        and inp.affected_org_count >= PROVIDER_ORG_MIN
    ):
        return "S3", "provider_org_count"
    if actor == "state" and critical_target:
        return "S3", "state_on_critical"
    if confirmed and impact in {"disruption", "destructive"} and critical_target:
        return "S3", "critical_disruption"
    # P1 (.12): 被害組織の規模だけでは S3 にしない (大規模な単一の民間事業者の停止・侵害は S2)
    if ax.get("exploitation") == "exploited_in_wild" and ax.get("target") in _PRODUCT_TARGETS:
        return "S3", "exploited_product"
    if impact in _HARMED and ax.get("magnitude") in _LARGE_MAGNITUDE:
        return "S3", "large_magnitude"
    # 件数でなく金額で表される被害 (暗号資産の窃取・詐欺など)。重要インフラの定義は広げず規模で拾う
    if impact in _HARMED and loss_usd >= LARGE_LOSS_USD:
        return "S3", "large_loss"
    # 侵害そのものは確認され、流出が「可能性」の段階のものも単一組織の侵害として S2
    if impact in _HARMED and conf in {"confirmed", "possible"}:
        if is_provider and confirmed and impact != "unauthorized_access":
            return "S2", "provider_unquantified"
        return "S2", "harm"
    # 攻撃者の主張だけ (暴露サイトへの掲載など) は、業務停止の報道がなければ参考扱い。
    # ランサムウェアの掲載は暗号化 (destructive) と読まれやすいので、停止の報道だけを S2 にする
    if impact == "disruption" and conf == "claimed_only":
        return "S2", "claimed_disruption"
    if ax.get("exploitation") in {"poc", "exploited_in_wild"} or actor == "state":
        return "S2", "poc_or_state"
    return "S1", "incident"


def strategic_weight(inp: ImportanceInputs, nations: Iterable[str]) -> StrategicWeight | None:
    """政策・地政学の記事の戦略上の重み (サイバーの記事には付けない)。

    注視国が関与する出来事の報道 = 重 / 注視国を扱う論評・まとめ = 中 / 注視国が主体でない = 軽。
    """
    if inp.category not in {"geopolitical", "policy"}:
        return None
    if not tuple(nations):
        return "light"
    return "moderate" if inp.article_type in _DERIVATIVE_TYPES else "heavy"


def japan_relation(inp: ImportanceInputs) -> JapanRelation:
    """日本との関係の強さ (標的 > 被害 > 言及)。"""
    if inp.sir_ids & _JP_TARGETED_SIRS:
        return "targeted"
    if inp.victim_country == "JP" or inp.sir_ids & _JP_AFFECTED_SIRS:
        return "affected"
    if "JP" in inp.involved_countries or "JP" in inp.mentioned_countries:
        return "mentioned"
    return "none"


#: 旧 1 本化 facet ``level_filter`` (top/notable/relevant) → 新 3 独立 facet
#: (``min_severity``, ``relevant_only``, ``include_strategic``) への写像 (2026-10-04)。
#: 「関連性ありの重大」のように旧 facet では表せない組み合わせが選べないという利用者指摘を
#: 受けて 3 独立 facet に置き換えたが、旧パラメータ (API 後方互換・保存済み widget 設定の
#: 移行前) を引き続き解釈できるよう、この写像を SSoT として両方から参照する。
#: "top"=重大のみ / "notable"=注意以上 (旧仕様で軸なし heavy も含んでいた → toggle on) /
#: "relevant"=関連性あり (旧仕様は深刻さ無し記事を除いていた → 参考以上 + 関連性のみ)。
def legacy_level_filter_to_severity(level_filter: str | None) -> tuple[str, bool, bool]:
    """``(min_severity, relevant_only, include_strategic)`` を返す。不明な値は絞り込み無し。"""
    if level_filter == "top":
        return "S3", False, False
    if level_filter == "notable":
        return "S2", False, True
    if level_filter == "relevant":
        return "S1", True, False
    return "", False, False


def is_relevant(jp: JapanRelation, nations: Iterable[str], sir_ids: Iterable[str]) -> bool:
    """関連性あり = 日本が標的・被害 / 注視国が関与 / 関連性の核の SIR に該当。"""
    if jp in {"targeted", "affected"}:
        return True
    if tuple(nations):
        return True
    return bool(RELEVANCE_CORE_SIRS & set(sir_ids))


#: 本文に書かれた CVSS の値 (「CVSS 9.8」「CVSSv3.1: 9.8」「CVSS スコア 9.8」等)。
#: CVSS の直後の版 (v3.1 / 4.0) は値ではないので先に読み飛ばす
_CVSS_HEAD = re.compile(r"CVSS(?:\s*(?:v|version)?\s*[234]\.[01x])?", re.IGNORECASE)
_SCORE = re.compile(r"(?<![\d.])(\d{1,2}\.\d)(?![\d.])")
_CVSS_WINDOW = 30
#: 値は無いが「critical / クリティカル / 緊急」と CVSS の区分だけ書かれている場合 (= 9.0 以上)
_CVSS_CRITICAL = re.compile(
    r"CVSS[^\n]{0,40}?(critical|クリティカル|緊急)|(critical|クリティカル|緊急)[^\n]{0,20}?CVSS",
    re.IGNORECASE,
)


def stated_cvss(text: str) -> float:
    """本文に書かれた CVSS の最大値 (書かれていなければ 0)。

    手元の NVD の記録は新しい CVE をまだ採点していないことが多い
    (正解集の CVE 記事 47 件中 11 件で欠落)。
    """
    best = 0.0
    for head in _CVSS_HEAD.finditer(text):
        window = text[head.end() : head.end() + _CVSS_WINDOW].split("\n", 1)[0]
        m = _SCORE.search(window)
        if m and float(m.group(1)) <= MAX_CVSS:
            best = max(best, float(m.group(1)))
    if best == 0.0 and _CVSS_CRITICAL.search(text):
        return CVSS_CRITICAL
    return best


_USD_AMOUNT = re.compile(
    r"(?:US)?\$\s?(\d[\d,]*(?:\.\d+)?)\s*(billion|million|bn|b|m)?(?![a-z])", re.IGNORECASE
)
_JA_AMOUNT = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(兆|億|万)?\s*(米ドル|ドル|円)")
_EN_SCALE = {"billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6, "m": 1e6}
_JA_SCALE = {"兆": 1e12, "億": 1e8, "万": 1e4}


def _num(raw: str) -> float:
    try:
        return float(raw.replace(",", ""))
    except ValueError:
        return 0.0


_SENTENCE = re.compile(r"[。\n]|(?<=[a-z0-9])\.\s")
#: 攻撃者の主張・販売・企業の規模・送信数の文 (§4: 主張された件数・規模では重くしない。売上は
#: 被害額でなく、送信したメールの数は被害者の数でない)
_CLAIM_OR_SIZE_WORDS = re.compile(
    r"主張|販売|売上|売り上げ|収益|身代金|要求|ダークウェブ|フォーラム|送信|"
    r"claim|for sale|sold|selling|revenue|forum|advertis|ransom|demand",
    re.IGNORECASE,
)
#: 金額を被害額と読む文の語
_LOSS_WORDS = re.compile(
    r"盗|窃取|被害|損害|流出|詐取|不正送金|stole|steal|drain|theft|loss|lost|heist|launder",
    re.IGNORECASE,
)


#: 件数・金額を打ち消す文 (要約が「70 万件は送信数で、流出ではありません」と注記する等)
_NEGATION_WORDS = re.compile(
    r"ではありません|ではない|できません|とは言えない|否定|確認されていな|確認されていません|"
    r"not the|no evidence|did not|does not",
    re.IGNORECASE,
)
#: 言い方の引用だけの文 (「『45万人分が漏えいした』とは言えない」の引用部分)
_QUOTE_ONLY = re.compile(r"^\s*[-・]?\s*「[^」]*」\s*$")


def _sentences(text: str, must: re.Pattern[str]) -> list[str]:
    """``must`` の語を含み、主張・販売・企業規模・打ち消しの語を含まない文。"""
    return [
        s
        for s in _SENTENCE.split(text)
        if must.search(s)
        and not _CLAIM_OR_SIZE_WORDS.search(s)
        and not _NEGATION_WORDS.search(s)
        and not _QUOTE_ONLY.match(s)
    ]


def stated_loss_usd(text: str) -> float:
    """本文に書かれた被害額の最大値 (米ドル換算)。

    被害の語のある文の金額だけを読む。売上・販売価格・身代金の要求額・攻撃者の主張は数えない
    (正解集で被害額を根拠にした S3 の誤り 4 件中 3 件が売上・アクセス権の販売価格だった)。
    """
    best = 0.0
    for sent in _sentences(text, _LOSS_WORDS):
        for m in _USD_AMOUNT.finditer(sent):
            best = max(best, _num(m.group(1)) * _EN_SCALE.get((m.group(2) or "").lower(), 1.0))
        for m in _JA_AMOUNT.finditer(sent):
            v = _num(m.group(1)) * _JA_SCALE.get(m.group(2) or "", 1.0)
            best = max(best, v / JPY_PER_USD if m.group(3) == "円" else v)
    return best


#: 日本語の数 (位取り付き): 「21万7,295」「17万7千」「1億2,300万」「3千万」「1.5万」を 1 つに読む。
#: 数字 + 単位 (千万・百万・億・万・千) の並びで、最後の端数は単位なしの数字
_JA_NUM = r"\d[\d,]*(?:\.\d+)?(?:\s*(?:千万|百万|億|万|千)\s*(?:\d[\d,]*(?:\.\d+)?)?)*"
_JA_NUM_TOKEN = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(千万|百万|億|万|千)?")
_JA_UNIT_SCALE = {"千万": 1e7, "百万": 1e6, "億": 1e8, "万": 1e4, "千": 1e3}
#: 被害の件数 (人・記録・アカウント・口座・世帯)
_JA_COUNT = re.compile(
    rf"({_JA_NUM})\s*(?:超|以上|余り?|あまり)?\s*の?\s*"
    r"(件|人分|名分|人|名|アカウント|レコード|口座|世帯)"
)
_EN_COUNT = re.compile(
    r"(\d[\d,]*(?:\.\d+)?)\s*(thousand|million|billion|mn|bn|k|m)?\s+(?:[a-z-]+\s+){0,2}?"
    r"(records|users|customers|accounts|people|individuals|patients|members|subscribers|"
    r"employees|email addresses|residents|students|clients|households)",
    re.IGNORECASE,
)
_EN_COUNT_SCALE = {
    "thousand": 1e3,
    "million": 1e6,
    "billion": 1e9,
    "mn": 1e6,
    "bn": 1e9,
    "k": 1e3,
    "m": 1e6,
}
#: 件数を被害の数と読む文の語 (同じ文に無ければ数えない — 利用者数・市場規模を拾わない)。
#: 誤送付・誤公開・表示・ダウンロード可能のような事故由来の語と、対象件数・被害者数のような
#: 件数そのものを指す語も含む (正解集の読み損ね: 誤送付 17.7 万人分・他社の個人情報が表示された
#: 13,460 名分・対象件数の単純合計 21.7 万件)
_HARM_WORDS = re.compile(
    r"流出|漏えい|漏洩|窃取|盗まれ|盗難|閲覧され|不正アクセス|改ざん|侵害|暴露|公開され|複製|"
    r"誤送付|誤送信|誤公開|誤交付|誤って|混入|表示され|ダウンロード(?:でき|可能)|閲覧(?:でき|可能)|"
    r"対象件数|対象者数|対象人数|被害件数|被害者|被害を受け|影響を受け|"
    r"leak|breach|expos|stolen|steal|stole|compromis|exfiltrat|accessed|copied|"
    r"victims|affected|impacted|notified",
    re.IGNORECASE,
)
#: 件数の直後がこれなら被害者の数ではない (送信したメール・試行・ファイル・脆弱性・事案・ドメイン等)
_NOT_VICTIM_AFTER = re.compile(
    r"^\s*(?:を?超える|超|以上|程度)?\s*の?\s*(?:不審な?|迷惑|スパム)?\s*"
    r"(メール|フィッシング|攻撃|試行|脆弱性|ファイル|送金|ダウンロード|通知|事案|事件|インシデント|"
    r"(?:混入)?報告(?!書)|検知|検出|ログ|IP|ドメイン|サイト|URL|パッケージ|リクエスト|アクセス|CVE|サーバ|端末|"
    r"組織|企業|社|詐欺|マルウェア|サンプル|投稿|問い合わせ|認証|通信|検索)"
)
_CVE_ID = re.compile(r"CVE-\d{4}-\d+", re.IGNORECASE)
#: 関連記事・参照の見出し行 (本文の被害ではない)。件数の読み取りから除く
_RELATED_LINE = re.compile(
    r"^\s*[-・*]?\s*(?:related|see also|read more|also read|関連記事|関連リンク|関連)\b.*$"
    r"|^\s*(?:関連記事|関連リンク|関連)\s*[:：].*$",
    re.IGNORECASE | re.MULTILINE,
)


def _ja_number(raw: str) -> int:
    """位取り付きの日本語の数 (``_JA_NUM`` の一致) を整数にする。

    「21万7,295」→ 217295 / 「17万7千」→ 177000 / 「3千万」→ 30000000 / 「1億2,300万」→ 123000000。
    """
    total = 0.0
    pending = 0.0  # 万・億でまだ位取りしていない分 (千の位や端数)
    for num_raw, unit in _JA_NUM_TOKEN.findall(raw):
        num = _num(num_raw)
        if unit == "千":
            pending += num * 1_000
        elif unit == "万":
            total += (pending + num) * 1e4
            pending = 0.0
        elif unit == "億":
            total += (pending + num) * 1e8
            pending = 0.0
        elif unit:
            total += (pending + num) * _JA_UNIT_SCALE[unit]
            pending = 0.0
        else:
            pending += num
    return int(total + pending)


#: 「対象は…」の文が、被害の語を探しに戻る直前の文の数
#: (「…が表示される状態となった。発覚は…。対象は 2,322 企業・団体の 13,460 名分」)
_CONTEXT_SENTENCES = 2
_TARGET_LEAD = re.compile(r"^\s*[-・]?\s*(?:対象|該当|影響)")


def _victim_count_sentences(text: str) -> list[str]:
    """件数を読む文: 被害の語を含む文と、被害の語を含む文の近くの「対象は…」の文。

    主張・販売・企業規模・打ち消しの文、CVE を並べる文は除く (``_sentences`` と同じ除外)。
    """
    sents = _SENTENCE.split(text)
    out: list[str] = []
    for i, s in enumerate(sents):
        if (
            _CLAIM_OR_SIZE_WORDS.search(s)
            or _NEGATION_WORDS.search(s)
            or _QUOTE_ONLY.match(s)
            or _CVE_ID.search(s)
        ):
            continue
        has_harm = bool(_HARM_WORDS.search(s))
        follows_harm = bool(_TARGET_LEAD.match(s)) and any(
            _HARM_WORDS.search(prev) for prev in sents[max(0, i - _CONTEXT_SENTENCES) : i]
        )
        if has_harm or follows_harm:
            out.append(s)
    return out


def stated_victim_count(text: str) -> int:
    """本文に書かれた被害の件数の最大値 (書かれていなければ 0)。

    深刻度の軸の「規模」は要約から付けるため、本文の件数が抜ける (正解集の無作為抽出で S3 の
    見逃し 2 件) 一方、件数の無い記事に大きな規模を付ける (規模を根拠の S3 は 20 件中 14 件が誤り)。
    被害の語のある文の、人・記録・アカウントの数だけを数える。ダウンロード数・送金数・送信数・
    ファイル数・攻撃者が主張する件数は被害者の数ではない (基準の文 §4)。

    2026-10-12: 全角数字 (NFKC)、万の後ろの千 (17万7千)、千万・億の組合せ、事故由来の語
    (誤送付・表示)、対象件数、関連記事の見出し行の除外を追加した。

    2026-11-28: 旗 ``VICTIM_COUNT_SCOPED`` で、会員数などの規模の数と、他に件数があるときの
    委託先・運営元の全体の件数を数えない (``src/cti/victim_count_scope.py``)。
    """
    from src.cti import victim_count_scope as vcs

    cleaned = _RELATED_LINE.sub("", unicodedata.normalize("NFKC", text))
    own: list[int] = []
    third: list[int] = []
    legacy = 0
    for sent in _victim_count_sentences(cleaned):
        is_third = vcs.is_third_party_sentence(sent)
        for start, n in _sentence_counts(sent):
            legacy = max(legacy, n)
            if not vcs.is_scale_count(sent, start):
                (third if is_third else own).append(n)
    mode = vcs.mode()
    if mode == vcs.MODE_OFF:
        return legacy
    scoped = vcs.scoped_best(own, third)
    if mode == vcs.MODE_ON:
        return scoped
    if scoped != legacy:
        _log.info("victim_count_scoped", legacy=legacy, scoped=scoped)
    return legacy


def _sentence_counts(sent: str) -> list[tuple[int, int]]:
    """1 文の被害の件数の候補 (数の位置, 値)。"""
    out: list[tuple[int, int]] = []
    for m in _JA_COUNT.finditer(sent):
        if _NOT_VICTIM_AFTER.match(sent[m.end() :]):
            continue
        out.append((m.start(), _ja_number(m.group(1))))
    for m in _EN_COUNT.finditer(sent):
        scale = _EN_COUNT_SCALE.get((m.group(2) or "").lower(), 1.0)
        out.append((m.start(), int(_num(m.group(1)) * scale)))
    return out


#: 影響を受けた「組織」の単位 (日本語は数字の直後、英語は数字の後ろの名詞)
_ORG_UNITS_JA = r"(?:組織|機関|団体|施設|法人|事業者|医療機関|病院|企業|社|店舗|拠点)"
_ORG_COUNT_JA = re.compile(rf"(\d[\d,]*)\s*(万)?\s*{_ORG_UNITS_JA}")
#: 「医療機関最大 787 件」のように単位が先で、数字の後ろが件・社の形
_ORG_COUNT_JA_REV = re.compile(
    r"(?:医療機関|組織|機関|団体|施設|法人|事業者|企業|病院)[^\d。\n]{0,6}(\d[\d,]*)\s*(?:件|社|施設|機関|組織|法人)"
)
_ORG_COUNT_EN = re.compile(
    r"(\d[\d,]*)\s+(?:[a-z-]+\s+){0,2}?(organi[sz]ations|companies|institutions|hospitals|clinics|"
    r"firms|tenants|clients|customers|businesses|agencies|municipalities)",
    re.IGNORECASE,
)
#: 数が会社の規模・実績の説明のとき (「顧客 1 万社超が利用」) は被害の数ではない
_ORG_SCALE_CONTEXT = re.compile(r"(?:顧客|導入|利用|取引|契約|加盟|提携)[^\d。\n]{0,4}$")
_ORG_COUNT_MAX = 100_000  # 桁違い (年・金額の取り違え) を除く


def stated_org_count(text: str) -> int:
    """本文に書かれた「影響を受けた組織の数」の最大値 (書かれていなければ 0、P2 .12)。

    被害の語のある文の、組織・機関・企業などの数だけを数える。顧客数・導入数など会社の規模を
    示す数 (「顧客 1 万社超」) と、個人の数は被害組織の数ではない。
    """
    best = 0
    cleaned = _RELATED_LINE.sub("", unicodedata.normalize("NFKC", text))
    for sent in _victim_count_sentences(cleaned):
        for m in _ORG_COUNT_JA.finditer(sent):
            if _ORG_SCALE_CONTEXT.search(sent[: m.start()]):
                continue
            n = int(_num(m.group(1)) * (1e4 if m.group(2) else 1))
            if n <= _ORG_COUNT_MAX:
                best = max(best, n)
        for m in _ORG_COUNT_JA_REV.finditer(sent):
            best = max(best, min(int(_num(m.group(1))), _ORG_COUNT_MAX))
        for m in _ORG_COUNT_EN.finditer(sent):
            n = int(_num(m.group(1)))
            if n <= _ORG_COUNT_MAX:
                best = max(best, n)
    return best


#: 復旧・再開を伝える見出しの語 (P5)
_RECOVERY_WORDS = re.compile(
    r"再開|復旧(?:し|済|完了)|平常(?:運転|運用|稼働)|通常(?:稼働|運用)|restor|resum|back online",
    re.IGNORECASE,
)
#: 新しい被害の事実、または復旧がまだ終わっていない・復旧の話ではないことを示す見出しの語
#: (復旧・再開の語があっても深刻さを残す)
_NOT_RECOVERY_ONLY_WORDS = re.compile(
    r"新たに|追加|拡大|判明|特定|明らか|調査結果|確認され|増え|増加|流出|漏えい|漏洩|漏れ|被害|侵害|影響|"
    r"困難|長期|未定|未だ|いまだ|継続|停止中|分岐|学ぶ|追跡|繰り返し|"
    r"additional|newly|expanded|more than|leak|exposed|stolen|still|ongoing",
    re.IGNORECASE,
)


_RECOVERY_SUMMARY_V2_ENV = "IMPORTANCE_RECOVERY_SUMMARY_V2"
_RECOVERY_HARM_IMPACTS: frozenset[str] = frozenset({"data_leak", "destructive"})


def recovery_summary_v2_enabled() -> bool:
    """``IMPORTANCE_RECOVERY_SUMMARY_V2`` (既定 ``0``)。``1`` のみ有効。"""
    return os.environ.get(_RECOVERY_SUMMARY_V2_ENV, "0").strip() == "1"


def is_recovery_only(
    title: str,
    *,
    summary: str = "",
    axes: Mapping[str, str] | None = None,
) -> bool:
    """見出しが復旧・再開だけを伝え、新しい被害の事実を含まないか (P5 .12)。空の見出しは False。

    任意引数 ``summary`` を渡すと、要約に新規被害・継続障害の語がある続報を保護する。
    ``axes`` に確認済みの情報流出・破壊的被害がある場合も ``recovery_only`` に落とさない。
    """
    if not title:
        return False
    if not _RECOVERY_WORDS.search(title):
        return False
    text = f"{title}\n{summary}" if summary else title
    if _NOT_RECOVERY_ONLY_WORDS.search(text):
        return False
    return not (
        axes
        and axes.get("confirmation") == "confirmed"
        and axes.get("impact") in _RECOVERY_HARM_IMPACTS
        and summary
    )


def corrected_axes(axes: Mapping[str, str], victim_count: int) -> dict[str, str]:
    """深刻度の軸の「規模」を本文の件数で直す (版 .7)。

    - 本文に被害の件数があれば、それで規模を決める (上げも下げもする)
    - 件数が本文に無いのに 10 万件以上の規模が付いていれば「不明」に戻す (要約からの過大な推定)
    - 攻撃者の主張だけの事案は、件数があっても大きな規模にしない (基準の文 §4)

    正解集 (Opus 5.5) の測定用 250 件で、S3 の適合率 71% → 77%・深刻さの正解率 85% → 89%
    (s21 の軸)。無作為 200 件の見逃し 7 件中 2 件を拾い、新たな誤った S3 は 0 件。
    """
    out = dict(axes)
    if not out:
        return out
    if victim_count:
        out["magnitude"] = magnitude_of(victim_count)
    if out.get("magnitude") in _LARGE_MAGNITUDE and (
        not victim_count or out.get("confirmation") == "claimed_only"
    ):
        out["magnitude"] = "unknown"
    return out


def magnitude_of(count: int) -> str:
    """件数 → 深刻度の軸の「規模」の値。"""
    if count >= MAGNITUDE_1M:
        return "ge_1m"
    if count >= MAGNITUDE_100K:
        return "100k_1m"
    return "1k_100k" if count >= MAGNITUDE_1K else "lt_1k"


#: 記事の主題の CVE とみなす年の幅 (今年と前年)。過去の修正済み CVE への言及を KEV の根拠にしない
SUBJECT_CVE_YEARS = 2
_CVE_YEAR = re.compile(r"^CVE-(\d{4})-", re.IGNORECASE)


def subject_kev(
    cves: Iterable[str],
    kev: frozenset[str],
    year: int,
    *,
    title: str = "",
    summary: str = "",
) -> bool:
    """記事の主題とみなせる新しい CVE が KEV に載っているか。

    正解集 (版 .6) の定め: 記事が触れるだけの古い CVE (既に修正済み) が KEV に載っていても
    S3 にしない。今年と前年の CVE に限ることで近似する。

    ``title`` を渡すと (版 .11) さらに主題に絞る: KEV 掲載の CVE が見出しに出ているか、要約が名指す
    CVE がその 1 つだけのとき。KEV の更新の告知 (複数追加) や、本文に KEV の CVE が出てくるだけの
    記事を外す。``title`` が空なら従来どおり (材料が無い呼び出しの後方互換)。
    """
    recent = [
        c.upper()
        for c in cves
        if (m := _CVE_YEAR.match(c)) and int(m.group(1)) > year - SUBJECT_CVE_YEARS
    ]
    on_kev = [c for c in recent if c in kev]
    if not on_kev or not title:
        return bool(on_kev)
    title_upper = title.upper()
    if any(c in title_upper for c in on_kev):
        return True
    named = set(_CVE_ID.findall(summary.upper()))
    return len(named) == 1 and named <= set(on_kev)
