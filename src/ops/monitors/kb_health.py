"""ローカル KB 健全性監視 (M3 Monitor: kb_health / KB-1-01)。

監視項目:
- ``kb.empty``: ``kb_meta`` に登録はあるが ``kb_entities`` が 0 件 (初回投入前は誤報しない)
- ``kb.stale:<source>``: 一次データごとの鮮度閾値超過 (wikidata/nta=120d, nvd_cpe=30d, geo=400d)
- ``kb.norm_mismatch:<source>``: ``kb_meta.norm_version`` がコード定数 ``NORM_VERSION`` と不一致
- ``kb.nta_missing``: ``KB_NTA_FALLBACK`` が有効なのに ``data/kb/nta_houjin.sqlite`` 不在
  (``READ_ONLY=1`` コンテナでは抑止、M7)
- ``kb.unreconciled_collision``: 週次更新等で未レビューの層間 ``norm_key`` 衝突が記録された場合
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from src.cti.org_normalizer import NORM_VERSION
from src.ops.findings import Finding
from src.tools import env

if TYPE_CHECKING:
    from src.storage.run_history import RunHistoryRepository

DEFAULT_NTA_SQLITE_PATH = Path("data/kb/nta_houjin.sqlite")

#: ソース別の鮮度警告閾値 (日、M8: 四半期更新に対し 90 日だと毎回誤報するため 120 日)。
STALE_DAYS_BY_SOURCE: dict[str, int] = {
    "wikidata": 120,
    "nta_gov": 120,
    "nta_houjin": 120,
    "nvd_cpe": 30,
    "geo_cities": 400,
    "geo_admin1": 400,
}


def _parse_iso_utc(raw: str) -> datetime | None:
    s = (raw or "").strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _is_readonly() -> bool:
    return env.flag("READ_ONLY", "0").strip().lower() in ("1", "true", "yes", "on")


def check_kb_health(
    repo: RunHistoryRepository,
    now: datetime,
    *,
    nta_path: Path = DEFAULT_NTA_SQLITE_PATH,
) -> list[Finding] | None:
    """ローカル KB の鮮度・件数・版整合・NTA ファイル存在を検査する。

    DB 読み取り自体に失敗した場合は ``None`` を返し、既存の所見を誤って解消させない。
    """
    now_utc = now.astimezone(UTC) if now.tzinfo is not None else now.replace(tzinfo=UTC)
    try:
        with repo._connect() as con:
            meta_rows = con.execute(
                "SELECT source, version_tag, norm_version, row_count, group_counts_json, "
                "ingested_at FROM kb_meta"
            ).fetchall()
            ent_row = con.execute("SELECT COUNT(*) AS cnt FROM kb_entities").fetchone()
    except Exception:  # noqa: BLE001 — DB 未到達/表不在は None で判定保留
        return None

    findings: list[Finding] = []
    entity_count = int(ent_row["cnt"]) if ent_row is not None else 0

    if meta_rows and entity_count == 0:
        findings.append(
            Finding(
                key="kb.empty",
                severity="warn",
                title="ローカル KB (kb_entities) が 0 件です",
                detail={"meta_sources": len(meta_rows), "entity_count": 0},
            )
        )

    for row in meta_rows:
        src = str(row["source"])
        norm_ver = str(row["norm_version"] or "")
        if norm_ver and norm_ver != NORM_VERSION:
            findings.append(
                Finding(
                    key=f"kb.norm_mismatch:{src}",
                    severity="critical",
                    title=f"KB 正規化版が不一致 ({src}: {norm_ver} != {NORM_VERSION})",
                    detail={"source": src, "db_norm": norm_ver, "code_norm": NORM_VERSION},
                )
            )
        ingested = _parse_iso_utc(str(row["ingested_at"] or ""))
        max_days = STALE_DAYS_BY_SOURCE.get(src, 120)
        if ingested is not None:
            age_days = int((now_utc - ingested).total_seconds() // 86400)
            if age_days > max_days:
                findings.append(
                    Finding(
                        key=f"kb.stale:{src}",
                        severity="warn",
                        title=f"KB 一次データ {src} が {age_days} 日未更新 (上限 {max_days} 日)",
                        detail={"source": src, "age_days": age_days, "limit_days": max_days},
                    )
                )
        try:
            gcounts = json.loads(str(row["group_counts_json"] or "{}"))
        except ValueError:
            gcounts = {}
        unrec = int(gcounts.get("unreconciled_collisions", 0)) if isinstance(gcounts, dict) else 0
        if unrec > 0:
            findings.append(
                Finding(
                    key=f"kb.unreconciled_collision:{src}",
                    severity="warn",
                    title=f"KB クラスタ未統合の衝突が {unrec} 件あります ({src})",
                    detail={"source": src, "unreconciled_collisions": unrec},
                )
            )

    nta_flag = env.flag("KB_NTA_FALLBACK", "1").strip().lower()
    if not _is_readonly() and nta_flag in ("1", "shadow") and not nta_path.exists():
        findings.append(
            Finding(
                key="kb.nta_missing",
                severity="warn",
                title=f"Cold NTA SQLite が不在です ({nta_path})",
                detail={"path": str(nta_path), "flag": nta_flag},
            )
        )

    return findings
