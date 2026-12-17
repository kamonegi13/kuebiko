"""段B: 台帳駆動の Estimate 構築 (SYNTHESIS_STATE=1 で出力源になる)。

毎期ゼロから nominate→ground する代わりに、持続台帳を更新して Estimate を得る:
1. 割当 (決定論): プール全記事 → 既存 Situation。150 cap の選定競争なし。
2. 増分 ACH: 新着証拠を得た Situation を「前回判定 + 新着のみ」で対称再評価
   (毎 run 再導出による仮説フリップ不安定の解消)。指標照合 (I&W) 込み。
3. detect-new: 未割当残余から PIR + 使命序列で新規追跡を開設 (落選理由の台帳化)。
4. adversarial 検証 → revision/証拠の永続化 → Estimate は「本 run で動いた判定」の射影。

見逃しは翌 run に未割当として再浮上し回復可能 (一発勝負の廃止 = 設計 §3)。
設計: docs/synthesis_situation_ledger_design.md。
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

from src.assessment.ach_count_shadow import record_ach_count_shadow
from src.assessment.assign_strong_anchor import StrongAnchorRun, strong_anchor_blocks
from src.assessment.assignment import (
    ArticleKeys,
    SituationKeys,
    build_article_keys,
    build_situation_keys,
    match_claim,
    match_situation,
    split_anchor_keys,
    topic_tokens,
)
from src.assessment.claim_guard import (
    CLAIM_RESET_PLACEHOLDER,
    apply_subject_gate,
    claim_reset_enabled,
    guard_claim,
    internal_claim_text,
    log_internal_claim,
)
from src.assessment.detect_bundle_log import Outcome, make_claim_id, resolve_outcomes
from src.assessment.detect_scope import relevant_titles_by_embedding
from src.assessment.detect_step import DetectContext, decide_detect, shadow_records
from src.assessment.dup_rescue import try_rescue
from src.assessment.ledger import (
    _judgment_pir_ids,
    _pir_ids_for_articles,
    _reactivate_if_dormant,
    _revision_from_judgment,
    _sweep_lifecycle,
    compute_delta_type,
)
from src.assessment.ledger_flags import seed_cluster_filter_mode, seed_strict_mode
from src.assessment.occurrence_floor import apply_occurrence_floor
from src.assessment.question_store import hypotheses_for_standing
from src.assessment.revision_grounding import (
    build_gate_owners,
    gate_analysis,
    no_japan_link,
)
from src.assessment.seed_cluster_filter import apply_seed_cluster_filter
from src.assessment.seed_probe import (
    apply_e2,
    claim_cosines,
    run_deadline,
    run_seed_probe_shadow,
    seed_e2_apply_enabled,
    seed_origins,
    seed_probe_anchors,
    seed_probe_mode,
)
from src.assessment.situation_store import (
    AssignedBy,
    DeltaType,
    RevisionRow,
    SituationRow,
    SituationStore,
)
from src.assessment.source_basis_counted import resolve_source_basis_confidence
from src.assessment.standing import (
    POSTURE_ACTIVE_JP,
    STANDING_KIND,
    STANDING_SEEDS,
    ensure_standing_situations,
    harvest_standing_evidence,
    has_jp_direct_evidence,
    select_standing_reassessments,
    standing_enabled,
    standing_reserve,
)
from src.cti.nation_gazetteer import nations_in_text
from src.logging_config import get_logger
from src.storage.run_history import RunHistoryRepository
from src.synthesis.grounded.clustering import anchor_entities, expand_claim_sources
from src.synthesis.grounded.detect_ml import (
    compose_llm_candidates as detect_ml_compose_candidates,
)
from src.synthesis.grounded.detect_ml import (
    is_rollup_title as detect_ml_is_rollup_title,
)
from src.synthesis.grounded.detect_ml import (
    prefilter_top_k as detect_ml_prefilter_top_k,
)
from src.synthesis.grounded.estimate import (
    _CONF_RANK,
    STRONG_ATTRIBUTION,
    Confidence,
    Estimate,
    EvidenceItem,
    HypothesisScore,
    KeyJudgment,
)
from src.synthesis.grounded.hypotheses import get_hypothesis
from src.synthesis.grounded.incremental import (
    _DETECT_OPEN_MAX_TOTAL,
    CARRIED_INDICATORS_MAX,
    DetectResult,
    PriorJudgmentView,
    detect_new_claims,
    incremental_ground_and_score,
    merge_union_claims,
)
from src.synthesis.grounded.passes import ground_and_score, truncate_body
from src.tools.llm_client import LLMClient
from src.tools.model_tiers import Step
from src.tools.task_prefix import client_for_step

_log = get_logger(__name__)

# 割当は決定論なのでプールを選定競争 (150) より広く取れる (設計 §3.0、安全上限)。
_STATEFUL_POOL_LIMIT = 500


def considered_article_count(repo: RunHistoryRepository, *, since_iso: str, until_iso: str) -> int:
    """窓の中の high+medium の配信記事の数 (表示の「考慮 N 記事」の母数)。

    割当のプールは ``_STATEFUL_POOL_LIMIT`` で頭打ちになるので、``len(pool)`` を母数にすると
    週次は常に 500 と出ていた (2026-11-20、11-19 監査 D1)。射影の経路と同じ数え方。
    """
    with repo._connect() as conn:  # noqa: SLF001 — 読み取り専用の意図的共有
        row = conn.execute(
            "SELECT COUNT(DISTINCT article_id) FROM articles"
            " WHERE status = 'posted' AND importance IN ('high', 'medium')"
            " AND created_at >= ? AND created_at <= ?",
            (since_iso, until_iso),
        ).fetchone()
    return int(row[0] or 0)


def log_pool_capped(
    pool: Sequence[Mapping[str, Any]], *, considered: int, period_type: str
) -> None:
    """割当のプールが上限で頭打ちになったら、落ちた件数を記録する (黙って落とさない)。"""
    if len(pool) < _STATEFUL_POOL_LIMIT or considered <= len(pool):
        return
    _log.warning(
        "ledger_pool_capped",
        period_type=period_type,
        limit=_STATEFUL_POOL_LIMIT,
        total=considered,
        dropped=considered - len(pool),
        pool_high=sum(1 for a in pool if a.get("importance") == "high"),
    )


# detect-new prompt に載せる残余の上限 (超過は log = no-silent-caps。翌 run に再浮上する)。
# 2026-07-07: detect は高速 26B (fast_llm) を使うため 150 → 500 に拡大 (プール上限と同値、
# 通常週の未割当を全件読める)。旧 150 は遅い 31B の 900s timeout を招いていた根治。
_DETECT_INPUT_MAX = 500
_MAX_NEW_SOURCES_PER_UPDATE = 8  # 増分 ACH で読む新着本文の上限/Situation
# 1 run で増分 ACH にかける Situation 数の上限。超過分は繰越し = 次 run が再回収する
# (no-silent-caps: 繰越は必ず log)。monthly は軌跡射影が主のため小さい。
#
# daily 6 → 12 (2026-09-15): 旧値は **Dense 31B が 1 呼出 数十〜百秒級だった時期の予算制**。
# 全 26B 化後の実測では増分 ACH 1 呼出 = 中央 32 秒 (s17、入力 2.4-7.0k tok) で約 1/3。
# 上限は毎 run 拘束されており (25 run で updated がほぼ常に cap 貼り付き、繰越 14-107)、
# 証拠の滞留は中央 0.8 日 / p90 3.6 日だった。12 なら +6×32s ≒ +3.2 分/run で滞留が半減する。
# ⚠ 上げると Estimate の moved も増えるため、報告の幅は render 側で別に有界化する
# (render._MOVED_SECTION_MAX — 台帳の鮮度と報告の幅は別の要求)。
# weekly/monthly は幅の設計が別途必要 (weekly は判定 中央 92 件 / prompt 40k tok) なので据置。
_MAX_UPDATES_BY_PERIOD: dict[str, int] = {"daily": 12, "weekly": 12, "monthly": 4}
# 運用弁: backlog の強制排水用に cap を一時上書きする env (通常は未設定 = period 別既定)。
# 手動 run (docker exec) と併用する。定時 cron に恒常設定しない (timeout 予算を壊す)。
_REASSESS_CAP_ENV = "SYNTHESIS_REASSESS_CAP"
#: 地政学の文脈情勢 (domain が _GEO_DOMAINS) の予約枠 (2026-09-19)。
#: サイバーは「追跡の主力」、地政学は「判断を支える文脈」で、要る鮮度が違う。予約枠を置かないと
#: 証拠量の多い地政学が優先度順で枠を取り (実測: revision の 45% を 26 件が消費、直近 3 日で
#: 地政学 19 + 軍事 11)、単一事象の更新が繰り越された。**除外はしない** — サイバーは物理的な
#: 地政学に影響され、また与えるため (利用者指摘 2026-09-19)。情勢 9 件を 2 件/run なら約 2.5 日で
#: 一巡し、文脈としての鮮度は保てる。0 で無効 (予約せず従来どおり優先度順に競合)。
_GEO_RESERVE_ENV = "SYNTHESIS_GEO_RESERVE"
_DEFAULT_GEO_RESERVE = 2
# 再評価キューが 1 Situation あたり回収する未読証拠の上限 (実際に本文を読むのは
# _MAX_NEW_SOURCES_PER_UPDATE 件。超過分は read_at NULL のままキューに残り silent drop
# しない — 新しい順なので新着が常に優先、静穏期に残余が排水される)。
_UNREAD_PER_SITUATION = 20


def first_answer(*, title: str, leading: str, is_standing: bool) -> str:
    """revision の無い Situation の 1 版目に置く判定文。

    常設情報要求では **問いを判定文にしない**。``ground_and_score`` は渡された claim を
    そのまま判定文にするため、問いを渡すと「答え = 問い」のオウム返しが 1 版目に焼き付き、
    増分 ACH の「変えないなら前回のまま」がそれを永続化する (2026-09-15 実測: cn は
    75 版すべてが問い文だった)。初回はリード仮説のラベルを答えに置き、2 版目以降は
    増分 ACH が問いへの答えを書く (プロンプトが問い用に切り替わる)。
    """
    if not is_standing:
        return title
    hyp = get_hypothesis(leading)
    return hyp.label if hyp else leading


def _standing_question(situation_id: str, title: str = "") -> str:
    """常設情報要求の問い文 (event なら空)。

    現行 4 seed は ``STANDING_SEEDS`` が SSoT、昇格した問い (``s-standing-q-*``) は
    situation の title が問いの文 (``question_store.promote``)。
    問いがあると増分 ACH は「問いへの答え」を書くプロンプトに切り替わる
    (事象用の claim 指示だと問い文をオウム返しし続ける — 2026-09-15 実測)。
    ⚠ 2026-10-12 まで昇格した問いは空を返し、事象用のプロンプトで評価されていた
    (答えが問いの主語を離れ他国の事例になる不具合の根)。
    """
    from src.assessment.question_store import is_promoted_question

    seed = next((s.title for s in STANDING_SEEDS if s.situation_id == situation_id), "")
    if seed:
        return seed
    return title if is_promoted_question(situation_id) else ""


def _aggregate_signal_for(
    situation_id: str,
    *,
    is_standing: bool,
    repo: RunHistoryRepository,
    db_path: Path,
    now: datetime,
) -> tuple[str, Any]:
    """型が要求する問いにだけ集約を供給する (段B-3d)。返り値=(提示用テキスト, 測定)。

    A (presence) は 2 本腕の証拠規則で既に蓄積を扱うので供給しない — 足すと同じ観測を
    二重に数える。E/H は蓄積が無いと「新着数本を読んだ印象」で答えることになる。
    """
    if not is_standing:
        return "", None
    from src.assessment.question_store import aggregate_population_for, needs_aggregate_signal

    if not needs_aggregate_signal(situation_id, db_path=db_path):
        return "", None
    from src.assessment.aggregate_signal import build_measurement

    return build_measurement(
        condition=aggregate_population_for(situation_id, db_path=db_path),
        now=now,
        db_path=db_path,
        repo=repo,
    )


def _aggregate_cap_for(
    pending: dict[str, Any], *, leading: str, db_path: Path
) -> tuple[Confidence, str] | None:
    """集約による確度上限 (段B-3h)。standing 以外・集約なしは None。"""
    if not pending.get("standing") or pending.get("agg") is None:
        return None
    from src.assessment.aggregate_signal import aggregate_confidence_cap
    from src.assessment.question_store import threat_slot_for

    sid = pending.get("sid")
    return aggregate_confidence_cap(
        pending["agg"],
        leading=leading,
        threat=threat_slot_for(str(sid), db_path=db_path) if sid else None,
    )


def title_follows_claim(row: SituationRow) -> bool:
    """title を評価済み claim へ追従させてよいか (event のみ真)。

    event situation では正しい — 単発事象で開いた situation が続報で scope 拡大しても
    「〜が実施された」のまま固まらないため (同一性追従 P2)。

    **常設情報要求では誤り**: 問いは固定で、動くのは答えだけ。LLM の claim は**答え**なので、
    追従させると問い自体が上書きされる。2026-09-15 実測では seed 4 問のうち 3 問が別の問いへ
    変質していた (北朝鮮の問いは「日本の重要インフラ」を落として韓国金融の話になっていた)。
    しかも posture カードは見出しが国名・本文が仮説ラベルのため UI では劣化が見えなかった。
    """
    return row.kind != STANDING_KIND


def geo_reserve() -> int:
    """地政学の文脈情勢の予約枠 (env ``SYNTHESIS_GEO_RESERVE``、0 で無効)。"""
    raw = os.environ.get(_GEO_RESERVE_ENV, "").strip()
    if raw.isdigit():
        return int(raw)
    return _DEFAULT_GEO_RESERVE


def split_geo_reserved(
    candidates: dict[str, list[str]],
    domain_by_sid: dict[str, str],
    latest_rev_at: dict[str, str],
    *,
    reserve: int,
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """候補を (サイバー等, 地政学の予約分) に分ける (純粋関数)。

    地政学は**最終判定が古い順**に reserve 件だけ取る (証拠量ではなく鮮度で選ぶ — 文脈に要るのは
    「古くなっていないこと」で、証拠量で競わせると元の偏りに戻る)。
    reserve=0 なら分けない (全件が通常の優先度競争に入る = 従来挙動)。
    """
    from src.synthesis.grounded.hypotheses import is_geo_domain

    if reserve <= 0:
        return dict(candidates), {}
    geo = [sid for sid in candidates if is_geo_domain(domain_by_sid.get(sid, ""))]
    picked = sorted(geo, key=lambda sid: (latest_rev_at.get(sid, ""), sid))[:reserve]
    reserved = {sid: candidates[sid] for sid in picked}
    rest = {sid: v for sid, v in candidates.items() if sid not in reserved and sid not in set(geo)}
    return rest, reserved


def select_reassessments(
    candidates: dict[str, list[str]],
    latest_rev_at: dict[str, str],
    *,
    cap: int,
) -> tuple[list[str], list[str]]:
    """増分 ACH にかける Situation を優先度順に選ぶ。返り値 = (選定 sid, 繰越 sid)。

    優先度: 新着証拠が多い順 (判定が動く見込みの proxy) → 最終判定が古い順 → sid (決定論)。
    評価されると未評価カウントが 0 に戻るため、高流量の Situation が予算枠を
    占有し続けず自然に輪番になる。
    """
    order = sorted(
        candidates,
        key=lambda sid: (-len(candidates[sid]), latest_rev_at.get(sid, ""), sid),
    )
    return order[:cap], order[cap:]


_FALLBACK_STANDING = 3  # 動いた判定ゼロの日に立てる standing 判定数

#: delta_note に発火指標を併記するときの印。**書き手と読み手が共有する**
#: (読み手 = ui/services/standing_posture)。「なぜ答えが動いたか」と「何が観測されたか」は
#: 別の事実なので、表示側で分離できるよう code 生成の固定接頭辞にしてある
#: (LLM の自由文を parse するのではなく、自分が書いた形式を読む)。
FIRED_INDICATOR_MARKER = "指標発火: "

# 週次対称反証 sweep の有界化 (監査 2026-07-16): 1 回の batch call で安全に収まる上限
# (adversarial の max_tokens 4,000 ÷ ~50 tokens/review ≈ 80 の 1/3 マージン)。
_SWEEP_CAP = 24
_SWEEP_SALIENCE_TOP = 8  # salience 上位は毎週必ず反証に晒す (最重要判定の定着防止)


def _select_sweep_targets(
    candidates: list[KeyJudgment],
    *,
    week_number: int,
    cap: int = _SWEEP_CAP,
    salience_top: int = _SWEEP_SALIENCE_TOP,
) -> tuple[list[KeyJudgment], int]:
    """週次反証 sweep の対象を有界に選ぶ (決定論・stateless ローテ)。返り値=(対象, 今週見送り数)。

    salience 上位 salience_top 件は毎週固定で対象、残余は ISO 週番号によるラウンドロビンで
    数週かけて全量を一巡する。swept-at の状態列を持たずに公平な巡回を得る (台帳が
    いくら育っても 1 回の sweep コストは cap で一定)。
    """
    from src.assessment.salience import rank_judgments

    if len(candidates) <= cap:
        return list(candidates), 0
    ranked = rank_judgments(tuple(candidates))
    top = list(ranked[:salience_top])
    rest = sorted(ranked[salience_top:], key=lambda j: j.id)
    slots = max(1, cap - len(top))
    groups = -(-len(rest) // slots)  # ceil — 全量を groups 週で一巡
    picked = [j for i, j in enumerate(rest) if i % groups == week_number % groups]
    selected = top + picked[:slots]
    return selected, len(candidates) - len(selected)


def _prior_view(
    rev: RevisionRow,
    excerpts: list[dict[str, str]],
    *,
    carried: tuple[str, ...] = (),
    reset_internal_claim: bool = False,
) -> PriorJudgmentView:
    """台帳の latest revision から増分 prompt 用の前回判定ビューを作る。

    ``carried`` = まだ open な監視指標 (horizon 内)。直前 revision の indicators を
    先頭に置き、持ち越し分を後ろに重複排除して連結する — 最新の watch list を
    優先しつつ、押し出された過去指標も照会対象に残す。
    """
    # 前回の claim に台帳内部の文が混ざっていたら渡さない (持ち越しを断つ)。そのまま渡すと
    # 「前回の答えをそのまま返してよい」で同じ文が毎時再生産される。混入が無ければ何もしない
    # ので、書き直された後は自然に効かなくなる。
    claim = rev.claim
    if reset_internal_claim and internal_claim_text(claim):
        claim = CLAIM_RESET_PLACEHOLDER
    hyps = tuple(
        {
            "hypothesis": str(h.get("hypothesis", "")),
            "consistent": int(h.get("consistent", 0)),
            "inconsistent": int(h.get("inconsistent", 0)),
        }
        for h in json.loads(rev.hypotheses_json or "[]")
    )
    return PriorJudgmentView(
        claim=claim,
        claim_type=rev.claim_type,
        leading_hypothesis=rev.leading_hypothesis,
        confidence=rev.confidence,
        hypotheses=hyps,
        indicators=tuple(
            dict.fromkeys(
                [
                    *(str(i) for i in json.loads(rev.indicators_json or "[]")),
                    *carried,
                ]
            )
        )[:CARRIED_INDICATORS_MAX],
        key_excerpts=tuple(excerpts),
    )


def _build_source(
    repo: RunHistoryRepository, aid: str, *, historical: bool = False
) -> dict[str, str] | None:
    """article_id → ACH 用 source dict (pipeline._build_source と同型)。"""
    from src.synthesis.grounded.chronology import article_chronology
    from src.synthesis.grounded.pipeline import _HISTORICAL_BODY_CHARS

    g = repo.get_article_grounding(aid)
    if not g or not g["text"]:
        return None
    chrono = article_chronology(
        report=g.get("reported_at") or g.get("created_at"),
        event_date=g.get("event_date"),
        event_date_basis=g.get("event_date_basis"),
    )
    text = (
        truncate_body(g["text"], max_chars=_HISTORICAL_BODY_CHARS)
        if historical
        else truncate_body(g["text"])
    )
    return {
        "article_id": aid,
        "feed_title": g["feed_title"],
        "feed_url": g["feed_url"],
        "text": text,
        "chronology": chrono.label,
        "historical": "1" if historical else "",
    }


_DETECT_SCOPE_FLAG = "DETECT_SCOPE_NARROW"


async def detect_active_titles(
    situations: Sequence[SituationRow],
    detect_input: Sequence[Mapping[str, object]],
    repo: RunHistoryRepository,
) -> list[str]:
    """detect へ渡す「既に追跡中の情勢」(候補記事と意味的に近いものだけ)。

    判定は **埋込** (情勢の題名 × 記事の要約)。根拠と実測は :mod:`src.assessment.detect_scope`。
    ``DETECT_SCOPE_NARROW=0`` で従来の「全 active」へ戻せる。

    ⚠ **埋込が作れなければ絞らない** (全 active を返す)。絞りは prompt を縮める最適化で、
    失敗時は既知の挙動へ倒す — 情勢を落として二重開設を招く方が高くつく。
    """
    active = [r for r in situations if r.status == "active"]
    if os.environ.get(_DETECT_SCOPE_FLAG, "1").strip() in ("0", "false", "False"):
        return [r.title for r in active]
    started = time.monotonic()
    try:
        sits, cands = await _detect_scope_vectors(active, detect_input, repo)
    except Exception as e:  # noqa: BLE001 — 絞りの失敗で detect を止めない
        _log.warning("detect_scope_embed_failed", error=str(e)[:160], active=len(active))
        return [r.title for r in active]
    if not sits or not cands:
        _log.warning("detect_scope_no_vectors", situations=len(sits), candidates=len(cands))
        return [r.title for r in active]
    kept = relevant_titles_by_embedding(situations=sits, candidates=cands)
    _log.info(
        "detect_scope_narrowed",
        active=len(active),
        kept=len(kept),
        candidates=len(cands),
        summary_backed=sum(1 for _, _, is_summary in cands if is_summary),
        elapsed_seconds=round(time.monotonic() - started, 1),
    )
    return kept


async def _claim_dup_confirmed(claim: str, situation_title: str) -> bool:
    """claim と情勢の題名が意味的にも近いか (`claim_dup` の閾値)。

    ⚠ 埋込が作れなければ **True** (従来どおり繋ぐ) — 関門の失敗で挙動を変えない。
    """
    from src.assessment.claim_dup import confirm_by_embedding

    try:
        vecs = await _embed_texts([claim, situation_title])
    except Exception as e:  # noqa: BLE001 — 確認できなくても台帳の更新は続ける
        _log.warning("claim_dup_embed_failed", error=str(e)[:160])
        return True
    return confirm_by_embedding(claim_vec=vecs[0], situation_vec=vecs[1])


#: 関門で落ちた割当をログに出す上限 (1 run あたり。全件の数は集計ログに出す)
_ASSIGN_GATE_LOG_MAX = 40


def _load_seed_kinds(repo: RunHistoryRepository, pool_ids: Sequence[str]) -> dict[str, str] | None:
    """LEDGER_SEED_STRICT 用の記事の種別。旗 off は引かず、失敗は None (従来) に倒す。"""
    if seed_strict_mode() == "off":
        return None
    try:
        return repo.get_article_kinds(pool_ids)
    except Exception as e:  # noqa: BLE001 — 旗の材料の失敗で台帳の run を止めない
        _log.warning("ledger_seed_strict_shadow_failed", error=type(e).__name__, stage="kinds")
        return None


async def _apply_assign_gate(
    *,
    new_by_sid: Mapping[str, list[str]],
    assigned_by_aid: Mapping[str, str],
    unassigned: Sequence[dict[str, object]],
    pool_by_id: Mapping[str, Mapping[str, object]],
    situation_titles: Mapping[str, str],
    repo: RunHistoryRepository,
    art_keys: Mapping[str, ArticleKeys] | None = None,
    sit_keys: Mapping[str, SituationKeys] | None = None,
    store: SituationStore | None = None,
) -> tuple[dict[str, list[str]], dict[str, str], list[dict[str, object]]]:
    """規則による割当に確認を課す (`assign_gate`)。**入力は書き換えず新しい組を返す**。

    判定は ``ASSIGN_ML=1`` かつモデルがあれば ML (`assign_model`)、なければ埋込の類似度 0.6。
    ``ASSIGN_ML=1`` かつ ``ASSIGN_PROBE_FEATURE=1`` なら gemma4:26b の P(yes) を ML の
    特徴量にもう 1 列足す (F2b、既定 off、data/eval/f2_report.md)。
    shadow: 落ちるはずの割当を記録するだけ / on: 落ちた記事を未割当へ戻す (detect の候補になる)。
    ⚠ 埋込が作れなければ割当を残す — 関門の失敗で台帳の挙動を変えない。
    """
    from src.assessment.assign_gate import gate_mode

    mode = gate_mode()
    kept = {sid: list(aids) for sid, aids in new_by_sid.items()}
    by = dict(assigned_by_aid)
    rest = list(unassigned)
    if mode == "off" or not kept:
        return kept, by, rest
    try:
        sit_vecs, art_vecs = await _gate_vectors(kept, situation_titles, repo)
        probe_p_yes = await _probe_assign_evidence(
            kept, art_keys=art_keys, sit_keys=sit_keys, repo=repo
        )
        decide, judge = _gate_decider(
            kept,
            sit_vecs,
            art_vecs,
            repo=repo,
            art_keys=art_keys,
            sit_keys=sit_keys,
            store=store,
            probe_p_yes=probe_p_yes,
        )
    except Exception as e:  # noqa: BLE001 — 確認できなくても台帳の割当は続ける
        _log.warning("assign_gate_embed_failed", error=str(e)[:160], mode=mode)
        return kept, by, rest
    dropped = [
        (sid, aid, score)
        for sid in sorted(kept)
        for aid in kept[sid]
        for passed, score in [decide(sid, aid)]
        if not passed
    ]
    _log_gate(mode, judge, kept, by, dropped, art_vecs)
    if mode != "on" or not dropped:
        return kept, by, rest
    return _drop_assignments(kept, by, rest, dropped, pool_by_id)


async def _gate_vectors(
    kept: Mapping[str, list[str]],
    situation_titles: Mapping[str, str],
    repo: RunHistoryRepository,
    *,
    save_fresh: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """情勢の題名と記事の要約埋込 (無い記事はその場で作る。``save_fresh=False`` は保存しない)。"""
    sids = sorted(kept)
    titles = [situation_titles.get(s, "") for s in sids]
    sit_vecs = dict(zip(sids, await _embed_texts(titles), strict=True))
    aids = sorted({a for v in kept.values() for a in v})
    art_vecs = _unit_vectors(repo.load_summary_embeddings(aids))
    # ⚠ プールの記事には要約が無いので DB から引く (見出しだけで作ると保存済みと形が食い違う)
    inputs = repo.summary_embedding_inputs([a for a in aids if a not in art_vecs])
    fresh_ids = sorted(inputs)
    fresh_vecs = await _embed_texts([inputs[a] for a in fresh_ids])
    fresh = dict(zip(fresh_ids, fresh_vecs, strict=True))
    art_vecs.update({a: v for a, v in fresh.items() if v is not None})
    if save_fresh:
        _save_fresh_summary_embeddings(repo, fresh)
    return sit_vecs, art_vecs


def _gate_decider(
    kept: Mapping[str, list[str]],
    sit_vecs: Mapping[str, Any],
    art_vecs: Mapping[str, Any],
    *,
    repo: RunHistoryRepository,
    art_keys: Mapping[str, ArticleKeys] | None,
    sit_keys: Mapping[str, SituationKeys] | None,
    store: SituationStore | None,
    probe_p_yes: Mapping[tuple[str, str], float | None] | None = None,
) -> tuple[Callable[[str, str], tuple[bool, float | None]], str]:
    """(情勢, 記事) → (通すか, 点数) の判定器と、その名前 ('ml' / 'embed')。

    ``probe_p_yes`` (F2b、既定 None = 未使用): (situation_id, article_id) → gemma4:26b の
    P(yes)。probe モデル (``load_assign_model_probe``) があり、かつ該当組に値があるときだけ
    base の特徴量に logit を 1 列足した拡張モデルで判定する。それ以外は base モデルのまま
    (旧挙動を保つ — 本番モデルの切替ごとの再検証を要さない)。
    """
    from src.assessment.assign_gate import evaluate_gate
    from src.assessment.assign_model import (
        assign_ml_enabled,
        load_assign_model,
        load_assign_model_probe,
    )

    def by_embed(sid: str, aid: str) -> tuple[bool, float | None]:
        r = evaluate_gate(article_vec=art_vecs.get(aid), situation_vec=sit_vecs.get(sid))
        return r.passed, r.cos

    model = load_assign_model() if assign_ml_enabled() else None
    if model is None or art_keys is None or sit_keys is None or store is None:
        return by_embed, "embed"
    probe_model = load_assign_model_probe()
    seed_c = _seed_centroids(sorted(kept), art_vecs, repo=repo, store=store)
    created = {a: r.created_at for a, r in repo.get_articles_by_ids(sorted(art_vecs)).items()}

    def by_ml(sid: str, aid: str) -> tuple[bool, float | None]:
        av, sv = art_vecs.get(aid), sit_vecs.get(sid)
        if av is None or sv is None or aid not in art_keys or sid not in sit_keys:
            return by_embed(sid, aid)  # 材料が揃わなければ埋込の関門で判定する
        from src.assessment.assign_features import append_probe_feature, assign_feature_vector

        sk = sit_keys[sid]
        seed = seed_c.get(sid)
        base = assign_feature_vector(
            art_keys[aid],
            sk,
            cos_title=float(av @ sv),
            cos_seed=None if seed is None else float(av @ seed),
            age_days=_days_between(sk.row.opened_at, created.get(aid)),
        )
        p_yes = None if probe_p_yes is None else probe_p_yes.get((sid, aid))
        if probe_model is not None and p_yes is not None:
            from src.assessment.assign_probe import probe_logit

            x = append_probe_feature(base, probe_logit(p_yes))
            p = probe_model.probability(x)
            return p >= probe_model.threshold, p
        p = model.probability(base)
        return p >= model.threshold, p

    return by_ml, "ml"


async def _probe_assign_evidence(
    kept: Mapping[str, list[str]],
    *,
    art_keys: Mapping[str, ArticleKeys] | None,
    sit_keys: Mapping[str, SituationKeys] | None,
    repo: RunHistoryRepository,
) -> dict[tuple[str, str], float | None]:
    """``ASSIGN_PROBE_FEATURE=1`` のときだけ、各組の P(yes) (gemma4:26b) を読む (F2b)。

    既定 off。material (art_keys/sit_keys) が無い・flag off・ASSIGN_ML off・probe モデルが
    無いときは空で返す — 呼び出し側 (``_gate_decider``) はそのまま base モデルへ退避する。
    1 件の probe 失敗で台帳の割当は止めない (None を記録して続ける)。
    """
    from src.assessment.assign_model import assign_ml_enabled, load_assign_model_probe
    from src.assessment.assign_probe import assign_probe_feature_enabled, probe_assign_p_yes

    out: dict[tuple[str, str], float | None] = {}
    if (
        not assign_probe_feature_enabled()
        or not assign_ml_enabled()
        or art_keys is None
        or sit_keys is None
        or load_assign_model_probe() is None
    ):
        return out
    from src.config_loader import load_app_config

    config = load_app_config()
    aids = sorted({a for v in kept.values() for a in v})
    arts = repo.get_articles_by_ids(aids)
    for sid in sorted(kept):
        sk = sit_keys.get(sid)
        if sk is None:
            continue
        for aid in kept[sid]:
            ak = art_keys.get(aid)
            art = arts.get(aid)
            if ak is None or art is None:
                continue
            try:
                out[(sid, aid)] = await probe_assign_p_yes(
                    situation_title=sk.row.title,
                    anchors=sk.row.anchors,
                    article_title=ak.title,
                    article_summary=art.summary or "",
                    config=config,
                )
            except Exception as e:  # noqa: BLE001 — 1 件の失敗で台帳の割当を止めない
                _log.warning(
                    "assign_probe_failed", situation_id=sid, article_id=aid, error=str(e)[:160]
                )
                out[(sid, aid)] = None
    return out


def _seed_centroids(
    sids: Sequence[str],
    art_vecs: Mapping[str, Any],
    *,
    repo: RunHistoryRepository,
    store: SituationStore,
) -> dict[str, Any]:
    """情勢ごとの開設時の記事 (seed) の埋込の平均 (正規化)。"""
    import numpy as np

    seeds = store.evidence_ids_by_situation(list(sids), assigned_by="seed")
    seed_ids = sorted({a for v in seeds.values() for a in v})
    vecs = _unit_vectors(repo.load_summary_embeddings(seed_ids))
    out: dict[str, Any] = {}
    for sid, aids in seeds.items():
        got = [vecs[a] for a in aids if a in vecs]
        if got:
            mean = np.mean(got, axis=0)
            norm = float(np.linalg.norm(mean))
            if norm:
                out[sid] = mean / norm
    return out


def _days_between(opened_at: str, created_at: object) -> float:
    try:
        a = datetime.fromisoformat(str(opened_at).replace("Z", "+00:00"))
        b = (
            created_at
            if isinstance(created_at, datetime)
            else datetime.fromisoformat(str(created_at))
        )
        return (b - a).total_seconds() / 86400
    except (TypeError, ValueError):
        return 0.0


def _log_gate(
    mode: str,
    judge: str,
    kept: Mapping[str, list[str]],
    by: Mapping[str, str],
    dropped: Sequence[tuple[str, str, float | None]],
    art_vecs: Mapping[str, Any],
) -> None:
    for sid, aid, score in dropped[:_ASSIGN_GATE_LOG_MAX]:
        _log.info(
            "assign_gate_drop",
            mode=mode,
            judge=judge,
            situation_id=sid,
            article_id=aid,
            rule=by.get(aid, ""),
            score=None if score is None else round(score, 3),
        )
    _log.info(
        "assign_gate",
        mode=mode,
        judge=judge,
        checked=sum(len(v) for v in kept.values()),
        dropped=len(dropped),
        no_vector=sum(1 for v in kept.values() for a in v if art_vecs.get(a) is None),
    )


def _drop_assignments(
    kept: Mapping[str, list[str]],
    by: Mapping[str, str],
    rest: Sequence[dict[str, object]],
    dropped: Sequence[tuple[str, str, float | None]],
    pool_by_id: Mapping[str, Mapping[str, object]],
) -> tuple[dict[str, list[str]], dict[str, str], list[dict[str, object]]]:
    """落ちた割当を外し、どの情勢にも残らない記事を未割当へ戻す (新しい組を返す)。"""
    drop_set = {(s, a) for s, a, _ in dropped}
    new_kept = {s: [a for a in v if (s, a) not in drop_set] for s, v in kept.items()}
    new_kept = {s: v for s, v in new_kept.items() if v}
    still = {a for v in new_kept.values() for a in v}
    gone = [a for _, a, _ in dropped if a not in still]
    new_by = {a: r for a, r in by.items() if a not in gone}
    back = [dict(pool_by_id.get(a, {"article_id": a})) for a in dict.fromkeys(gone) if a in by]
    new_rest = [*rest, *back]
    return new_kept, new_by, new_rest


def _save_fresh_summary_embeddings(repo: RunHistoryRepository, vecs: Mapping[str, Any]) -> None:
    """その場で作った要約埋込を保存する (次の run で作り直さない)。失敗しても割当は続ける。"""
    if not vecs:
        return
    try:
        from src.tools.model_tiers import resolve_embedding_model

        repo.save_summary_embeddings(
            {a: v for a, v in vecs.items() if v is not None}, model=resolve_embedding_model()
        )
    except Exception as e:  # noqa: BLE001
        _log.warning("assign_gate_save_embeddings_failed", error=str(e)[:160])


def _unit_vectors(vecs: Mapping[str, Any]) -> dict[str, Any]:
    import numpy as np

    out: dict[str, Any] = {}
    for key, v in vecs.items():
        arr = np.asarray(v, dtype=np.float32)
        norm = float(np.linalg.norm(arr))
        if norm:
            out[key] = arr / norm
    return out


async def _embed_texts(texts: Sequence[str]) -> list[Any]:
    """正規化済み埋込をまとめて作る (空文字は None)。"""
    import numpy as np

    from src.config_loader import load_app_config
    from src.tools.embedding_client import OllamaEmbeddingClient
    from src.tools.model_tiers import resolve_embedding_model

    client = OllamaEmbeddingClient(
        base_url=load_app_config().ollama_base_url, model=resolve_embedding_model()
    )
    out: list[Any] = []
    for text in texts:
        body = (text or "").strip()
        if not body:
            out.append(None)
            continue
        arr = np.asarray((await client.embed(body)).vector, dtype=np.float32)
        norm = float(np.linalg.norm(arr))
        out.append(arr / norm if norm else None)
    return out


async def _detect_scope_vectors(
    active: Sequence[SituationRow],
    detect_input: Sequence[Mapping[str, object]],
    repo: RunHistoryRepository,
) -> tuple[list[tuple[str, str, Any]], list[tuple[str, Any, bool]]]:
    """情勢の題名と候補記事の埋込を揃える (要約が無い記事は見出しで代替)。"""
    import numpy as np

    from src.config_loader import load_app_config
    from src.tools.embedding_client import OllamaEmbeddingClient
    from src.tools.model_tiers import resolve_embedding_model

    config = load_app_config()

    def _unit(vec: Any) -> Any:
        arr = np.asarray(vec, dtype=np.float32)
        norm = float(np.linalg.norm(arr))
        return arr / norm if norm else None

    aids = [str(a.get("article_id", "")) for a in detect_input if a.get("article_id")]
    stored = repo.load_summary_embeddings(aids)
    client = OllamaEmbeddingClient(base_url=config.ollama_base_url, model=resolve_embedding_model())
    cands: list[tuple[str, Any, bool]] = []
    for art in detect_input:
        aid = str(art.get("article_id", ""))
        if aid in stored:
            vec = _unit(stored[aid])
            if vec is not None:
                cands.append((aid, vec, True))
                continue
        title = str(art.get("title", "")).strip()
        if not title:
            continue
        vec = _unit((await client.embed(title)).vector)
        if vec is not None:
            cands.append((aid, vec, False))
    sits: list[tuple[str, str, Any]] = []
    for row in active:
        title = row.title.strip()
        if not title:
            continue
        vec = _unit((await client.embed(title)).vector)
        if vec is not None:
            sits.append((row.situation_id, title, vec))
    return sits, cands


def _final_delta(
    *,
    prev: RevisionRow,
    was_dormant: bool,
    leading: str,
    confidence: str,
    claim: str,
    scope_expanded: bool,
) -> DeltaType:
    """delta 分類 (コード決定論)。基本分類の no_change を escalated/claim_revised で細分。"""
    base = compute_delta_type(
        prev_leading=prev.leading_hypothesis,
        prev_confidence=prev.confidence,
        leading=leading,
        confidence=confidence,
        was_dormant=was_dormant,
    )
    if base == "no_change" and scope_expanded:
        return "escalated"
    if base == "no_change" and claim.strip() != prev.claim.strip():
        return "claim_revised"
    return base


def refresh_ledger_assignments(
    *,
    repo: RunHistoryRepository,
    store: SituationStore,
    db_path: Path,
    now: datetime | None = None,
) -> int:
    """割当のみの台帳リフレッシュ (LLM ゼロ・revision/report 生成なし)。

    staleness auto-trigger 用 (状態中心の原則: **収集イベント=軽い状態更新 (決定論)、
    評価とレポート生成=定時**)。stateful フル synthesis (5-12 LLM 呼出) を収集
    pipeline の尻尾で回すと 1800s 予算を構造的に超える (2026-07-04 実測 3 連続 timeout)。
    新着はここで証拠として台帳に載り、次の定時 run が増分 ACH で評価する。
    返り値: 新規に割当てた記事数。
    """
    from src.synthesis.generator import _build_high_importance_cross_axis, _resolve_period
    from src.synthesis.grounded.pipeline import _POOL_IMPORTANCE

    now_dt = now or datetime.now(UTC)
    now_iso = now_dt.isoformat()
    _s, _e, _label, lookback, _bw = _resolve_period(period_type="daily", now=now_dt)
    pool = _build_high_importance_cross_axis(
        lookback_hours=lookback,
        db_path=db_path,
        limit=_STATEFUL_POOL_LIMIT,
        importance_levels=_POOL_IMPORTANCE,
    )
    pool_ids = [str(a.get("article_id", "")) for a in pool if a.get("article_id")]
    entities_by_id = repo.entity_keys_for_articles(pool_ids)
    situations = store.load_situations(("active", "dormant"))
    # standing (常設情報要求) は汎用 matcher の対象外 — 国 anchor による戦線バケット
    # 吸着の再発防止 (段A、収穫は harvest_standing_evidence 専用経路)。
    sit_keys = [build_situation_keys(r) for r in situations if r.kind != STANDING_KIND]
    already = store.assigned_article_ids()
    assigned = 0
    reopened_seen: set[str] = set()
    anchor_run = StrongAnchorRun(store)
    for a in pool:
        aid = str(a.get("article_id", ""))
        if not aid or aid in already:
            continue
        art = build_article_keys(
            article_id=aid,
            title=str(a.get("title", "")),
            entity_keys=frozenset(entities_by_id.get(aid, set())),
        )
        matched = match_situation(art, sit_keys)
        if strong_anchor_blocks(
            matched, art, entity_keys=entities_by_id.get(aid, set()), run=anchor_run
        ):
            matched = None
        if matched is None:
            continue
        sit, by = matched
        if store.record_assignment(
            situation_id=sit.row.situation_id, article_id=aid, added_at=now_iso, assigned_by=by
        ):
            assigned += 1
        # 監査 backlog 2026-07-05: dormant→active の無言反転で reopened シグナルが
        # 喪失していた (auto-trigger 軽量経路)。revision として可視化してから反転する。
        _reactivate_if_dormant(
            store=store, sit_row=sit.row, now_iso=now_iso, reopened_seen=reopened_seen
        )
        store.touch_situation(sit.row.situation_id, last_evidence_at=now_iso, status="active")
    # 常設情報要求 (段A): 開設 (冪等) + 専用収穫 R1-R3。flag off なら何もしない。
    standing_added = 0
    if standing_enabled():
        ensure_standing_situations(store=store, now_iso=now_iso)
        standing_added = harvest_standing_evidence(
            store=store, repo=repo, db_path=db_path, now_iso=now_iso, lookback_hours=lookback
        )
    dormant, closed = _sweep_lifecycle(store=store, now=now_dt)
    _log.info(
        "ledger_assignments_refreshed",
        pool=len(pool),
        assigned=assigned,
        standing=standing_added,
        dormant=dormant,
        closed=closed,
    )
    return assigned


def rebuild_relations(*, store: SituationStore, sit_keys: list[SituationKeys], now_iso: str) -> int:
    """active/dormant Situation 間の関係エッジを決定論で再構築 (共有 anchor、冪等)。

    same_actor / same_campaign = 強 anchor の共有、shared_nation = 国 2 つ以上の共有。
    時系列 (temporal_sequence) は event_date 被覆が上がるまで見送り。因果は主張しない (§3.4)。
    """
    added = 0
    for i, a in enumerate(sit_keys):
        for b in sit_keys[i + 1 :]:
            shared_strong = a.strong & b.strong
            for key in sorted(shared_strong):
                t, _, v = key.partition(":")
                rel = {"actor": "same_actor", "campaign": "same_campaign"}.get(t)
                if rel:
                    store.add_relation(
                        a_id=a.row.situation_id,
                        b_id=b.row.situation_id,
                        rel_type=rel,
                        basis=v,
                        now_iso=now_iso,
                    )
                    added += 1
            shared_nations = a.nations & b.nations
            if len(shared_nations) >= 2:
                store.add_relation(
                    a_id=a.row.situation_id,
                    b_id=b.row.situation_id,
                    rel_type="shared_nation",
                    basis="+".join(sorted(shared_nations)[:4]),
                    now_iso=now_iso,
                )
                added += 1
    return added


def _trajectory_note(revs: list[RevisionRow]) -> str:
    """期間内 revision 列 → 軌跡の決定論要約 (weekly/monthly の delta_note)。"""
    seq = [r.delta_type for r in revs if r.delta_type != "no_change"]
    if not seq:
        return f"期間内 {len(revs)} 回更新 (判定は不変)"
    return f"期間内の推移: {'→'.join(seq)} ({len(revs)} revisions)"


def _strongest_delta(revs: list[RevisionRow]) -> str:
    """期間内で最も大きい delta (weekly/monthly 判定の delta_type、決定論優先順)。"""
    order = (
        "hypothesis_flip",
        "opened",
        "escalated",
        "reopened",
        "strengthened",
        "weakened",
        "claim_revised",
        "closing",
    )
    present = {r.delta_type for r in revs}
    for d in order:
        if d in present:
            return d
    return "no_change"


def _japan_related_for_keys(claim: str, keys: set[str]) -> bool:
    """claim + entity キー集合から日本関連 (当事=party) かを判定する (決定論)。

    H4 (japan_relevance SSoT 化): 言及のみ (mentioned_country:JP) は routing が意図的に
    排除する層なので、salience のブーストにも乗せない (当事 = party のみ真)。
    """
    from src.cti.japan_relevance import japan_claim_relevance

    return japan_claim_relevance(claim, keys) == "party"


def _is_japan_related(j: KeyJudgment, entities_by_id: dict[str, set[str]]) -> bool:
    """判定が日本に関わるか (salience の日本関連フラグ、決定論)。"""
    keys = {k for e in j.evidence for k in entities_by_id.get(e.article_id, set())}
    return _japan_related_for_keys(j.claim, keys)


def _revision_to_judgment(
    sid: str, rev: RevisionRow, *, domain: str = "unclassified"
) -> KeyJudgment:
    """standing fallback 用: 保存済み revision を KeyJudgment に復元 (新規 LLM なし)。"""
    hyps = tuple(
        HypothesisScore(
            hypothesis=str(h.get("hypothesis", "")),
            consistent=int(h.get("consistent", 0)),
            inconsistent=int(h.get("inconsistent", 0)),
            verdict=str(h.get("verdict", "viable")),  # type: ignore[arg-type]
        )
        for h in json.loads(rev.hypotheses_json or "[]")
    )
    return KeyJudgment(
        id=sid,
        claim=rev.claim,
        domain=domain,
        leading_hypothesis=rev.leading_hypothesis,
        confidence=rev.confidence,  # type: ignore[arg-type]
        confidence_basis=rev.confidence_basis,
        hypotheses=hyps,
        evidence=(),
        key_assumptions=tuple(json.loads(rev.assumptions_json or "[]")),
        missing_evidence=tuple(json.loads(rev.missing_json or "[]")),
        indicators=tuple(json.loads(rev.indicators_json or "[]")),
        claim_type=rev.claim_type,
        implication=rev.implication,
    )


# 射影用の証拠再水和上限。抜粋表示は render 側で更に絞る (excerpts[:3])。
# 上限到達時も大半の Situation (数十件) は全量が入り、article_count の正直さを保つ。
_REHYDRATE_EVIDENCE_LIMIT = 200


def _rehydrate_for_projection(
    judgments: list[KeyJudgment],
    *,
    store: SituationStore,
    repo: RunHistoryRepository,
    evidence_limit: int = _REHYDRATE_EVIDENCE_LIMIT,
) -> list[KeyJudgment]:
    """standing/trajectory 判定に台帳証拠と日本関連フラグを復元する (監査 2026-07-05 P3)。

    ``_revision_to_judgment`` は evidence=() で復元するため、weekly/monthly の旗艦報告が
    article_count=0 + source_caveat「本評価は接地証拠が乏しく」という**虚偽**を出し、
    さらに japan_related が常に False で W_JP boost が weekly headline 選定で死んでいた。
    証拠は台帳に永続済み — 射影時に決定論で再水和する (LLM なし)。

    状態分離 (2026-07-16): EvidenceItem に載せるのは **評価済み** 行のみ (割当だけの行を
    「中立の証拠 (内容なし)」に化けさせない)。日本関連 / PIR 再導出の entity 幅は従来通り
    全割当記事から取り、未評価分は unassessed_count で正直に併記する。
    """
    out: list[KeyJudgment] = []
    for j in judgments:
        try:
            ev = tuple(
                EvidenceItem(
                    article_id=e["article_id"],
                    source_tier=e["source_tier"],
                    attribution_basis=e["attribution_basis"],  # type: ignore[arg-type]
                    excerpt=e["excerpt"],
                    polarity=e["polarity"],  # type: ignore[arg-type]
                )
                for e in store.evidence_items(j.id, limit=evidence_limit)
            )
            counts = store.evidence_state_counts([j.id]).get(j.id, {})
            jj = replace(
                j,
                evidence=ev,
                unassessed_count=max(0, counts.get("total", 0) - counts.get("assessed", 0)),
            )
            # entity 幅は評価済みに限定しない: 割当記事も観測として japan/PIR 導出に使う
            # (旧実装は bare 行込みの evidence 全行から取っていた — 幅を維持する)。
            all_ids = sorted(store.evidence_ids_by_situation([j.id]).get(j.id, set()))
            ents = repo.entity_keys_for_articles(all_ids) if all_ids else {}
            keys = {k for aid in all_ids for k in ents.get(aid, set())}
            jj = replace(jj, japan_related=_japan_related_for_keys(jj.claim, keys))
            # L1b: standing/trajectory 判定の pir_ids も現 entity から再導出 (非空時のみ)。
            # 開設時に空だった situation の salience が PIR 盲目にならないよう自己修復する。
            if all_ids:
                fresh_pir = _pir_ids_for_articles(all_ids, ents)
                if fresh_pir:
                    jj = replace(jj, pir_ids=fresh_pir)
        except Exception as e:  # noqa: BLE001 — 再水和失敗は素の判定で続行 (報告を止めない)
            _log.warning("evidence_rehydrate_failed", situation_id=j.id, error=str(e))
            jj = j
        out.append(jj)
    return out


def _closing_judgments(
    *,
    store: SituationStore,
    repo: RunHistoryRepository,
    start_iso: str,
    moved_ids: set[str],
) -> list[KeyJudgment]:
    """期間内に close された Situation を「収束」判定として射影する。

    監査 backlog 2026-07-05: closing revision は lifecycle sweep が生成するが、
    closed は割当/standing の母集団 (active/dormant) から外れるため、ここで
    拾わないと朝刊の「収束」が構造的に空のままになる。render 側は
    delta_type != no_change を【変化した判定】に載せるので「収束」ラベルで出る。
    """
    out: list[KeyJudgment] = []
    for r in store.load_situations(("closed",)):
        if not r.closed_at or r.closed_at < start_iso or r.situation_id in moved_ids:
            continue
        rev = store.latest_revision(r.situation_id)
        if rev is None:
            continue
        out.append(
            replace(
                _revision_to_judgment(r.situation_id, rev, domain=r.domain),
                delta_type="closing",
                pir_ids=r.pir_ids,
            )
        )
    return _rehydrate_for_projection(out, store=store, repo=repo, evidence_limit=5)


async def build_estimate_stateful(  # noqa: PLR0915 — 更新オペレーションの主経路 (段階は関数分割済)
    *,
    llm: LLMClient,
    period_type: str,
    repo: RunHistoryRepository,
    store: SituationStore,
    now: datetime | None = None,
    db_path: Path = Path("data/run_history.db"),
    kev_set: frozenset[str] | None = None,
    fast_llm: LLMClient | None = None,
    reassess_cap: int | None = None,
    open_new: bool = True,
) -> Estimate:
    """台帳を更新し、本 run で動いた判定の Estimate を返す (SYNTHESIS_STATE=1 の出力源)。

    ``fast_llm`` (26B) が渡されれば入力の多い triage (detect-new: 未割当を読んで新規 claim を
    選ぶ) に使う。narrative 推論 (ACH/adversarial 等) は主 ``llm`` (Dense 31B) のまま。
    None なら detect も ``llm`` を流用 (後方互換)。
    """
    from src.cti.source_basis import classify_source_tier
    from src.synthesis.generator import _build_high_importance_cross_axis, _resolve_period
    from src.synthesis.grounded.adversary import adversarial_review, apply_adversarial
    from src.synthesis.grounded.pipeline import (
        _CONTEXT_WINDOW_HOURS,
        _MAX_HISTORICAL_PER_CLAIM,
        _POOL_IMPORTANCE,
    )

    # 新規開設の採点・反証役・見立て変更時の書き直しは Step.LEDGER_ACH_AUX (旧 SYNTHESIS_ANALYSIS
    # 借用。解決先・timeout・印は借り元と同じ)。増分の採点 (incremental_ground_and_score) は
    # 学習した課題そのものなので ``llm`` のまま
    aux_llm = client_for_step(llm, Step.LEDGER_ACH_AUX)
    now_dt = now or datetime.now(UTC)
    now_iso = now_dt.isoformat()
    start, end, label, lookback, _bw = _resolve_period(period_type=period_type, now=now_dt)

    pool = _build_high_importance_cross_axis(
        lookback_hours=lookback,
        db_path=db_path,
        limit=_STATEFUL_POOL_LIMIT,
        importance_levels=_POOL_IMPORTANCE,
    )
    considered = considered_article_count(
        repo, since_iso=(now_dt - timedelta(hours=lookback)).isoformat(), until_iso=now_iso
    )
    log_pool_capped(pool, considered=considered, period_type=period_type)
    pool_ids = [str(a.get("article_id", "")) for a in pool if a.get("article_id")]
    entities_by_id = repo.entity_keys_for_articles(pool_ids)
    title_by_id = {str(a.get("article_id", "")): str(a.get("title", "")) for a in pool}

    situations = store.load_situations(("active", "dormant"))
    standing_sids = {r.situation_id for r in situations if r.kind == STANDING_KIND}
    row_by_sid = {r.situation_id: r for r in situations}
    latest_revs: dict[str, RevisionRow] = {}
    sit_keys: list[SituationKeys] = []
    for row in situations:
        rev = store.latest_revision(row.situation_id)
        if rev is not None:
            latest_revs[row.situation_id] = rev
        if row.kind == STANDING_KIND:
            continue  # standing は汎用 matcher の対象外 (収穫は専用経路。revision は評価に使う)
        sit_keys.append(build_situation_keys(row, claim_type=rev.claim_type if rev else ""))

    # ---- 1. 割当 (決定論): 新着記事 → 既存 Situation。書込は ACH 後 (rich な証拠行を優先) ----
    already = store.assigned_article_ids()
    new_by_sid: dict[str, list[str]] = {}
    assigned_by_aid: dict[str, str] = {}
    unassigned: list[dict[str, object]] = []
    art_keys_by_id: dict[str, ArticleKeys] = {}
    anchor_run = StrongAnchorRun(
        store,
        {sid: rev.claim for sid, rev in latest_revs.items()}
        | {r.situation_id: "" for r in situations if r.situation_id not in latest_revs},
    )
    for a in pool:
        aid = str(a.get("article_id", ""))
        if not aid or aid in already:
            continue
        art = build_article_keys(
            article_id=aid,
            title=title_by_id.get(aid, ""),
            entity_keys=frozenset(entities_by_id.get(aid, set())),
        )
        art_keys_by_id[aid] = art
        matched = match_situation(art, sit_keys)
        if strong_anchor_blocks(
            matched,
            art,
            entity_keys=entities_by_id.get(aid, set()),
            run=anchor_run,
            defer_shadow_log=True,
        ):
            matched = None
        if matched is None:
            unassigned.append(a)
        else:
            sit, by = matched
            new_by_sid.setdefault(sit.row.situation_id, []).append(aid)
            assigned_by_aid[aid] = by
    # 規則の割当に埋込の確認を課す (規則は候補を出す役。同じ情勢率は anchor 31% / token 4%)
    new_by_sid, assigned_by_aid, unassigned = await _apply_assign_gate(
        new_by_sid=new_by_sid,
        assigned_by_aid=assigned_by_aid,
        unassigned=unassigned,
        pool_by_id={str(a.get("article_id", "")): a for a in pool},
        situation_titles={r.situation_id: r.title for r in situations},
        repo=repo,
        art_keys=art_keys_by_id,
        sit_keys={k.row.situation_id: k for k in sit_keys},
        store=store,
    )
    anchor_run.flush_shadow(
        new_by_sid
    )  # 関門を通って残る割当だけを shadow log (確率は関門内で閉じる)

    # ---- 1a. standing (常設情報要求) の開設 + 専用収穫 (段A: 評価には回さない) ----
    if standing_enabled():
        ensure_standing_situations(store=store, now_iso=now_iso)
        harvest_standing_evidence(
            store=store, repo=repo, db_path=db_path, now_iso=now_iso, lookback_hours=lookback
        )

    # ---- 1b. 再評価キュー: 毎時 refresh が先に割当てた未読証拠を台帳から回収 ----
    # refresh_ledger_assignments (割当のみ・LLM ゼロ) が載せた証拠は already に入るため
    # 上の走査には現れない。read_at IS NULL (未読) を台帳自身から導出して増分 ACH に
    # 渡す。これが無いと割当が評価を永久に追い越す (2026-07-11 実測: 33/63 Situation の
    # 飢餓)。旧「最終 revision より新しい」比較は revision が立つたびに未読分を黙って
    # 脱落させていた (2026-07-16 状態分離で根治)。
    backlog = store.unread_evidence(per_situation_limit=_UNREAD_PER_SITUATION)
    for sid, aids in backlog.items():
        cur = new_by_sid.setdefault(sid, [])
        known_aids = set(cur)
        cur.extend(a for a in aids if a not in known_aids)
    # 段B: standing は event と競合させず専用の予約枠で選ぶ (cap の内数 = 総呼出不変)。
    standing_unassessed = {sid: new_by_sid.get(sid, []) for sid in standing_sids}
    if standing_sids:
        new_by_sid = {sid: v for sid, v in new_by_sid.items() if sid not in standing_sids}
    standing_sel: list[str] = []
    if standing_enabled() and standing_sids:
        standing_sel = select_standing_reassessments(
            standing_rows=[r for r in situations if r.kind == STANDING_KIND],
            unassessed=standing_unassessed,
            latest_rev_at={
                sid: latest_revs[sid].created_at for sid in standing_sids if sid in latest_revs
            },
            now_iso=now_iso,
            reserve=standing_reserve(),
        )
    # 証拠ゼロの standing は評価できない (sources 無し) — 予約枠を消費させない
    # (証拠ゼロの KP が毎 run 候補になり event 枠を空費した実測 07-13 の修正)。
    standing_batch: dict[str, list[str]] = {}
    for sid in standing_sel:
        aids = standing_unassessed.get(sid) or store.evidence_article_ids(
            sid, limit=_MAX_NEW_SOURCES_PER_UPDATE
        )
        if aids:
            standing_batch[sid] = aids

    # ---- 1c. 予算: 増分 ACH は高コストのため優先度順に cap、超過分は繰越し ----
    cap_env = os.environ.get(_REASSESS_CAP_ENV, "").strip()
    cap = (
        int(cap_env)
        if cap_env.isdigit() and int(cap_env) > 0
        else _MAX_UPDATES_BY_PERIOD.get(period_type, _MAX_UPDATES_BY_PERIOD["daily"])
    )
    if reassess_cap is not None and reassess_cap > 0:
        cap = reassess_cap  # 毎時の増分再評価 (開設なし・小 cap) 用の明示指定
    # standing 予約枠は cap の内数 (event 側を縮めて総 LLM 呼出を不変に保つ)
    event_cap = max(1, cap - len(standing_batch))
    # 地政学の文脈情勢も予約枠の内数 (2026-09-19)。除外ではなく配分 — 鮮度を保ったまま
    # 単一事象 (サイバー) の更新枠を空ける
    rev_at = {sid: r.created_at for sid, r in latest_revs.items()}
    cyber_candidates, geo_reserved = split_geo_reserved(
        new_by_sid,
        {r.situation_id: r.domain for r in situations},
        rev_at,
        reserve=min(geo_reserve(), max(0, event_cap - 1)),
    )
    if geo_reserved:
        _log.info(
            "geo_reserved_reassessments",
            reserved=sorted(geo_reserved),
            geo_candidates=sum(
                1 for sid in new_by_sid if sid not in cyber_candidates and sid not in geo_reserved
            )
            + len(geo_reserved),
        )
    selected_sids, deferred_sids = select_reassessments(
        cyber_candidates,
        rev_at,
        cap=max(1, event_cap - len(geo_reserved)),
    )
    selected_sids = [*selected_sids, *geo_reserved]
    # 予約から漏れた地政学は繰越 (証拠は下の deferred 経路で bare 保存される)
    deferred_sids = [
        *deferred_sids,
        *(sid for sid in new_by_sid if sid not in cyber_candidates and sid not in geo_reserved),
    ]
    # 繰越 Situation の pool 由来割当は bare 証拠として先に永続化する (割当は失わない。
    # 評価は次 run が unread_evidence 経由で回収する)。backlog 由来は台帳に既存。
    for sid in deferred_sids:
        pool_aids = [a for a in new_by_sid[sid] if a in assigned_by_aid]
        for aid in pool_aids:
            store.record_assignment(
                situation_id=sid,
                article_id=aid,
                added_at=now_iso,
                assigned_by=assigned_by_aid[aid],  # type: ignore[arg-type]
            )
        if pool_aids:
            store.touch_situation(sid, last_evidence_at=now_iso, status="active")
    if deferred_sids:
        _log.warning(
            "stateful_reassess_deferred",
            cap=cap,
            selected=len(selected_sids),
            deferred=len(deferred_sids),
            backlog_situations=len(backlog),
            deferred_sids=deferred_sids[:10],
        )
    new_by_sid = {sid: new_by_sid[sid] for sid in selected_sids}
    # 段B: 選定された standing を評価対象に合流 (staleness 選定で新着ゼロなら既存証拠で問い直す)
    new_by_sid.update(standing_batch)
    if standing_batch:
        _log.info(
            "standing_reassessments_selected",
            selected=sorted(standing_batch),
            event_cap=event_cap,
        )

    # ---- 2. detect-new: 未割当残余から新規開設候補 (PIR + 使命序列 + 落選理由) ----
    try:
        from src.pir.integration import build_synthesis_pir_context, get_pir_config

        pir_context = build_synthesis_pir_context(get_pir_config().priorities)
    except Exception:  # noqa: BLE001 — PIR 不在でも detect-new は動かす (基準は使命序列のみ)
        pir_context = []
    detect_input = unassigned[:_DETECT_INPUT_MAX]
    if len(unassigned) > _DETECT_INPUT_MAX:
        _log.warning("stateful_detect_input_capped", total=len(unassigned), cap=_DETECT_INPUT_MAX)
    # dup guard は standing も含む全 active (detect-new が常設問いを event として再開設しない)。
    # ⭐ ただし **候補記事と重なるものだけ** に絞る (2026-09-21): 一覧は追跡中 147 件で
    #    9,668 tok = detect プロンプトの 63% を占め、台帳が増えるほど無制限に伸びていた
    #    (本番は既に 13.6k tok で MLX の壁 14.1k に接していた)。詳細は detect_scope。
    #    ``DETECT_SCOPE_NARROW=0`` で従来 (全 active) に戻す。
    active_titles = await detect_active_titles(situations, detect_input, repo)
    # detect (未割当を読んで新規 claim を選ぶ triage) は入力が多いので fast ティアを使う。
    # ⚠ 元の理由「Dense 31B で 150 件を読むと 900s 超」は失効 (narrative も今は 26B MoE)。
    # ⭐ **モデルは gemma4:26b に明示固定** (v28)。fast の既定は s17 だが、detect だけは
    #   素の base のまま — 2026-09-19 の ML 前段・和集合・replay の検証が**すべてこの腕に
    #   紐づく**ため。s17 に替えるなら再検証が要る (未実施)。
    # ML 前段 (SYNTHESIS §47): 候補を確率上位 K 件に絞ってから LLM が claim を選ぶ。
    # 失敗時は絞らずに従来どおり (ML は可用性に影響させない)
    ml_scores: dict[str, float] = {}
    ml_kinds: dict[str, str] = {}
    ml_floor: set[str] = set()
    if not open_new:
        # 更新専用 (毎時の増分再評価): 新規開設は朝夕の定時 run に任せる
        detect_input = []
    try:
        ml_scores, ml_kinds, ml_floor = await _score_detect_ml(
            store=store, detect_input=detect_input
        )
    except Exception as exc:  # noqa: BLE001
        _log.warning("detect_ml_score_failed", error=type(exc).__name__)
    llm_input = detect_input
    top_k = detect_ml_prefilter_top_k()
    if top_k > 0:
        # 勧告 (月例・KEV 追加・注意喚起) は追跡単位にしない — ML の有無に関わらず決定論で外す
        rollup_ids = {
            str(a.get("article_id", ""))
            for a in detect_input
            if detect_ml_is_rollup_title(str(a.get("title", "") or ""))
        }
        # 下限保証: ML の採点が取れていればその判定 (high or 日本標的 breach)、無ければ high のみ
        high_ids = ml_floor or {
            str(a.get("article_id", ""))
            for a in detect_input
            if str(a.get("importance", "") or "") == "high"
        }
        all_ids = [str(a.get("article_id", "")) for a in detect_input]
        keep = set(
            detect_ml_compose_candidates(
                ml_scores if ml_scores else dict.fromkeys(all_ids, 0.0),
                top_k=top_k if ml_scores else 0,
                high_ids=high_ids,
                excluded=rollup_ids,
            )
        )
        llm_input = [a for a in detect_input if str(a.get("article_id", "")) in keep]
        _log.info(
            "detect_ml_prefilter",
            candidates=len(detect_input),
            kept=len(llm_input),
            top_k=top_k if ml_scores else 0,
            high_floor=len(high_ids - rollup_ids),
            rollup_dropped=len(rollup_ids),
        )
    _record_detect_scores(
        store=store,
        run_at=now_iso,
        scores=ml_scores,
        kinds=ml_kinds,
        detect_input=detect_input,
        llm_input=llm_input,
        floor_ids=ml_floor,
    )
    # detect の決定 (従来の LLM detect + ML 和集合 + 束ねの関門、または DETECT_DECOMPOSE=1 の
    # 分けた形)。束ねの記録 (detect_bundles) の行もここで作る
    detect_ctx = DetectContext(
        llm_input=llm_input,
        detect_input=detect_input,
        ml_scores=ml_scores,
        ml_kinds=ml_kinds,
        entities_by_id=entities_by_id,
        sit_keys=sit_keys,
        art_keys=art_keys_by_id,
        repo=repo,
        store=store,
        llm=fast_llm or llm,
        active_titles=active_titles,
        pir_context=pir_context,
        period_label=label,
        now_iso=now_iso,
    )
    decision = await decide_detect(detect_ctx)
    detected = decision.detected
    bundle_variant = decision.bundle_variant
    bundle_records = list(decision.bundle_records)
    # 分けた形の合流は通常の割当に足す (同じ run の増分 ACH で評価され、永続化・休眠復帰も同じ経路)
    if decision.merges:
        new_by_sid = {
            **new_by_sid,
            **{sid: [*new_by_sid.get(sid, []), *aids] for sid, aids in decision.merges.items()},
        }
        assigned_by_aid = {
            **assigned_by_aid,
            **{aid: "token" for aids in decision.merges.values() for aid in aids},
        }

    period_start = now_dt - timedelta(hours=lookback)
    context_start = now_dt - timedelta(hours=_CONTEXT_WINDOW_HOURS.get(period_type, 90 * 24))

    # ---- 3. LLM 判定: (a) 増分更新 (b) 新規開設のフル接地。永続化は adversarial 後 ----
    pending: list[dict[str, Any]] = []  # {kind, sid?, claim, domain, analysis, ...}

    for sid, new_aids in sorted(new_by_sid.items()):
        row = row_by_sid[sid]
        is_standing = row.kind == STANDING_KIND
        # standing は問いの**型**が競合仮説を決める (event の domain 選択を使わない)。
        # 昇格した問い (config_store 登録済み) はその型の骨格、現行 4 seed と
        # 引けなかった場合は POSTURE に倒れる = 挙動不変 (段B-3、fail-open)。
        hyp_override = hypotheses_for_standing(sid) if is_standing else None
        agg_signal, agg_measurement = _aggregate_signal_for(
            sid, is_standing=is_standing, repo=repo, db_path=db_path, now=now_dt
        )
        prev = latest_revs.get(sid)
        sources: list[dict[str, str]] = []
        tier_by_id: dict[str, str] = {}
        for aid in new_aids[:_MAX_NEW_SOURCES_PER_UPDATE]:
            src = _build_source(repo, aid)
            if src:
                sources.append(src)
                tier_by_id[aid] = classify_source_tier(src["feed_title"], src["feed_url"])
        if not sources:
            continue
        if prev is None:
            # revision の無い Situation (standing の初回評価 / event の異常系): フル接地
            analysis = await ground_and_score(
                llm=aux_llm,
                claim=row.title,
                domain=row.domain,
                sources=sources,
                tier_by_id=tier_by_id,
                hypotheses_override=hyp_override,
                # 初回評価にも集約を渡す — ここが最初の答えを決める場面で、
                # 落とすと記事数本の印象で確度が決まる (2026-09-16 実測で発生)。
                aggregate_signal=agg_signal,
            )
            first_claim = first_answer(
                title=row.title, leading=analysis.leading_hypothesis, is_standing=is_standing
            )
            pending.append(
                {
                    "kind": "opened",
                    "sid": sid,
                    "claim": first_claim,
                    "domain": row.domain,
                    "analysis": analysis,
                    "new_aids": new_aids,
                    "read_aids": [s["article_id"] for s in sources],
                    "fired": (),
                    "scope_expanded": False,
                    "was_dormant": row.status == "dormant",
                    "standing": is_standing,
                    "agg": agg_measurement,
                }
            )
            continue
        # 指標の持ち越し: open な予測は horizon の間ずっと再提示する。直前 revision の
        # 3 件だけを見せる旧挙動では、3 件上限に押し出された指標が照会されないまま
        # 30 日後に「外れ」と採点されていた ([[forecast.py]] module docstring 参照)。
        prior_view = _prior_view(
            prev,
            store.evidence_excerpts(sid),
            carried=store.open_indicators_for(sid, limit=CARRIED_INDICATORS_MAX),
            reset_internal_claim=is_standing and claim_reset_enabled(),
        )
        try:
            inc = await incremental_ground_and_score(
                llm=llm,
                situation_title=row.title,
                prior=prior_view,
                domain=row.domain,
                sources=sources,
                tier_by_id=tier_by_id,
                hypotheses_override=hyp_override,
                question=_standing_question(sid, row.title),
                aggregate_signal=agg_signal,
                no_japan_link=no_japan_link(
                    claim=prev.claim,
                    anchors=row.anchors,
                    entity_keys={k for a in new_aids for k in entities_by_id.get(a, set())},
                    evidence_text="\n".join(s["text"][:600] for s in sources),
                ),
            )
        except Exception as e:  # noqa: BLE001 — 1 Situation の失敗で run を止めない
            _log.warning("stateful_incremental_failed", situation=sid, error=str(e))
            continue
        # 累計集計の整合の影の記録 (ACH_COUNT_INVARIANT、出力不変)
        record_ach_count_shadow(situation_id=sid, prior=prior_view, inc=inc)
        if inc.claim == CLAIM_RESET_PLACEHOLDER:  # 書き直さず写された → 前回を保持
            inc = replace(inc, claim=prev.claim)
        # 提示できた指標だけに印を付ける (cap で載らなかった分は未照会のまま = 外れにしない)
        store.mark_forecasts_presented(sid, prior_view.indicators)
        pending.append(
            {
                "kind": "update",
                "sid": sid,
                "claim": inc.claim,
                "domain": row.domain,
                "analysis": inc.analysis,
                "new_aids": new_aids,
                "read_aids": [s["article_id"] for s in sources],
                "fired": inc.fired_indicators,
                "scope_expanded": inc.scope_expanded,
                "was_dormant": row.status == "dormant",
                "prev": prev,
                "standing": is_standing,
                "agg": agg_measurement,
            }
        )

    opened_count = 0
    bundle_outcomes: dict[str, tuple[Outcome, str | None, str]] = {}
    # LEDGER_SEED_STRICT: まとめ記事 (article_kinds) の判定に使う種別 (旗が off なら引かない)
    seed_kinds = _load_seed_kinds(repo, pool_ids)
    # LEDGER_SEED_PROBE (shadow): 開設の seed に問いを当てて確率を記録するだけ。run 全体の時間の期限
    # LEDGER_SEED_E2=1: 問いの結果 (E2) で拡張・過去文脈の行を実際に外す (probe も走る)
    seed_e2_apply = seed_e2_apply_enabled()
    seed_probe_on = seed_probe_mode() == "shadow" or seed_e2_apply
    seed_probe_deadline = run_deadline() if seed_probe_on else 0.0
    for c in detected.open:
        cid = _safe_claim_id(now_iso, bundle_variant, c.article_ids, c.claim)
        # 重複ガード: 既存 Situation に照合したら開設せず割当扱い (NetNut 型重複の根治)
        strong, nations = split_anchor_keys(
            frozenset().union(*(entities_by_id.get(a, set()) for a in c.article_ids))
            if c.article_ids
            else frozenset()
        )
        art_like = ArticleKeys(
            article_id="",
            title=c.claim,
            strong=strong,
            nations=frozenset(nations | nations_in_text(c.claim)),
            tokens=topic_tokens(c.claim),
        )
        dup = match_claim(art_like, sit_keys)
        if dup is not None and not await _claim_dup_confirmed(c.claim, dup[0].row.title):
            # ⚠ キーの重なりだけで繋ぐと **繋いだうち正しいのは 14%** (Opus ラベル 422 件)。
            #   誤って繋ぐと本来開設すべき追跡が消えるので、意味的にも近いかを確認する。
            _log.info(
                "claim_dup_rejected_by_embedding",
                situation_id=dup[0].row.situation_id,
                rule=dup[1],
            )
            dup = None
        dup_target: tuple[str, str] | None = (
            (dup[0].row.situation_id, dup[1]) if dup is not None else None
        )
        if dup_target is None:  # LEDGER_DUP_RESCUE: 同じ事案の既存情勢へ (旗 on のときだけ返る)
            rescued = try_rescue(
                store=store,
                sit_keys=sit_keys,
                entities_by_id=entities_by_id,
                titles_by_id=title_by_id,
                article_ids=c.article_ids,
                claim=c.claim,
                run_at=now_iso,
            )
            dup_target = (rescued.situation_id, "dup_rescue") if rescued else None
        if dup_target is not None:
            sid = dup_target[0]
            dup_by: AssignedBy = "dup_rescue" if dup_target[1] == "dup_rescue" else "token"
            for aid in c.article_ids:
                store.record_assignment(
                    situation_id=sid, article_id=aid, added_at=now_iso, assigned_by=dup_by
                )
            store.touch_situation(sid, last_evidence_at=now_iso, status="active")
            store.log_detection(
                run_at=now_iso,
                article_id=c.article_ids[0],
                decision="assigned",
                reason=f"開設候補が既存に照合: {c.claim[:60]}",
                situation_id=sid,
            )
            bundle_outcomes[cid] = ("merged", sid, f"既存に照合 ({dup_target[1]})")
            continue
        # フル接地 (裏取りクラスタ拡張 + 過去文脈 — 初回接地にのみ歴史窓を使う)
        expanded = expand_claim_sources(
            claim_text=c.claim,
            seed_ids=c.article_ids,
            pool=pool,
            entities_by_id=entities_by_id,
            max_sources=_MAX_NEW_SOURCES_PER_UPDATE,
            kind_by_id=seed_kinds,
            situation_ref=cid,
        )
        # LEDGER_SEED_CLUSTER_FILTER (出力監査 11-28 P1): claim に名前の出ない塊・拡張の記事を外す。
        # on は過去文脈のアンカーを絞った後の根拠から作る (汚れたアンカーで過去文脈が汚れない)
        seed_mode = seed_cluster_filter_mode()
        if seed_mode == "on":
            expanded = list(
                apply_seed_cluster_filter(
                    mode="on",
                    repo=repo,
                    claim=c.claim,
                    expanded=expanded,
                    hist_ids=(),
                    pool_titles=title_by_id,
                    pool_entities=entities_by_id,
                ).expanded
            )
        anchors_hist = anchor_entities(entities_by_id, tuple(expanded))
        hist_ids = (
            repo.articles_for_entity_keys(
                anchors_hist,
                since=context_start,
                before=period_start,
                limit=_MAX_HISTORICAL_PER_CLAIM,
            )
            if anchors_hist
            else []
        )
        seeds = apply_seed_cluster_filter(
            mode=seed_mode,
            repo=repo,
            claim=c.claim,
            expanded=expanded,
            hist_ids=hist_ids,
            pool_titles=title_by_id,
            pool_entities=entities_by_id,
            situation_ref=cid,
        )
        hist_ids = list(seeds.hist_ids)
        e2_removed_count = 0
        if seed_probe_on:  # 旗が shadow のとき出力は変えない (例外は run_seed_probe_shadow が握る)
            probe_ids = [*expanded, *hist_ids]
            origins = seed_origins(c.article_ids, expanded, hist_ids)
            probe_result = await run_seed_probe_shadow(
                claim=c.claim,
                article_ids=probe_ids,
                # 塊の記事だけから anchors を作る (別事案の entity で Yes に寄らない)
                anchors=seed_probe_anchors(c.claim, list(c.article_ids), entities_by_id),
                origin_by_id=origins,
                cos_by_id=await claim_cosines(c.claim, probe_ids, repo),
                repo=repo,
                situation_ref=cid,
                run_deadline=seed_probe_deadline,
            )
            if seed_e2_apply:  # 問えなかった行・塊の行は外さない (e2_removed に入らない)
                applied = apply_e2(expanded, hist_ids, probe_result.e2_removed)
                expanded = list(applied.expanded)
                hist_ids = list(applied.hist_ids)
                e2_removed_count = applied.removed_count
        sources = []
        tier_by_id = {}
        for aid in expanded:
            src = _build_source(repo, aid)
            if src:
                sources.append(src)
                tier_by_id[aid] = classify_source_tier(src["feed_title"], src["feed_url"])
        seen = {s["article_id"] for s in sources}
        for aid in hist_ids:
            if aid in seen:
                continue
            src = _build_source(repo, aid, historical=True)
            if src:
                sources.append(src)
                tier_by_id[aid] = classify_source_tier(src["feed_title"], src["feed_url"])
        if not sources:
            bundle_outcomes[cid] = ("skipped", None, "本文を取得できた記事なし")
            continue
        try:
            analysis = await ground_and_score(
                llm=aux_llm, claim=c.claim, domain=c.domain, sources=sources, tier_by_id=tier_by_id
            )
        except Exception as e:  # noqa: BLE001
            _log.warning("stateful_open_ground_failed", claim=c.claim[:60], error=str(e))
            bundle_outcomes[cid] = ("skipped", None, "接地(ACH)に失敗")
            continue
        pending.append(
            {
                "kind": "opened",
                "sid": None,
                "claim": c.claim,
                "domain": c.domain,
                "analysis": analysis,
                "new_aids": list(expanded),
                "read_aids": [s["article_id"] for s in sources],
                "fired": (),
                "scope_expanded": False,
                "was_dormant": False,
                "bundle_cid": cid,
                "seed_dropped": len(seeds.dropped) + e2_removed_count,
            }
        )
        opened_count += 1

    # ---- 4. 確度較正 → KeyJudgment 化 → adversarial → 永続化 ----
    judgments: list[KeyJudgment] = []
    meta_by_id: dict[str, dict[str, Any]] = {}
    gate_owners = build_gate_owners(situations)
    gate_article_cache: dict[str, dict[str, Any] | None] = {}
    for p in pending:
        analysis = p["analysis"]
        sid = p["sid"]
        # 含意・指標・欠けている証拠の関門 (LEDGER_IMPL_GROUNDING / LEDGER_JP_IMPLICATION)
        analysis = gate_analysis(
            analysis,
            prev=p.get("prev") or latest_revs.get(sid or ""),
            repo=repo,
            store=store,
            situation_id=sid,
            row=row_by_sid.get(sid) if sid else None,
            claim=str(p["claim"]),
            read_aids=p["read_aids"],
            entities_by_id=entities_by_id,
            owners=gate_owners,
            article_cache=gate_article_cache,
        )
        prior_aids = store.evidence_ids_by_situation([sid]).get(sid, set()) if sid else set()
        basis_ids = list({*prior_aids, *p["new_aids"]})
        sb, conf, reason = resolve_source_basis_confidence(
            repo=repo,
            store=store,
            situation_id=sid,
            basis_ids=basis_ids,
            new_aids=list(p["new_aids"]),
            kev_set=kev_set,
            analysis=analysis,
        )
        basis = f"ACH={analysis.llm_confidence} / source_basis={sb.confidence}"
        if reason:
            basis = f"{basis} / {reason}"
        # 集約 cap (方向中立、段B-3h): 変化の主張を集約が支持しないなら確度を抑える。
        # leading は変えない — ACH の証拠駆動判定を尊重し、確度だけを落とす。
        # 散文でプロンプトに載せても ACH の集計に席が無く効かなかったため、ここが唯一の座。
        agg_cap = _aggregate_cap_for(p, leading=analysis.leading_hypothesis, db_path=db_path)
        if agg_cap is not None and _CONF_RANK[agg_cap[0]] < _CONF_RANK[conf]:
            basis = f"{basis} / {agg_cap[1]}により {conf}→{agg_cap[0]}"
            conf = agg_cap[0]
        # 段B posture cap (方向中立): H-P1 (日本 CI へ事前配置進行中) は JP 直接証拠
        # (帰属済み JP victim 観測) なしでは high にしない (設計 §4.2)。
        if (
            p.get("standing")
            and analysis.leading_hypothesis == POSTURE_ACTIVE_JP
            and conf == "high"
            and sid is not None
            and not has_jp_direct_evidence(db_path=db_path, situation_id=str(sid))
        ):
            conf = "moderate"
            basis = f"{basis} / posture_cap: JP直接証拠なしは moderate 上限"
        jid = sid or f"new-{len(judgments) + 1}"
        judgments.append(
            KeyJudgment(
                id=jid,
                claim=str(p["claim"]),
                domain=str(p["domain"]),
                leading_hypothesis=analysis.leading_hypothesis,
                confidence=conf,
                confidence_basis=basis,
                hypotheses=analysis.hypotheses,
                evidence=analysis.evidence,
                key_assumptions=analysis.key_assumptions,
                missing_evidence=analysis.missing_evidence,
                indicators=analysis.indicators,
                claim_type=analysis.claim_type,
                implication=analysis.implication,
            )
        )
        # 発生の確度 (LEDGER_OCCURRENCE_FLOOR、旗 0 は同じ object)
        judgments[-1] = apply_occurrence_floor(judgments[-1], repo=repo, store=store)
        meta_by_id[jid] = p

    if judgments:
        try:
            reviews = await adversarial_review(llm=aux_llm, judgments=tuple(judgments))
            judgments = [apply_adversarial(j, reviews.get(j.id)) for j in judgments]
        except Exception as e:  # noqa: BLE001
            _log.warning("adversarial_review_failed", error=str(e))

    revisions = flips = 0
    enriched: list[KeyJudgment] = []
    for j in judgments:
        p = meta_by_id[j.id]
        sid = p["sid"]
        touched_row = None  # 既存 situation の更新対象 (書き込みは atomic ブロックで)
        if sid is None:
            pir_ids = _judgment_pir_ids(j, entities_by_id)
            row = store.open_situation(
                title=j.claim,
                domain=j.domain,
                anchors=_open_anchors(j, entities_by_id),
                pir_ids=pir_ids,
                now_iso=now_iso,
            )
            sid = row.situation_id
            _record_track(store, row.situation_id, row.anchors, [e.article_id for e in j.evidence])
            store.log_detection(
                run_at=now_iso,
                article_id=j.evidence[0].article_id if j.evidence else "",
                decision="opened",
                reason=j.claim[:80],
                situation_id=sid,
            )
            delta: DeltaType = "opened"
            note = "新規開設 (detect-new)"
            if p.get("bundle_cid"):
                n_dropped = int(p.get("seed_dropped") or 0)
                bundle_outcomes[str(p["bundle_cid"])] = (
                    "opened",
                    sid,
                    f"seed_dropped={n_dropped}" if n_dropped else "",
                )
        else:
            row = row_by_sid[sid]
            # L1b: 開設時に pir 未タグ (取込 inline の遅延) で空だった situation を自己修復。
            # 現 entity から再導出し、非空なら判定と situation の両方を更新 (空なら既存維持)。
            pir_ids = _judgment_pir_ids(j, entities_by_id) or row.pir_ids
            if pir_ids and pir_ids != row.pir_ids:
                store.update_pir_ids(sid, pir_ids)
            prev = p.get("prev") or latest_revs.get(sid)
            if prev is None:
                delta, note = "opened", "初回判定"
                j, gate_note = apply_subject_gate(j, None, _standing_question(sid, row.title))
                log_internal_claim(j)
                if gate_note:
                    note = f"{note} / {gate_note}"
            else:
                j, hold_note = _hold_unconfirmed_flip(j, prev, was_dormant=bool(p["was_dormant"]))
                # 反転確定時の claim 書き直し + 問いの主語の関門 (claim_guard)
                guard = await guard_claim(
                    llm=aux_llm,
                    j=j,
                    prev=prev,
                    question=_standing_question(sid, row.title),
                    title=row.title,
                    flip_confirmed=(
                        j.leading_hypothesis != prev.leading_hypothesis
                        and not bool(p["was_dormant"])
                    ),
                )
                j = guard.judgment
                delta = _final_delta(
                    prev=prev,
                    was_dormant=bool(p["was_dormant"]),
                    leading=j.leading_hypothesis,
                    confidence=j.confidence,
                    claim=j.claim,
                    scope_expanded=bool(p["scope_expanded"]),
                )
                note = _delta_note(prev, j, delta)
                for extra in (hold_note, *guard.notes):
                    if extra:
                        note = f"{note} / {extra}" if note else extra
            touched_row = row
        if p["fired"]:
            note = (note + " / " if note else "") + FIRED_INDICATOR_MARKER + "; ".join(p["fired"])
        # LLM (guard_claim) の await は済んでいる。ここから mark_read までは await せず
        # 1 トランザクションにする (途中失敗で「改訂だけ無い/証拠だけ無い」を残さない)。
        with store._repo.atomic():  # noqa: SLF001
            if touched_row is not None:
                store.touch_situation(sid, last_evidence_at=now_iso, status="active")
                # 同一性追従 (P2): 評価済み claim が title と乖離したら title を進める。
                # 単発事象で開いた Situation が続報で scope 拡大しても「〜が実施された」の
                # ままにならない (claim は incremental の sanity ガード済み。id は不変)。
                # 常設情報要求は対象外 — 問いは不変で動くのは答えだけ (title_follows_claim)。
                if j.claim and j.claim != touched_row.title and title_follows_claim(touched_row):
                    store.update_title(sid, j.claim)
                    _log.info("situation_title_evolved", situation=sid, title=j.claim[:80])
            rev_row = _revision_from_judgment(
                j, situation_id=sid, delta_type=delta, delta_note=note, now_iso=now_iso
            )
            store.add_revision(rev_row)
            revisions += 1
            if delta == "hypothesis_flip":
                flips += 1
            # 証拠の永続化 (状態分離): ACH 引用は評価として上書き (毎時割当が先行した記事の
            # 評価を落とさない = 旧 add_evidence の冪等 skip が招いた silent 損失の根治)、
            # 引用に至らなかった割当分は観測のみ、prompt に読ませた記事は read_at で読了を刻む。
            cited = {ev.article_id for ev in j.evidence}
            for ev in j.evidence:
                store.record_assessment(
                    situation_id=sid,
                    article_id=ev.article_id,
                    assessed_at=now_iso,
                    polarity=ev.polarity,
                    attribution_basis=ev.attribution_basis,
                    excerpt=ev.excerpt,
                    source_tier=ev.source_tier,
                )
            for aid in p["new_aids"]:
                if aid not in cited:
                    store.record_assignment(
                        situation_id=sid,
                        article_id=aid,
                        added_at=now_iso,
                        assigned_by=assigned_by_aid.get(aid, "seed"),  # type: ignore[arg-type]
                    )
            read_aids = [str(a) for a in p.get("read_aids", [])]
            if read_aids:
                store.mark_read(situation_id=sid, article_ids=read_aids, read_at=now_iso)
        counts = store.evidence_state_counts([sid]).get(sid, {})
        # 段C: delta を estimate の一級データとして judgment に刻む (render は射影に徹する)
        enriched.append(
            replace(
                j,
                id=sid,
                delta_type=delta,
                delta_note=note,
                fired_indicators=tuple(p["fired"]),
                pir_ids=pir_ids,
                japan_related=_is_japan_related(j, entities_by_id),
                unassessed_count=max(0, counts.get("total", 0) - counts.get("assessed", 0)),
            )
        )
    judgments = enriched

    # detect の束ねの記録 (M2): 開設ループの結果で確定して残す。失敗しても本体を落とさない
    try:
        # shadow: 本番の開設ループの後ろで分けた形を走らせる (追加の LLM 呼出は時間の予算つき)
        bundle_records.extend(await shadow_records(detect_ctx))
        store.record_detect_bundles(resolve_outcomes(bundle_records, bundle_outcomes))
    except Exception as exc:  # noqa: BLE001 — 記録は本体の可用性に影響させない
        _log.warning("detect_bundles_record_failed", error=type(exc).__name__)

    # ---- 5. 落選/未割当の監査台帳 + lifecycle ----
    rejected_ids = set()
    for aid, reason in detected.rejected:
        rejected_ids.add(aid)
        store.log_detection(run_at=now_iso, article_id=aid, decision="rejected", reason=reason)
    un_high = 0
    opened_aids = {a for p in pending if p["sid"] is None for a in p["new_aids"]}
    for a in detect_input:
        aid = str(a.get("article_id", ""))
        if aid in rejected_ids or aid in opened_aids:
            continue
        if str(a.get("importance", "") or "") == "high":
            un_high += 1
            store.log_detection(
                run_at=now_iso,
                article_id=aid,
                decision="unassigned",
                reason="既存不適合・開設判断で未選定",
            )
    dormant, closed = _sweep_lifecycle(store=store, now=now_dt)

    # ---- 5b. 段D: 関係エッジ再構築 (決定論・冪等) + 週次 対称 red-team sweep ----
    all_rows = store.load_situations(("active", "dormant"))
    all_keys = [build_situation_keys(r) for r in all_rows]
    relations_added = rebuild_relations(store=store, sit_keys=all_keys, now_iso=now_iso)

    moved_ids = {j.id for j in judgments}
    swept_refuted = 0
    if period_type == "weekly":
        # アンカリング対策: 変化が無くても active の判定に反証を試みる (§3.5)。
        # 反証成立のみ revision を追記 (weakened/flip)。失敗しても run を止めない。
        # 監査 2026-07-16: 台帳成長 (41→93 situation) で全 active 一括の batch call が
        # adversarial の出力上限 (4,000 tokens) を超え sweep 全体が silent skip する
        # 切断バグ → salience 上位 + 週番号ラウンドロビンの有界ローテ (N=24) に変更。
        # 全量は数週で一巡し、今週の未対象は log する (no silent caps)。
        sweep_candidates = [
            _revision_to_judgment(
                r.situation_id,
                latest_revs[r.situation_id],
                domain=r.domain,
            )
            for r in all_rows
            if r.status == "active"
            and r.situation_id in latest_revs
            and r.situation_id not in moved_ids
        ]
        standing_targets, sweep_skipped = _select_sweep_targets(
            sweep_candidates, week_number=now_dt.isocalendar()[1]
        )
        if sweep_skipped:
            _log.info(
                "weekly_sweep_rotation",
                selected=len(standing_targets),
                skipped_until_next_weeks=sweep_skipped,
            )
        standing_targets = _rehydrate_for_projection(
            standing_targets, store=store, repo=repo, evidence_limit=5
        )
        if standing_targets:
            try:
                reviews = await adversarial_review(llm=aux_llm, judgments=tuple(standing_targets))
                for j in standing_targets:
                    rev_after = apply_adversarial(j, reviews.get(j.id))
                    if not rev_after.adversarial_refuted:
                        continue
                    prev = latest_revs[j.id]
                    delta = compute_delta_type(
                        prev_leading=prev.leading_hypothesis,
                        prev_confidence=prev.confidence,
                        leading=rev_after.leading_hypothesis,
                        confidence=rev_after.confidence,
                        was_dormant=False,
                    )
                    store.add_revision(
                        _revision_from_judgment(
                            rev_after,
                            situation_id=j.id,
                            delta_type=delta if delta != "no_change" else "weakened",
                            delta_note=f"週次対称検証で反証: {rev_after.adversarial_note[:120]}",
                            now_iso=now_iso,
                        )
                    )
                    swept_refuted += 1
            except Exception as e:  # noqa: BLE001 — sweep 失敗で weekly を止めない
                _log.warning("weekly_adversarial_sweep_failed", error=str(e))

    # ---- 5c. 段D: weekly/monthly は「期間内 revision 軌跡」を判定に昇格 (期間=render軸) ----
    if period_type in ("weekly", "monthly"):
        # 上限は period_end でなく「当 run の now」: weekly は完結した前週を総括するため
        # end (週境界) は過去だが、当 run 自身が書く revision (増分 ACH / sweep) は
        # end より後の時刻で正当な軌跡構成要素。除外すべきは「当 run より後に書かれた
        # revision」(過去期間の backfill 再生成での未来混入) のみ。
        window_revs = store.revisions_since(
            start.isoformat(), until_iso=max(end.isoformat(), now_iso)
        )
        row_by_id = {r.situation_id: r for r in all_rows}
        trajectory: list[KeyJudgment] = []
        for sid, revs in sorted(window_revs.items()):
            row_t = row_by_id.get(sid)
            if row_t is None:
                continue
            latest = revs[-1]
            trajectory.append(
                replace(
                    _revision_to_judgment(sid, latest, domain=row_t.domain),
                    delta_type=_strongest_delta(revs),
                    delta_note=_trajectory_note(revs),
                    pir_ids=row_t.pir_ids,
                )
            )
        if trajectory:
            judgments = _rehydrate_for_projection(trajectory, store=store, repo=repo)
            moved_ids = {j.id for j in judgments}

    # ---- 6. Estimate: 動いた判定 + standing 上位 (段C: 継続セクションの供給源)。
    # standing は「新しい順」でなく salience 順 (最重要の継続判定を立てる)。
    from src.assessment.salience import rank_judgments

    standing_all = tuple(
        _rehydrate_for_projection(
            [
                replace(
                    _revision_to_judgment(
                        r.situation_id, latest_revs[r.situation_id], domain=r.domain
                    ),
                    delta_type="no_change",
                    pir_ids=r.pir_ids,
                )
                for r in situations
                if r.situation_id in latest_revs
                and r.status == "active"
                and r.situation_id not in moved_ids
            ],
            store=store,
            repo=repo,
        )
    )
    judgments = [*judgments, *rank_judgments(standing_all)[:_FALLBACK_STANDING]]

    # ---- 6b. 期間内に close された Situation を「収束」として射影 ----
    # (closing revision の生成は _sweep_lifecycle 側。失敗しても estimate 本体を止めない)
    try:
        judgments = [
            *judgments,
            *_closing_judgments(
                store=store, repo=repo, start_iso=start.isoformat(), moved_ids=moved_ids
            ),
        ]
    except Exception as e:  # noqa: BLE001
        _log.warning("closing_projection_failed", error=str(e))

    _log.info(
        "stateful_estimate_built",
        period_type=period_type,
        pool=len(pool),
        situations=len(situations),
        updated=sum(1 for p in pending if p["kind"] == "update"),
        reassess_backlog=len(backlog),
        reassess_deferred=len(deferred_sids),
        opened=opened_count,
        revisions=revisions,
        flips=flips,
        unassigned=len(unassigned),
        unassigned_high_logged=un_high,
        detect_rejected=len(detected.rejected),
        dormant=dormant,
        closed=closed,
        relations_added=relations_added,
        swept_refuted=swept_refuted,
    )
    # ---- 7. forecast lifecycle 同期 (監査 2026-07-05 P4): indicators の open→scored ----
    # 決定論・冪等・LLM なし。失敗しても estimate 本体を止めない (補助系)。
    try:
        from src.assessment.forecast import update_forecasts

        rows_now = store.load_situations(("active", "dormant", "closed"))
        active_now = {r.situation_id for r in rows_now if r.status == "active"}
        closed_now = {r.situation_id for r in rows_now if r.status == "closed"}
        fresh_revs = {
            sid: rev
            for sid in sorted(active_now)
            if (rev := store.latest_revision(sid)) is not None
        }
        update_forecasts(
            store=store,
            now=now or datetime.now(UTC),
            latest_indicators_by_sid={
                sid: [str(i) for i in json.loads(rev.indicators_json or "[]")]
                for sid, rev in fresh_revs.items()
            },
            fired_by_sid={j.id: list(j.fired_indicators) for j in judgments if j.fired_indicators},
            active_sids=active_now,
            closed_sids=closed_now,
        )
    except Exception as e:  # noqa: BLE001
        _log.warning("forecast_sync_failed", error=str(e))

    judgment_ids = [j.id for j in judgments]
    relations = tuple(
        (r["a_id"], r["b_id"], r["rel_type"], r["basis"]) for r in store.relations_for(judgment_ids)
    )
    return Estimate(
        period_type=period_type,
        period_start=start,
        period_end=end,
        judgments=tuple(judgments),
        model=getattr(llm, "model", ""),
        considered_count=max(considered, len(pool)),
        relations=relations,
    )


async def build_projection_estimate(
    *,
    period_type: str,
    repo: RunHistoryRepository,
    store: SituationStore,
    now: datetime,
) -> Estimate:
    """台帳の既存 revision から期間 Estimate を**射影のみ**で組み立てる (欠落期間の backfill 用)。

    評価 (割当 / 増分 ACH / detect-new / adversarial / lifecycle) は一切行わず、台帳にも
    書き込まない — 「報告は状態の射影」の純形。過去時刻 now で通常経路を回すと revision が
    過去 created_at で追記され順序が壊れるため、backfill はこの経路のみを使う
    (監査 2026-07-16 設計 §2)。§5c (軌跡昇格) + §6 (standing 射影) + §6b (収束) と同じ
    組み立てを until=now (当時の run 時刻相当) で行う。standing 射影は
    latest_revision_before(until) で当時の判定を復元する (situations.status は現在値=近似)。
    """
    from src.assessment.salience import rank_judgments
    from src.synthesis.generator import _resolve_period

    start, end, _label, lookback, _bw = _resolve_period(period_type=period_type, now=now)
    now_iso = now.isoformat()
    until_iso = max(end.isoformat(), now_iso)

    window_revs = store.revisions_since(start.isoformat(), until_iso=until_iso)
    rows = store.load_situations(("active", "dormant"))
    row_by_id = {r.situation_id: r for r in rows}
    judgments: list[KeyJudgment] = []
    for sid, revs in sorted(window_revs.items()):
        row_t = row_by_id.get(sid)
        if row_t is None:
            continue
        judgments.append(
            replace(
                _revision_to_judgment(sid, revs[-1], domain=row_t.domain),
                delta_type=_strongest_delta(revs),
                delta_note=_trajectory_note(revs),
                pir_ids=row_t.pir_ids,
            )
        )
    judgments = _rehydrate_for_projection(judgments, store=store, repo=repo)
    moved_ids = {j.id for j in judgments}

    standing_all: list[KeyJudgment] = []
    for r in rows:
        if r.status != "active" or r.situation_id in moved_ids:
            continue
        rev = store.latest_revision_before(r.situation_id, until_iso=until_iso)
        if rev is None:
            continue
        standing_all.append(
            replace(
                _revision_to_judgment(r.situation_id, rev, domain=r.domain),
                delta_type="no_change",
                pir_ids=r.pir_ids,
            )
        )
    standing_all = _rehydrate_for_projection(standing_all, store=store, repo=repo)
    judgments = [*judgments, *rank_judgments(tuple(standing_all))[:_FALLBACK_STANDING]]
    try:
        judgments = [
            *judgments,
            *_closing_judgments(
                store=store, repo=repo, start_iso=start.isoformat(), moved_ids=moved_ids
            ),
        ]
    except Exception as e:  # noqa: BLE001
        _log.warning("closing_projection_failed", error=str(e))

    # considered = 当時のノミネート・プール相当 (期間終端までの lookback 窓、正直な母数表示用)
    considered = considered_article_count(
        repo, since_iso=(now - timedelta(hours=lookback)).isoformat(), until_iso=now_iso
    )

    judgment_ids = [j.id for j in judgments]
    relations = tuple(
        (r["a_id"], r["b_id"], r["rel_type"], r["basis"]) for r in store.relations_for(judgment_ids)
    )
    _log.info(
        "projection_estimate_built",
        period_type=period_type,
        trajectory=len(moved_ids),
        judgments=len(judgments),
        considered=considered,
    )
    return Estimate(
        period_type=period_type,
        period_start=start,
        period_end=end,
        judgments=tuple(judgments),
        model="",
        considered_count=considered,
        relations=relations,
    )


def _record_track(
    store: SituationStore, situation_id: str, anchors: frozenset[str], article_ids: list[str]
) -> None:
    """開設した台帳の型 (actor / campaign) を記録する。失敗しても開設は続ける。"""
    from src.assessment.situation_track import decide_track_for, registry_is_group

    try:
        track = decide_track_for(
            anchors,
            article_ids,
            store.subjects_for_articles(article_ids),
            is_group=registry_is_group(),
        )
        store.set_track(situation_id, track)
    except Exception as e:  # noqa: BLE001 — 型が付けられなくても台帳は開く (campaign 扱い)
        _log.warning("situation_track_failed", situation_id=situation_id, error=str(e)[:160])


def _open_anchors(j: KeyJudgment, entities_by_id: dict[str, set[str]]) -> frozenset[str]:
    """開設 Situation の anchors (強 entity + 国) を証拠記事 entity + claim gazetteer で導出。"""
    keys: set[str] = set()
    nations: set[str] = set(nations_in_text(j.claim))
    for e in j.evidence:
        strong, ns = split_anchor_keys(frozenset(entities_by_id.get(e.article_id, set())))
        keys |= strong
        nations |= ns
    keys |= {f"involved_country:{n}" for n in nations}
    return frozenset(keys)


#: 低確度の反転を保留したときの印 (次の改訂で同じ見立てが首位なら確定する)
PENDING_FLIP_MARKER = "見立ての候補: "
_PENDING_FLIP_RE = re.compile(re.escape(PENDING_FLIP_MARKER) + r"([a-z0-9_]+)")


def _hold_unconfirmed_flip(
    j: KeyJudgment, prev: RevisionRow, *, was_dormant: bool
) -> tuple[KeyJudgment, str]:
    """低確度の見立ての反転は 1 回では確定させない (2026-10-02)。戻り値は (記録する判定, 注記)。

    直近 30 日の反転のうち、低確度のものは 31% が次の改訂で元に戻った (中 20%・高 13%)。
    1 回目は見立て・確度・結論文を前回のまま記録し、候補を注記に残す。次の再評価でも同じ
    見立てが首位なら確定する。仮説の採点はそのまま残す (首位に合わせた判定は書込の seam で
    導き直される)。``LEDGER_FLIP_HYSTERESIS=0`` で従来どおり即確定。

    ⚠ 確かな出所 (政府・ベンダー・研究者・被害組織) の反証が根拠の反転は保留しない —
    前回の判断に引きずられない (アンカリングしない) 対称原則 (TestAnchoringGolden) が優先。
    揺れるのは、そうした根拠のない低確度の反転。
    """
    if os.environ.get("LEDGER_FLIP_HYSTERESIS", "1") == "0":
        return j, ""
    if was_dormant or j.leading_hypothesis == prev.leading_hypothesis or j.confidence != "low":
        return j, ""
    if any(
        e.polarity == "contradicts" and e.attribution_basis in STRONG_ATTRIBUTION
        for e in j.evidence
    ):
        return j, ""
    pending = _PENDING_FLIP_RE.search(prev.delta_note or "")
    if pending and pending.group(1) == j.leading_hypothesis:
        return j, "低確度の見立ての変化を 2 回続けて確認"
    prev_conf = prev.confidence if prev.confidence in ("high", "moderate", "low") else "low"
    held = replace(
        j,
        leading_hypothesis=prev.leading_hypothesis,
        confidence=cast(Confidence, prev_conf),
        claim=prev.claim,
    )
    return held, f"{PENDING_FLIP_MARKER}{j.leading_hypothesis} (低確度・次の評価で確認)"


def _delta_note(prev: RevisionRow, j: KeyJudgment, delta: DeltaType) -> str:
    if delta == "hypothesis_flip":
        unrevised = " (結論文は未改訂)" if j.claim.strip() == prev.claim.strip() else ""
        return f"見立て {prev.leading_hypothesis}→{j.leading_hypothesis}{unrevised}"
    if delta in ("strengthened", "weakened"):
        return f"確度 {prev.confidence}→{j.confidence}"
    if delta == "claim_revised":
        return "claim 文言を改訂"
    if delta == "escalated":
        return "被害・標的の拡大を観測"
    if delta == "reopened":
        return "休眠から再活性化"
    return ""


async def _unbundle_detected(
    detected: DetectResult,
    *,
    repo: RunHistoryRepository,
    entities_by_id: Mapping[str, set[str]],
    detect_input: Sequence[Mapping[str, object]],
    llm: LLMClient,
    active_titles: list[str],
    pir_context: list[dict[str, str]],
    period_label: str,
) -> DetectResult:
    """束ねた claim を塊ごとに書き直す (`claim_bundle`)。書き直しは ML 和集合と同じ経路
    (detect_ml_select.j2 = 選び直さず claim を書く) を塊ごとに呼ぶ。"""
    from src.assessment.claim_bundle import unbundle_claims

    ids = sorted({a for c in detected.open for a in c.article_ids})
    if not ids:
        return detected
    by_id = {str(a.get("article_id", "")): a for a in detect_input}

    async def rewrite(cluster: list[str]) -> DetectResult:
        return await detect_new_claims(
            llm=llm,
            articles=[dict(by_id[a]) for a in cluster if a in by_id],
            active_titles=active_titles,
            pir_context=pir_context,
            period_label=period_label,
            template="synthesis/detect_ml_select.j2",
        )

    return await unbundle_claims(
        detected,
        strong_by_aid={
            a: split_anchor_keys(frozenset(entities_by_id.get(a, set())))[0] for a in ids
        },
        items_by_aid=repo.event_item_ids_by_article(ids),
        rewrite=rewrite,
        vec_by_aid=_unit_vectors(repo.load_summary_embeddings(ids)),
    )


def _safe_claim_id(run_at: str, variant: str, article_ids: Sequence[str], claim: str) -> str:
    """束ねの記録の id。作れなければ空 (記録の失敗で開設ループを落とさない)。"""
    try:
        return make_claim_id(run_at, variant, article_ids, claim)
    except Exception as exc:  # noqa: BLE001
        _log.warning("detect_bundle_claim_id_failed", error=type(exc).__name__)
        return ""


async def _add_ml_union_claims(
    *,
    detected: DetectResult,
    llm: LLMClient,
    detect_input: list[dict[str, object]],
    ml_scores: dict[str, float],
    active_titles: list[str],
    pir_context: list[dict[str, str]],
    period_label: str,
) -> DetectResult:
    """ML の上位を「開く対象」として LLM に claim だけ書かせ、開設に足す (SYNTHESIS §51)。

    LLM は選び直さない — 落としてよいのは「既に追跡中」「評価対象となる主張がない」の 2 つだけ
    (prompts/synthesis/detect_ml_select.j2)。claim の文は ACH の入力になるため、決定論の仮 claim
    では質が落ちる。上限は ``_DETECT_OPEN_MAX`` を LLM 側と合算で超えないよう切る。
    """
    from src.synthesis.grounded import detect_ml

    top_k = detect_ml.union_top_k()
    if top_k <= 0:
        return detected
    opened = {a for c in detected.open for a in c.article_ids}
    rollup = {
        str(a.get("article_id", ""))
        for a in detect_input
        if detect_ml.is_rollup_title(str(a.get("title", "") or ""))
    }
    picks = set(
        detect_ml.union_additions(ml_scores, top_k=top_k, already_opened=opened, excluded=rollup)
    )
    if not picks:
        return detected
    articles = [a for a in detect_input if str(a.get("article_id", "")) in picks]
    extra = await detect_new_claims(
        llm=llm,
        articles=articles,
        active_titles=active_titles,
        pir_context=pir_context,
        period_label=period_label,
        template="synthesis/detect_ml_select.j2",
    )
    merged = merge_union_claims(detected, extra, cap=_DETECT_OPEN_MAX_TOTAL)
    _log.info(
        "detect_ml_union",
        ml_picks=len(picks),
        llm_claims=len(detected.open),
        ml_claims=len(extra.open),
        merged=len(merged.open),
    )
    return merged


async def _score_detect_ml(
    *,
    store: SituationStore,
    detect_input: list[dict[str, object]],
) -> tuple[dict[str, float], dict[str, str], set[str]]:
    """detect ML (SYNTHESIS §47) で候補を採点する。返り値 = (確率, 種別, 下限保証の id)。

    ⚠ 種別は **Step.EVENT_KIND のモデル**で判定する (2026-09-23)。以前は detect の LLM を
      借りていたため、detect に割り当てた n17c (種別を学習していない) が朝夕のブリーフごとに
      種別キャッシュへ書き込み、67% が other に倒れていた。キャッシュは群化 (pair の特徴量) と
      detect ML の特徴量が共有する — step の借用は割当の変更を黙って波及させる。
    """
    from src import config_loader
    from src.eventnews import event_kind
    from src.synthesis.grounded import detect_ml
    from src.tools import model_tiers

    if not detect_input:
        return {}, {}, set()
    model = detect_ml.load_detect_model()
    if model is None:
        return {}, {}, set()
    repo = store._repo  # noqa: SLF001 — 既存の接続 seam を共有
    triples = [
        (
            str(a.get("article_id", "")),
            str(a.get("title", "") or ""),
            str(a.get("summary", "") or ""),
        )
        for a in detect_input
        if a.get("article_id")
    ]

    kind_llm = model_tiers.build_llm_for(
        model_tiers.Step.EVENT_KIND, config_loader.load_app_config()
    )

    async def _classify(title: str, summary: str) -> str:
        return await event_kind.classify(kind_llm, title, summary)

    kinds = await detect_ml.ensure_kinds(
        repo, triples, _classify, model_label=getattr(kind_llm, "model", "")
    )
    await _ensure_severity_axes(repo, triples, expected_model=model.axes_model)
    articles = detect_ml.build_detect_articles(repo, [t[0] for t in triples], kinds)
    return (
        detect_ml.score_articles(model, articles),
        {a: x.kind for a, x in articles.items()},
        detect_ml.floor_article_ids(articles),
    )


async def _ensure_severity_axes(
    repo: Any, triples: list[tuple[str, str, str]], *, expected_model: str
) -> None:
    """detect 候補の深刻度の軸を穴埋めする (毎時の段が先に付けているので通常は少数)。

    ⚠ 軸は **Step.SEVERITY_AXES のモデル**で付ける (種別と同じく step を借用しない)。detect ML は
      軸を付けたモデルの癖ごと学習しているため、割当が学習時と違えば警告する (止めはしない —
      ML を外すと候補の絞り込みごと消え、LLM に全候補が流れる方が被害が大きい)。
    """
    from src import config_loader
    from src.cti import severity_axes
    from src.synthesis.grounded import detect_ml
    from src.tools import model_tiers

    axes_llm = model_tiers.build_llm_for(
        model_tiers.Step.SEVERITY_AXES, config_loader.load_app_config()
    )
    label = str(getattr(axes_llm, "model", ""))
    if expected_model and label and label != expected_model:
        _log.warning("detect_ml_axes_model_mismatch", trained_on=expected_model, assigned=label)

    async def _classify(
        title: str, summary: str, body: str = "", published: str | None = None
    ) -> dict[str, str] | None:
        axes = await severity_axes.classify_axes(axes_llm, title, summary, body, published)
        return axes.model_dump() if axes is not None else None

    await detect_ml.ensure_axes(
        repo,
        triples,
        _classify,
        model_label=label,
        bodies=severity_axes.fetch_bodies(repo, [t[0] for t in triples]),
        published=severity_axes.fetch_published(repo, [t[0] for t in triples]),
    )


def _record_detect_scores(
    *,
    store: SituationStore,
    run_at: str,
    scores: dict[str, float],
    kinds: dict[str, str],
    detect_input: list[dict[str, object]],
    llm_input: list[dict[str, object]],
    floor_ids: set[str],
) -> None:
    """採点した全候補の確率と前段の扱いを記録する (P0-17、旗 off / 採点無しなら何もしない)。

    記録だけで開設・合流は変えない。失敗しても detect を止めない。
    """
    from src.assessment.detect_score_record import build_score_records, score_record_enabled
    from src.synthesis.grounded import detect_ml

    if not score_record_enabled() or not scores:
        return
    try:
        model = detect_ml.load_detect_model()
        if model is None:
            return
        rollup_ids = {
            str(a.get("article_id", ""))
            for a in detect_input
            if detect_ml.is_rollup_title(str(a.get("title", "") or ""))
        }
        records = build_score_records(
            run_at=run_at,
            scores=scores,
            kinds=kinds,
            llm_input_ids={str(a.get("article_id", "")) for a in llm_input},
            floor_ids=floor_ids,
            rollup_ids=rollup_ids,
            threshold=model.threshold,
            axes_model=model.axes_model,
        )
        store.record_detect_candidates(records)
        _log.info("detect_score_recorded", rows=len(records))
    except Exception as exc:  # noqa: BLE001 — 記録は本体の可用性に影響させない
        _log.warning("detect_score_record_failed", error=type(exc).__name__)


def _record_detect_ml_shadow(
    *,
    store: SituationStore,
    run_at: str,
    scores: dict[str, float],
    kinds: dict[str, str],
    llm_opened: set[str],
) -> None:
    """閾値以上の上位を detect_ml_shadow に記録する (flag OFF / 採点無しなら何もしない)。"""
    from src.synthesis.grounded import detect_ml

    if not detect_ml.shadow_enabled() or not scores:
        return
    model = detect_ml.load_detect_model()
    if model is None:
        return
    picks = detect_ml.shadow_select(scores, threshold=model.threshold)
    store.record_detect_shadow(
        run_at=run_at,
        picks=[(aid, p, kinds.get(aid, "other"), aid in llm_opened) for aid, p in picks],
    )
    _log.info(
        "detect_ml_shadow",
        candidates=len(scores),
        picked=len(picks),
        overlap_with_llm=sum(aid in llm_opened for aid, _ in picks),
        llm_opened=len(llm_opened),
    )
