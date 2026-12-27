"""本文取得 User-Agent の自己修復ジョブ (2026-07-27)。

docs/body_extraction_and_entity_integrity_redesign.md §2.2。

ハードコードした UA (Chrome/xxx) はいずれ陳腐化し、WAF がボット署名として 403 を返す
(GBHackers 953/953=100% 切り株の真因)。

  1. canary = 直近 full 取得できたドメインの代表 URL (repo.sample_healthy_source_urls)。
  2. 現行 UA で canary を probe (raw GET・rotation 無し) して成功率を測る。
  2'. Chrome の現行安定版が UA より新しければ、canary で悪化しないことを確かめて上げる
      (2026-12-26)。canary は「取れているサイト」なので、古い版だけを弾くサイトは成功率に
      現れず、133 のまま 160 まで取り残されて GBHackers が 520 で 2 か月全滅した。
      版の照会に失敗したときは以降の判定だけで動く。
  3. 健全 (>= 閾値) なら何もしない。
  4. 劣化時は候補 UA (Chrome major +1..+3 の Mac/Win) を canary で実測検証。
  5. 現行を明確に上回る候補があれば .env + os.environ を更新し #system へ通知。
  6. 全候補も失敗 = UA でなくサイト/ネットワーク側 → 手動レビュー通知 (盲目的に上げない)。

READ_ONLY instance では scheduler 自体が起動しないため、このジョブ (=.env write) は
full instance のみで走る。
"""

from __future__ import annotations

import re

import httpx

from src.logging_config import get_logger
from src.storage.run_history import RunHistoryRepository
from src.tools import env
from src.tools.url_guard import UnsafeUrlError, assert_safe_public_url
from src.tools.user_agent import (
    BROWSER_HEADERS,
    ENV_FIREFOX_USER_AGENT,
    ENV_USER_AGENT,
    browser_user_agent,
    firefox_user_agent,
    format_firefox_ua,
)

_log = get_logger(__name__)

_ENV_KEY = ENV_USER_AGENT
_FIREFOX_ENV_KEY = ENV_FIREFOX_USER_AGENT
_CHROME_RE = re.compile(r"Chrome/(\d+)")
_FIREFOX_RE = re.compile(r"Firefox/(\d+)")
# 健全とみなす成功率。これ未満なら UA 劣化を疑い候補を試す。
_HEALTHY_RATIO = 0.6
# 採用条件: 候補がこの成功率以上、かつ現行を上回ること。
_ADOPT_RATIO = 0.8
# Chrome major を +1..+_MAX_BUMP まで試す (月 ~1 版 → 週次で 3 ヶ月分吸収)。
_MAX_BUMP = 3
_PROBE_TIMEOUT = 12.0
# Chrome 安定版の版番号 (Google 公式の VersionHistory API)。
_CHROME_VERSIONS_URL = (
    "https://versionhistory.googleapis.com/v1/chrome/platforms/mac/channels/stable/versions"
)
# Firefox 安定版の版番号 (Mozilla 公式 product-details JSON)。
_FIREFOX_VERSIONS_URL = "https://product-details.mozilla.org/1.0/firefox_versions.json"


def _chrome_ua(major: int, *, windows: bool = False) -> str:
    platform = "Windows NT 10.0; Win64; x64" if windows else "Macintosh; Intel Mac OS X 10_15_7"
    return (
        f"Mozilla/5.0 ({platform}) AppleWebKit/537.36 "
        f"(KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36"
    )


def _candidate_uas(current_ua: str) -> list[str]:
    """現行 UA の Chrome major から +1..+MAX の候補 (Mac/Win) を組む。"""
    m = _CHROME_RE.search(current_ua)
    if not m:
        return []
    base = int(m.group(1))
    out: list[str] = []
    for bump in range(1, _MAX_BUMP + 1):
        out.append(_chrome_ua(base + bump))
        out.append(_chrome_ua(base + bump, windows=True))
    return out


async def _latest_chrome_major(client: httpx.AsyncClient) -> int | None:
    """Chrome 安定版の現行メジャー版。照会できなければ None。"""
    try:
        resp = await client.get(_CHROME_VERSIONS_URL, params={"pageSize": 1})
        resp.raise_for_status()
        return int(str(resp.json()["versions"][0]["version"]).split(".")[0])
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as e:
        _log.warning("ua_latest_chrome_lookup_failed", error=type(e).__name__)
        return None


async def _latest_firefox_major(client: httpx.AsyncClient) -> int | None:
    """Firefox 安定版の現行メジャー版。照会できなければ None。"""
    try:
        resp = await client.get(_FIREFOX_VERSIONS_URL)
        resp.raise_for_status()
        return int(str(resp.json()["LATEST_FIREFOX_VERSION"]).split(".")[0])
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as e:
        _log.warning("ua_latest_firefox_lookup_failed", error=type(e).__name__)
        return None


async def _update_firefox_to_latest(client: httpx.AsyncClient, canaries: list[str]) -> str | None:
    """Firefox 安定版が現行より新しく、canary で悪化しなければ更新して新 UA を返す。"""
    current = firefox_user_agent()
    m = _FIREFOX_RE.search(current)
    latest = await _latest_firefox_major(client)
    if m is None or latest is None or latest <= int(m.group(1)):
        return None
    current_ratio = await _probe_success_ratio(client, current, canaries)
    candidate = format_firefox_ua(latest)
    ratio = await _probe_success_ratio(client, candidate, canaries)
    if ratio == 0 or ratio < current_ratio:
        _log.warning(
            "ua_latest_firefox_rejected",
            latest=latest,
            current_ratio=round(current_ratio, 2),
            latest_ratio=round(ratio, 2),
        )
        return None
    _adopt_firefox_ua(candidate)
    await _notify(
        "本文取得 Firefox 代替 UA を更新",
        f"Firefox {m.group(1)} → {latest}。canary {len(canaries)} 件の成功率 "
        f"{current_ratio:.0%} → {ratio:.0%}。",
    )
    _log.info(
        "ua_firefox_updated",
        old_ratio=current_ratio,
        new_ratio=ratio,
        new_ua=candidate,
    )
    return candidate


async def _update_to_latest(
    client: httpx.AsyncClient, current: str, current_ratio: float, canaries: list[str]
) -> dict[str, object] | None:
    """現行の安定版が新しく、canary で悪化しなければ採用して統計を返す。それ以外は None。"""
    m = _CHROME_RE.search(current)
    latest = await _latest_chrome_major(client)
    if m is None or latest is None or latest <= int(m.group(1)):
        return None
    candidate = _chrome_ua(latest)
    ratio = await _probe_success_ratio(client, candidate, canaries)
    if ratio == 0 or ratio < current_ratio:
        _log.warning(
            "ua_latest_chrome_rejected",
            latest=latest,
            current_ratio=round(current_ratio, 2),
            latest_ratio=round(ratio, 2),
        )
        return None
    _adopt_ua(candidate)
    await _notify(
        "本文取得 UA を現行の Chrome に更新",
        f"Chrome {m.group(1)} → {latest}。canary {len(canaries)} 件の成功率 "
        f"{current_ratio:.0%} → {ratio:.0%}。",
    )
    _log.info("ua_health_updated", old_ratio=current_ratio, new_ratio=ratio, new_ua=candidate)
    return {
        "status": "updated",
        "current_ratio": current_ratio,
        "new_ratio": ratio,
        "new_ua": candidate,
    }


def exclude_hostile_canaries(urls: list[str]) -> list[str]:
    """敵対的 host の canary を、適用中 (policy=on) / 停止中 (PAUSE) なら外す。

    この job は UA を替えて複数回 probe するため、敵対的 host には「ボット UA を含む UA の
    総当たり」になる。適用中・停止中は probe しない。それ以外 (shadow / 0) は従来どおり
    probe するが、hostile の canary は毎回ログ ``ua_health_hostile_canary`` に残す。
    """
    from src.tools import hostile_fetch

    kept: list[str] = []
    for url in urls:
        plan = hostile_fetch.plan_for(url)
        if not plan.hostile:
            kept.append(url)
            continue
        excluded = plan.enforce or plan.paused
        _log.info(
            "ua_health_hostile_canary",
            host=plan.verdict.host,
            mode=plan.mode,
            paused=plan.paused,
            action="excluded" if excluded else "would_exclude",
        )
        if not excluded:
            kept.append(url)
    return kept


async def _probe_success_ratio(client: httpx.AsyncClient, ua: str, urls: list[str]) -> float:
    """指定 UA で canary URL 群を GET し、200 の割合を返す (rotation 無しの純 probe)。"""
    if not urls:
        return 0.0
    ok = 0
    for url in urls:
        try:
            assert_safe_public_url(url)
            resp = await client.get(url, headers={"User-Agent": ua, **BROWSER_HEADERS})
        except (httpx.TimeoutException, httpx.RequestError, UnsafeUrlError):
            continue
        if resp.status_code == 200:
            ok += 1
    return ok / len(urls)


async def run_ua_health_check(
    repo: RunHistoryRepository | None = None,
    *,
    canary_limit: int = 8,
) -> dict[str, object]:
    """UA 健全性を canary で検証し、劣化時は検証済みの新 UA に自己修復する。統計 dict を返す。"""
    repo = repo or RunHistoryRepository()
    current = browser_user_agent()
    canaries = exclude_hostile_canaries(repo.sample_healthy_source_urls(limit=canary_limit))
    if not canaries:
        _log.info("ua_health_no_canaries")
        return {"status": "no_canaries", "canaries": 0}

    async with httpx.AsyncClient(timeout=_PROBE_TIMEOUT, follow_redirects=True) as client:
        firefox_ua = await _update_firefox_to_latest(client, canaries)
        current_ratio = await _probe_success_ratio(client, current, canaries)
        updated = await _update_to_latest(client, current, current_ratio, canaries)
        if updated is not None:
            if firefox_ua is not None:
                updated["firefox_ua"] = firefox_ua
            return updated
        if current_ratio >= _HEALTHY_RATIO:
            _log.info("ua_health_ok", ratio=round(current_ratio, 2), canaries=len(canaries))
            out: dict[str, object] = {
                "status": "healthy",
                "current_ratio": current_ratio,
                "canaries": len(canaries),
            }
            if firefox_ua is not None:
                out["firefox_ua"] = firefox_ua
            return out

        # 劣化 → 候補を昇順 (最小 bump 優先) に検証
        best_ua: str | None = None
        best_ratio = current_ratio
        for cand in _candidate_uas(current):
            ratio = await _probe_success_ratio(client, cand, canaries)
            if ratio >= _ADOPT_RATIO and ratio > best_ratio:
                best_ua, best_ratio = cand, ratio
                break  # 最小 bump で閾値を満たしたら採用 (これ以上上げない)

    if best_ua is None:
        # 候補も全滅 = UA でなくサイト/ネットワーク側の問題 → 盲目的に上げず通知のみ
        await _notify(
            "UA 健全性 低下 (手動レビュー推奨)",
            f"現行 UA の canary 成功率 {current_ratio:.0%} だが代替 UA も改善せず。"
            "サイト/ネットワーク側の問題の可能性があります。",
        )
        _log.warning("ua_health_degraded_no_fix", current_ratio=round(current_ratio, 2))
        return {"status": "degraded_no_fix", "current_ratio": current_ratio}

    _adopt_ua(best_ua)
    await _notify(
        "本文取得 UA を自己修復",
        f"canary {len(canaries)} 件で検証し UA を更新しました。"
        f"成功率 {current_ratio:.0%} → {best_ratio:.0%}。新 UA: {best_ua.split(') ', 1)[-1]}",
    )
    _log.info(
        "ua_health_self_healed",
        old_ratio=round(current_ratio, 2),
        new_ratio=round(best_ratio, 2),
        new_ua=best_ua,
    )
    return {
        "status": "self_healed",
        "current_ratio": current_ratio,
        "new_ratio": best_ratio,
        "new_ua": best_ua,
    }


def _persist_env_ua(env_key: str, new_ua: str) -> None:
    """UA を .env に永続化 + os.environ に即時反映 (構築時解決が次回から拾う)。"""
    from pathlib import Path

    from src.ui.services.env_editor import update_env

    env.set_runtime(env_key, new_ua)  # in-process 即時反映 (再起動不要)
    try:
        # .env は CWD 直下 (AppConfig の env_file=".env" と同じ、コンテナは CWD=/app)。
        update_env(Path(".env"), {env_key: new_ua})
    except Exception as e:  # noqa: BLE001 — 永続化失敗でも in-process は効く
        _log.warning("ua_env_persist_failed", env_key=env_key, error=str(e))


def _adopt_ua(new_ua: str) -> None:
    """新 Chrome UA を .env と os.environ へ反映する。"""
    _persist_env_ua(_ENV_KEY, new_ua)


def _adopt_firefox_ua(new_ua: str) -> None:
    """新 Firefox 代替 UA を .env と os.environ へ反映する。"""
    _persist_env_ua(_FIREFOX_ENV_KEY, new_ua)


async def _notify(title: str, body: str) -> None:
    """ops チャンネルへ通知 (READ_ONLY/suppress は helper が処理、失敗は握り潰す)。"""
    from src.ui.services.ops_notify import post_ops_message

    await post_ops_message(title=title, body=body)
