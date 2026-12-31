"""古くなった版の作り直しの規則 (``EVENTNEWS_STALE_REGEN``、2026-11-28)。

docs/output_audit_1128_delivery.md P5: 続報が見出し・BLUF に入らない事象がある。版を作り直す
契機は 2 つしか無かった — (1) 毎時の群化で記事が ``updated`` (新しい駆動 entity・初の裏取り・
tier/importance の上昇・新しい数値) で参加したとき、(2) 統合 (current_version を 0 に戻す)。
``reinforced`` の参加 (別媒体の続報で上の条件に当たらないもの) は何本積もっても作り直さない
ので、続報が増えても版は最初の構成のまま残る。

規則 (決定論、純粋関数):

- ``new_members``: 現在の版より後に参加した記事が ``STALE_MIN_NEW_MEMBERS`` 件以上
- ``alert_joined``: 現在の版より後に、alert へ配信された記事が参加し、版の時点の構成記事には
  alert が 1 件も無かった (深刻さ S3 の続報が見出しに届いていない)

旗: ``0`` (コードの既定) = 何もしない / ``shadow`` = 作り直す候補をログ
``eventnews_stale_regen_shadow`` に出すだけ / ``1`` = 1 回あたり ``STALE_REGEN_PER_RUN`` 件まで
作り直す (統合の後の再生成と同じ時間予算の中)。
"""

from __future__ import annotations

from dataclasses import dataclass

from src.tools import env

MODE_ENV = "EVENTNEWS_STALE_REGEN"
MIN_NEW_ENV = "EVENTNEWS_STALE_MIN_NEW_MEMBERS"
PER_RUN_ENV = "EVENTNEWS_STALE_REGEN_PER_RUN"

#: 作り直す新着の件数の下限。直近 7 日に動いた事象で 3 件以上は 7 件 (11-28 の本番 DB)、
#: 2 件以上にすると 1 日あたりの作り直しが数倍になる (narrative の時間を食う)。
STALE_MIN_NEW_MEMBERS = 3
#: 1 回 (毎時) に作り直す上限。統合の後の再生成と同じ枠を取り合うので小さく置く。
STALE_REGEN_PER_RUN = 2
#: 候補にする事象の新しさ (最終報道からの日数)。古い事象は読まれないので作り直さない。
STALE_ACTIVE_DAYS = 7


@dataclass(frozen=True)
class StaleRow:
    """1 事象の版と構成記事の集計 (repo が SQL で作る)。"""

    item_id: str
    version_generated_at: str
    n_members: int
    n_after: int  # 現在の版より後に参加した記事数
    alert_after: bool  # 版の後の参加に alert 配信の記事がある
    alert_before: bool  # 版の時点の構成記事に alert 配信の記事がある
    last_reported_at: str
    # P1-16: 5 条件差分更新トリガ用の任意フラグ (既存呼出との後方互換を保つ)
    has_retraction: bool = False  # ② 撤回
    has_correction: bool = False  # ③ 訂正 (invalidated_at / stale_reason)
    confidence_dropped: bool = False  # ④ 確認度低下
    was_split: bool = False  # ⑤ 事象分割


def mode() -> str:
    v = env.flag(MODE_ENV, "shadow").strip().lower()
    return v if v in ("shadow", "1") else "0"


def _int_env(name: str, default: int) -> int:
    raw = env.flag(name, "").strip()
    return int(raw) if raw.isdigit() and int(raw) > 0 else default


def min_new_members() -> int:
    return _int_env(MIN_NEW_ENV, STALE_MIN_NEW_MEMBERS)


def per_run() -> int:
    return _int_env(PER_RUN_ENV, STALE_REGEN_PER_RUN)


def stale_reasons(row: StaleRow, *, min_new: int = STALE_MIN_NEW_MEMBERS) -> tuple[str, ...]:
    """作り直す理由 (空 = 作り直さない)。P1-16 の 5 条件差分更新トリガを統一表現する。

    ① 新記事/新事実追加 (`new_members` / `alert_joined`)
    ② 撤回 (`retraction`)
    ③ 訂正 (`correction`)
    ④ 確認度低下 (`confidence_drop`)
    ⑤ 事象分割 (`event_split`)
    """
    reasons: list[str] = []
    if row.n_after >= min_new:
        reasons.append("new_members")
    if row.alert_after and not row.alert_before:
        reasons.append("alert_joined")
    if row.has_retraction:
        reasons.append("retraction")
    if row.has_correction:
        reasons.append("correction")
    if row.confidence_dropped:
        reasons.append("confidence_drop")
    if row.was_split:
        reasons.append("event_split")
    return tuple(reasons)


def should_skip_solo_non_lane_prose(
    *,
    n_members: int,
    lanes: tuple[str, ...] | list[str] | None = (),
) -> bool:
    """P1-16 / Step A4: 単独記事かつレーン A/B 非該当の散文生成スキップ判定。

    ``lanes is None`` (``lanes_json IS NULL`` の未分類過去記事) は fail-open (スキップしない)
    として重要単発記事の取りこぼしを防ぐ。
    """
    if n_members > 1 or lanes is None:
        return False
    return not any(str(ln).startswith(("A", "B")) for ln in lanes)


_URGENT_REASONS: frozenset[str] = frozenset(
    {"alert_joined", "retraction", "correction", "confidence_drop", "event_split"}
)


def rank_stale(rows: list[StaleRow], *, min_new: int) -> list[tuple[StaleRow, tuple[str, ...]]]:
    """作り直す候補を優先順に (緊急 5 条件 → 新着の多い順 → 新しい順)。"""
    picked = [(r, stale_reasons(r, min_new=min_new)) for r in rows]
    picked = [(r, why) for r, why in picked if why]
    return sorted(
        picked,
        key=lambda p: (
            not any(r in _URGENT_REASONS for r in p[1]),
            -p[0].n_after,
            _neg(p[0].last_reported_at),
        ),
    )


def _neg(ts: str) -> tuple[int, ...]:
    # 新しい順にするための反転キー (ISO 文字列の各文字の符号を反転)
    return tuple(-ord(c) for c in ts)


__all__ = [
    "MODE_ENV",
    "STALE_ACTIVE_DAYS",
    "STALE_MIN_NEW_MEMBERS",
    "STALE_REGEN_PER_RUN",
    "StaleRow",
    "min_new_members",
    "mode",
    "per_run",
    "rank_stale",
    "should_skip_solo_non_lane_prose",
    "stale_reasons",
]
