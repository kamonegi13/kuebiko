"""P4-02a: C1〜C7 消費者の ``article_victims`` shadow 投影と比較ログ。

設計: docs/design/north_star_master/03_detail_phase2_3_4_models_and_convergence.md §3.1
- 波 1 (C1〜C7) の各判定を ``article_victims`` の ``role='subject'`` 行のみから純粋計算し、
  現行レガシー経路の出力と shadow 比較して構造化ログ (``article_victims_c1_c7_shadow``) に記録する。
- **独立安全網卒業条件**: C1 が ``article_victims`` 単独で直近 30 日の E1 型事案
  (委託先・顧客のみの言及で主題被害者なし) を誤報 0 件で止められることを実証した後にのみ、
  ``P4-02b`` で ``SUBJECT_HARM_GATE`` を 10 項目削除で卒業する。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from src.cti.victim_record import is_harm_confirmed_fields
from src.logging_config import get_logger
from src.storage.article_victims_store import ArticleVictimRow

_log = get_logger(__name__)

_NUM_RE = re.compile(r"([0-9][0-9,\.]*)\s*(万|億|k|m|million|thousand)?", re.IGNORECASE)
_UNIT_MULT: dict[str, float] = {
    "万": 1e4,
    "億": 1e8,
    "k": 1e3,
    "thousand": 1e3,
    "m": 1e6,
    "million": 1e6,
}


@dataclass(frozen=True)
class VictimC1ToC7Projection:
    """``article_victims`` の ``role='subject'`` 行から導出した C1〜C7 の統一ビュー。"""

    #: C1: 日本の主題被害者が確認済み (confirmed / access_confirmed) か
    c1_jp_urgent_eligible: bool
    #: C2: レーン B 即時速報対象になり得る確認済み主題被害者が居るか
    c2_v2_alert_subject_confirmed: bool
    #: C4: 日本関連 (主題被害者の country_resolved == 'JP')
    c4_japan_subject: bool
    #: C5: 主題被害者の最大明示件数 (count_expr から解析、無ければ 0)
    c5_stated_victim_count: int
    #: C6: 主題被害者の解決済み国コード集合 (重複排除・昇順)
    c6_victim_countries: tuple[str, ...]
    #: C7: 主題被害者の解決済みセクタ集合 + 日本重要インフラ該当フラグ
    c7_victim_sectors: tuple[str, ...]
    c7_jp_ci_hit: bool
    #: E1 抑止判定: 行は存在するが subject 行が 0 件 (supplier/customer/other のみ)
    e1_non_subject_only: bool


@dataclass(frozen=True)
class LegacyC1ToC7Snapshot:
    """比較対象の現行レガシー出力 (C1〜C7)。"""

    c1_jp_urgent_eligible: bool = False
    c2_v2_alert_subject_confirmed: bool = False
    c4_japan_subject: bool = False
    c5_stated_victim_count: int = 0
    c6_victim_country: str | None = None
    c7_victim_sector: str | None = None
    c7_jp_ci_hit: bool = False


@dataclass(frozen=True)
class ShadowDiffReport:
    """1 記事分の C1〜C7 shadow 比較結果。"""

    article_id: str
    projection: VictimC1ToC7Projection
    diffs: tuple[str, ...]
    #: レガシーが C1=True なのに article_victims が E1 (non_subject_only) で抑止した件
    e1_suppressed_legacy_alert: bool

    @property
    def matched(self) -> bool:
        return len(self.diffs) == 0


def parse_count_expr(expr: str | None) -> int:
    """``count_expr`` (例: ``'約12万人'``, ``'50,000 accounts'``) から最大件数を整数で返す。"""
    if not expr or not expr.strip():
        return 0
    best = 0
    for m in _NUM_RE.finditer(expr):
        raw_num = m.group(1).replace(",", "")
        unit = (m.group(2) or "").lower()
        try:
            val = float(raw_num) * _UNIT_MULT.get(unit, 1.0)
        except ValueError:
            continue
        if val > best:
            best = int(round(val))
    return best


def _effective_country(r: ArticleVictimRow) -> str:
    val = (r.country_resolved or r.country_llm or "").strip().upper()
    return val if len(val) == 2 and val.isalpha() else ""


def _effective_sector(r: ArticleVictimRow) -> str:
    return (r.sector_resolved or r.sector_llm or "").strip().lower()


def project_c1_c7(rows: Sequence[ArticleVictimRow]) -> VictimC1ToC7Projection:
    """``article_victims`` 行群から C1〜C7 の統一投影を純粋計算する。"""
    subjects = [r for r in rows if r.role == "subject"]
    non_subject_only = bool(rows) and not subjects

    countries = tuple(sorted({c for r in subjects if (c := _effective_country(r))}))
    sectors = tuple(sorted({s for r in subjects if (s := _effective_sector(r))}))

    confirmed_subjects = [
        r
        for r in subjects
        if is_harm_confirmed_fields(
            access_confirmed=r.access_confirmed,
            confirmation=r.confirmation,
            impact=r.impact,
        )
    ]
    jp_subjects = [r for r in subjects if _effective_country(r) == "JP"]
    jp_confirmed = [
        r
        for r in jp_subjects
        if is_harm_confirmed_fields(
            access_confirmed=r.access_confirmed,
            confirmation=r.confirmation,
            impact=r.impact,
        )
    ]
    jp_ci = any(r.is_critical_infra for r in jp_subjects)
    max_count = max((parse_count_expr(r.count_expr) for r in subjects), default=0)

    return VictimC1ToC7Projection(
        c1_jp_urgent_eligible=bool(jp_confirmed),
        c2_v2_alert_subject_confirmed=bool(confirmed_subjects),
        c4_japan_subject=bool(jp_subjects),
        c5_stated_victim_count=max_count,
        c6_victim_countries=countries,
        c7_victim_sectors=sectors,
        c7_jp_ci_hit=jp_ci,
        e1_non_subject_only=non_subject_only,
    )


def compare_c1_c7_shadow(
    article_id: str,
    rows: Sequence[ArticleVictimRow],
    legacy: LegacyC1ToC7Snapshot,
    *,
    emit_log: bool = True,
) -> ShadowDiffReport:
    """``article_victims`` 投影とレガシー C1〜C7 を比較し、差分があれば構造化ログへ記録する。"""
    proj = project_c1_c7(rows)
    diffs: list[str] = []
    if proj.c1_jp_urgent_eligible != legacy.c1_jp_urgent_eligible:
        diffs.append("c1_jp_urgent")
    if proj.c2_v2_alert_subject_confirmed != legacy.c2_v2_alert_subject_confirmed:
        diffs.append("c2_v2_alert")
    if proj.c4_japan_subject != legacy.c4_japan_subject:
        diffs.append("c4_japan_subject")
    if (proj.c5_stated_victim_count > 0) != (legacy.c5_stated_victim_count > 0):
        diffs.append("c5_stated_victim_count")
    leg_cc = (legacy.c6_victim_country or "").strip().upper()
    if (leg_cc and leg_cc not in proj.c6_victim_countries) or (
        not leg_cc and proj.c6_victim_countries
    ):
        diffs.append("c6_victim_country")
    leg_sec = (legacy.c7_victim_sector or "").strip().lower()
    if leg_sec and leg_sec not in proj.c7_victim_sectors:
        diffs.append("c7_victim_sector")
    if proj.c7_jp_ci_hit != legacy.c7_jp_ci_hit:
        diffs.append("c7_jp_ci_hit")

    e1_suppressed = legacy.c1_jp_urgent_eligible and proj.e1_non_subject_only
    report = ShadowDiffReport(
        article_id=article_id,
        projection=proj,
        diffs=tuple(diffs),
        e1_suppressed_legacy_alert=e1_suppressed,
    )
    if emit_log:
        _log.info(
            "article_victims_c1_c7_shadow",
            article_id=article_id,
            rows=len(rows),
            matched=report.matched,
            diffs=list(report.diffs),
            e1_non_subject_only=proj.e1_non_subject_only,
            e1_suppressed_legacy_alert=e1_suppressed,
            c1_proj=proj.c1_jp_urgent_eligible,
            c1_legacy=legacy.c1_jp_urgent_eligible,
        )
    return report


def evaluate_article_victims_shadow(
    repo: Any,
    article_id: str,
    legacy: LegacyC1ToC7Snapshot,
    *,
    emit_log: bool = True,
) -> ShadowDiffReport:
    """DB の ``article_victims`` を読んで ``compare_c1_c7_shadow`` を実行する。"""
    from src.storage.article_victims_store import list_article_victims

    rows = list_article_victims(repo, article_id)
    return compare_c1_c7_shadow(article_id, rows, legacy, emit_log=emit_log)


__all__ = [
    "LegacyC1ToC7Snapshot",
    "ShadowDiffReport",
    "VictimC1ToC7Projection",
    "compare_c1_c7_shadow",
    "evaluate_article_victims_shadow",
    "parse_count_expr",
    "project_c1_c7",
]
