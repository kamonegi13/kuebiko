"""KEV 入り後の深刻度の再導出 (P1 / P4-01b、2027-01-01 本番昇格済)。

記事を書いた後に KEV 入りした CVE の記事は、``article_importance_v2`` が未処理の行しか導出しない
ので深刻度が古いまま残る。今の KEV で再導出した結果を ``kev_rederive_shadow`` に監査記録し、
Neon × Opus 二重裁定 (38/40 = 95.0%, κ=1.00) 合格済の傍論除外ガードを満たす S3 昇格のみ
``article_importance_v2`` の深刻度へ反映する (通知 push は行わない)。LLM なし。
設計と判定は docs/replay_prereg/vuln_notability_1213.md §8.3・§8.5。
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

from src.cti.importance_v2 import ImportanceInputs, derive
from src.cti.kev_rederive import Rederived, change_kind, state_sig
from src.cti.kev_rederive_store import processed_sigs, record
from src.logging_config import get_logger
from src.storage.run_history import RunHistoryRepository
from src.tools.kev_client import KEV_EVIDENCE_WINDOW_DAYS, get_kev_added_dates

_log = get_logger(__name__)

#: 記事の遡り日数 (深刻度の画面と同じ程度)。
LOOKBACK_DAYS = 60
#: 1 回の上限 (決まりごとだけなので軽いが、初回の溜まりを数回に分ける)。
PER_RUN_LIMIT = 300
_CHUNK = 400
#: P4-01b 傍論除外ガード: 脆弱性・勧告カテゴリは本文 CVE 一致で主題とみなす。
_VULN_CATEGORIES: frozenset[str] = frozenset({"vulnerability", "vuln", "advisory", "patch"})
#: P4-01b S3 昇格を許可する再導出根拠。
_PROMOTABLE_BASES: frozenset[str] = frozenset({"kev", "exploited"})
#: 非脆弱性記事 (侵害・事案) で S3 昇格を許可する実悪用軸の値。
_ACTIVE_EXPLOITATION_VALUES: frozenset[str] = frozenset({"exploited_in_wild", "in_the_wild"})


def should_promote_kev_s3(
    inp: ImportanceInputs,
    *,
    old_severity: str | None,
    new_severity: str | None,
    new_basis: str,
    matched_kev_cves: set[str],
) -> bool:
    """P4-01b: KEV 再導出で ``article_importance_v2`` を S3 へ昇格してよいか判定する純関数。

    - S3 への上方遷移 (``new_severity == 'S3'`` かつ ``old_severity != 'S3'``) に限定。
    - 傍論での単発 CVE 言及 (#9 恐喝事案の未確認付記等) を防ぐため、
      (1) 脆弱性/勧告カテゴリ、(2) 見出しに該当 KEV CVE 記載、または
      (3) 要約に該当 KEV CVE 記載 かつ 実悪用確認済 (``exploited_in_wild``) のいずれかを必須とする。
    """
    if new_severity != "S3" or old_severity == "S3" or new_basis not in _PROMOTABLE_BASES:
        return False
    if not matched_kev_cves:
        return False
    cat = (inp.category or "").strip().lower()
    if cat in _VULN_CATEGORIES:
        return True
    title_u = (inp.title or "").upper()
    if any(cve in title_u for cve in matched_kev_cves):
        return True
    summary_u = (inp.summary or "").upper()
    exploitation = str(inp.axes.get("exploitation") or "").strip().lower()
    return exploitation in _ACTIVE_EXPLOITATION_VALUES and any(
        cve in summary_u for cve in matched_kev_cves
    )


def _recent_kev(now: datetime) -> dict[str, date]:
    """掲載から根拠窓以内の KEV 入り (CVE → 掲載日)。"""
    today = now.date()
    return {
        c.upper(): d
        for c, d in get_kev_added_dates().items()
        if d is not None and 0 <= (today - d).days <= KEV_EVIDENCE_WINDOW_DAYS
    }


def _candidate_cves(repo: Any, cves: Sequence[str], since: str) -> dict[str, set[str]]:
    """最近 KEV 入りした CVE を持つ記事 → その CVE の集合。"""
    out: dict[str, set[str]] = defaultdict(set)
    with repo._connect() as conn:  # noqa: SLF001
        for i in range(0, len(cves), _CHUNK):
            chunk = list(cves[i : i + _CHUNK])
            marks = ",".join("?" for _ in chunk)
            rows = conn.execute(
                "SELECT ae.article_id AS article_id, ae.value AS cve FROM article_entities ae"  # noqa: S608
                " JOIN articles a ON a.article_id = ae.article_id AND a.status = 'posted'"
                f" WHERE ae.entity_type = 'cve' AND UPPER(ae.value) IN ({marks})"
                " AND a.created_at >= ?",
                (*chunk, since),
            ).fetchall()
            for r in rows:
                out[str(r["article_id"])].add(str(r["cve"]).upper())
    return dict(out)


def _old_values(repo: Any, ids: Sequence[str]) -> dict[str, tuple[str | None, str]]:
    out: dict[str, tuple[str | None, str]] = {}
    with repo._connect() as conn:  # noqa: SLF001
        for i in range(0, len(ids), _CHUNK):
            chunk = list(ids[i : i + _CHUNK])
            marks = ",".join("?" for _ in chunk)
            for r in conn.execute(
                "SELECT article_id, severity, severity_basis FROM article_importance_v2"  # noqa: S608
                f" WHERE article_id IN ({marks})",
                tuple(chunk),
            ).fetchall():
                out[str(r["article_id"])] = (r["severity"], str(r["severity_basis"] or ""))
    return out


def _channels(repo: Any, ids: Sequence[str]) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    with repo._connect() as conn:  # noqa: SLF001
        for i in range(0, len(ids), _CHUNK):
            chunk = list(ids[i : i + _CHUNK])
            marks = ",".join("?" for _ in chunk)
            for r in conn.execute(
                "SELECT article_id, posted_channel FROM articles"  # noqa: S608
                f" WHERE status = 'posted' AND article_id IN ({marks})",
                tuple(chunk),
            ).fetchall():
                if r["posted_channel"] or str(r["article_id"]) not in out:
                    out[str(r["article_id"])] = r["posted_channel"]
    return out


def rederive_shadow(repo: Any, *, now: datetime | None = None) -> dict[str, int]:
    """KEV 状態が変わった (未再導出の) 記事を再導出して記録する。要約 (件数だけ) を返す。"""
    at = now or datetime.now(UTC)
    kev = _recent_kev(at)
    since = (at - timedelta(days=LOOKBACK_DAYS)).isoformat()
    candidates = _candidate_cves(repo, sorted(kev), since) if kev else {}
    sigs = {aid: state_sig({c: kev[c] for c in cves}) for aid, cves in candidates.items()}
    done = processed_sigs(repo, sorted(candidates))
    todo = [a for a in sorted(candidates) if sigs[a] not in done.get(a, set())][:PER_RUN_LIMIT]
    if not todo:
        return {"candidates": len(candidates), "processed": 0, "up": 0, "promoted": 0}
    inputs = repo.importance_inputs_for_ids(todo)
    old = _old_values(repo, todo)
    channel = _channels(repo, todo)
    rows: list[Rederived] = []
    promoted = 0
    for aid, inp in inputs.items():
        new = derive(inp)
        old_sev, old_basis = old.get(aid, (None, ""))
        rows.append(
            Rederived(
                article_id=aid,
                state_sig=sigs[aid],
                old_severity=old_sev,
                old_basis=old_basis,
                new_severity=new.severity,
                new_basis=new.severity_basis,
                new_relevant=new.relevant,
                posted_channel=channel.get(aid),
            )
        )
        if should_promote_kev_s3(
            inp,
            old_severity=old_sev,
            new_severity=new.severity,
            new_basis=new.severity_basis,
            matched_kev_cves=candidates.get(aid, set()),
        ):
            repo.save_importance_v2(aid, new)
            promoted += 1
    record(repo, rows, rederived_at=at)
    up = sum(1 for r in rows if change_kind(r.old_severity, r.new_severity) == "up")
    _log.info(
        "kev_rederive_shadow",
        processed=len(rows),
        up=up,
        promoted=promoted,
        candidates=len(candidates),
    )
    return {"candidates": len(candidates), "processed": len(rows), "up": up, "promoted": promoted}


async def run_kev_rederive_shadow() -> dict[str, int]:
    """毎時ジョブの入口。DB 読み書きは別スレッドで。失敗は握ってチェーンを止めない。"""
    try:
        return await asyncio.to_thread(rederive_shadow, RunHistoryRepository())
    except Exception as e:  # noqa: BLE001
        _log.warning("kev_rederive_shadow_failed", error=f"{type(e).__name__}: {e}")
        return {"candidates": 0, "processed": 0, "up": 0, "promoted": 0, "error": 1}


__all__ = [
    "LOOKBACK_DAYS",
    "PER_RUN_LIMIT",
    "rederive_shadow",
    "run_kev_rederive_shadow",
    "should_promote_kev_s3",
]
