"""軽量 FIRST EPSS クライアント (Step C / 4B / H13)。

設計原則:
- **履歴テーブル (``cve_epss_history``) は作らない**。テーブルは ``cve_epss``
  (``cve_id PK, epss, percentile, epss_7d_ago, model_version, updated_at``) のみ。
- 日次同期時に FIRST 公式の **当日 CSV と 7 日前 CSV** をストリーム読込し、
  DB 記事に出現済みの CVE (＋ウォッチリスト対象 CVE) だけを抽出して upsert する。
- CSV 先頭コメントの ``model_version`` を当日と 7 日前で比較し、**モデル版が変化した日は
  ``epss_7d_ago`` を NULL にして ``delta_7d`` 判定を自動無効化**する (全件誤昇格防止)。
- A2 昇格条件は ``(epss >= 0.50 AND 公開 180 日以内)`` または ``delta_7d >= 0.25`` に厳格限定。
"""

from __future__ import annotations

import csv
import gzip
import io
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING

import httpx

from src.logging_config import get_logger

if TYPE_CHECKING:
    from src.storage.run_history import RunHistoryRepository

_log = get_logger(__name__)

EPSS_CSV_URL_TEMPLATE = "https://epss.empiricalsecurity.com/epss_scores-{date}.csv.gz"
_FETCH_TIMEOUT_SECONDS = 30.0
_MODEL_VERSION_RE = re.compile(r"model_version:([^,\s]+)")
_CVE_YEAR_RE = re.compile(r"^CVE-(\d{4})-\d+$", re.IGNORECASE)

EPSS_HIGH_THRESHOLD = 0.50
EPSS_HIGH_MAX_AGE_DAYS = 180
EPSS_SPIKE_DELTA_THRESHOLD = 0.25


@dataclass(frozen=True)
class CveEpssRecord:
    cve_id: str
    epss: float
    percentile: float
    epss_7d_ago: float | None
    model_version: str
    updated_at: str


@dataclass(frozen=True)
class EpssSyncSummary:
    target_cves: int
    updated: int
    model_version: str
    model_version_7d: str
    delta_enabled: bool


def parse_epss_csv_stream(
    lines: Iterable[str],
    target_cves: frozenset[str],
) -> tuple[str, dict[str, tuple[float, float]]]:
    """FIRST EPSS CSV ストリームから ``(model_version, {cve: (epss, percentile)})`` を抽出する。"""
    model_version = ""
    scores: dict[str, tuple[float, float]] = {}
    if not target_cves:
        return model_version, scores

    data_lines: list[str] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            m = _MODEL_VERSION_RE.search(line)
            if m:
                model_version = m.group(1).strip()
            continue
        if line.lower().startswith("cve,"):
            continue
        # 高速プレフィルタ: 行先頭の CVE ID で対象外 99% を CSV パース前に弾く
        comma = line.find(",")
        if comma <= 0:
            continue
        cve_upper = line[:comma].strip().upper()
        if cve_upper in target_cves:
            data_lines.append(line)

    for row in csv.reader(data_lines):
        if len(row) < 3:
            continue
        cve = row[0].strip().upper()
        try:
            epss_val = float(row[1])
            pct_val = float(row[2])
        except ValueError:
            continue
        scores[cve] = (epss_val, pct_val)
    return model_version, scores


def fetch_epss_csv_for_date(
    target_date: date,
    target_cves: frozenset[str],
    *,
    url_template: str = EPSS_CSV_URL_TEMPLATE,
) -> tuple[str, dict[str, tuple[float, float]]]:
    """指定日の FIRST EPSS ``.csv.gz`` を取得・ストリーム解凍して対象 CVE のみ返す。"""
    if not target_cves:
        return "", {}
    url = url_template.format(date=target_date.isoformat())
    with httpx.stream(
        "GET",
        url,
        timeout=_FETCH_TIMEOUT_SECONDS,
        follow_redirects=True,
        headers={"User-Agent": "kuebiko-epss-sync/1.0"},
    ) as resp:
        resp.raise_for_status()
        raw_bytes = resp.read()
    with gzip.GzipFile(fileobj=io.BytesIO(raw_bytes)) as gz:
        text_stream = io.TextIOWrapper(gz, encoding="utf-8", errors="replace")
        return parse_epss_csv_stream(text_stream, target_cves)


def collect_db_target_cves(
    repo: RunHistoryRepository,
    *,
    extra_cves: Sequence[str] = (),
) -> frozenset[str]:
    """DB 記事に出現済みの CVE と追加指定 CVE (ウォッチリスト等) の和集合を返す。"""
    cves: set[str] = {c.strip().upper() for c in extra_cves if c and c.strip()}
    with repo._connect() as conn:  # noqa: SLF001
        rows = conn.execute(
            "SELECT DISTINCT UPPER(value) AS cve FROM article_entities WHERE entity_type = 'cve'"
        ).fetchall()
        for r in rows:
            val = str(r["cve"] or "").strip().upper()
            if val.startswith("CVE-"):
                cves.add(val)
    return frozenset(cves)


def sync_epss_for_repo(
    repo: RunHistoryRepository,
    *,
    today: date | None = None,
    extra_cves: Sequence[str] = (),
    fetch_fn: Callable[[date, frozenset[str]], tuple[str, dict[str, tuple[float, float]]]]
    | None = None,
) -> EpssSyncSummary:
    """当日と 7 日前の FIRST EPSS を同期し、対象 CVE のみ ``cve_epss`` へ upsert する。"""
    ref_date = today or datetime.now(UTC).date()
    targets = collect_db_target_cves(repo, extra_cves=extra_cves)
    if not targets:
        return EpssSyncSummary(0, 0, "", "", False)

    fetcher = fetch_fn or fetch_epss_csv_for_date
    effective_date = ref_date
    try:
        mv_today, scores_today = fetcher(effective_date, targets)
    except httpx.HTTPStatusError as e:
        if e.response is not None and e.response.status_code in (403, 404):
            effective_date = ref_date - timedelta(days=1)
            _log.info(
                "epss_today_not_published_fallback_yesterday",
                requested=ref_date.isoformat(),
                fallback=effective_date.isoformat(),
            )
            mv_today, scores_today = fetcher(effective_date, targets)
        else:
            raise

    mv_7d = ""
    scores_7d: dict[str, tuple[float, float]] = {}
    try:
        mv_7d, scores_7d = fetcher(effective_date - timedelta(days=7), targets)
    except Exception as e:  # noqa: BLE001 — 7 日前取得失敗時は当日値のみ保存し delta 無効
        _log.warning("epss_7d_fetch_failed", error=type(e).__name__)

    # H13: モデル版が変化した日は delta_7d 判定を自動無効化する
    delta_enabled = bool(scores_7d) and (not mv_today or not mv_7d or mv_today == mv_7d)
    if scores_7d and not delta_enabled:
        _log.info(
            "epss_model_version_changed_delta_disabled",
            model_version_today=mv_today,
            model_version_7d=mv_7d,
        )

    now_iso = datetime.now(UTC).isoformat()
    updated = 0
    with repo._connect() as conn:  # noqa: SLF001
        for cve_id, (epss_val, pct_val) in scores_today.items():
            prev_epss: float | None = None
            if delta_enabled and cve_id in scores_7d:
                prev_epss = scores_7d[cve_id][0]
            conn.execute(
                "INSERT INTO cve_epss "
                "(cve_id, epss, percentile, epss_7d_ago, model_version, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(cve_id) DO UPDATE SET "
                "epss = excluded.epss, "
                "percentile = excluded.percentile, "
                "epss_7d_ago = excluded.epss_7d_ago, "
                "model_version = excluded.model_version, "
                "updated_at = excluded.updated_at",
                (cve_id, epss_val, pct_val, prev_epss, mv_today, now_iso),
            )
            updated += 1
        conn.commit()
    return EpssSyncSummary(
        target_cves=len(targets),
        updated=updated,
        model_version=mv_today,
        model_version_7d=mv_7d,
        delta_enabled=delta_enabled,
    )


def load_cve_epss_map(conn: object, cves: Iterable[str]) -> dict[str, CveEpssRecord]:
    """DB ``cve_epss`` から指定 CVE 群のレコードを読む (hot-path 安全、表不在時は空)。"""
    norm = list(dict.fromkeys(c.strip().upper() for c in cves if c and c.strip()))
    if not norm:
        return {}
    out: dict[str, CveEpssRecord] = {}
    try:
        for i in range(0, len(norm), 200):
            chunk = norm[i : i + 200]
            ph = ",".join("?" for _ in chunk)
            rows = conn.execute(  # type: ignore[attr-defined]
                "SELECT cve_id, epss, percentile, epss_7d_ago, model_version, updated_at "  # noqa: S608
                f"FROM cve_epss WHERE cve_id IN ({ph})",
                tuple(chunk),
            ).fetchall()
            for r in rows:
                cid = str(r["cve_id"]).upper()
                out[cid] = CveEpssRecord(
                    cve_id=cid,
                    epss=float(r["epss"]),
                    percentile=float(r["percentile"]),
                    epss_7d_ago=(float(r["epss_7d_ago"]) if r["epss_7d_ago"] is not None else None),
                    model_version=str(r["model_version"] or ""),
                    updated_at=str(r["updated_at"] or ""),
                )
    except Exception:  # noqa: BLE001
        return {}
    return out


def is_cve_recent_for_epss(
    cve_id: str,
    *,
    cve_published_at: datetime | None,
    now: datetime,
    max_age_days: int = EPSS_HIGH_MAX_AGE_DAYS,
) -> bool:
    """CVE 公開日が ``max_age_days`` (既定 180 日) 以内かを安全側 (不明=False) で判定する。"""
    now_utc = now.astimezone(UTC) if now.tzinfo is not None else now.replace(tzinfo=UTC)
    # 古い年号の CVE (CVE-2021-44228 等) が新しい記事で再言及された場合の誤昇格を構造的に防止
    m = _CVE_YEAR_RE.match(cve_id.strip())
    if m and int(m.group(1)) < now_utc.year - 1:
        return False
    if cve_published_at is not None:
        pub_utc = (
            cve_published_at.astimezone(UTC)
            if cve_published_at.tzinfo is not None
            else cve_published_at.replace(tzinfo=UTC)
        )
        age_days = (now_utc - pub_utc).days
        return age_days <= max_age_days
    return False


def epss_a2_reason(
    rec: CveEpssRecord,
    *,
    cve_published_at: datetime | None,
    now: datetime,
) -> str | None:
    """A2 昇格条件 (H13) を評価する。

    - (b) ``delta_7d >= 0.25`` (急騰、モデル版変更時は ``epss_7d_ago=None`` で自動無効)
    - (a) ``epss >= 0.50`` かつ CVE 公開 180 日以内
    """
    if rec.epss_7d_ago is not None and (rec.epss - rec.epss_7d_ago) >= EPSS_SPIKE_DELTA_THRESHOLD:
        return "A2:epss_spike"
    if rec.epss >= EPSS_HIGH_THRESHOLD and is_cve_recent_for_epss(
        rec.cve_id, cve_published_at=cve_published_at, now=now
    ):
        return "A2:epss_high"
    return None


__all__ = [
    "EPSS_CSV_URL_TEMPLATE",
    "EPSS_HIGH_MAX_AGE_DAYS",
    "EPSS_HIGH_THRESHOLD",
    "EPSS_SPIKE_DELTA_THRESHOLD",
    "CveEpssRecord",
    "EpssSyncSummary",
    "collect_db_target_cves",
    "epss_a2_reason",
    "fetch_epss_csv_for_date",
    "is_cve_recent_for_epss",
    "load_cve_epss_map",
    "parse_epss_csv_stream",
    "sync_epss_for_repo",
]
