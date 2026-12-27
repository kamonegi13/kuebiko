"""パターンごとの件数の 1 文を組み立てる (overall_render の「内訳:」行で使用)。

旧 ``SYNTHESIS_HEADLINE_PATTERN`` (見出し先頭に件数を置く案) は利用者の要件と逆向きのため
撤去済み。``count_sentence`` のみ ``overall_render.py`` が再利用する。
"""

from __future__ import annotations

from src.synthesis.grounded.patterns import PatternPlan, region_label


def count_sentence(plan: PatternPlan) -> str:
    """パターンごとの件数の 1 文 (パターンが無ければ空)。注目・そのほかは件数だけ添える。"""
    if not plan.patterns:
        return ""
    parts = [
        f"{region_label(p.region, p.kind_label)} {p.count} 件"
        + (f" (うち S3 {p.s3_count})" if p.s3_count else "")
        for p in plan.patterns
    ]
    if plan.notable:
        parts.append(f"単独の重い事案 {len(plan.notable)} 件")
    if plan.rest:
        parts.append(f"そのほか {len(plan.rest)} 件")
    return "、".join(parts) + "。"
