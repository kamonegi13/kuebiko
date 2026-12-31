"""影の記録 (shadow 旗) の構造化ログ行を DB に残す structlog プロセッサ (2026-11-27)。

動機: in-process の job が出す shadow イベントは app コンテナの stdout にしか出ず、デプロイの
コンテナ再作成で消える。旗を on にする判断の材料が残らないため、**許可リストの名前だけ**を
``shadow_events`` に写す。

- プロセッサは event dict を**そのまま返す** (出力は不変)。例外は絶対に上げない。
- payload は標準キーと機密らしいキー (本文・題・要約・プロンプト等) を除き、長い文字列は切り詰める。
- 書き込みは ``local_usage.LocalUsageBuffer`` と同じ型でバッチ (50 件 / 10 秒)。logging の経路は
  DB を待たない (バッファに積むだけ。flush は別スレッド)。失敗は ``write_failures`` に数える。
- 旗 ``SHADOW_EVENT_SINK`` (コード既定 0、compose 既定 1)。``READ_ONLY=1`` の instance は書かない。
"""

from __future__ import annotations

import atexit
import json
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Final

from structlog.types import EventDict

from src.tools import env

SHADOW_EVENT_SINK_ENV = "SHADOW_EVENT_SINK"
_ON_VALUES = ("1", "true", "yes", "on")

# 永続化する shadow イベント名 (SSoT)。新しい shadow 旗を足したらここへ 1 行足す。
SHADOW_EVENT_ALLOWLIST: tuple[str, ...] = (
    "eventnews_merge_closure_recheck",
    # 11-28: 出典基盤を厳格な行だけで数える (SOURCE_BASIS_COUNTED、焼き込み済)
    "jp_victim_importance_floor",
    "subject_kind_gate",
    "translate_retain_lines_v2",
    "summary_meta_sentence",
    "dedup_periodic_exempt",
    "victim_country_fill",
    "geo_theatre_hint",
    "dedup_rule_shadow",
    "dedup_pair_probe",
    "dedup_pair_probe_release",
    "daily_focus_claim_gate_shadow",
    "eventnews_merge_frequent_recent",
    "geo_rescue_learned_union",
    # 11-28: 許可リストから漏れていた in-process の shadow (棚卸し shadow_flags_review_1128 §3-1)
    "pipeline_clock_jump",
    "pipeline_timeout_with_clock_jump",
    "job_recovery_timeout_retry_shadow",
    "eventnews_stale_regen",
    "eventnews_stale_regen_shadow",
    "eventnews_unit_swap",
    # 11-28: 投稿直前の重複判定の 2 つの再設計 (dedup_v2 / dedup_strict) の影の記録
    # 12-25: dedup 4 旗 (PRIMARY/ROOT_DELIVERED/VICTIM_ORG_V2/CVE_SET) を整理・一本化
    # 11-29: 開設の seed の問い (LEDGER_SEED_PROBE、evidence_link_probe の seed の層)
    "ledger_seed_probe_shadow",
    # 11-28: 状況総括の冒頭の総括 (docs/synthesis_overall_assessment.md)
    "synthesis_overall_assessment_shadow",
    "spotlight_tail_v2_shadow",
    # 11-28: 意味の関門の登録簿 (src/semantic_gates/)。関門を足してもイベント名は増やさない
    "semantic_gate_shadow",
    # 11-28: 群化の 1 経路の判定 (EVENTNEWS_ONE_PATH=shadow)
    "eventnews_one_path_decision",
    "eventnews_one_path_shadow",
    "eventnews_one_path_applied",  # 12-12: 旗 1 の適用の要約
    "eventnews_one_path_failed",  # 12-12: 旗 1 の計画で例外 (今の計画に戻した)
    "eventnews_one_path_fallback",  # 12-12: 旗 1 が今の経路に戻った理由
    # 11-29: alert の線の利用者判断 (VULN_EXTRA_BASIS / DEDUP_PUSH_ROOT_ONLY は 12-25 整理)
    "japan_watch_push_bundle_excluded",
    # 12-11: 日本の緊急の alert (ALERT_JP_URGENT、D1)
    "jp_urgent_alert_shadow",
    # 12-11: 主題の組織自身の被害のつなぎの関門 (SUBJECT_HARM_GATE)
    "subject_harm_gate_shadow",
    # 12-17: モデルの誤りを独立に見つける本番側の検査 (C5 ACH の集計・C6 要約の識別子)
    "ach_count_invariant_shadow",
    "summary_identifier_ungrounded",
    # 12-26: サイト側の障害が続く間の待機 (HOST_WAIT)。旗 1 の後も残す
    "host_wait",
    # 12-27: JB-10 遮断記事の決定論の被害国補完 (DENIED_DETERMINISTIC_FILL)
    "denied_victim_fill_shadow",
    # 12-28: AN-21 毎時 refresh での割当関門 (LEDGER_REFRESH_GATE=shadow)
    "ledger_refresh_gate_would_drop",
    # 12-28: AN-01 見出し一致の抑止で被害組織が食い違う候補 (DEDUP_VICTIM_CONFLICT=shadow)
    "dedup_victim_conflict",
    # 12-28: AN-20 判定済み組織同一性による拒否解除候補 (EVENTNEWS_VETO_JUDGED_NAMES=shadow)
    "merge_veto_name_lift",
    # 12-28: AN-04 事象アイテム経由の続報候補 (FOLLOWUP_EVENT=shadow)
    "followup_event_candidate",
    # 12-28: AN-09b 総括 pool の事象あたり上限適用記録 (SYNTHESIS_POOL_PER_EVENT)
    "synthesis_pool_capped",
    # 12-28: M13 内容の関門の当たり・失敗記録
    "content_gate_hit",
    "content_gate_failed",
    # 12-28: IN-18 孤立した構成記事の検出 (EVENTNEWS_ISOLATED_MEMBER=shadow)
    "eventnews_isolated_member",
    # 12-28: IS-01 disclosed_only 記事からの T1190 除去候補/適用記録 (SUMMARY_TTP_AXIS_FILTER)
    "ttp_axis_filter_would_drop",
    # 12-30: Local KB Stage 1b 下流消費者 shadow 記録 (KB-2-01、consumer= で識別)
    "kb_consumer_shadow",
    # 12-31: North Star v3 軍事・防衛サイバー PIR shadow 判定記録
    "military_cyber_pir_shadow",
    # 12-31: P4-02a article_victims C1〜C7 shadow 比較記録
    "article_victims_c1_c7_shadow",
    # 12-31: Step A4 ALERT_DEMOTION_V2 shadow 降格候補記録
    "alert_demotion_v2_shadow",
)
_ALLOWED = frozenset(SHADOW_EVENT_ALLOWLIST)

# 永続化しない shadow ログイベントとその理由 (FL-10 / W-2-1-11)。
# src/ で _log.info("..._shadow...") を出す名前は SHADOW_EVENT_ALLOWLIST かここかの
# どちらかに必ず載せる (tests/unit/test_shadow_event_sink.py で固定)。
NOT_PERSISTED: Final[Mapping[str, str]] = {
    "axes_low_jp_breach_shadow": "off にした (FL-08 8-5)",
    "ci_posture_signal_v2_shadow": "旗が本番で shadow でない (final=1)",
    "daily_focus_claim_gate_shadow_skipped": (
        "スキップ通知のみ (本体は daily_focus_claim_gate_shadow)"
    ),
    "eventnews_entity_gate_shadow": "旗が効かない (FL-07)",
    "eventnews_pair_shadow": "専用表 event_pair_shadow へ直接保存 (eval 用)",
    "kev_rederive_shadow": "専用表 kev_rederive_shadow へ直接保存 (eval 用)",
    "late_body_promote_shadow": "旗が本番で shadow でない (final=1)",
    "synthesis_grounded_shadow": "旗が本番で shadow でない (final=1)",
    "vuln_subject_scope_v2_shadow": "旗が本番で shadow でない (final=1)",
}

# payload に入れない structlog の標準キー
_STANDARD_KEYS = frozenset(
    {"event", "logger", "level", "timestamp", "lineno", "func_name", "module"}
)
# 名前にこれらを含むキーは値を残さない (本文・資格情報の取りこぼし防止)
_SENSITIVE_KEY_PARTS = (
    "key",
    "token",
    "secret",
    "password",
    "webhook",
    "authorization",
    "cookie",
    "body",
    "text",
    "prompt",
    "summary",
    "title",
)
MAX_STRING_CHARS = 300
MAX_LIST_ITEMS = 50
FLUSH_SIZE = 50
FLUSH_INTERVAL_SECONDS = 10.0
MAX_PENDING = 2000
SHUTDOWN_FLUSH_TIMEOUT_SECONDS = 2.0
_COMPONENT = "shadow_event_sink"

ShadowRow = tuple[str, str, str]
BatchWriter = Callable[[Sequence[ShadowRow]], None]


def _count_failure(exc: BaseException) -> None:
    """失敗の計数。``write_failures`` は logging_config を使うため遅延 import (循環回避)。"""
    try:
        from src.ops.write_failures import record_failure

        record_failure(_COMPONENT, exc)
    except Exception:  # noqa: BLE001, S110 — 計数の失敗でログ経路を壊さない
        pass


def sink_enabled() -> bool:
    """旗が on で、書き込みのない instance (READ_ONLY=1) でもないか。"""
    if env.flag(SHADOW_EVENT_SINK_ENV, "1").strip().lower() not in _ON_VALUES:
        return False
    return env.flag("READ_ONLY", "0").strip().lower() not in _ON_VALUES


def _is_sensitive(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in _SENSITIVE_KEY_PARTS)


def _clean_value(value: Any) -> Any:
    if isinstance(value, str):
        return value if len(value) <= MAX_STRING_CHARS else value[:MAX_STRING_CHARS] + "…"
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return {str(k): _clean_value(v) for k, v in value.items() if not _is_sensitive(str(k))}
    if isinstance(value, (list, tuple)):
        return [_clean_value(v) for v in list(value)[:MAX_LIST_ITEMS]]
    return _clean_value(str(value))


def build_payload(event_dict: EventDict) -> dict[str, Any]:
    """標準キーと機密らしいキーを除き、値を切り詰めた payload。"""
    return {
        str(k): _clean_value(v)
        for k, v in event_dict.items()
        if k not in _STANDARD_KEYS and not _is_sensitive(str(k))
    }


def _default_writer(batch: Sequence[ShadowRow]) -> None:
    from src.storage.run_history import RunHistoryRepository  # 遅延 import (循環回避)

    RunHistoryRepository().record_shadow_events(batch)


class ShadowEventBuffer:
    """スレッド安全なバッファ。``add`` / ``flush`` は例外を上げず、書き込みは別スレッド。"""

    def __init__(
        self,
        writer: BatchWriter = _default_writer,
        *,
        flush_size: int = FLUSH_SIZE,
        flush_interval: float = FLUSH_INTERVAL_SECONDS,
        max_pending: int = MAX_PENDING,
    ) -> None:
        self._writer = writer
        self._flush_size = flush_size
        self._flush_interval = flush_interval
        self._max_pending = max_pending
        self._lock = threading.RLock()
        self._pending: list[ShadowRow] = []
        self._last_flush = time.monotonic()

    def add(self, row: ShadowRow) -> None:
        overflowed = False
        with self._lock:
            self._pending = [*self._pending, row]
            if len(self._pending) > self._max_pending:
                self._pending = self._pending[-self._max_pending :]
                overflowed = True
            due = (
                len(self._pending) >= self._flush_size
                or time.monotonic() - self._last_flush >= self._flush_interval
            )
        if overflowed:
            _count_failure(OverflowError("buffer overflow"))
        if due:
            self._flush_in_thread()

    def _drain(self) -> list[ShadowRow]:
        with self._lock:
            batch, self._pending = self._pending, []
            self._last_flush = time.monotonic()
        return batch

    def _write(self, batch: Sequence[ShadowRow]) -> None:
        if not batch:
            return
        try:
            self._writer(batch)
        except Exception as e:  # noqa: BLE001 — 記録の失敗でログ出力を壊さない
            _count_failure(e)

    def _flush_in_thread(self) -> None:
        """書き込みを別スレッドへ (ログを呼んだスレッドを DB で塞がない)。"""
        batch = self._drain()
        if batch:
            threading.Thread(target=self._write, args=(batch,), daemon=True).start()

    def flush(self, timeout: float = SHUTDOWN_FLUSH_TIMEOUT_SECONDS) -> None:
        """終了時: 別スレッドで書き出し ``timeout`` 秒で見切る (DB 停止で終了を遅らせない)。"""
        batch = self._drain()
        if not batch:
            return
        worker = threading.Thread(target=self._write, args=(batch,), daemon=True)
        worker.start()
        worker.join(timeout)


_BUFFER = ShadowEventBuffer()
atexit.register(_BUFFER.flush)


def make_shadow_event_processor(
    buffer: ShadowEventBuffer | None = None,
    enabled: Callable[[], bool] = sink_enabled,
) -> Callable[[Any, str, EventDict], EventDict]:
    """structlog プロセッサを作る。event dict は常にそのまま返す。"""
    target = buffer or _BUFFER

    def _processor(_: Any, __: str, event_dict: EventDict) -> EventDict:
        try:
            name = event_dict.get("event")
            if name in _ALLOWED and enabled():
                ts = str(event_dict.get("timestamp") or "")
                payload = json.dumps(build_payload(event_dict), ensure_ascii=False, default=str)
                target.add((str(name), ts, payload))
        except Exception as e:  # noqa: BLE001 — 何があってもログ出力を壊さない
            _count_failure(e)
        return event_dict

    return _processor


shadow_event_processor = make_shadow_event_processor()
