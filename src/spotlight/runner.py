"""PIR Spotlight pipeline runner。

config/delivery/pir.yaml の spotlight.enabled=true な PIR each に対して narrative 生成、
pir_spotlight 表に UPSERT。weekly cron / 手動 trigger 共通 entrypoint。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.assessment.context import build_assessment_context
from src.logging_config import get_logger
from src.pir.integration import get_pir_config
from src.pir.models import Pir
from src.spotlight.generator import _resolve_period, generate_spotlight
from src.spotlight.models import SpotlightPeriod
from src.storage.run_history import RunHistoryRepository
from src.tools import env
from src.tools.llm_client import LLMClient

_log = get_logger(__name__)
_WEEKLY_FORCE_REFRESH_DAYS = 7


def _diff_skip_enabled() -> bool:
    """Phase 1-15c: ``SPOTLIGHT_DIFF_SKIP=1`` で前回以降に新規一致 0 件の PIR をスキップ。"""
    return env.flag("SPOTLIGHT_DIFF_SKIP", "0").strip().lower() in ("1", "true", "yes", "on")


def _has_new_pir_activity(repo: RunHistoryRepository | None, pir_id: str, since: datetime) -> bool:
    """``since`` 以降に当該 PIR へ新規一致した記事が 1 件以上あるか (失敗時は True で安全側)。"""
    if repo is None:
        return True
    try:
        with repo._connect() as conn:  # noqa: SLF001
            row = conn.execute(
                "SELECT 1 FROM article_entities e "
                "JOIN articles a ON a.article_id = e.article_id "
                "WHERE e.entity_type = 'pir' AND e.value = ? AND a.created_at > ? LIMIT 1",
                (pir_id, since.isoformat()),
            ).fetchone()
        return row is not None
    except Exception:  # noqa: BLE001
        return True


@dataclass(frozen=True)
class SpotlightRunResult:
    """1 回の spotlight run の集計結果。"""

    generated: list[str] = field(default_factory=list)  # 生成成功 PIR id
    skipped_no_matches: list[str] = field(default_factory=list)  # 該当記事不足
    skipped_disabled: list[str] = field(default_factory=list)  # spotlight 無効
    skipped_unchanged: list[str] = field(default_factory=list)  # 前回以降に新規一致なし
    errors: list[str] = field(default_factory=list)  # PIR id + error 詳細


_NEVER_GENERATED = datetime.min.replace(tzinfo=UTC)


def order_by_staleness(
    candidates: list[Pir], generated_at_by_pir: dict[str, datetime]
) -> list[Pir]:
    """更新が最も古い PIR から先に処理する順へ並べる (新しい list を返す純粋関数)。

    ⚠ 2026-10-24: 全体の上限 (1800 秒) に対し 1 run が 1500〜1800 秒かかるため、固定順だと
    打ち切りのたびに**末尾の同じ PIR だけ**が更新されず滞留した (実測: 10-23 に 4 件が
    前日の内容のまま)。古い順なら打ち切られても次の run が取りこぼし分から始まる。
    未生成は最優先。同順位は元の順 (sorted は安定)。
    """
    return sorted(
        candidates,
        key=lambda p: generated_at_by_pir.get(p.id, _NEVER_GENERATED),
    )


def _load_generated_at(repo: RunHistoryRepository | None, period_type: str) -> dict[str, datetime]:
    """PIR ごとの最新生成時刻。取得失敗は固定順への縮退 (空 dict) で run を止めない。"""
    if repo is None:
        return {}
    try:
        rows = repo.list_all_latest_spotlights(period_type=period_type)
    except Exception as e:  # noqa: BLE001
        _log.warning("spotlight_staleness_lookup_failed", error=str(e))
        return {}
    return {
        r.pir_id: r.generated_at if r.generated_at.tzinfo else r.generated_at.replace(tzinfo=UTC)
        for r in rows
    }


async def run_pir_spotlights(
    *,
    llm: LLMClient,
    repo: RunHistoryRepository | None = None,
    period_type: SpotlightPeriod = "weekly",
    target_pir_ids: list[str] | None = None,
    now: datetime | None = None,
) -> SpotlightRunResult:
    """Spotlight pipeline 本体。

    Args:
        llm: LLM client (``build_llm_for(Step.PIR_SPOTLIGHT, ...)`` で組む)
        repo: 永続化用、None なら dry-run
        period_type: 生成 window (daily/weekly/monthly)
        target_pir_ids: 対象 PIR id list (None なら spotlight.enabled=true 全件)
        now: 期間計算の基準時刻 (テスト用、None で現時刻)

    Returns:
        SpotlightRunResult
    """
    # ⚠ **実行時 SSoT は DB** (config_store)。seed の yaml を直読みすると UI/DB で
    # 広げた spotlight.enabled が届かない — 2026-08-30 に 20 件へ広げたのに
    # yaml のままの 5 件しか回っていなかった。
    cfg = get_pir_config()
    candidates: list[Pir] = []
    for p in cfg.priorities:
        if target_pir_ids is not None:
            if p.id not in target_pir_ids:
                continue
        else:
            if not p.spotlight.enabled:
                continue
        candidates.append(p)
    generated_at_by_pir = _load_generated_at(repo, period_type)
    candidates = order_by_staleness(candidates, generated_at_by_pir)

    _log.info(
        "spotlight_run_start",
        period_type=period_type,
        candidates=len(candidates),
        model=llm.model,
    )

    generated: list[str] = []
    skipped_no_matches: list[str] = []
    skipped_disabled: list[str] = []
    skipped_unchanged: list[str] = []
    errors: list[str] = []

    # 状態中心: 横断 assessment (国家相関/forecast/鮮度) を 1 run 1 回だけ構築し全 PIR で共有
    # (出力中心の独立再導出を排除)。窓は spotlight の対象期間と一致させる (時間軸の混在を避ける)。
    start, end, _ = _resolve_period(period_type, now)
    lookback_hours = int((end - start).total_seconds() / 3600)
    assessment = build_assessment_context(
        nation_window_days=max(1, round(lookback_hours / 24)),
        freshness_lookback_hours=lookback_hours,
        db_path=Path("data/run_history.db"),
    )

    now_utc = (
        (now.astimezone(UTC) if now.tzinfo else now.replace(tzinfo=UTC))
        if now is not None
        else datetime.now(UTC)
    )
    use_diff_skip = _diff_skip_enabled() and target_pir_ids is None

    for pir in candidates:
        if not pir.enabled:
            skipped_disabled.append(pir.id)
            continue
        if use_diff_skip:
            last_gen = generated_at_by_pir.get(pir.id)
            if (
                last_gen is not None
                and (now_utc - last_gen) < timedelta(days=_WEEKLY_FORCE_REFRESH_DAYS)
                and not _has_new_pir_activity(repo, pir.id, last_gen)
            ):
                skipped_unchanged.append(pir.id)
                continue
        try:
            record = await generate_spotlight(
                pir, llm=llm, period_type=period_type, now=now, assessment=assessment
            )
            if record is None:
                skipped_no_matches.append(pir.id)
                continue
            if repo is not None:
                repo.upsert_pir_spotlight(record)
            generated.append(pir.id)
        except Exception as e:  # noqa: BLE001
            err_msg = f"{pir.id}: {type(e).__name__}: {e}"
            errors.append(err_msg)
            _log.error("spotlight_pir_failed", pir_id=pir.id, error=str(e))

    _log.info(
        "spotlight_run_complete",
        generated=len(generated),
        skipped_no_matches=len(skipped_no_matches),
        skipped_disabled=len(skipped_disabled),
        skipped_unchanged=len(skipped_unchanged),
        errors=len(errors),
    )

    return SpotlightRunResult(
        generated=generated,
        skipped_no_matches=skipped_no_matches,
        skipped_disabled=skipped_disabled,
        skipped_unchanged=skipped_unchanged,
        errors=errors,
    )
