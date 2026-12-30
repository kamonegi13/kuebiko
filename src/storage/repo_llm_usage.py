"""外部 LLM 呼出のトークン消費記録 (llm_usage テーブル)。

接続先レジストリ拡張 (2026-07-24): anthropic / OpenAI 互換接続先の呼出ごとに
トークン数を記録し、UI のモデルタブで消費 (5h窓/今日/7日) を表示する。

消費台帳の一本化 (2026-07-26): claudecode (サブスク) も本テーブルに記録する。
従来は bridge 側 JSONL (7日保持) が claudecode の表示 SSoT だったが、保持期間・
フィールド・格納先が他 provider と非対称で drift 源になるため DB に統合した。
bridge の JSONL 自己観測は内部 debug 用として残るが、UI 表示はここから読む。
記録は fail-safe (呼出側が例外を握る) — 消費記録の失敗で LLM 呼出を壊さない。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from src.storage.repo_base import RunHistoryRepositoryBase

if TYPE_CHECKING:
    from src.tools.local_usage import LocalUsageRecord

_JST = ZoneInfo("Asia/Tokyo")
# 保持日数 (config/data_registry.yaml の llm_usage 365 日と統一、DA-13)
_RETENTION_DAYS = 365


def _opt_flag(value: bool | None) -> int | None:
    return None if value is None else int(value)


def _opt_ms(value: int | None) -> int | None:
    return None if value is None else max(0, int(value))


def _opt_int(value: Any) -> int | None:
    return None if value is None else int(value)


def _opt_bool(value: Any) -> bool | None:
    return None if value is None else bool(value)


class LlmUsageMixin(RunHistoryRepositoryBase):
    """llm_usage テーブルの読み書き。"""

    def record_llm_usage(
        self,
        *,
        provider: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        duration_ms: int,
        cache_read_tokens: int = 0,
        cost_usd: float = 0.0,
        step: str | None = None,
        prompt_sha: str | None = None,
        prompt_ref: str | None = None,
        call_id: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO llm_usage (ts, provider, model, input_tokens, output_tokens,"
                " duration_ms, cache_read_tokens, cost_usd, step, prompt_sha, prompt_ref, call_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    datetime.now(UTC).isoformat(),
                    provider[:40],
                    model[:80],
                    max(0, int(input_tokens)),
                    max(0, int(output_tokens)),
                    max(0, int(duration_ms)),
                    max(0, int(cache_read_tokens)),
                    max(0.0, float(cost_usd)),
                    (step or "")[:80] or None,
                    (prompt_sha or "")[:64] or None,
                    (prompt_ref or "")[:160] or None,
                    (call_id or "")[:64] or None,
                ),
            )

    def record_local_llm_usage_batch(self, batch: Sequence[LocalUsageRecord]) -> None:
        """ローカル (Ollama) 呼び出しの step 別の記録をまとめて書く (P0-16)。"""
        if not batch:
            return
        ts = datetime.now(UTC).isoformat()
        rows = [
            (
                ts,
                r.provider[:40],
                r.model[:80],
                max(0, r.input_tokens),
                max(0, r.output_tokens),
                max(0, r.duration_ms),
                (r.step or "")[:80] or None,
                max(0, r.max_tokens),
                int(r.hit_token_cap),
                int(r.structured),
                max(0, r.output_chars),
                (r.error_class or "")[:80] or None,
                _opt_flag(r.choices_present),
                _opt_flag(r.floor_used),
                int(r.fallback),
                _opt_ms(r.load_ms),
                _opt_ms(r.prompt_eval_ms),
                _opt_ms(r.eval_ms),
                (r.prompt_sha or "")[:64] or None,
                (r.prompt_ref or "")[:160] or None,
                (r.call_id or "")[:64] or None,
            )
            for r in batch
        ]
        with self._connect() as conn:
            conn.executemany(
                "INSERT INTO llm_usage (ts, provider, model, input_tokens, output_tokens,"
                " duration_ms, step, max_tokens, hit_token_cap, structured, output_chars,"
                " error_class, choices_present, floor_used, fallback,"
                " load_ms, prompt_eval_ms, eval_ms, prompt_sha, prompt_ref, call_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )

    def list_local_llm_usage(self, *, days: int) -> list[dict[str, Any]]:
        """直近 ``days`` 日のローカル呼び出しの行 (集計は呼び出し側の純関数)。"""
        from src.tools.local_usage import LOCAL_PROVIDER, PROBE_PROVIDER

        since = (datetime.now(UTC) - timedelta(days=days)).isoformat()
        with self._connect() as conn:
            rows: list[Any] = conn.execute(
                "SELECT provider, step, model, duration_ms, input_tokens, output_tokens,"
                " hit_token_cap, error_class, choices_present, floor_used, fallback,"
                " load_ms, prompt_eval_ms, eval_ms"
                " FROM llm_usage WHERE provider IN (?, ?) AND ts >= ?",
                (LOCAL_PROVIDER, PROBE_PROVIDER, since),
            ).fetchall()
        return [
            {
                "provider": r["provider"],
                "step": r["step"],
                "model": r["model"],
                "duration_ms": int(r["duration_ms"] or 0),
                "input_tokens": int(r["input_tokens"] or 0),
                "output_tokens": int(r["output_tokens"] or 0),
                "hit_token_cap": bool(r["hit_token_cap"]),
                "error_class": r["error_class"],
                "choices_present": _opt_bool(r["choices_present"]),
                "floor_used": _opt_bool(r["floor_used"]),
                "fallback": bool(r["fallback"]),
                "load_ms": _opt_int(r["load_ms"]),
                "prompt_eval_ms": _opt_int(r["prompt_eval_ms"]),
                "eval_ms": _opt_int(r["eval_ms"]),
            }
            for r in rows
        ]

    def llm_usage_summary(self) -> dict[str, dict[str, Any]]:
        """provider 別の消費集計 {provider: {window: {...}, "last_call_at": iso|None}}。

        window = "window_5h" (レート律速の単位) / "today" (JST) / "days7"。
        各 window は calls / input_tokens / output_tokens / cache_read_tokens /
        cost_usd_equivalent を持つ — 旧 bridge usage payload と同形にして
        UI (モデルタブ Claude Code カード / 接続先パネル) の表示を共通化する。
        """
        from src.tools.local_usage import LOCAL_PROVIDER, PROBE_PROVIDER

        now = datetime.now(UTC)
        windows = {
            "window_5h": (now - timedelta(hours=5)).isoformat(),
            "today": datetime.now(_JST)
            .replace(hour=0, minute=0, second=0, microsecond=0)
            .astimezone(UTC)
            .isoformat(),
            "days7": (now - timedelta(days=7)).isoformat(),
        }
        out: dict[str, dict[str, Any]] = {}
        with self._connect() as conn:
            for wname, since in windows.items():
                rows: list[Any] = conn.execute(
                    "SELECT provider, COUNT(*) AS calls, SUM(input_tokens) AS itok,"
                    " SUM(output_tokens) AS otok, SUM(cache_read_tokens) AS ctok,"
                    " SUM(cost_usd) AS cost FROM llm_usage WHERE ts >= ?"
                    " AND provider NOT IN (?, ?) GROUP BY provider",
                    (since, LOCAL_PROVIDER, PROBE_PROVIDER),
                ).fetchall()
                for r in rows:
                    prov = str(r["provider"])
                    out.setdefault(prov, {})[wname] = {
                        "calls": int(r["calls"] or 0),
                        "input_tokens": int(r["itok"] or 0),
                        "output_tokens": int(r["otok"] or 0),
                        "cache_read_tokens": int(r["ctok"] or 0),
                        "cost_usd_equivalent": round(float(r["cost"] or 0.0), 4),
                    }
            last_rows: list[Any] = conn.execute(
                "SELECT provider, MAX(ts) AS last_ts FROM llm_usage"
                " WHERE provider NOT IN (?, ?) GROUP BY provider",
                (LOCAL_PROVIDER, PROBE_PROVIDER),
            ).fetchall()
            for r in last_rows:
                prov = str(r["provider"])
                if prov in out and r["last_ts"]:
                    try:
                        out[prov]["last_call_at"] = (
                            datetime.fromisoformat(str(r["last_ts"])).astimezone(_JST).isoformat()
                        )
                    except ValueError:
                        out[prov]["last_call_at"] = None
        return out
