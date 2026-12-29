"""detect の ML 化 — 学習済みロジスティック回帰で「新規追跡を開く価値」を採点する (2026-09-17)。

設計 (docs/research/llm_training/SYNTHESIS.md §47): 審判ラベル (盲検・現行非依存) を目標に
`detect_features.feature_vector` の 39 列で学習。時系列分割で同量 precision 0.69 (現行 0.38)。
本番はまず **shadow** (ML の選抜を `detect_ml_shadow` に記録するだけ、開設は現行のまま)。

モデルは JSON (``config/models/detect_model.json``、`scripts/train_detect_ml.py` が書く)。
本番は sklearn に依存しない (pair_model と同じ方針)。列の対応は ``feature_names`` の一致で
関門する (列ずれは load で None = ML を黙って使わない)。
"""

from __future__ import annotations

import asyncio
import json
import math
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog

from src.cti.japan_relevance import is_japan_targeted_row
from src.cti.source_basis import classify_source_tier
from src.synthesis.grounded.detect_features import (
    FEATURE_NAMES,
    KNOWN_ACTOR_KEY,
    DetectArticle,
    feature_vector,
)
from src.tools import env

# 月例更新・カタログ追加・注意喚起の類 = 勧告であって追跡単位でない (2026-09-15「勧告は見張り」)。
# ML は importance と kind で拾ってしまうため、候補から決定論で外す (バックテスト 09-17)。
# 判定は事象ニュース層と共有するので tools へ移した (2026-09-27)。この名前で参照する呼び元がある
from src.tools.rollup_title import ROLLUP_PATTERNS as ROLLUP_PATTERNS  # noqa: E402
from src.tools.rollup_title import is_rollup_title as is_rollup_title  # noqa: E402

_log = structlog.get_logger(__name__)

DEFAULT_MODEL_PATH = Path("config/models/detect_model.json")
# 閾値 / shadow 切替は定数で持つ (env は使わない)。
_PREFILTER_ENV = "DETECT_ML_PREFILTER"
_UNION_ENV = "DETECT_ML_UNION"
#: 和集合で ML 側が開く件数/run の既定 (2026-09-19、SYNTHESIS §51)。replay 5 日の実測:
#: LLM のみ 3.0 開設/日 (審判=開設 8) / ML のみ 3.4 (10) / **和集合 6.2 (17)** で精度は 53→55%。
#: 両腕が共通して開いた記事は 31 件中 1 件 = 視点が直交しており、和集合のコストは足し算になる。
#: 6.2 開設/日 は審判の基準 (≈6/日) と一致し、下流の消化能力 (毎時 6 + 朝夕 12/run) の内側。
#: 0 で無効 (= LLM の選定のみ、従来)。
UNION_TOP_K_DEFAULT = 4
#: detect (LLM) に渡す候補を ML の上位この件数に絞る既定値。**15 → 30** (2026-09-18)。
#: 凍結データ (時系列分割・評価 10 日) で候補セットの取りこぼしを実測した結果:
#:   top15 → 審判=開設の 4 記事 / 3 事象が候補外、top20 → 4 / 3、top25 → 3 / 3、**top30 → 1 / 1**。
#: 確率の下限を足す案 (top20 + p>=0.75 等) は 2 / 2 止まりで、件数を増やす方が効いた
#: (日によって記事量が 3 倍違い、高確率でも上位 20 に入り切らない日がある)。
#: top30 でも候補は中央 33 件 = 従来の全件投入 (150-500) の 5-15 分の 1。0 で無効
PREFILTER_TOP_K_DEFAULT = 30
#: shadow で記録する上限 (下流の消化能力 ≈6 開設/日 に合わせる)
SHADOW_TOP_K = 6
#: 1 run で種別を新たに分類する上限 (fast ティア ~1s/件、synthesis の timeout 内に収める)
_KIND_CLASSIFY_MAX = 200
#: 1 run で深刻度の軸を新たに付ける上限。軸は毎時保守チェーンが先に付けておくので、ここは
#: 取りこぼしの穴埋め (~3 秒/件 × 並列 2 → 40 件 ≈ 1 分)。超過分は軸なし (one-hot 全 0)
_AXES_CLASSIFY_MAX = 40
_AXES_CONCURRENCY = 2
_CHUNK = 200


@dataclass(frozen=True)
class DetectModel:
    """標準化 + ロジスティック回帰。``feature_names`` の順で値を渡すこと。"""

    feature_names: tuple[str, ...]
    mean: tuple[float, ...]
    scale: tuple[float, ...]
    coef: tuple[float, ...]
    intercept: float
    threshold: float
    #: 学習に使った軸を付けたモデル (``Step.SEVERITY_AXES``)。本番の割当と食い違えば警告する
    #: — ML は軸を付けたモデルの癖ごと学習している (2026-09-25)。空 = 記録なし
    axes_model: str = ""

    def probability(self, features: Sequence[float]) -> float:
        if len(features) != len(self.feature_names):
            raise ValueError(
                f"特徴量の数が合いません: {len(features)} != {len(self.feature_names)}"
            )
        z = self.intercept
        for x, m, s, w in zip(features, self.mean, self.scale, self.coef, strict=True):
            z += w * ((x - m) / s if s else 0.0)
        return 1.0 / (1.0 + math.exp(-z))


def load_detect_model(path: Path | None = None) -> DetectModel | None:
    """JSON を読む。無い / 列が現在の FEATURE_NAMES と違う → None (ML を使わない)。"""
    target = path or DEFAULT_MODEL_PATH
    if not target.exists():
        return None
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        names = tuple(str(n) for n in raw["feature_names"])
        if names != FEATURE_NAMES:
            _log.warning("detect_ml_feature_mismatch", path=str(target))
            return None
        return DetectModel(
            feature_names=names,
            mean=tuple(float(v) for v in raw["mean"]),
            scale=tuple(float(v) for v in raw["scale"]),
            coef=tuple(float(v) for v in raw["coef"]),
            intercept=float(raw["intercept"]),
            threshold=float(raw["threshold"]),
            axes_model=str(raw.get("axes_model", "")),
        )
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        _log.warning("detect_ml_model_invalid", path=str(target), error=type(exc).__name__)
        return None


def prefilter_top_k() -> int:
    """LLM detect の前段で候補を絞る件数 (``DETECT_ML_PREFILTER``、既定 30、0 = 絞らない)。"""
    raw = env.flag(_PREFILTER_ENV, str(PREFILTER_TOP_K_DEFAULT))
    try:
        return max(0, int(raw))
    except ValueError:
        return PREFILTER_TOP_K_DEFAULT


def prefilter_select(scores: dict[str, float], *, top_k: int) -> list[str]:
    """確率順に上位 top_k 件の article_id (純粋関数)。top_k<=0 なら全件をそのまま返す。"""
    ranked = sorted(scores, key=lambda a: (-scores[a], a))
    return ranked if top_k <= 0 else ranked[:top_k]


def floor_article_ids(articles: Mapping[str, DetectArticle]) -> set[str]:
    """ML の順位に関わらず必ず LLM へ渡す記事 (下限保証、2026-09-18)。

    - ``importance=high``: 国家系など特徴量に写らない文脈を LLM に見せる
    - **日本標的の breach**: 被害組織が日本で侵害型のもの。CVE も TTP も持たない国内侵害は
      特徴量が薄く確率が上がらないが (実測: 日本の大学への侵入が p=0.27 で候補外)、
      任務上は追跡単位そのもの。実測の増分は 1 日あたり数件。
    """
    return {
        aid
        for aid, a in articles.items()
        if a.importance == "high"
        or (a.kind == "breach" and is_japan_targeted_row(a.victim_country_iso, a.posted_channel))
    }


def union_top_k() -> int:
    """和集合で ML 側が開く件数 (``DETECT_ML_UNION``、既定 4、0 = 無効)。"""
    raw = env.flag(_UNION_ENV, str(UNION_TOP_K_DEFAULT))
    try:
        return max(0, int(raw))
    except ValueError:
        return UNION_TOP_K_DEFAULT


def union_additions(
    scores: dict[str, float],
    *,
    top_k: int,
    already_opened: set[str],
    excluded: set[str],
) -> list[str]:
    """LLM が開かなかったもののうち、ML の確率上位 top_k 件 (純粋関数)。

    **並べ替えてから切る** (09-19 の replay で逆にして腕が無効になった)。LLM が既に開いた記事と
    勧告 (excluded) は除いてから数えるので、和集合の増分がそのまま top_k 件になる。
    """
    if top_k <= 0:
        return []
    pool = {a: p for a, p in scores.items() if a not in already_opened and a not in excluded}
    return prefilter_select(pool, top_k=top_k)


def compose_llm_candidates(
    scores: dict[str, float],
    *,
    top_k: int,
    high_ids: set[str],
    excluded: set[str],
) -> list[str]:
    """LLM detect に渡す候補 = ML 上位 top_k ∪ 下限保証 (``floor_article_ids``) − 除外 (純粋関数)。

    下限保証は、特徴量に写らない文脈 (国家系・CVE を持たない国内侵害) を LLM に見せるため。
    scores が空 (モデル無し) でも除外だけは効く (呼び出し側が全候補を渡す)。
    """
    eligible = {a: p for a, p in scores.items() if a not in excluded}
    ordered = prefilter_select(eligible, top_k=top_k)
    extra = sorted(a for a in high_ids if a not in excluded and a not in ordered)
    return ordered + extra


def shadow_select(
    scores: dict[str, float], *, threshold: float, top_k: int = SHADOW_TOP_K
) -> list[tuple[str, float]]:
    """閾値以上を確率順に最大 top_k 件 (純粋関数)。"""
    ranked = sorted(
        ((a, p) for a, p in scores.items() if p >= threshold), key=lambda t: (-t[1], t[0])
    )
    return ranked[:top_k]


def _actor_nation_map() -> dict[str, str]:
    """アクター id → 国家帰属 (ISO-2 小文字)。辞書が読めなければ空 (fail-open)。"""
    try:
        from src.cti.actor_normalizer import load_actor_aliases

        return {a.id: (a.nation or "").lower() for a in load_actor_aliases().actors if a.nation}
    except Exception as exc:  # noqa: BLE001 — 辞書不在でも採点は続ける
        _log.warning("detect_ml_actor_dict_unavailable", error=type(exc).__name__)
        return {}


def build_detect_articles(
    repo: Any, article_ids: Sequence[str], kinds: dict[str, str]
) -> dict[str, DetectArticle]:
    """DB 行 + entity 件数 + 種別 + 深刻度の軸 → DetectArticle (学習ハーネスと本番で同じ組み立て)。

    軸は DB (``article_severity_axes``) から読む。無い記事は軸なし (one-hot が全 0)。
    """
    out: dict[str, DetectArticle] = {}
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    nation_of = _actor_nation_map()
    ids = list(dict.fromkeys(article_ids))
    axes_of: Mapping[str, Mapping[str, str]] = (
        repo.get_severity_axes(ids) if hasattr(repo, "get_severity_axes") else {}
    )
    with repo._connect() as conn:  # noqa: SLF001 — 読み取り専用の接続 seam 共有
        for i in range(0, len(ids), _CHUNK):
            chunk = ids[i : i + _CHUNK]
            ph = ",".join("?" * len(chunk))
            for r in conn.execute(
                "SELECT article_id, entity_type, value FROM article_entities "  # noqa: S608
                f"WHERE article_id IN ({ph})",
                tuple(chunk),
            ).fetchall():
                aid, etype = str(r["article_id"]), str(r["entity_type"])
                counts[aid][etype] += 1
                if etype == "involved_country":
                    counts[aid][f"country:{str(r['value'] or '').upper()}"] += 1
                elif etype == "actor":
                    nation = nation_of.get(str(r["value"] or ""))
                    if nation:
                        counts[aid][f"actor_nation:{nation}"] += 1
                    counts[aid][KNOWN_ACTOR_KEY] += 1
            from src.kb.stage1_consumers import restore_pre_kb_field_map

            kb_prev_country = restore_pre_kb_field_map(conn, chunk, "victim_country_iso")
            for r in conn.execute(
                "SELECT article_id, title, summary, importance, category, feed_title, feed_url, "  # noqa: S608
                f"victim_country_iso, posted_channel FROM articles WHERE article_id IN ({ph})",
                tuple(chunk),
            ).fetchall():
                aid = str(r["article_id"])
                eff_country = (
                    kb_prev_country[aid] if aid in kb_prev_country else r["victim_country_iso"]
                )
                out[aid] = DetectArticle(
                    article_id=aid,
                    title=str(r["title"] or ""),
                    summary=str(r["summary"] or ""),
                    importance=str(r["importance"] or ""),
                    category=str(r["category"] or ""),
                    tier=classify_source_tier(str(r["feed_title"] or ""), str(r["feed_url"] or "")),
                    kind=kinds.get(aid, "other"),
                    victim_country_iso=eff_country,
                    posted_channel=r["posted_channel"],
                    entity_counts=dict(counts.get(aid, {})),
                    axes=axes_of.get(aid),
                )
    return out


async def ensure_kinds(
    repo: Any,
    articles: Sequence[tuple[str, str, str]],
    classify: Callable[[str, str], Awaitable[str]],
    *,
    model_label: str,
    limit: int = _KIND_CLASSIFY_MAX,
) -> dict[str, str]:
    """種別キャッシュを引き、無いものは classify して cache (上限あり、超過分は other)。"""
    ids = [a[0] for a in articles]
    kinds: dict[str, str] = dict(repo.get_article_kinds(ids))
    missing = [a for a in articles if a[0] not in kinds][:limit]
    for aid, title, summary in missing:
        kind = await classify(title, summary)
        kinds[aid] = kind
        repo.set_article_kind(aid, kind, model_label)
    if missing:
        _log.info("detect_ml_kinds_classified", articles=len(missing))
    return kinds


async def ensure_axes(
    repo: Any,
    articles: Sequence[tuple[str, str, str]],
    classify: Callable[..., Awaitable[Mapping[str, str] | None]],
    *,
    model_label: str,
    limit: int = _AXES_CLASSIFY_MAX,
    concurrency: int = _AXES_CONCURRENCY,
    bodies: Mapping[str, str] | None = None,
    published: Mapping[str, str] | None = None,
) -> int:
    """軸が無い記事を classify して保存する (上限あり)。新たに付けた件数を返す。

    失敗 (None) は保存しない — 次の run でまた試す (欠測を「被害なし」等に化けさせない)。
    ``bodies`` (article_id → 本文) が渡され、その記事の本文があるときだけ ``classify`` に
    第 3 引数で本文を渡す (``AXES_FROM_BODY=1`` の呼び手のみ。無ければ従来の 2 引数)。
    ``published`` (article_id → 公開日) も渡されたときは第 4 引数で公開日を渡す。
    """
    have = repo.get_severity_axes([a[0] for a in articles])
    missing = [a for a in articles if a[0] not in have][:limit]
    if not missing:
        return 0
    sem = asyncio.Semaphore(max(1, concurrency))

    async def _one(aid: str, title: str, summary: str) -> bool:
        async with sem:
            body = (bodies or {}).get(aid, "")
            if not body:
                axes = await classify(title, summary)
            elif published is None:
                axes = await classify(title, summary, body)
            else:
                axes = await classify(title, summary, body, published.get(aid))
        if axes is None:
            return False
        repo.set_severity_axes(aid, axes, model_label)
        return True

    done = sum(await asyncio.gather(*(_one(*a) for a in missing)))
    _log.info("severity_axes_classified", requested=len(missing), saved=done)
    return done


def score_articles(model: DetectModel, articles: dict[str, DetectArticle]) -> dict[str, float]:
    return {aid: model.probability(feature_vector(a)) for aid, a in articles.items()}
