"""V2 の vuln (push) の規則に足す 2 つの根拠 (``VULN_EXTRA_BASIS``、2026-11-29 利用者判断 4)。

利用者判断 (11-29): 次の 2 つは alert ではなく **vuln (push)** に送る (関連性を問わない):

- (i) ``distribution_compromise``: 広く使われる製品・配布経路の汚染 (正規の配布経路から悪性版)。
  ``importance_v2.derive_severity`` が既に S3 / basis=distribution_compromise を付けるが、
  V2.vuln の basis (kev / exploited / exploited_product) に入っておらず、関連性が無いと
  watch (push なし) に落ちていた (docs/alert_miss_analysis.md §6 D2)
- (ii) ``state_campaign_wide``: 国家系のキャンペーンで、標的が重要インフラでないもの。
  ``derive_severity`` に対応する basis は無い (国家系の S3 は ``state_on_critical`` =
  重要インフラの標的だけ、``malware_state_wide`` は category=malware だけ)。
  そこで**深刻さの導出は変えず**、配信の規則の側に次の狭い条件を置く (同 §6 D3 / §2 C8):
  深刻さが付いている (非サイバー・派生・復旧だけ・軸なしは外す) ∧ 軸の
  ``actor == state`` ∧ ``scope`` が広い (multi_org_or_provider / sector_wide / national) ∧
  ``confirmation == confirmed`` ∧ ``impact`` が実際の被害 (unauthorized_access /
  data_exposure / disruption / destructive) ∧ 標的が重要インフラでない
  (``importance_v2.is_critical_target_value``、P7 と同じ線)。

- (iii) ``state_on_critical_harm`` (12-03): 国家系が重要インフラ (政府・防衛を含む P7 の線) を
  標的にした S3 (``severity_basis == state_on_critical``) で、軸が ``confirmed`` かつ実際の被害。
  S3 でも関連性が無いと V2.alert に届かず watch に落ちていた (直近 21 日で約 20 件) ため、
  (ii) の重要インフラ版として vuln へ。分類は ``derive_severity`` の basis をそのまま使う。

12-03 の絞り込み (新しい語彙は作らず既存の信号だけを再利用):

- 法執行の発表 (``law_enforcement_gate.has_law_enforcement_keyword``) は国家系の 2 つ (ii)(iii)
  から外す (押収・摘発の発表は alert と同じく読む記事で push しない)
- まとめ・日報 (``roundup_detector.is_roundup`` / ``is_roundup_article``) は 3 つすべてから外す
- 配布経路の汚染で軸の impact が none / attempted (被害の記載なし: 研究・阻止) は外す

どれも basis が既に V2.vuln に入る記事 (kev / exploited / exploited_product) には付けない。
規則は ``src/cti/routing_v2.M3B_RULES`` の ``V2.vuln_extra`` (V2.alert・V2.vuln の後、
V2.japan_watch の前)。first-match なので、S3 ∧ 関連性ありは従来どおり alert が先に取る。
(ii) は japan_watch (日本が標的・被害) より前に評価されるため、該当すれば vuln (push) に移る。

旗 ``VULN_EXTRA_BASIS`` (コードの既定 0):

- ``0``: routing の property ``vuln_extra_basis`` は常に空 (規則は一致しない = 従来と同一)
- ``shadow``: property は空のまま。該当する記事をログ ``vuln_extra_basis_shadow``
  (記事 id・根拠・今の channel・規則が入った場合の channel) に出す
- ``1``: property に根拠を入れる。**本番の配信のルールセットは DB (config_store,
  key=routing_rules)** なので、``V2.vuln_extra`` を DB のルールセットにも足さないと効かない
  (``scripts/apply_m3b_routing_rules.py --apply`` が M3B_RULES をそのまま新しい版として保存する)。
  旗が 0 / shadow の間は DB に規則があっても一致しない
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from src.cti.importance_v2 import HARMED_IMPACTS, WIDE_SCOPES, is_critical_target_value
from src.cti.law_enforcement_gate import has_law_enforcement_keyword
from src.cti.roundup_detector import is_roundup, is_roundup_article

VULN_EXTRA_BASIS_ENV = "VULN_EXTRA_BASIS"
SHADOW_EVENT = "vuln_extra_basis_shadow"

BASIS_DISTRIBUTION = "distribution_compromise"
BASIS_STATE_CAMPAIGN = "state_campaign_wide"
BASIS_STATE_CRITICAL = "state_on_critical_harm"
_RESEARCH_ARTICLE_TYPE = "research"
EXTRA_BASES: tuple[str, ...] = (BASIS_DISTRIBUTION, BASIS_STATE_CAMPAIGN, BASIS_STATE_CRITICAL)

#: 配布経路の汚染でも被害の記載がない impact (阻止・研究。importance_v2 の軸の値)
_NO_VICTIM_IMPACTS: frozenset[str] = frozenset({"none", "attempted"})
_STATE_CRITICAL_SEVERITY_BASIS = "state_on_critical"

#: V2.vuln が既に拾う basis (``routing_v2.M3B_RULES`` の V2.vuln と同じ値)
VULN_RULE_BASES: frozenset[str] = frozenset({"kev", "exploited", "exploited_product"})


def mode() -> str:
    """``0`` / ``shadow`` / ``1`` (不明な値は 0)。"""
    raw = os.environ.get(VULN_EXTRA_BASIS_ENV, "0").strip().lower()
    if raw in ("1", "on", "true"):
        return "1"
    return "shadow" if raw == "shadow" else "0"


def _text(value: object) -> str:
    if value is None:
        return ""
    return str(getattr(value, "value", value)).strip().lower()


def _is_state_campaign_wide(axes: Mapping[str, object], victim_sector: str) -> bool:
    return (
        _text(axes.get("actor")) == "state"
        and _text(axes.get("scope")) in WIDE_SCOPES
        and _text(axes.get("confirmation")) == "confirmed"
        and _text(axes.get("impact")) in HARMED_IMPACTS
        and not is_critical_target_value(_text(axes.get("target")), victim_sector)
    )


def _is_state_critical_harm(axes: Mapping[str, object]) -> bool:
    return (
        _text(axes.get("confirmation")) == "confirmed"
        and _text(axes.get("impact")) in HARMED_IMPACTS
    )


def extra_vuln_basis(
    *,
    severity: str | None,
    severity_basis: str,
    axes: Mapping[str, object] | None,
    victim_sector: str,
    title: str = "",
    summary: str = "",
    article_type: str = "",
    category: str = "",
) -> str:
    """vuln に足す根拠 (``EXTRA_BASES`` のどれか) を返す。当たらなければ空 (純粋関数)。"""
    if not severity or severity_basis in VULN_RULE_BASES:
        return ""
    if is_roundup_article(title, category=category) or is_roundup(
        title, llm_article_type=article_type, category=category
    ):
        return ""
    axes_map: Mapping[str, object] = axes if isinstance(axes, Mapping) else {}
    if severity_basis == BASIS_DISTRIBUTION:
        no_victim = _text(axes_map.get("impact")) in _NO_VICTIM_IMPACTS
        return "" if no_victim else BASIS_DISTRIBUTION
    if not axes_map or has_law_enforcement_keyword(title, summary):
        return ""
    if _is_state_campaign_wide(axes_map, victim_sector or ""):
        return BASIS_STATE_CAMPAIGN
    # 解析レポート型の研究記事は即時の通知に向かない (過去の活動のまとめが多い。12-03 利用者判断)
    if (
        severity_basis == _STATE_CRITICAL_SEVERITY_BASIS
        and article_type.strip().lower() != _RESEARCH_ARTICLE_TYPE
        and _is_state_critical_harm(axes_map)
    ):
        return BASIS_STATE_CRITICAL
    return ""


__all__ = [
    "BASIS_DISTRIBUTION",
    "BASIS_STATE_CAMPAIGN",
    "BASIS_STATE_CRITICAL",
    "EXTRA_BASES",
    "SHADOW_EVENT",
    "VULN_EXTRA_BASIS_ENV",
    "VULN_RULE_BASES",
    "extra_vuln_basis",
    "mode",
]
