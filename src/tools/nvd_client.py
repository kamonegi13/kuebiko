"""NVD (National Vulnerability Database) CVSS client (Phase 2.5 K5b)。

KEV (実悪用の権威 catalog) を補完し、CVE の **深刻度 (CVSS base score)** を NVD 公式
API から取得して deterministic に扱えるようにする。これまで「危険な脆弱性か」は記事本文
prose からの regex 推定に依存していた。

設計 (KEV client と同じ hot-path 安全思想):
- ``get_cvss`` は **cache を読むだけで fetch しない** (routing/表示の hot-path で network を
  踏まない)。cache 無しは None に degrade。
- ``refresh_cvss`` のみが fetch する。未取得 / TTL 切れの CVE だけを **件数・時間で bounded**
  に取得 (NVD は API key 無しだと ~5 req/30s のため rate limit + deadline で抑制)。
- 公開脆弱性 metadata (CVSS) の取得のみ。記事本文等は一切送信しない (CLAUDE.md §9 適合)。
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

import httpx

from src.logging_config import get_logger

_log = get_logger(__name__)

NVD_API_URL = "https://services.nvd.nist.gov/rest/json/cves/2.0"
CVEORG_API_URL = "https://cveawg.mitre.org/api/cve/{cve_id}"
_CACHE_PATH = Path("data/cache/nvd_cache.json")
_CACHE_TTL_SECONDS = 30 * 24 * 3600  # 採点済み CVSS は安定するので 30 日
_UNSCORED_TTL_SECONDS = 24 * 3600  # 未採点 CVE は NVD/CNA の採点反映を拾うため 24h で再取得
_FETCH_TIMEOUT_SECONDS = 20.0
# API key 無しの NVD レート制限 (~5 req/30s) を尊重する最小間隔。
_MIN_FETCH_INTERVAL_SECONDS = 6.5
_CVE_RE = re.compile(r"^CVE-(?:19|20)\d{2}-\d{4,7}$", re.IGNORECASE)
CRITICAL_CVSS_THRESHOLD = 9.0

# {CVE(upper): {"base_score": float, "severity": str, "fetched_at": epoch}}
_mem_cache: dict[str, dict[str, Any]] | None = None


def _load_cache() -> dict[str, dict[str, Any]]:
    global _mem_cache  # noqa: PLW0603
    if _mem_cache is not None:
        return _mem_cache
    if _CACHE_PATH.exists():
        try:
            raw = json.loads(_CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                _mem_cache = {str(k).upper(): v for k, v in raw.items() if isinstance(v, dict)}
                return _mem_cache
        except Exception:  # noqa: BLE001
            pass
    _mem_cache = {}
    return _mem_cache


def _save_cache(cache: dict[str, dict[str, Any]]) -> None:
    try:
        _CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _CACHE_PATH.write_text(json.dumps(cache, sort_keys=True), encoding="utf-8")
    except OSError as e:
        _log.warning("nvd_cache_write_failed", error=str(e))


def get_cvss(cve_id: str) -> tuple[float, str] | None:
    """CVE の ``(base_score, severity)`` を **cache から** 返す (fetch しない)。

    cache 無しは None (CVSS 不明として degrade)。最新化は ``refresh_cvss`` 経由。
    """
    if not cve_id:
        return None
    entry = _load_cache().get(cve_id.strip().upper())
    if not entry:
        return None
    score = entry.get("base_score")
    if not isinstance(score, (int, float)):
        return None
    return float(score), str(entry.get("severity") or "")


def max_cvss(cve_ids: list[str]) -> float:
    """CVE-ID list の中で cache にある CVSS の最大値 (無ければ 0.0)。"""
    best = 0.0
    for c in cve_ids:
        info = get_cvss(c)
        if info and info[0] > best:
            best = info[0]
    return best


def get_affected(cve_id: str) -> tuple[list[str], list[str]]:
    """CVE の affected ``(vendors, products)`` を cache から返す (無ければ ([], []))。"""
    entry = _load_cache().get(cve_id.strip().upper())
    if not isinstance(entry, dict):
        return [], []
    vendors = entry.get("vendors")
    products = entry.get("products")
    return (
        [str(v) for v in vendors] if isinstance(vendors, list) else [],
        [str(p) for p in products] if isinstance(products, list) else [],
    )


def cves_for_affected(term: str) -> list[str]:
    """affected **vendor または product** が ``term`` (大小無視) に一致する CVE-ID リスト。

    exposure facet を vendor 粒度 (fortinet) だけでなく product 粒度 (fortios) でも
    効かせるための逆引き (1 入力で vendor/product どちらでも絞れる)。cache のみ参照。
    """
    t = term.strip().lower()
    if not t:
        return []
    out: list[str] = []
    for cve, entry in _load_cache().items():
        if not isinstance(entry, dict):
            continue
        vendors = entry.get("vendors")
        products = entry.get("products")
        names = [str(x).strip().lower() for x in (vendors or []) if isinstance(vendors, list)]
        names += [str(x).strip().lower() for x in (products or []) if isinstance(products, list)]
        if t in names:
            out.append(cve)
    return sorted(out)


def all_affected() -> list[str]:
    """cache に出現する全 vendor + product (affected facet の autocomplete 候補、sorted unique)。"""
    out: set[str] = set()
    for entry in _load_cache().values():
        if not isinstance(entry, dict):
            continue
        for key in ("vendors", "products"):
            vals = entry.get(key)
            if isinstance(vals, list):
                out.update(str(x).strip() for x in vals if str(x).strip())
    return sorted(out)


def _parse_cvss(payload: dict[str, Any]) -> tuple[float, str] | None:
    """NVD API レスポンスから CVSS base score/severity を抽出 (v3.1>v4.0>v3.0>v2)。"""
    vulns = payload.get("vulnerabilities") if isinstance(payload, dict) else None
    if not isinstance(vulns, list) or not vulns:
        return None
    cve = vulns[0].get("cve") if isinstance(vulns[0], dict) else None
    metrics = cve.get("metrics") if isinstance(cve, dict) else None
    if not isinstance(metrics, dict):
        return None
    for key in ("cvssMetricV31", "cvssMetricV40", "cvssMetricV30", "cvssMetricV2"):
        arr = metrics.get(key)
        if isinstance(arr, list) and arr and isinstance(arr[0], dict):
            data = arr[0].get("cvssData", {})
            score = data.get("baseScore")
            if isinstance(score, (int, float)):
                sev = data.get("baseSeverity") or arr[0].get("baseSeverity") or ""
                return float(score), str(sev)
    return None


def _parse_cveorg_cvss(payload: dict[str, Any]) -> tuple[float, str] | None:
    """CVE.org (CNA/ADP 公式 JSON 5.0) から CVSS base score/severity を抽出。"""
    containers = payload.get("containers") if isinstance(payload, dict) else None
    if not isinstance(containers, dict):
        return None
    blocks: list[dict[str, Any]] = []
    cna = containers.get("cna")
    if isinstance(cna, dict):
        blocks.append(cna)
    adp = containers.get("adp")
    if isinstance(adp, list):
        blocks.extend(b for b in adp if isinstance(b, dict))
    for key in ("cvssV3_1", "cvssV4_0", "cvssV3_0", "cvssV2_0"):
        for blk in blocks:
            metrics = blk.get("metrics")
            if not isinstance(metrics, list):
                continue
            for m in metrics:
                data = m.get(key) if isinstance(m, dict) else None
                if isinstance(data, dict):
                    score = data.get("baseScore")
                    if isinstance(score, (int, float)):
                        return float(score), str(data.get("baseSeverity") or "")
    return None


def _parse_cveorg_affected(payload: dict[str, Any]) -> tuple[list[str], list[str]]:
    """CVE.org の containers.cna.affected から vendor / product 名を抽出する。"""
    containers = payload.get("containers") if isinstance(payload, dict) else None
    cna = containers.get("cna") if isinstance(containers, dict) else None
    affected = cna.get("affected") if isinstance(cna, dict) else None
    vendors: set[str] = set()
    products: set[str] = set()
    if isinstance(affected, list):
        for item in affected:
            if not isinstance(item, dict):
                continue
            v = str(item.get("vendor") or "").strip()
            p = str(item.get("product") or "").strip()
            if v and v.lower() not in ("n/a", "unknown", "*"):
                vendors.add(v.lower())
            if p and p.lower() not in ("n/a", "unknown", "*"):
                products.add(p.lower())
    return sorted(vendors), sorted(products)


def _fetch_cveorg(cve_id: str) -> dict[str, Any] | None:
    """CVE.org 公式 API から 1 CVE の JSON 5.0 を取得 (NVD 未採点時の公式 CNA フォールバック)。"""
    resp = httpx.get(
        CVEORG_API_URL.format(cve_id=cve_id),
        timeout=_FETCH_TIMEOUT_SECONDS,
        follow_redirects=True,
    )
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    payload = resp.json()
    return payload if isinstance(payload, dict) else None


def _parse_cpe(payload: dict[str, Any]) -> tuple[list[str], list[str]]:
    """NVD response から affected vendor/product を抽出。

    ``cpe:2.3:<part>:<vendor>:<product>:<version>:...`` の vendor/product を集める
    (``*`` / 空は無視、``_`` は空白化)。「自分のスタックは影響を受けるか」(exposure) 用。
    """
    vulns = payload.get("vulnerabilities") if isinstance(payload, dict) else None
    if not isinstance(vulns, list) or not vulns:
        return [], []
    cve = vulns[0].get("cve") if isinstance(vulns[0], dict) else None
    configs = cve.get("configurations") if isinstance(cve, dict) else None
    vendors: set[str] = set()
    products: set[str] = set()
    if isinstance(configs, list):
        for cfg in configs:
            nodes = cfg.get("nodes") if isinstance(cfg, dict) else None
            for node in nodes or []:
                matches = node.get("cpeMatch") if isinstance(node, dict) else None
                for m in matches or []:
                    crit = m.get("criteria") if isinstance(m, dict) else None
                    if not isinstance(crit, str) or not crit.startswith("cpe:2.3:"):
                        continue
                    parts = crit.split(":")
                    if len(parts) > 4:
                        v = parts[3].replace("_", " ").strip()
                        p = parts[4].replace("_", " ").strip()
                        if v and v != "*":
                            vendors.add(v)
                        if p and p != "*":
                            products.add(p)
    return sorted(vendors), sorted(products)


def _fetch_one(cve_id: str) -> dict[str, Any] | None:
    """NVD API から 1 CVE の生レスポンスを取得 (失敗時 None)。CVSS/CPE を呼出側で parse。"""
    resp = httpx.get(
        NVD_API_URL,
        params={"cveId": cve_id},
        timeout=_FETCH_TIMEOUT_SECONDS,
        follow_redirects=True,
    )
    resp.raise_for_status()
    payload = resp.json()
    return payload if isinstance(payload, dict) else None


def refresh_cvss(
    cve_ids: list[str],
    *,
    max_fetch: int = 15,
    deadline_seconds: float = 45.0,
    max_age_seconds: int = _CACHE_TTL_SECONDS,
) -> int:
    """未取得 / TTL 切れの CVE の CVSS を bounded に fetch して cache を更新する。

    ``max_fetch`` 件 または ``deadline_seconds`` 経過で打ち切り (NVD のレート制限尊重)。
    fetch 失敗は skip (fail-safe)。返り値は新規 fetch できた件数。
    hot-path では呼ばない (app 起動時等に呼ぶ)。
    """
    fetched, _errors = refresh_cvss_with_errors(
        cve_ids,
        max_fetch=max_fetch,
        deadline_seconds=deadline_seconds,
        max_age_seconds=max_age_seconds,
    )
    return fetched


def refresh_cvss_with_errors(
    cve_ids: list[str],
    *,
    max_fetch: int = 15,
    deadline_seconds: float = 45.0,
    max_age_seconds: int = _CACHE_TTL_SECONDS,
) -> tuple[int, int]:
    """``refresh_cvss`` と同じ処理を行い、(取得成功件数, 取得失敗件数) を返す (M2)。"""
    cache = _load_cache()
    now = time.time()
    # 取得対象: 形式が正しく、未取得 or TTL 切れ。重複除去 + 入力順保持。
    targets: list[str] = []
    seen: set[str] = set()
    for raw in cve_ids:
        c = str(raw).strip().upper()
        if c in seen or not _CVE_RE.match(c):
            continue
        seen.add(c)
        entry = cache.get(c)
        if entry is not None:
            fetched = entry.get("fetched_at", 0)
            has_score = isinstance(entry.get("base_score"), (int, float))
            ttl = max_age_seconds if has_score else min(max_age_seconds, _UNSCORED_TTL_SECONDS)
            fresh = isinstance(fetched, (int, float)) and (now - fetched) < ttl
            # CPE (vendors) を後付けした移行期: fresh でも vendors 未取得なら再 fetch して補完。
            if fresh and "vendors" in entry:
                continue
        targets.append(c)

    fetched_count = 0
    error_count = 0
    started = time.monotonic()
    for i, cve in enumerate(targets):
        if fetched_count >= max_fetch:
            break
        if time.monotonic() - started > deadline_seconds:
            _log.info("nvd_refresh_deadline", fetched=fetched_count, remaining=len(targets) - i)
            break
        if i > 0:
            time.sleep(_MIN_FETCH_INTERVAL_SECONDS)
        try:
            payload = _fetch_one(cve)
        except Exception as e:  # noqa: BLE001
            _log.warning("nvd_fetch_failed", cve=cve, error=str(e))
            error_count += 1
            continue
        if payload is not None:
            cvss = _parse_cvss(payload)
            vendors, products = _parse_cpe(payload)
            source = "nvd"
            # NVD は新規 CVE の採点が数週遅れるため、未採点時は
            # CVE.org (CNA/ADP 公式) へフォールバック。
            if cvss is None:
                try:
                    cveorg_payload = _fetch_cveorg(cve)
                except Exception as e:  # noqa: BLE001
                    _log.warning("cveorg_fetch_failed", cve=cve, error=str(e))
                    cveorg_payload = None
                if cveorg_payload is not None:
                    cvss = _parse_cveorg_cvss(cveorg_payload)
                    if cvss is not None:
                        source = "cveorg"
                    if not vendors and not products:
                        vendors, products = _parse_cveorg_affected(cveorg_payload)
            new_entry: dict[str, Any] = {
                "fetched_at": now,
                "vendors": vendors,
                "products": products,
            }
            if cvss is not None:
                new_entry["base_score"] = cvss[0]
                new_entry["severity"] = cvss[1]
                new_entry["source"] = source
            cache[cve] = new_entry
            fetched_count += 1
    if fetched_count > 0:
        _save_cache(cache)
        _log.info("nvd_cvss_refreshed", fetched=fetched_count, errors=error_count)
    return fetched_count, error_count
