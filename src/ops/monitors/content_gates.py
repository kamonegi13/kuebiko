"""M13 内容の関門の失敗監視 (content.gate_silent)。

条件 (docs/design/coherence_1227/02_detail/content.md M13 有効化の線の手順 7):
    旗が 0 でない検査器の対象の生成が 7 日で 100 件以上あるのに
    ``content_gate_failed`` が 10 件以上。
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import UTC, datetime, timedelta

from src.content_gates.record import FAILED_EVENT
from src.content_gates.register import CHECKS
from src.content_gates.spec import check_mode
from src.ops.findings import Finding
from src.storage.run_history import RunHistoryRepository

WINDOW_DAYS = 7
MIN_GENERATIONS = 100
MIN_FAILURES = 10


def check_content_gates(repo: RunHistoryRepository, now: datetime) -> list[Finding] | None:
    """旗が有効 (shadow/1) な内容関門の 7 日間の例外多発を検知する。"""
    active = [spec for spec in CHECKS if check_mode(spec) != "0"]
    if not active:
        return []

    since_iso = (now.astimezone(UTC) - timedelta(days=WINDOW_DAYS)).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        gen_rows = conn.execute(
            "SELECT step, COUNT(*) AS n FROM llm_usage WHERE ts >= ? GROUP BY step",
            (since_iso,),
        ).fetchall()
        fail_rows = conn.execute(
            "SELECT payload_json FROM shadow_events WHERE event = ? AND ts >= ?",
            (FAILED_EVENT, since_iso),
        ).fetchall()

    gen_by_step: dict[str, int] = {str(r["step"]): int(r["n"] or 0) for r in gen_rows}
    fail_by_check: Counter[str] = Counter()
    for r in fail_rows:
        try:
            payload = json.loads(str(r["payload_json"] or "{}"))
        except ValueError:
            continue
        if isinstance(payload, dict) and payload.get("check"):
            fail_by_check[str(payload["check"])] += 1

    findings: list[Finding] = []
    for spec in active:
        gens = gen_by_step.get(spec.product, 0)
        fails = fail_by_check.get(spec.name, 0)
        if gens >= MIN_GENERATIONS and fails >= MIN_FAILURES:
            findings.append(
                Finding(
                    key=f"content.gate_silent:{spec.name}",
                    severity="info",
                    title=(
                        f"内容関門 {spec.name} で例外が多発 "
                        f"({fails} 件 / 生成 {gens} 件・直近 {WINDOW_DAYS} 日)"
                    ),
                    detail={
                        "check": spec.name,
                        "product": spec.product,
                        "generations": gens,
                        "failures": fails,
                        "window_days": WINDOW_DAYS,
                    },
                )
            )
    return findings
