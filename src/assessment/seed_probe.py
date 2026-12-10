# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""開設時の seed の結び付きを Jev 型の問いで確かめる影の記録 (``LEDGER_SEED_PROBE``、2026-11-29)。

事前登録 docs/replay_prereg/evidence_link_probe.md の結果 (§9): 台帳の根拠のうち開設の seed の層では、
assign の問い (``assign_probe_question``、``Step.ASSIGN_EVIDENCE_JUDGE``、Gemma 3 の形式) + しきい値が
線 1 を満たした (残した行の別事案 0.122・関連の行を失う 0.045)。名前の絞り込み
(``LEDGER_SEED_CLUSTER_FILTER``) は別事案を 35% 残した。anchor・token・nation の層は満たさず対象外、学習器は採らない。

この module は開設の seed 候補 (塊 + 拡張 + 過去文脈) の各行に問いを 1 回当て、P(Yes) を
``ledger_seed_probe_shadow`` に記録するだけ (**開設の出力は変えない**)。入力は測定と同じ:
情勢の題 = 開設する claim、固有名詞 = 開設の anchors (強い entity + 国)、記事の題と要約 (先頭 600 字は問いの側で切る)。
しきい値は測定の分割なしの全件の値 (``pick_t`` = 関係ありを外す割合 ≤ 0.05 の中で別事案の残りが最小、
780 行) で、s26r × Gemma 3 の形式にだけ在る。他のモデルでは確率だけを残し「外すはず」の判定はしない。
⚠ しきい値は全件で選んだ値 (同じ標本の見込み) で、shadow の新しい標本で決め直す (事前登録 §9.4 5)。

意味の関門の登録簿 (``src/semantic_gates/``) は使わない: 登録簿のしきい値の引きは step ごとに ``main`` 1 つで、
assign_evidence_judge の ``main`` (s26r 0.924、台帳の割当 ML の別の用途) と衝突する。
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal

from src.assessment.assign_probe import assign_probe_question
from src.assessment.assignment import split_anchor_keys
from src.cti.nation_gazetteer import nations_in_text
from src.logging_config import get_logger
from src.tools.decision_probe import probe_choice
from src.tools.model_tiers import Step, resolve_step_model

if TYPE_CHECKING:
    from src.config_loader import AppConfig

_log = get_logger(__name__)

SEED_PROBE_ENV = "LEDGER_SEED_PROBE"
SEED_PROBE_EVENT = "ledger_seed_probe_shadow"
SEED_PROBE_STEP = Step.ASSIGN_EVIDENCE_JUDGE
#: 測定した問いの文面の sha256 先頭 16 桁 (``assign_probe_question`` を変えたらこの測定は無効)
SEED_PROBE_QUESTION_SHA = "a6cd15829002c4ce"
#: 測定のしきい値 (全件 780 行の pick_t)。モデル × Gemma 3 の形式でだけ有効
SEED_PROBE_THRESHOLDS: Mapping[str, float] = MappingProxyType(
    {"kuebiko-sft:s26r": 0.2018132270610754}
)
#: 1 回の開設で問う行の上限・開設ごとの時間・1 回の run 全体の時間 (測定は約 0.2 秒/行)
SEED_PROBE_MAX_ROWS = 40
SEED_PROBE_OPENING_BUDGET_SECONDS = 30.0
SEED_PROBE_RUN_BUDGET_SECONDS = 90.0
#: E2 (事前登録 docs/replay_prereg/seed_filter_combo_1204.md §3.3): 塊以外の行を残す条件
#: (p2 = 塊の anchors だけで問うた P(Yes) ≥ 0.15 かつ 記事要約と claim の cos ≥ 0.5。cos 欠測は通す)。
#: S2 を見た後に作った規則の値 (見込み) — shadow の新しい記録で確かめるまで適用しない
E2_MIN_PROBABILITY = 0.15
E2_MIN_COSINE = 0.5
ORIGIN_CLUSTER = "cluster"
ORIGIN_EXPANDED = "expanded"
ORIGIN_PAST_CONTEXT = "past_context"
_ORIGINS = (ORIGIN_CLUSTER, ORIGIN_EXPANDED, ORIGIN_PAST_CONTEXT)
_PROB_DIGITS = 4
_LOGGED_IDS_MAX = 60

SeedProbeMode = Literal["off", "shadow"]

SEED_E2_ENV = "LEDGER_SEED_E2"


def seed_probe_mode() -> SeedProbeMode:
    """``LEDGER_SEED_PROBE``。``shadow`` だけが有効 (``1`` は未実装 = off)。"""
    return "shadow" if os.environ.get(SEED_PROBE_ENV, "0").strip().lower() == "shadow" else "off"


def seed_e2_apply_enabled() -> bool:
    """``LEDGER_SEED_E2=1`` のとき、E2 が外すと判定した行を開設の根拠から実際に外す (既定 0 = 記録のみ)。"""
    return os.environ.get(SEED_E2_ENV, "0").strip() == "1"


@dataclass(frozen=True)
class E2Applied:
    """E2 を適用した後の開設の根拠 (入力は変えず新しい tuple を返す)。"""

    expanded: tuple[str, ...]
    hist_ids: tuple[str, ...]
    removed_count: int


def apply_e2(expanded: Sequence[str], hist_ids: Sequence[str], removed: Sequence[str]) -> E2Applied:
    """E2 が外す行 (``removed``) を拡張と過去文脈から除く。塊の行は ``removed`` に入らない (e2_would_keep)。"""
    gone = frozenset(removed)
    kept_expanded = tuple(a for a in expanded if a not in gone)
    kept_hist = tuple(a for a in hist_ids if a not in gone)
    count = (len(expanded) - len(kept_expanded)) + (len(hist_ids) - len(kept_hist))
    return E2Applied(kept_expanded, kept_hist, count)


def run_deadline(clock: Callable[[], float] = time.monotonic) -> float:
    """1 回の run (開設の繰り返し全体) の期限。"""
    return clock() + SEED_PROBE_RUN_BUDGET_SECONDS


def seed_probe_anchors(
    claim: str, article_ids: Sequence[str], entities_by_id: Mapping[str, set[str]]
) -> frozenset[str]:
    """開設の anchors と同じ導出 (``stateful._open_anchors``: 強い entity + 国 + claim の国)。"""
    keys: set[str] = set()
    nations: set[str] = set(nations_in_text(claim))
    for aid in article_ids:
        strong, ns = split_anchor_keys(frozenset(entities_by_id.get(aid, set())))
        keys |= strong
        nations |= ns
    keys |= {f"involved_country:{n}" for n in nations}
    return frozenset(keys)


def seed_origins(
    cluster_ids: Sequence[str], expanded_ids: Sequence[str], hist_ids: Sequence[str]
) -> dict[str, str]:
    """seed 行の出どころ。塊 > 拡張 (塊以外の ``expanded``) > 過去文脈 (``hist_ids``、重複は先着)。"""
    origin: dict[str, str] = dict.fromkeys(cluster_ids, ORIGIN_CLUSTER)
    for aid in expanded_ids:
        origin.setdefault(aid, ORIGIN_EXPANDED)
    for aid in hist_ids:
        origin.setdefault(aid, ORIGIN_PAST_CONTEXT)
    return origin


def e2_would_keep(origin: str, probability: float, cosine: float | None) -> bool:
    """E2: 塊は常に残す。それ以外は p2 と cos の両方が線以上のときだけ (cos 欠測は通す)。"""
    if origin == ORIGIN_CLUSTER:
        return True
    if probability < E2_MIN_PROBABILITY:
        return False
    return cosine is None or cosine >= E2_MIN_COSINE


def e2_split(
    probabilities: Mapping[str, float],
    origin_by_id: Mapping[str, str],
    cos_by_id: Mapping[str, float],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """問えた行を (残す, 外す) に分ける。出どころ不明の行は拡張として扱う。"""
    kept: list[str] = []
    removed: list[str] = []
    for aid, p in probabilities.items():
        origin = origin_by_id.get(aid, ORIGIN_EXPANDED)
        (kept if e2_would_keep(origin, p, cos_by_id.get(aid)) else removed).append(aid)
    return tuple(kept), tuple(removed)


async def claim_cosines(
    claim: str,
    article_ids: Sequence[str],
    repo: Any,
    embed: Callable[[Sequence[str]], Any] | None = None,
) -> dict[str, float]:
    """記事の要約埋込と claim の埋込の cos。埋込が無い記事・作れない場合は欠ける (呼び手が通す)。"""
    try:
        if embed is None:
            from src.assessment.stateful import _embed_texts  # noqa: PLC0415

            embed = _embed_texts
        from src.assessment.stateful import _unit_vectors  # noqa: PLC0415

        vecs = _unit_vectors(repo.load_summary_embeddings(list(article_ids)))
        claim_vec = (await embed([claim]))[0]
        if claim_vec is None or not vecs:
            return {}
        return {aid: float(v @ claim_vec) for aid, v in vecs.items()}
    except Exception as e:  # noqa: BLE001 — 影の記録の失敗で開設を止めない
        _log.warning("ledger_seed_probe_failed", stage="cosine", error_type=type(e).__name__)
        return {}


@dataclass(frozen=True)
class SeedProbeResult:
    """1 開設の記録。``probabilities`` は問えた行の P(Yes)。"""

    model: str
    threshold: float | None
    probabilities: Mapping[str, float]
    would_drop: tuple[str, ...]
    n_failed: int
    n_skipped: int
    #: E2 の影の記録 (出どころ別・``origin_by_id`` が空なら E2 は計算しない)
    origin_by_id: Mapping[str, str] = MappingProxyType({})
    e2_kept: tuple[str, ...] = ()
    e2_removed: tuple[str, ...] = ()

    def e2_counts(self) -> dict[str, dict[str, int]]:
        """出どころ別の {kept, removed} 件数。"""
        removed = set(self.e2_removed)
        kept = set(self.e2_kept)
        out: dict[str, dict[str, int]] = {}
        for origin in _ORIGINS:
            ids = [a for a, o in self.origin_by_id.items() if o == origin]
            out[origin] = {
                "kept": sum(1 for a in ids if a in kept),
                "removed": sum(1 for a in ids if a in removed),
            }
        return out

    @property
    def n_probed(self) -> int:
        return len(self.probabilities)


async def run_seed_probe_shadow(
    *,
    claim: str,
    article_ids: Sequence[str],
    anchors: frozenset[str],
    repo: Any,
    config: AppConfig | Any = None,
    situation_ref: str = "",
    model: str | None = None,
    probe: Any = probe_choice,
    run_deadline: float | None = None,
    clock: Callable[[], float] = time.monotonic,
    origin_by_id: Mapping[str, str] | None = None,
    cos_by_id: Mapping[str, float] | None = None,
) -> SeedProbeResult:
    """各 seed 行に問いを 1 回当てて記録する。失敗は数えて握る (例外は上げない)。"""
    resolved = model or resolve_step_model(SEED_PROBE_STEP)
    threshold = SEED_PROBE_THRESHOLDS.get(resolved)
    ids = list(dict.fromkeys(article_ids))
    started = clock()
    probs: dict[str, float] = {}
    failed = skipped = 0
    try:
        if config is None:
            from src.config_loader import load_app_config  # noqa: PLC0415

            config = load_app_config()
        arts = repo.get_articles_by_ids(ids)
    except Exception as e:  # noqa: BLE001 — 影の記録の失敗で開設を止めない
        _log.warning("ledger_seed_probe_failed", stage="load", error_type=type(e).__name__)
        arts = {}
    for n, aid in enumerate(ids):
        over_run = run_deadline is not None and clock() >= run_deadline
        if (
            n >= SEED_PROBE_MAX_ROWS
            or over_run
            or clock() - started >= SEED_PROBE_OPENING_BUDGET_SECONDS
        ):
            skipped += 1
            continue
        art = arts.get(aid)
        if art is None:
            failed += 1
            continue
        question = assign_probe_question(
            situation_title=claim,
            anchors=anchors,
            article_title=art.title or "",
            article_summary=art.summary or "",
        )
        try:
            got = await probe(SEED_PROBE_STEP, question, ("Yes", "No"), config=config)
        except Exception as e:  # noqa: BLE001
            _log.warning("ledger_seed_probe_failed", stage="probe", error_type=type(e).__name__)
            failed += 1
            continue
        p = None if got is None else got.get("Yes")
        if p is None:
            failed += 1
            continue
        probs[aid] = float(p)
    drop = tuple(a for a, p in probs.items() if threshold is not None and p < threshold)
    origins = dict(origin_by_id or {})
    kept, removed = e2_split(probs, origins, cos_by_id or {}) if origins else ((), ())
    result = SeedProbeResult(
        resolved, threshold, probs, drop, failed, skipped, origins, kept, removed
    )
    _log_result(result, situation_ref, len(ids))
    return result


def _log_result(r: SeedProbeResult, situation_ref: str, rows: int) -> None:
    """記事 id と確率と件数だけ (題・本文・claim・要約は出さない)。"""
    _log.info(
        SEED_PROBE_EVENT,
        situation=situation_ref,
        model=r.model,
        threshold=r.threshold,
        rows=rows,
        probed=r.n_probed,
        failed=r.n_failed,
        skipped=r.n_skipped,
        would_drop=len(r.would_drop),
        would_drop_ids=sorted(r.would_drop)[:_LOGGED_IDS_MAX],
        e2_counts=r.e2_counts() if r.origin_by_id else None,
        e2_removed_ids=sorted(r.e2_removed)[:_LOGGED_IDS_MAX],
        e2_kept_ids=sorted(r.e2_kept)[:_LOGGED_IDS_MAX],
        probabilities={
            a: round(p, _PROB_DIGITS) for a, p in list(r.probabilities.items())[:_LOGGED_IDS_MAX]
        },
    )


__all__ = [
    "SEED_PROBE_ENV",
    "SEED_PROBE_EVENT",
    "SEED_PROBE_MAX_ROWS",
    "SEED_PROBE_QUESTION_SHA",
    "SEED_PROBE_STEP",
    "SEED_PROBE_THRESHOLDS",
    "SeedProbeResult",
    "claim_cosines",
    "SEED_E2_ENV",
    "E2Applied",
    "apply_e2",
    "e2_split",
    "e2_would_keep",
    "seed_e2_apply_enabled",
    "run_deadline",
    "seed_origins",
    "run_seed_probe_shadow",
    "seed_probe_anchors",
    "seed_probe_mode",
]
