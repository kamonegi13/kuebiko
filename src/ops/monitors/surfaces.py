"""公開面の鮮度・到達性の M3 監視。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from src.ops.findings import Finding
from src.storage.run_history import RunHistoryRepository

_DEPLOY_STAMP = "deploy_site_last_ok.json"
_EXPORT_REPORTS: tuple[tuple[str, str], ...] = (
    ("mirror", "export_report_mirror.json"),
    ("public", "export_report_public.json"),
)
_UNKNOWN_KEY_TOP_LIMIT = 10
_SURFACE_SPECS: tuple[tuple[str, str, str], ...] = (
    ("public", "標準", "public_site_dist/data/meta.json"),
    ("mirror", "アドバンスド", "mirror_dist/data/meta.json"),
)


def _deploy_stamp_age_hours(path: Path, now: datetime) -> float | None:
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            ts_str = raw.get("ts") or raw.get("finished_at") or raw.get("generated_at")
            if ts_str:
                at = datetime.fromisoformat(str(ts_str).replace("Z", "+00:00"))
                at = at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)
                return (now - at).total_seconds() / 3600
            ep = raw.get("epoch") or raw.get("ts_epoch")
            if isinstance(ep, (int, float)) and ep > 0:
                return (now.timestamp() - float(ep)) / 3600
    except (OSError, ValueError, TypeError):
        pass
    try:
        return (now.timestamp() - path.stat().st_mtime) / 3600
    except OSError:
        return None


def check_surfaces(
    repo: RunHistoryRepository,
    now: datetime,
    *,
    data_dir: Path | None = None,
) -> list[Finding]:
    """公開面の meta.json / 配信最終成功印の古さと到達性失敗を Finding で返す。"""
    from src.ui.services.site_freshness_watch import (
        DEFAULT_DATA_DIR,
        STALE_HOURS,
        _age_hours,
        check_deploy_stale,
    )

    root = data_dir if data_dir is not None else DEFAULT_DATA_DIR
    findings: list[Finding] = []

    # 1. surfaces.site_stale:<surface> (meta.json + deploy_site_last_ok.json)
    for surface, label, rel in _SURFACE_SPECS:
        age = _age_hours(root / rel, now)
        if age is not None and age > STALE_HOURS:
            findings.append(
                Finding(
                    key=f"surfaces.site_stale:{surface}",
                    severity="critical",
                    title=f"公開面書き出し停滞 ({label}): {age:.1f}h 前 (上限 {STALE_HOURS}h)",
                    detail={"age_hours": round(age, 1)},
                )
            )

    deploy_age = _deploy_stamp_age_hours(root / _DEPLOY_STAMP, now)
    if deploy_age is not None and deploy_age > STALE_HOURS:
        findings.append(
            Finding(
                key="surfaces.site_stale:deploy_site",
                severity="critical",
                title=f"公開面配信の最終成功が古い: {deploy_age:.1f}h 前 (上限 {STALE_HOURS}h)",
                detail={"age_hours": round(deploy_age, 1)},
            )
        )

    # 1b. site.deploy_stale:<side> (HO-12: 面ごとの配信成功印)
    findings.extend(check_deploy_stale(root, now))

    # 2. surfaces.unreachable / surfaces.probe_broken (job_last_run の public-reachability)
    with repo._connect() as conn:  # noqa: SLF001
        row = conn.execute(
            "SELECT outcome, reason, detail, counts_json FROM job_last_run"
            " WHERE job_id = 'public-reachability'"
        ).fetchone()
    if row is not None and str(row["outcome"] or "") == "failed":
        reason = str(row["reason"] or "")
        detail_str = str(row["detail"] or "")
        try:
            cnt = json.loads(str(row["counts_json"] or "{}"))
        except ValueError:
            cnt = {}
        http_status = int(cnt.get("status", 0)) if isinstance(cnt, dict) else 0
        if "probe_broken" in reason or "probe_broken" in detail_str:
            findings.append(
                Finding(
                    key="surfaces.probe_broken",
                    severity="warn",
                    title=f"公開面の到達性プローブ自体が故障 ({reason or 'probe_broken'})",
                    detail={"error_type": (reason or "probe_broken")[:120]},
                )
            )
        else:
            findings.append(
                Finding(
                    key="surfaces.unreachable",
                    severity="critical",
                    title=f"公開面に到達できません (HTTP {http_status or reason})",
                    detail={"status": http_status},
                )
            )

    # 3. surfaces.export_unknown_key (M6: data/export_report_<mirror|public>.json)
    unknown_keys: dict[str, int] = {}
    for _surface, fname in _EXPORT_REPORTS:
        rpath = root / fname
        if not rpath.is_file():
            continue
        try:
            raw = json.loads(rpath.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        dropped = raw.get("dropped") if isinstance(raw, dict) else None
        if not isinstance(dropped, dict):
            continue
        for k, v in dropped.items():
            if isinstance(v, (int, float)) and int(v) > 0:
                unknown_keys[str(k)] = unknown_keys.get(str(k), 0) + int(v)

    if unknown_keys:
        ordered = sorted(unknown_keys.items(), key=lambda kv: (-kv[1], kv[0]))
        top_summary = ", ".join(f"{k} ({n})" for k, n in ordered[:_UNKNOWN_KEY_TOP_LIMIT])
        findings.append(
            Finding(
                key="surfaces.export_unknown_key",
                severity="warn",
                title=(
                    f"公開面書き出しで未登録キーを {len(unknown_keys)} 種 "
                    f"(延べ {sum(unknown_keys.values())} 件) 落としました"
                ),
                detail={
                    "distinct_keys": len(unknown_keys),
                    "total_dropped": sum(unknown_keys.values()),
                    "top": top_summary,
                },
            )
        )

    return findings
