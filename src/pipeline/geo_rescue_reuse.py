"""地政学の救済の判定を記録して、繰り越した記事で使い回す (2026-11-28、監査 D4 O1 の救済部分)。

triage の使い回し (``triage_reuse``) の救済版。救済の判定 (flat/pir の判定 + v2 の問い + 学習版) は
1 run 約 63 秒で、繰り越した記事では毎 run 同じ判定を繰り返す。学習版 (``GEO_RESCUE_LEARNED``) は
pir・問い・埋め込みの確率で決まるので、鍵は**判定を変えうる入力をすべて**含める:
URL・救済モデル・flat の prompt 全文・pir の prompt 全文・救済 prompt の選択・v2/学習版の旗・
学習モデル JSON の sha256・問いのモデル名・判定の入力 (preview)。どれかが変われば自動で外れる。

記録するのは**最終の判定 (救う/救わない + 理由)** だけ。LLM の失敗・v2 の fallback (timeout・
低予算・判定失敗)・学習版が走らなかった行は記録しない (flat に倒した判定を使い回さない)。

旗 ``GEO_RESCUE_DECISION_REUSE=0|shadow|1`` (コードの既定 0、compose の既定 shadow)。
shadow = 毎回判定し、記録があれば一致をログ ``geo_rescue_reuse_shadow`` に出す。1 = 使い回す。
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from src.logging_config import get_logger
from src.pipeline.geo_rescue_learned import DEFAULT_MODEL_PATH
from src.storage.run_history import RunHistoryRepository

_log = get_logger(__name__)

FLAG = "GEO_RESCUE_DECISION_REUSE"
TTL_HOURS = 24
#: これより古い記録は書き込みのついでに消す (TTL の 2 倍)
PURGE_AFTER_HOURS = 48

Mode = Literal["off", "shadow", "on"]


def reuse_mode() -> Mode:
    raw = os.environ.get(FLAG, "0").strip().lower()
    if raw == "shadow":
        return "shadow"
    if raw in {"1", "on", "true"}:
        return "on"
    return "off"


@dataclass(frozen=True)
class RescueKeyParts:
    """救済の判定を変えうる入力の全部。"""

    url: str
    model: str
    flat_prompt: str
    pir_prompt: str
    prompt_mode: str
    v2_mode: str
    learned_mode: str
    learned_sha: str
    judge_model: str
    preview: str


def rescue_key(parts: RescueKeyParts) -> str:
    digest = hashlib.sha256()
    for part in (
        parts.url,
        parts.model,
        parts.flat_prompt,
        parts.pir_prompt,
        parts.prompt_mode,
        parts.v2_mode,
        parts.learned_mode,
        parts.learned_sha,
        parts.judge_model,
        parts.preview,
    ):
        digest.update(part.encode("utf-8"))
        digest.update(b"\x00")
    return digest.hexdigest()


def learned_model_sha(path: Path | None = None) -> str:
    """学習モデル JSON の sha256 (無ければ ``none``)。差し替えれば鍵が変わる。"""
    p = path or DEFAULT_MODEL_PATH
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError:
        return "none"


@dataclass(frozen=True)
class CachedRescue:
    rescued: bool
    reason: str


class GeoRescueDecisionCache:
    """判定の記録の読み書き (失敗は握って「記録なし」に倒す — 救済を止めない)。"""

    def __init__(self, repo: RunHistoryRepository, *, now: datetime | None = None) -> None:
        self._repo = repo
        self._now = now or datetime.now(UTC)

    def get(self, key: str) -> CachedRescue | None:
        since = (self._now - timedelta(hours=TTL_HOURS)).isoformat()
        try:
            with self._repo._connect() as conn:  # noqa: SLF001
                row = conn.execute(
                    "SELECT rescued, reason FROM geo_rescue_decision_cache"
                    " WHERE decision_key = ? AND decided_at >= ?",
                    (key, since),
                ).fetchone()
        except Exception as e:  # noqa: BLE001
            _log.warning("geo_rescue_reuse_read_failed", error_type=type(e).__name__)
            return None
        if row is None:
            return None
        return CachedRescue(rescued=bool(row["rescued"]), reason=str(row["reason"] or ""))

    def put(self, key: str, *, rescued: bool, reason: str) -> None:
        try:
            with self._repo._connect() as conn:  # noqa: SLF001
                conn.execute(
                    "INSERT INTO geo_rescue_decision_cache (decision_key, rescued, reason,"
                    " decided_at) VALUES (?, ?, ?, ?) ON CONFLICT(decision_key) DO UPDATE SET"
                    " rescued = excluded.rescued, reason = excluded.reason,"
                    " decided_at = excluded.decided_at",
                    (key, 1 if rescued else 0, reason, self._now.isoformat()),
                )
        except Exception as e:  # noqa: BLE001
            _log.warning("geo_rescue_reuse_write_failed", error_type=type(e).__name__)

    def purge(self) -> None:
        cutoff = (self._now - timedelta(hours=PURGE_AFTER_HOURS)).isoformat()
        try:
            with self._repo._connect() as conn:  # noqa: SLF001
                conn.execute(
                    "DELETE FROM geo_rescue_decision_cache WHERE decided_at < ?", (cutoff,)
                )
        except Exception as e:  # noqa: BLE001
            _log.warning("geo_rescue_reuse_purge_failed", error_type=type(e).__name__)


def open_cache(mode: Mode) -> GeoRescueDecisionCache | None:
    """旗が 0 なら None (DB に触れない)。"""
    if mode == "off":
        return None
    cache = GeoRescueDecisionCache(RunHistoryRepository())
    cache.purge()
    return cache
