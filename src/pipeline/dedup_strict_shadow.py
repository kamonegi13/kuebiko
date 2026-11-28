"""配信直前の重複判定の厳格化の影の記録 (2026-11-28、``src/cti/dedup_strict.py``)。

旗 ``DEDUP_VICTIM_PRIMARY`` / ``DEDUP_ROOT_DELIVERED`` が ``shadow`` のとき、本番と同じ材料で
厳格な組のゲートをもう 1 回当て、判定が違えばログ ``dedup_strict_shadow`` に出す
(本番の判定は不変)。
同じ run の鍵は写しを使い (本番の写像を汚さない)、根の厳格化を含む組では同じ run で抑止された
記事が登録した鍵を写しから外す。失敗は握る。

当て直しの間は各層のログ (``*_dedup_skipped``・``content_dedup_match`` と
``DEDUP_VICTIM_ORG_V2`` / ``DEDUP_CVE_SET`` の影の記録) を ``quiet_dedup_logs`` で出さない —
本番の判定のログと二重にならず、shadow_events の件数も本番の 1 回分だけになる。
v2 / CVE 群の旗は本番と同じ値のまま当て直すので、この記録は「本番の構成に厳格化を足した差」。
"""

from __future__ import annotations

from typing import Any

from src.cti.dedup_strict import DedupStrictOptions, quiet_dedup_logs
from src.cti.identity_dedup import DedupGateResult, SeenRoots, check_pre_post_dedup
from src.logging_config import get_logger

_log = get_logger(__name__)


def _layer(result: DedupGateResult | None) -> str:
    if result is None:
        return ""
    return result.failure_reason.split(":", 1)[0].strip()


def _copy_seen(seen: SeenRoots, suppressed: set[str], *, drop_suppressed: bool) -> SeenRoots:
    if not isinstance(seen, dict):
        return set(seen)
    if not drop_suppressed:
        return dict(seen)
    return {k: v for k, v in seen.items() if v not in suppressed}


def _copy_sets(
    seen_sets: list[tuple[str, frozenset[str]]] | None,
    suppressed: set[str],
    *,
    drop_suppressed: bool,
) -> list[tuple[str, frozenset[str]]] | None:
    if seen_sets is None:
        return None
    if not drop_suppressed:
        return list(seen_sets)
    return [(root, cves) for root, cves in seen_sets if root not in suppressed]


def record_dedup_strict_shadow(
    *,
    options: DedupStrictOptions | None,
    production: DedupGateResult | None,
    msg: Any,
    art_id: str,
    channel: str,
    dedup_repo: Any,
    article: Any,
    seen_keys: SeenRoots,
    seen_cves: SeenRoots,
    suppressed_in_run: set[str],
    seen_victim_orgs: SeenRoots | None = None,
    seen_cve_sets: list[tuple[str, frozenset[str]]] | None = None,
) -> None:
    """厳格な組の判定を計算し、本番と違えば記録する。``options`` が None なら何もしない。"""
    if options is None or dedup_repo is None:
        return
    drop = options.root_delivered
    try:
        with quiet_dedup_logs():
            strict = check_pre_post_dedup(
                msg=msg,
                art_id=art_id,
                channel=channel,
                dedup_repo=dedup_repo,
                article=article,
                cross_channel_seen_keys=_copy_seen(
                    seen_keys, suppressed_in_run, drop_suppressed=drop
                ),
                cross_channel_seen_cves=_copy_seen(
                    seen_cves, suppressed_in_run, drop_suppressed=drop
                ),
                seen_victim_orgs=(
                    None
                    if seen_victim_orgs is None
                    else _copy_seen(seen_victim_orgs, suppressed_in_run, drop_suppressed=drop)
                ),
                seen_cve_sets=_copy_sets(seen_cve_sets, suppressed_in_run, drop_suppressed=drop),
                options=options,
            )
    except Exception as e:  # noqa: BLE001 — 影の計算の失敗で配信を止めない
        _log.warning("dedup_strict_shadow_failed", article_id=art_id, error=type(e).__name__)
        return
    both_pass = production is None and strict is None
    same_root = (
        production is not None
        and strict is not None
        and production.prior_article_id == strict.prior_article_id
    )
    if both_pass or same_root:
        return
    _log.info(
        "dedup_strict_shadow",
        article_id=art_id,
        channel=channel,
        old_layer=_layer(production),
        old_prior=production.prior_article_id if production else None,
        new_layer=_layer(strict),
        new_prior=strict.prior_article_id if strict else None,
        would_release=production is not None and strict is None,
        root_delivered=options.root_delivered,
        victim_primary=options.victim_primary,
    )


__all__ = ["record_dedup_strict_shadow"]
