"""記事フィルタ群: dedup / triage / thin-body prefetch / semantic dedup (src.main から分割)。"""

from __future__ import annotations

import asyncio
import os
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import urlparse

from src.config_loader import AppConfig
from src.cti.ingest_relevance import (
    geo_theatre_hint_mode,
    geo_theatre_reasons,
    ingest_relevance_hint,
)
from src.grok.report_url import is_grok_report_url
from src.logging_config import get_logger
from src.pipeline import dedup_periodic
from src.pipeline.geo_rescue_reuse import CachedRescue
from src.pipeline.geo_rescue_reuse import open_cache as open_rescue_cache
from src.pipeline.geo_rescue_reuse import reuse_mode as rescue_reuse_mode
from src.pipeline.geo_rescue_reuse_glue import record_rescue_decision, rescue_decision_key
from src.pipeline.geo_rescue_shadow import GeoRescueCandidate
from src.pipeline.geo_rescue_v2 import V2Outcome, decide_v2, geo_rescue_v2_mode
from src.pipeline.geo_rescue_v2 import log_outcome as log_v2_outcome
from src.pipeline.grok_convert import _is_grok_article
from src.pipeline.loop_priority import (
    Candidate,
    CarryoverStore,
    defer_mode,
    log_defer_shadow,
    log_priority_shadow,
    priority_mode,
    url_key,
)
from src.pipeline.triage_material import (
    blocked_material_mode,
    mark_no_material,
    material_for_triage,
)
from src.pipeline.triage_reuse import decision_key, open_cache, reuse_mode
from src.storage.repo_triage_rejections import TriageRejectionRow
from src.storage.repo_triage_shadow import TriageShadowRow
from src.storage.run_history import RunHistoryRepository
from src.tools.article_model import Article
from src.tools.block_page import is_block_page
from src.tools.content_extractor import ContentExtractor, check_extracted_identity
from src.tools.embedding_client import EmbeddingClient, EmbeddingError
from src.tools.llm_client import LLMClient
from src.tools.text_utils import strip_html as _strip_html
from src.tools.url_normalizer import url_hash

if TYPE_CHECKING:
    from src.tools.article_triage import ArticleTriage, TriageDecision

_log = get_logger(__name__)

# 意味 dedup の skip tier (§8b: 記録のみ・裏取り算入はしない)
SkipTier = Literal["hard", "cluster", "intra_batch"]
# skip 記録の照合種別: hard/cluster は永続ストアの url_hash、intra_batch はバッチ内 article_id
MatchedKind = Literal["url_hash", "article_id"]


@dataclass(frozen=True)
class SemanticSkip:
    """意味 dedup で破棄した記事の記録 (docs/event_news_design.md §8b)。

    v1 では **記録の蓄積のみ** — cluster tier 破棄を裏取りに算入する判断は分離・後置
    (近重複から独立性を製造する Goodhart を避けるため)。**filters.py は record を
    返すだけで DB 書込・dry_run 判定を持ち込まない** (レビュー A H3、書込は
    orchestrator の既存 ``not dry_run`` ブロックが担う)。
    """

    skipped_url: str
    skipped_title: str
    skipped_host: str
    feed_title: str
    feed_url: str
    tier: SkipTier
    matched_kind: MatchedKind
    matched_key: str


def _semantic_skip(
    article: Article,
    *,
    tier: SkipTier,
    matched_kind: MatchedKind,
    matched_key: str,
) -> SemanticSkip:
    """1 件の意味 dedup skip から ``SemanticSkip`` を組み立てる。

    host は article.url から都度導出する (Article に host フィールドは無いため)。
    feed_title/feed_url は Article に既存のフィールドをそのまま使う。
    """
    host = (urlparse(article.url).hostname or "").lower()
    return SemanticSkip(
        skipped_url=article.url,
        skipped_title=article.title,
        skipped_host=host,
        feed_title=article.feed_title,
        feed_url=article.feed_url,
        tier=tier,
        matched_kind=matched_kind,
        matched_key=matched_key,
    )


# triage の同時実行数 (2026-08-17)。既定 5 = 従来どおり。
#
# triage は「長い入力 → ごく短い出力」= prefill 主体。prefill は 1 リクエストだけで
# GPU 演算器を飽和させるため、束ねても **速くも遅くもならない**。実測 (gemma4:26b、
# 4 件 x 3 往復 ABABAB、OLLAMA_NUM_PARALLEL=4): 逐次 9.84s / 並列 9.89s = 1.00x。
#
# ⚠ 当初「並列で 0.68x に悪化する」と記録したが、これは 1 回ずつの単発測定によるノイズで
# 反復すると再現しなかった。**triage の並列度は速度上どちらでもよい** (既定 5 のまま)。
# 速度に効くのは decode 主体の記事処理側 (ARTICLE_CONCURRENCY、実測 1.85x)。
_TRIAGE_CONCURRENCY_DEFAULT = 5
_TRIAGE_CONCURRENCY_MAX = 8


def _triage_concurrency() -> int:
    """triage の同時実行数を解決する (env override → 既定 5、壊れた値は既定へ)。"""
    raw = os.environ.get("TRIAGE_CONCURRENCY", "").strip()
    if not raw:
        return _TRIAGE_CONCURRENCY_DEFAULT
    try:
        value = int(raw)
    except ValueError:
        return _TRIAGE_CONCURRENCY_DEFAULT
    if value < 1:
        return _TRIAGE_CONCURRENCY_DEFAULT
    return min(value, _TRIAGE_CONCURRENCY_MAX)


_INGEST_RULE_V2_ENV = "INGEST_RULE_V2"


def _ingest_rule_v2_enabled() -> bool:
    """M4 の取り込みルール (2026-10-08): ``flat triage >= medium OR 取り込みヒント``。

    既定 OFF = 従来どおり importance (triage の判定) のみで足切り。ON にする意味は
    ``TRIAGE_FLAT=1`` (平たい triage) と組み合わせたときのみ — 関連性を見ない平たい判定が
    日本・SIR・注視国の記事を落とさないための安全網 (docs/importance_relevance_redesign.md
    §6 M4)。triage が旧来の関連性込み判定のままでも hint の OR 自体は害にならないが、
    その場合は二重に関連性を効かせることになるため非推奨。
    """
    return os.environ.get(_INGEST_RULE_V2_ENV, "0").strip() in ("1", "true", "yes", "on")


def _geo_theatre_hint_fires(article: Article, triage: ArticleTriage) -> bool:
    """戦域ヒント (INGEST_GEO_THEATRE_HINT)。shadow は記録のみで False、1 だけ True を返す。"""
    mode = geo_theatre_hint_mode()
    if mode == "off":
        return False
    hit = geo_theatre_reasons(f"{article.title or ''}\n{triage._triage_content(article)}")
    if not hit:
        return False
    _log.info("geo_theatre_hint", article_id=article.id, theatres=list(hit), mode=mode)
    return mode == "on"


def _filter_duplicates(
    articles: list[Article],
    dedup_repo: RunHistoryRepository,
) -> tuple[list[Article], int, list[str]]:
    """URL ハッシュベースで既出記事を除外する (Phase 3a)。

    戻り値: (重複を除いた記事リスト, スキップ件数, スキップした article id リスト)。
    skipped_ids は呼び出し側で dedup 既読化 (次 run の再評価リサイクル防止) に使う。
    """
    # まず article ごとに hash を計算してバルク問い合わせ
    hashes = [url_hash(a.url) for a in articles]
    seen = dedup_repo.filter_unseen_hashes(hashes)
    # Phase B-cal: DB 既出 (seen) に加え、**同一バッチ内の URL 重複** も除外する。
    # 同じ記事が複数 feed 購読 (例: Google blog / Ifri を 2 つの feed 名で購読) から
    # 同一 run に入ると、どちらも DB 未登録のため両方 survive → 重複投稿していた。
    batch_seen: set[str] = set()
    survivors: list[Article] = []
    skipped_ids: list[str] = []
    for article, h in zip(articles, hashes, strict=True):
        # Grok のレポート本体は既知でも落とさない (2026-10-29)。通知メールの未読が再試行の
        # 権利で、繰り越し中のレポートを取り直したときに親ごと落とすと残りの投稿が消える。
        # 投稿の重複は展開時の投稿ごとの既知判定 (drop_seen_records) が落とす
        if h in seen and not (_is_grok_article(article) and is_grok_report_url(article.url)):
            skipped_ids.append(article.id)
            _log.info("dedup_skipped_url", article_id=article.id, url=article.url)
            continue
        if h in batch_seen:
            skipped_ids.append(article.id)
            _log.info("dedup_skipped_intra_batch", article_id=article.id, url=article.url)
            continue
        batch_seen.add(h)
        survivors.append(article)
    return survivors, len(skipped_ids), skipped_ids


async def _filter_by_triage(
    articles: list[Article],
    llm: LLMClient,
    *,
    keep_importance: set[str],
    max_keep: int,
    think: bool = False,
    rescue_llm: LLMClient | None = None,
    relevance_embedder: EmbeddingClient | None = None,
    relevance_cascade_llm: LLMClient | None = None,
    analysis_only_out: set[str] | None = None,
    geo_shadow_out: list[GeoRescueCandidate] | None = None,
    shadow_defer_out: list[tuple[Article, str, bool]] | None = None,
    geo_v2_config: AppConfig | None = None,
    geo_v2_remaining: Callable[[], float | None] | None = None,
) -> tuple[list[Article], int, list[str], int, list[TriageRejectionRow], list[TriageShadowRow]]:
    """軽量 LLM で重要度判定し、threshold 以上の記事のみ通す (Phase 3.1)。

    Grok 経路の記事は triage 対象外 (元から重要度を内包しているため)。
    importance ランク順 (high → medium → low) に並び替え、上位 ``max_keep`` 件
    までで打ち切る。

    ``think`` は thinking モード (True で深い推論、False で高速生成)。

    戻り値:
        survivors: triage 通過した記事リスト
        skipped: フィルタで落とした件数 (Grok 記事を除く全記事 - 通過分)
        skipped_ids: フィルタで落とした article id リスト
            (呼び出し側で dedup 既読化に使う)
        triage_error_count: LLM 失敗で medium fail-open した件数 (Phase 5P)
        rejected: **評価の結果 importance 不足で不採用**とした記事 (skipped の部分集合)。
            判定の重要度と理由つき (呼び出し側が triage_rejections に記録する、2026-10-02)。
            呼び出し側が URL 既読化する = 判断済みの終端状態 (2026-07-12)。
            max_keep の枠あふれ (評価は通ったが予算切り) は含めない —
            未採用でなく未処理であり、次 run のリトライ権を保持する。
        shadow_rows: M4 の影子記録 (``src.tools.triage_shadow``、2026-10-08)。
            現行判定と「平たい triage + 取り込みヒント」を並べて記録する安全網。
            本番の判定・配信には一切影響しない (呼び出し側が DB に保存するかは任意)。

    ``relevance_embedder`` / ``relevance_cascade_llm`` (M4、2026-10-08): 日本関連性 ML
    カスケードに使う埋込クライアント・LLM。いずれか None なら ML 側は skip (jp_prob 等は
    None で記録)。dedup 用に既に構築済みの embedder を再利用する想定 (同じ生産埋込モデル)。
    """
    from src.tools.article_triage import ArticleTriage  # 遅延インポート (循環回避)

    triage = ArticleTriage(llm, think=think)

    # Grok 記事はバイパス (重要度判定済)、RSS / scraper 由来のみ triage する
    grok_articles: list[Article] = []
    triage_targets: list[Article] = []
    for a in articles:
        if _is_grok_article(a):
            grok_articles.append(a)
        else:
            triage_targets.append(a)

    if not triage_targets:
        return articles, 0, [], 0, [], []

    # 確認・拒否の画面の文を材料から外す (TRIAGE_BLOCKED_MATERIAL、11-20)。on では外した写しを
    # 以降 (救済・取り込み) でも使う — 本文を外した記事は本処理で取り直される
    material_mode = blocked_material_mode()
    no_material: set[str] = set()
    prepared: list[Article] = []
    for a in triage_targets:
        stripped, empty = material_for_triage(a, material_mode)
        prepared.append(stripped)
        if empty:
            no_material.add(a.id)
    triage_targets = prepared

    # 並列 triage (既定 5 — Ollama サーバへの負荷バランス)
    sem = asyncio.Semaphore(_triage_concurrency())

    reuse = reuse_mode()
    cache = open_cache(reuse)
    model_name = str(getattr(llm, "model", ""))

    async def _decide(article: Article) -> TriageDecision:
        # 繰り越した記事の判定の使い回し (TRIAGE_DECISION_REUSE、11-20)
        if cache is None:
            return await triage.triage(article)
        key = decision_key(article.url or article.id, model_name, triage._build_prompt(article))
        cached = cache.get(key)
        if cached is not None and reuse == "on":
            _log.info("triage_reused", article_id=article.id, importance=cached.importance)
            return cached
        decision = await triage.triage(article)
        if cached is not None:
            _log.info(
                "triage_reuse_shadow",
                article_id=article.id,
                agree=cached.importance == decision.importance,
                cached=cached.importance,
                fresh=decision.importance,
            )
        cache.put(key, decision)
        return decision

    async def _one(article: Article) -> tuple[Article, str, bool, str]:
        async with sem:
            decision = await _decide(article)
            _log.info(
                "triage_decision",
                article_id=article.id,
                title=(article.title or "")[:80],
                importance=decision.importance,
                reason=decision.reason[:80],
            )
            return article, decision.importance, decision.error, decision.reason

    decisions: list[tuple[Article, str, bool, str]] = await asyncio.gather(
        *[_one(a) for a in triage_targets],
    )

    # Phase 5P: LLM 失敗 (fail-open) の件数を集計
    triage_error_count = sum(1 for _, _, err, _ in decisions if err)

    rescued: set[str] = set()
    geo_rescued: set[str] = set()
    rescue_started = time.monotonic()
    if rescue_llm is not None and os.environ.get("TRIAGE_GEO_RESCUE", "1") != "0":
        decisions, rescued = await _rescue_geopolitical(
            decisions,
            rescue_llm,
            keep_importance=keep_importance,
            think=think,
            shadow_out=geo_shadow_out,
            v2_config=geo_v2_config,
            v2_remaining=geo_v2_remaining,
        )
        geo_rescued = set(rescued)
    rescue_seconds = time.monotonic() - rescue_started

    # importance ランクで並び替え。救済した記事は同じ重要度の中で後ろ (枠あふれで先に押し出す)
    importance_rank = {"high": 0, "medium": 1, "low": 2}
    _shadow_loop_priority(decisions, rescued, keep_importance, max_keep, importance_rank)
    decisions.sort(key=lambda x: (importance_rank.get(x[1], 3), x[0].id in rescued))

    ingest_rule_v2 = _ingest_rule_v2_enabled()
    kept: list[Article] = []
    theatre_admitted: set[str] = set()  # 戦域ヒントで取り込んだ地政学の記事 id
    rejected: list[TriageRejectionRow] = []  # importance 不足 = 評価済み・不採用 (既読化対象)
    for article, importance, _err, reason in decisions:
        if importance not in keep_importance:
            # M4 (2026-10-08): INGEST_RULE_V2=1 なら、importance 不足でも取り込みヒント
            # (日本・注視国・関連性の核 SIR) が発火すれば落とさない。TRIAGE_FLAT=1 と
            # 組み合わせて使う想定 (§6)。hint は決定論・LLM 不使用なので全件に適用して安い。
            hint_fired = False
            if _geo_theatre_hint_fires(article, triage):
                hint_fired = True
                theatre_admitted.add(article.id)
            if ingest_rule_v2 and not hint_fired:
                hint = ingest_relevance_hint(
                    feed=(article.feed_title or "").strip(),
                    title=(article.title or "").strip(),
                    summary_preview=triage._triage_content(article),
                )
                hint_fired = hint.fired
            if hint_fired and len(kept) < max_keep:
                kept.append(article)
                continue
            rejected.append(
                TriageRejectionRow(
                    article_id=article.id,
                    url=article.url,
                    title=article.title or "",
                    feed_title=article.feed_title or "",
                    feed_url=article.feed_url or "",
                    importance=importance,
                    reason=mark_no_material(reason) if article.id in no_material else reason,
                )
            )
        elif len(kept) < max_keep:
            kept.append(article)
        # else: 枠あふれ (評価は keep 水準) — skipped には数えるが rejected ではない

    kept_ids = {a.id for a in kept}
    if defer_mode() == "shadow":
        log_defer_shadow(
            rescue_seconds=rescue_seconds,
            rescued=len(geo_rescued),
            rescued_in_kept=len(kept_ids & geo_rescued),
            kept=len(kept),
        )
    # GEO_RESCUE_MODE=analysis: 救済した地政学の記事は分析専用 (要約・タグ・群化・PIR 評価には
    # 入れるが Discord へは流さない)。呼び出し側が集合を渡したときだけ記録する
    if analysis_only_out is not None and geo_rescue_mode() == "analysis":
        analysis_only_out.update(kept_ids & (geo_rescued | theatre_admitted))
    skipped_ids = [a.id for a in triage_targets if a.id not in kept_ids]
    survivors = grok_articles + kept

    # M4 影子記録 (2026-10-08): 現行判定 (importance in keep_importance、max_keep の
    # 枠あふれは数えない) と平たい triage + 取り込みヒントを並べて記録する安全網。
    # 旗撤去済 (既定 0 = no-op)。
    # ``shadow_defer_out`` を渡されたら (2026-10-31) 判定の入力だけ渡して**ここでは回さない**:
    # 影の LLM 呼び出し (約 28 秒/run) は出力に効かないので、記事処理と永続化の後ろへ
    # 呼び出し側が回す (``pipeline.triage_shadow_deferred``)。
    shadow_rows: list[TriageShadowRow] = []
    shadow_decisions = [
        (article, importance, importance in keep_importance)
        for article, importance, _err, _reason in decisions
    ]
    if shadow_defer_out is not None:
        shadow_defer_out.extend(shadow_decisions)
        return survivors, len(skipped_ids), skipped_ids, triage_error_count, rejected, shadow_rows
    try:
        from src.tools.triage_shadow import run_triage_shadow

        shadow_rows = await run_triage_shadow(
            shadow_decisions,
            llm=llm,
            keep_importance=keep_importance,
            think=think,
            relevance_embedder=relevance_embedder,
            relevance_cascade_llm=relevance_cascade_llm,
        )
    except Exception as e:  # noqa: BLE001 — 影子記録の失敗は本処理を止めない
        _log.warning("triage_shadow_run_failed", error=str(e)[:200])

    return survivors, len(skipped_ids), skipped_ids, triage_error_count, rejected, shadow_rows


def _shadow_loop_priority(
    decisions: list[tuple[Article, str, bool, str]],
    rescued: set[str],
    keep_importance: set[str],
    max_keep: int,
    importance_rank: dict[str, int],
) -> None:
    """RSS_LOOP_PRIORITY=shadow: 新しい並び (エイジング) で選んだ集合との差をログに出すだけ。"""
    if priority_mode() != "shadow":
        return
    try:
        evaluated = [d for d in decisions if d[1] in keep_importance]
        store = CarryoverStore(RunHistoryRepository())
        carried = store.bump([d[0].url or d[0].id for d in decisions])
        candidates = [
            Candidate(
                article_id=a.id,
                importance_rank=importance_rank.get(imp, 3),
                is_analysis_only=a.id in rescued,
                carried=carried.get(url_key(a.url or a.id), 0),
                published=a.published,
            )
            for a, imp, _err, _reason in evaluated
        ]
        log_priority_shadow(candidates, max_keep, store=store)
    except Exception as e:  # noqa: BLE001 — 記録の失敗は本処理を止めない
        _log.warning("rss_loop_priority_shadow_failed", error_type=type(e).__name__)


#: 救済の対象 = triage が地政学・軍事・外交を理由に落とした記事 (理由の欄で判定する)
_GEO_REASON = re.compile(r"(地政学|軍事|外交|安全保障|海軍|演習|ミサイル|防衛|国防|核)")
_RESCUE_MARK = "[地政学の救済] "
_GEO_RESCUE_PROMPT_ENV = "GEO_RESCUE_PROMPT"
_GEO_RESCUE_MODE_ENV = "GEO_RESCUE_MODE"


def geo_rescue_mode() -> str:
    """救済した地政学の記事の扱い。``deliver`` (既定 = 従来どおり配信) / ``analysis`` (分析専用)。

    analysis = 救った記事を Discord へ流さず、分析 (要約・タグ・群化・PIR 評価・台帳の根拠) にだけ
    残す。DB では status='posted' / posted_channel=NULL / articles.analysis_only='geo_rescue'。
    地政学は PIR/SIR 評価の文脈・根拠として欲しいが、配信はしない (利用者判断 10-30)。
    """
    raw = os.environ.get(_GEO_RESCUE_MODE_ENV, "deliver").strip().lower()
    return "analysis" if raw == "analysis" else "deliver"


def geo_rescue_prompt_mode() -> str:
    """救済の prompt 選択 (2026-10-30)。``flat`` (既定、TRIAGE_FLAT に従う) / ``pir``。

    TRIAGE_FLAT=1 の本番では救済も平たい rubric になり (非サイバーの政策・地政学 = low)、
    救済率が 81% → 約 5% に落ちた。``pir`` なら救済だけ PIR-driven prompt
    (pir_geo_* SIR + triage_rubric の境界の決まり) で判定する。medium 上限は不変。
    """
    raw = os.environ.get(_GEO_RESCUE_PROMPT_ENV, "flat").strip().lower()
    return "pir" if raw == "pir" else "flat"


async def _rescue_geopolitical(
    decisions: list[tuple[Article, str, bool, str]],
    rescue_llm: LLMClient,
    *,
    keep_importance: set[str],
    think: bool,
    shadow_out: list[GeoRescueCandidate] | None = None,
    v2_config: AppConfig | None = None,
    v2_remaining: Callable[[], float | None] | None = None,
) -> tuple[list[tuple[Article, str, bool, str]], set[str]]:
    """地政学を理由に落ちた記事を、救済用のモデルで同じ基準のまま判定し直す (2026-10-02)。

    ``shadow_out`` (2026-10-31、``GEO_RESCUE_JUDGED_SHADOW``): 渡されたら、救済の候補と本番の
    flat の判定を追記する (追加の LLM 呼び出しはしない。v2 の判定は呼び出し側が後で影で取る)。

    triage の SFT モデル (s21) は「一般地政学 = low」を学習しており、地政学の SIR
    (サイバー以外) を足しても癖が判定基準より強く効く。実測: 落ちた注視国の地政学 60 件で
    medium 以上は s21 21 件 / 素の 26B 42 件、範囲外 30 件の誤取込は 1 / 3 件。
    救った記事は **medium に抑える** (サイバー要素のない軍事は high にしない、09-29 の
    利用者決定)。救済の判定に失敗したら元の判定 (low) のまま。
    """
    from src.tools.article_triage import ArticleTriage  # 遅延インポート (循環回避)

    targets = [
        i
        for i, (_a, imp, err, reason) in enumerate(decisions)
        if imp == "low" and not err and _GEO_REASON.search(reason or "")
    ]
    if not targets:
        return decisions, set()
    prompt_mode = geo_rescue_prompt_mode()
    triage = ArticleTriage(rescue_llm, think=think, force_pir=prompt_mode == "pir")
    sem = asyncio.Semaphore(_triage_concurrency())

    v2_mode = geo_rescue_v2_mode() if v2_config is not None else "0"
    reuse = rescue_reuse_mode()
    cache = open_rescue_cache(reuse)
    keys: dict[int, str] = {}
    reused: dict[int, CachedRescue] = {}

    def _key_for(article: Article) -> str | None:
        if cache is None:
            return None
        try:
            return rescue_decision_key(
                article,
                triage,
                rescue_llm=rescue_llm,
                think=think,
                prompt_mode=prompt_mode,
                v2_mode=v2_mode,
            )
        except Exception as e:  # noqa: BLE001 — 鍵が作れなければ使い回さない
            _log.warning("geo_rescue_reuse_key_failed", error_type=type(e).__name__)
            return None

    async def _one(i: int) -> tuple[int, TriageDecision | None, V2Outcome | None]:
        async with sem:
            article = decisions[i][0]
            key = _key_for(article)
            if key is not None and cache is not None:
                keys[i] = key
                hit = cache.get(key)
                if hit is not None and reuse == "on":
                    reused[i] = hit
                    _log.info("geo_rescue_reused", article_id=article.id, rescued=hit.rescued)
                    return i, None, None
            d = await triage.triage(article)
            if v2_mode == "0" or v2_config is None:
                return i, d, None
            outcome = await decide_v2(
                article,
                d,
                preview=triage._triage_content(article),
                prompt_mode=prompt_mode,
                rescue_llm=rescue_llm,
                think=think,
                config=v2_config,
                keep=keep_importance,
                remaining=v2_remaining,
            )
            return i, d, outcome

    out = list(decisions)
    rescued: set[str] = set()
    for i, d, outcome in await asyncio.gather(*(_one(i) for i in targets)):
        article = out[i][0]
        if d is None:  # 使い回し (GEO_RESCUE_DECISION_REUSE=1): 記録した判定をそのまま使う
            hit = reused[i]
            if hit.rescued:
                out[i] = (article, "medium", False, _RESCUE_MARK + hit.reason)
                rescued.add(article.id)
            continue
        if shadow_out is not None:
            shadow_out.append(
                GeoRescueCandidate(article=article, flat="error" if d.error else d.importance)
            )
        reason = d.reason
        keep_it = not d.error and d.importance in keep_importance
        if outcome is not None:
            log_v2_outcome(article.id, outcome, mode=v2_mode)
            if v2_mode == "1" and outcome.fallback is None:
                keep_it, reason = outcome.rescued, outcome.reason_text
        record_rescue_decision(
            cache,
            keys.get(i),
            article_id=article.id,
            decision=d,
            outcome=outcome,
            rescued=keep_it,
            reason=reason,
            reuse=reuse,
        )
        if not keep_it:
            continue
        out[i] = (article, "medium", False, _RESCUE_MARK + reason)
        rescued.add(article.id)
    _log.info(
        "triage_geo_rescue",
        candidates=len(targets),
        rescued=len(rescued),
        reused=len(reused),
        prompt_mode=prompt_mode,
        prompt_path=triage.prompt_path,
    )
    return out, rescued


#: prefetch で抽出したページ公開日を代用値の記事に充てる (P0-14)。既定 0 = 従来どおり充てない。
PREFETCH_RESOLVE_PUBLISHED_ENV = "PREFETCH_RESOLVE_PUBLISHED"


def is_prefetch_resolve_published_enabled() -> bool:
    """``PREFETCH_RESOLVE_PUBLISHED`` が有効か (既定 off、1/true/on/yes のみ on)。"""
    raw = os.environ.get(PREFETCH_RESOLVE_PUBLISHED_ENV, "0").strip().lower()
    return raw in {"1", "true", "on", "yes"}


async def _prefetch_thin_bodies(
    articles: list[Article],
    *,
    min_chars: int,
    max_concurrency: int = 5,
) -> tuple[list[Article], int]:
    """Phase 3 (収集の深掘り): thin feed 記事の本文を triage 前に先行抽出する。

    RSS が title + 短い description しか返さない feed は triage が薄い snippet だけで
    判定し、重要記事 (例: 中国/北朝鮮 APT 関連) を誤って低評価しがち。trafilatura
    (LLM 不要) で本文を取得して ``body_text`` を埋めた Article に差し替え、triage の
    判定材料を厚くする。survivor は本処理 (_process_article) で再抽出しない。

    ``PREFETCH_RESOLVE_PUBLISHED=1`` なら、公開日が代用値の記事に抽出した公開日も充てる。

    Grok 記事 (triage 対象外) と既に厚い記事はスキップ。抽出失敗はそのまま通す
    (graceful、body_text=None のまま従来挙動)。戻り値: (enriched, prefetched_count)。
    """
    from src.tools.text_utils import strip_html

    targets_idx = [
        i
        for i, a in enumerate(articles)
        if not _is_grok_article(a)
        and not a.body_text
        and len(strip_html(a.summary_html or "")) < min_chars
    ]
    if not targets_idx:
        return articles, 0

    from src.pipeline.briefing import _resolve_published

    resolve_published = is_prefetch_resolve_published_enabled()
    enriched = list(articles)
    sem = asyncio.Semaphore(max_concurrency)

    async def _one(idx: int) -> None:
        async with sem:
            a = articles[idx]
            try:
                extraction = await extractor.extract(a.url)
            except Exception as e:  # noqa: BLE001
                _log.info("thin_prefetch_failed", article_id=a.id, error=str(e))
                return
            # 取得成功でも **別記事の本文** が入ることがある (2026-08-18 実測 0.4%)。
            # 現時点では棄却せず記録のみ — 閾値を勘で決めて良い記事を捨てないため。
            check_extracted_identity(extraction, a.title, article_id=a.id)
            if (
                extraction.success
                and blocked_material_mode() == "on"
                and is_block_page(extraction.text)
            ):
                # 確認・拒否の画面の文は材料にしない (本処理で取り直す、11-20)
                _log.info("thin_prefetch_block_page", article_id=a.id)
                return
            if extraction.success and extraction.text.strip():
                updated = a.model_copy(update={"body_text": extraction.text})
                # prefetch した記事は本処理で再抽出されず _resolve_published が走らない
                # ため、scraper の代用公開日がここで解決しないと取込時刻のまま残る (P0-14)。
                enriched[idx] = (
                    _resolve_published(updated, extraction) if resolve_published else updated
                )

    async with ContentExtractor() as extractor:
        await asyncio.gather(*[_one(i) for i in targets_idx])

    prefetched = sum(1 for i in targets_idx if enriched[i].body_text)
    return enriched, prefetched


DEDUP_CLUSTER_SKIP_ENV = "DEDUP_CLUSTER_SKIP"


def cluster_skip_enabled() -> bool:
    """入口の ``cluster`` 帯スキップを行うか (既定 1 = 従来、0 = 下流の本文ベース重複へ流す)。"""
    return os.environ.get(DEDUP_CLUSTER_SKIP_ENV, "1").strip().lower() not in (
        "0",
        "off",
        "false",
    )


async def _filter_semantic_duplicates(
    articles: list[Article],
    dedup_repo: RunHistoryRepository,
    embedder: EmbeddingClient,
    *,
    threshold_hard: float,
    threshold_cluster: float,
    window_hours_hard: int,
    window_hours_cluster: int,
    cluster_judge: Callable[[Article, str], Awaitable[bool | None]] | None = None,
) -> tuple[list[Article], int, dict[str, tuple[str, list[float]]], list[str], list[SemanticSkip]]:
    """embedding コサイン類似度で意味的重複をスキップする (Phase 5L-2: 2 段階)。

    Args:
        threshold_hard: 「ほぼ同一記事」を弾く高 threshold (URL 違い再投稿防止)
        threshold_cluster: 「同事象別ソース」を弾く低 threshold (続報の集約)
        window_hours_hard: hard 判定の比較対象時間窓 (時間、0 で全期間)
        window_hours_cluster: cluster 判定の時間窓 (短期、続報取りこぼし回避)

    判定: hard / cluster いずれかにヒットすれば skip 扱い。

    戻り値:
        survivors: 重複でない記事リスト
        skipped: スキップ件数
        embeddings_to_persist: 投稿後に保存する {article_id: (model, vector)} マップ
        skipped_ids: スキップした article id リスト (dedup 既読化対象)
        skip_records: skip 1 件ごとの ``SemanticSkip`` (docs/event_news_design.md §8b)。
            DB 書込は呼び出し側 (orchestrator) が担う — このモジュールは record を
            返すだけ (レビュー A H3)。
    """
    survivors: list[Article] = []
    skipped_ids: list[str] = []
    skip_records: list[SemanticSkip] = []
    embeddings_to_persist: dict[str, tuple[str, list[float]]] = {}
    # R-D (dedup の時間的完全性): 永続ストアは投稿後にしか更新されないため、同一バッチ内
    # の同事象 (同日・別ソース) が互いに照合されず両方生き残る。実行中バッチの生存
    # embedding (正規化済) とも比較してこの穴を塞ぐ。
    import numpy as np

    batch_units: list[Any] = []
    batch_ids: list[str] = []
    periodic_mode = dedup_periodic.periodic_mode()
    cluster_skip = cluster_skip_enabled()

    for article in articles:
        # Grok のレポート本体は意味の重複判定に掛けない (2026-10-29、run 8740)。毎回別の
        # 内容のはずのレポートが、表題 "Grok" + 定型の短い本文で 1.0 一致して黙って落ち、
        # メールは既読になっていた。投稿の重複は展開時の投稿ごとの判定が受け持つ
        if _is_grok_article(article) and is_grok_report_url(article.url):
            _log.info(
                "dedup_semantic_bypass_grok_report",
                article_id=article.id,
                url=article.url,
            )
            survivors.append(article)
            continue
        text = _embedding_input_text(article)
        try:
            response = await embedder.embed(text)
        except EmbeddingError as e:
            # embedding 失敗時は graceful degradation (この記事はスキップせず続行)
            _log.warning(
                "semantic_dedup_embed_failed",
                article_id=article.id,
                url=article.url,
                error=str(e),
            )
            survivors.append(article)
            continue

        # ⚠ **判定の前に記録する** (2026-08-19)。従来は survivor だけを記録していたため、
        # 重複で落とした記事は 14 日 239 件すべて embedding が消え、「別の層なら捕まえ
        # られたか」「閾値変更で新たに落ちた記事は妥当か」を後から検証できなかった。
        # 落とす判断こそ根拠が要る。呼出側 (orchestrator) が skip 経路でも永続化する。
        embeddings_to_persist[article.id] = (response.model, list(response.vector))

        # 1. hard 判定 (再投稿防止 / 長窓 + 高 threshold)
        match_hard = dedup_repo.find_similar_embedding(
            response.vector,
            model=response.model,
            threshold=threshold_hard,
            window_hours=window_hours_hard,
        )
        periodic_exempted = False
        if match_hard is not None and periodic_mode != "0":
            periodic_reason = _periodic_exempt_reason(
                dedup_repo, article, match_hard[0], mode=periodic_mode, similarity=match_hard[1]
            )
            if periodic_reason is not None and periodic_mode == "1":
                match_hard = None
                periodic_exempted = True
        if match_hard is not None:
            matched_hash, similarity = match_hard
            skipped_ids.append(article.id)
            skip_records.append(
                _semantic_skip(
                    article, tier="hard", matched_kind="url_hash", matched_key=matched_hash
                )
            )
            _log.info(
                "dedup_skipped_semantic_match",
                article_id=article.id,
                url=article.url,
                similar_to=matched_hash,
                similarity=round(similarity, 4),
                tier="hard",
            )
            continue
        # 2. cluster 判定 (同事象別ソース / 短窓 + 低 threshold)
        # Phase 5T-L: Grok report は構造的に類似 (毎日同じテンプレ + 共通 section
        # 見出し) のため、article 単位の cluster tier で誤 skip される (過去 30 日で
        # 7 件全件 skip、月 35-50 incident 失損)。Grok 経路は hard tier のみで判定し
        # cluster tier を bypass する (真の content コピーは hard 0.92 で捕捉)。
        # incident 単位 dedup (案 C) は data 分析で追加価値が薄いと判定済。
        if periodic_exempted:
            pass  # 定期の発表の別の号は cluster 層でも落とさない (同じ類似度で捕まるため)
        elif not cluster_skip:
            pass  # 入口の題名のみ cluster skip をやめ、下流の本文ベース重複ゲートへ流す
        elif _is_grok_article(article):
            _log.info(
                "dedup_skipped_semantic_cluster_bypass_grok",
                article_id=article.id,
                url=article.url,
                reason="grok_structural_similarity_bypass",
            )
        else:
            match_cluster = dedup_repo.find_similar_embedding(
                response.vector,
                model=response.model,
                threshold=threshold_cluster,
                window_hours=window_hours_cluster,
            )
            if match_cluster is not None:
                matched_hash, similarity = match_cluster
                # ⭐ 一方向の救済網 (2026-09-03): cluster 帯の 10.2% が別内容だった
                #    (同一ベンダの別製品など)。duplicate と確答したときだけ skip。
                if cluster_judge is not None:
                    verdict = await cluster_judge(article, matched_hash)
                    if verdict is not True:
                        _log.info(
                            "dedup_cluster_rescued",
                            article_id=article.id,
                            url=article.url,
                            similar_to=matched_hash,
                            similarity=round(similarity, 4),
                            verdict="different" if verdict is False else "unclear",
                        )
                        match_cluster = None
            if match_cluster is not None:
                matched_hash, similarity = match_cluster
                skipped_ids.append(article.id)
                skip_records.append(
                    _semantic_skip(
                        article,
                        tier="cluster",
                        matched_kind="url_hash",
                        matched_key=matched_hash,
                    )
                )
                _log.info(
                    "dedup_skipped_semantic_match",
                    article_id=article.id,
                    url=article.url,
                    similar_to=matched_hash,
                    similarity=round(similarity, 4),
                    tier="cluster",
                )
                continue

        # 3. intra-batch 判定 (R-D): 実行中バッチで既に生き残った記事との cosine。
        # 永続ストアにまだ無い同バッチ記事同士の同事象漏れを塞ぐ。Grok は hard、
        # それ以外は cluster threshold (永続ストア比較と同じ基準)。
        nvec = np.asarray(response.vector, dtype=np.float32)
        nrm = float(np.linalg.norm(nvec))
        unit = nvec / nrm if nrm > 0.0 else nvec
        if nrm > 0.0 and batch_units:
            sims = np.stack(batch_units) @ unit
            bi = int(np.argmax(sims))
            bsim = float(sims[bi])
            intra_threshold = (
                threshold_hard
                if (_is_grok_article(article) or not cluster_skip)
                else threshold_cluster
            )
            if bsim >= intra_threshold:
                skipped_ids.append(article.id)
                skip_records.append(
                    _semantic_skip(
                        article,
                        tier="intra_batch",
                        matched_kind="article_id",
                        matched_key=batch_ids[bi],
                    )
                )
                _log.info(
                    "dedup_skipped_semantic_match",
                    article_id=article.id,
                    url=article.url,
                    similar_to=batch_ids[bi],
                    similarity=round(bsim, 4),
                    tier="intra_batch",
                )
                continue

        survivors.append(article)
        if nrm > 0.0:
            batch_units.append(unit)
            batch_ids.append(article.id)

    return survivors, len(skipped_ids), embeddings_to_persist, skipped_ids, skip_records


def _periodic_exempt_reason(
    dedup_repo: Any,
    article: Article,
    matched_hash: str,
    *,
    mode: str,
    similarity: float,
) -> str | None:
    """hard 一致の相手の見出しを引き、定期の発表の別の号なら理由を返す (ログも出す)。"""
    seen = dedup_repo.get_seen_url(matched_hash)
    if seen is None or not seen[0]:
        return None
    reason = dedup_periodic.periodic_exempt_reason(article.title, seen[0])
    if reason is not None:
        _log.info(
            "dedup_periodic_exempt",
            article_id=article.id,
            similar_to=matched_hash,
            similarity=round(similarity, 4),
            reason=reason,
            mode=mode,
        )
    return reason


def _embedding_input_text(article: Article) -> str:
    """embedding 入力文字列。タイトル + 本文先頭の HTML 除去テキスト。"""
    body = _strip_html(article.summary_html)[:1500]
    return f"{article.title}\n\n{body}".strip()


def _try_build_embedder(config: AppConfig) -> EmbeddingClient | None:
    """設定があれば EmbeddingClient を組み立てる。失敗時は None で graceful degradation。"""
    from src.tools.model_tiers import resolve_embedding_model

    model = resolve_embedding_model()
    if not model:
        # Phase 0 Q5: silent failure 低減。embedder 無しでは semantic dedup (4 層中 2 層:
        # 0.92 hard + cluster) が無効化されるため、INFO でなく WARNING で可視化する。
        _log.warning(
            "embedding_disabled",
            reason="embedding tier unassigned",
            impact="semantic dedup (embedding cosine) is OFF; only url-hash + Jaccard active",
        )
        return None
    try:
        from src.tools.embedding_client import OllamaEmbeddingClient

        return OllamaEmbeddingClient(
            base_url=config.ollama_base_url,
            model=model,
            query_prefix=config.ollama_embed_query_prefix,
        )
    except Exception as e:  # noqa: BLE001
        _log.warning("embedding_client_init_failed", error=str(e))
        return None
