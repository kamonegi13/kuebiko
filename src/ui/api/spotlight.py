"""PIR Spotlight API (Phase Diamond verify-spotlight)。

GET / POST endpoints:
  GET  /api/v1/spotlight              全 enabled PIR の最新 Spotlight list
  GET  /api/v1/spotlight/{pir_id}     1 PIR の最新 Spotlight (詳細)
  POST /api/v1/spotlight/{pir_id}/regenerate  user 手動 regenerate (主に LLM 比較用)

POST は READ_ONLY middleware で 403 block (readonly instance では generation 不可)。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from src.config_loader import load_app_config
from src.cti.source_basis import compute_source_basis
from src.logging_config import get_logger
from src.pir.evaluator import evaluate_pir_matches
from src.pir.integration import get_pir_config
from src.spotlight.generator import generate_spotlight
from src.spotlight.models import KeyEvent, SpotlightPeriod, SpotlightRecord
from src.storage.run_history import RunHistoryRepository
from src.tools.kev_client import get_kev_cve_set
from src.tools.llm_client import LLMClient, LLMForbiddenModelError, OllamaClient
from src.tools.model_registry import is_override_allowed
from src.tools.model_tiers import STEP_REGISTRY, Step, build_llm_for

_log = get_logger(__name__)

spotlight_api = APIRouter(prefix="/api/v1/spotlight", tags=["spotlight"])

# period_type (生 enum) → UI 表示用の日本語ラベル。
# ⚠ 生 enum を画面へ直接出さない (UI 文言規約)。新しい period を足したらここへ 1 行。
_PERIOD_LABELS: dict[str, str] = {
    "daily": "日次",
    "rolling7": "直近 7 日",
    "weekly": "週次",
    "monthly": "月次",
}
SPOTLIGHT_STALE_HOURS = 48


class SourceBasisView(BaseModel):
    """S1: key event の出典基盤 (信頼度を source メタから決定的に算出)。"""

    confidence: str  # high / medium / low
    best_tier: str  # official / research / news / social / unknown
    source_count: int
    has_official_authority: bool
    social_only: bool
    reason: str


class KeyEventView(KeyEvent):
    """KeyEvent + 出典基盤バッジ (UI/Discord 表示用)。"""

    source_basis: SourceBasisView


class SpotlightSummary(BaseModel):
    """1 件の Spotlight (一覧 + 詳細表示共通)。"""

    pir_id: str
    pir_title: str
    period_type: str
    period_start: str  # ISO
    period_end: str
    headline: str
    outlook: str
    key_events: list[KeyEventView]
    article_count: int
    llm_model: str
    generated_at: str
    # schema 整合 (2026-09-07): 不確実性の明示欄。旧行は空 list。
    caveats: list[str] = []
    unknowns: list[str] = []
    # AN-12: 48 時間超未更新フラグと、詳細取得時の直近 7 日該当件数
    is_stale: bool = False
    matches_in_window: int | None = None


def _enrich_event(
    ev: KeyEvent, repo: RunHistoryRepository, kev_set: frozenset[str]
) -> KeyEventView:
    # S4: key_event は単一 article のため、共有 CVE/actor を持つ別 source を逆引きして
    # 裏取りを機械的に検証する (14 日窓)。「Grok 単独だが同 CVE を CISA が報告」等を検出。
    sb = compute_source_basis(repo, [ev.article_id], kev_set=kev_set, corroborate_window_days=14)
    return KeyEventView(
        **ev.model_dump(),
        source_basis=SourceBasisView(
            confidence=sb.confidence,
            best_tier=sb.best_tier,
            source_count=sb.source_count,
            has_official_authority=sb.has_official_authority,
            social_only=sb.social_only,
            reason=sb.reason,
        ),
    )


def _is_stale(generated_at: datetime, *, now: datetime | None = None) -> bool:
    ref = datetime.now(UTC) if now is None else now.astimezone(UTC)
    gen = generated_at if generated_at.tzinfo is not None else generated_at.replace(tzinfo=UTC)
    return (ref - gen) > timedelta(hours=SPOTLIGHT_STALE_HOURS)


def _record_to_summary(
    rec: SpotlightRecord,
    repo: RunHistoryRepository,
    kev_set: frozenset[str],
    *,
    now: datetime | None = None,
    matches_in_window: int | None = None,
) -> SpotlightSummary:
    return SpotlightSummary(
        pir_id=rec.pir_id,
        pir_title=rec.pir_title,
        period_type=rec.period_type,
        period_start=rec.period_start.isoformat(),
        period_end=rec.period_end.isoformat(),
        headline=rec.headline,
        outlook=rec.outlook,
        key_events=[_enrich_event(ev, repo, kev_set) for ev in rec.key_events],
        article_count=rec.article_count,
        llm_model=rec.llm_model,
        generated_at=rec.generated_at.isoformat(),
        caveats=list(rec.caveats),
        unknowns=list(rec.unknowns),
        is_stale=_is_stale(rec.generated_at, now=now),
        matches_in_window=matches_in_window,
    )


class SpotlightListResponse(BaseModel):
    period_type: str
    items: list[SpotlightSummary]


@spotlight_api.get("", response_model=SpotlightListResponse)
# 既定は rolling7 (毎日作り直す直近 7 日)。週次は最大 7 日古いので既定に据えない。
def list_spotlights(period_type: SpotlightPeriod = "rolling7") -> SpotlightListResponse:
    """全 PIR の最新 Spotlight を取得 (UI 一覧用)。"""
    repo = RunHistoryRepository()
    kev_set = get_kev_cve_set()
    records = repo.list_all_latest_spotlights(period_type=period_type)
    return SpotlightListResponse(
        period_type=period_type,
        items=[_record_to_summary(r, repo, kev_set) for r in records],
    )


@spotlight_api.get("/{pir_id}", response_model=SpotlightSummary)
def get_spotlight(pir_id: str, period_type: SpotlightPeriod = "weekly") -> SpotlightSummary:
    """個別 PIR の最新 Spotlight (詳細画面用)。"""
    repo = RunHistoryRepository()
    rec = repo.get_latest_spotlight(pir_id=pir_id, period_type=period_type)
    if rec is None:
        raise HTTPException(
            status_code=404, detail="この PIR のスポットライトはまだ生成されていません"
        )
    now = datetime.now(UTC)
    matches_in_window: int | None = None
    if _is_stale(rec.generated_at, now=now):
        try:
            pir = get_pir_config().find(pir_id)
            if pir is not None:
                matches_in_window = len(evaluate_pir_matches(pir, lookback_hours=168, limit=5000))
        except Exception as exc:  # noqa: BLE001 — 補助指標の失敗で詳細表示を落とさない
            _log.warning(
                "spotlight_stale_match_count_failed", pir_id=pir_id, error=type(exc).__name__
            )
    return _record_to_summary(
        rec, repo, get_kev_cve_set(), now=now, matches_in_window=matches_in_window
    )


class RegenerateRequest(BaseModel):
    period_type: SpotlightPeriod = "weekly"
    # LLM model override (None なら Step.PIR_SPOTLIGHT のティア割当を使う)
    model: str | None = None


@spotlight_api.post("/{pir_id}/regenerate", response_model=SpotlightSummary)
async def regenerate_spotlight(pir_id: str, req: RegenerateRequest) -> SpotlightSummary:
    """1 PIR の Spotlight を即時 regenerate (主に LLM 比較 / debug 用)。"""
    # 取得元はジョブ側 (src/spotlight/runner.py) と同じ DB 正。片方だけ seed に戻さない。
    pir_cfg = get_pir_config()
    pir = pir_cfg.find(pir_id)
    if pir is None:
        raise HTTPException(status_code=404, detail=f"PIR が見つかりません: {pir_id}")

    app_cfg = load_app_config()
    # 既定は PIR spotlight ティア (fast)。req.model は A/B 比較用の明示 override
    # (compare_spotlight_models.py 経由)。override も whitelist を必ず通す (§4 防御)。
    if req.model:
        if not is_override_allowed(req.model):
            raise HTTPException(status_code=400, detail=f"未登録のモデルです: {req.model}")
        try:
            # 両分岐 (明示 override / ティア既定) が満たす共通インタフェースで受ける。
            # else 側の build_llm_for は LLMClient を返すため OllamaClient 注釈だと不一致。
            llm: LLMClient = OllamaClient(
                base_url=app_cfg.ollama_base_url,
                model=req.model,
                timeout_seconds=STEP_REGISTRY[Step.PIR_SPOTLIGHT].timeout_seconds,
            )
        except LLMForbiddenModelError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
    else:
        llm = build_llm_for(Step.PIR_SPOTLIGHT, app_cfg)
    record = await generate_spotlight(pir, llm=llm, period_type=req.period_type)
    if record is None:
        period_label = _PERIOD_LABELS.get(req.period_type, req.period_type)
        raise HTTPException(
            status_code=400,
            detail=f"対象記事が無いか生成に失敗しました ({period_label})",
        )
    repo = RunHistoryRepository()
    repo.upsert_pir_spotlight(record)
    return _record_to_summary(record, repo, get_kev_cve_set())
