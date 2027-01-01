"""Step A3 (1A / C1・C2・C3): Tier0 公開面 fail-closed クエリ・マスク・パージ世代 SSoT。

- SQL 層 (``LIMIT/OFFSET`` 前) ですべての除外条件 (``public_suppressed=0``・Grok 単独除外・
  ``ransomware.live`` 除外・``claimed_only`` 除外・切替時刻 ``PUBLIC_VICTIM_GATE_SINCE`` 以後の
  ``articles.created_at`` 基準被害確認ゲート) を強制し、ページング欠落を根絶する。
- 切替時刻以後の公開条件 (Opus C2):
  ``COALESCE(s.scope, '') = 'no_victim'`` OR
  (``victim_record_checked_at != ''`` AND (``article_victims`` 0 行 OR ``confirmed`` >= 1 行))
  により、正当な非被害・0 被害解析記事の誤遮断を防ぎつつ未検査新着の実名露出を 0 件にする。
- フィルタを実行したハンドラ自身が ``X-Public-Safe-Applied: 1`` ヘッダを付与し、
  ``export_mirror.py`` はヘッダ欠落時に fail-closed 中断する (Opus C1)。
- ``public_purge_epoch`` を DB (``config_store``) に保持し、SWR キャッシュキーへ含めることで
  ``readonly`` へ write ルートを増やさずに `:8001`/`:8002` のキャッシュを即時無効化する (Opus C3)。
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from fastapi import Request, Response

from src.export.public_safety_filter import (
    VICTIM_INCIDENT_CATEGORIES,
    scrub_unconfirmed_names,
)
from src.storage.config_store import get_config, save_config
from src.tools import env
from src.ui.read_only_policy import request_auth_state

PUBLIC_SAFE_HEADER = "X-Public-Safe-Applied"
PUBLIC_PURGE_EPOCH_KEY = "public_purge_epoch"

_EPOCH_CACHE_TTL_SECONDS = 5.0
_epoch_cache: dict[str, tuple[float, int]] = {}


def public_victim_gate_since() -> str:
    """切替時刻 (ISO8601 UTC、``articles.created_at`` 比較用)。空文字なら移行前モード。"""
    return env.flag("PUBLIC_VICTIM_GATE_SINCE", "").strip()


def require_public_suppressed(row: Mapping[str, Any]) -> int:
    """行から ``public_suppressed`` 列を厳格取得する。列欠損時は既定 0 にせず KeyError (C1)。"""
    if "public_suppressed" not in row:
        raise KeyError("public_suppressed column is missing from query result")
    val = row["public_suppressed"]
    return int(val or 0)


def public_purge_epoch(db_path: Path | None = None) -> int:
    """緊急パージ世代番号を返す (5 秒キャッシュ付き)。"""
    key = str(db_path) if db_path is not None else "default"
    now = time.monotonic()
    hit = _epoch_cache.get(key)
    if hit is not None and (now - hit[0]) < _EPOCH_CACHE_TTL_SECONDS:
        return hit[1]
    raw = get_config(PUBLIC_PURGE_EPOCH_KEY, db_path=db_path)
    epoch = int(raw.get("epoch", 0)) if isinstance(raw, dict) else 0
    _epoch_cache[key] = (now, epoch)
    return epoch


def bump_public_purge_epoch(db_path: Path | None = None) -> int:
    """緊急パージ世代番号を +1 し、インメモリキャッシュを即時破棄する。"""
    _epoch_cache.clear()
    raw = get_config(PUBLIC_PURGE_EPOCH_KEY, db_path=db_path)
    nxt = (int(raw.get("epoch", 0)) if isinstance(raw, dict) else 0) + 1
    save_config(
        PUBLIC_PURGE_EPOCH_KEY, {"epoch": nxt}, note="emergency public purge", db_path=db_path
    )
    key = str(db_path) if db_path is not None else "default"
    _epoch_cache[key] = (time.monotonic(), nxt)
    return nxt


def clear_purge_epoch_cache() -> None:
    """テスト用: 世代番号キャッシュをクリアする。"""
    _epoch_cache.clear()


def is_public_safe_request(request: Request | None, *, explicit_param: bool = False) -> bool:
    """公開安全フィルタを適用すべきリクエストか判定する。

    - クエリ ``public_safe=1`` (``export_mirror.py`` 等) が指定されたとき True。
    - ``READ_ONLY=1`` かつ未認証 (Tier0 匿名) のときはクエリ有無に関わらずサーバ側で強制 True (C1)。
    """
    if explicit_param:
        return True
    if request is None:
        return False
    qp = str(request.query_params.get("public_safe", "")).strip().lower()
    if qp in ("1", "true", "yes"):
        return True
    is_ro = env.flag("READ_ONLY", "0").strip().lower() in ("1", "true", "yes", "on")
    if is_ro:
        authed, _ = request_auth_state(request)
        if not authed:
            return True
    return False


def mark_public_safe_applied(response: Response | None) -> None:
    """実際に公開安全フィルタを適用したハンドラ内でのみ検証用ヘッダを付与する (C1)。"""
    if response is not None:
        response.headers[PUBLIC_SAFE_HEADER] = "1"


def public_article_filter_sql(
    alias: str = "a",
    *,
    gate_since: str | None = None,
) -> tuple[str, tuple[Any, ...]]:
    """単一記事を Tier0 公開可とする SQL ``WHERE`` 条件とパラメータを返す。"""
    eff_gate = public_victim_gate_since() if gate_since is None else gate_since.strip()
    clauses: list[str] = [
        f"COALESCE({alias}.public_suppressed, 0) = 0",
        f"LOWER(COALESCE({alias}.feed_title, '')) NOT IN ('grok', 'ransomware.live')",
        (
            f"NOT EXISTS (SELECT 1 FROM article_severity_axes _ps_ax "
            f"WHERE _ps_ax.article_id = {alias}.article_id "
            f"AND LOWER(COALESCE(_ps_ax.confirmation, '')) = 'claimed_only')"
        ),
        (
            f"(NOT EXISTS (SELECT 1 FROM article_victims _ps_v "
            f"WHERE _ps_v.article_id = {alias}.article_id) "
            f"OR EXISTS (SELECT 1 FROM article_victims _ps_vc "
            f"WHERE _ps_vc.article_id = {alias}.article_id "
            f"AND LOWER(COALESCE(_ps_vc.confirmation, '')) = 'confirmed'))"
        ),
    ]
    params: list[Any] = []
    if eff_gate:
        cats = tuple(sorted(VICTIM_INCIDENT_CATEGORIES))
        cat_ph = ",".join("?" for _ in cats)
        clauses.append(
            f"({alias}.created_at < ? "
            f"OR LOWER(COALESCE({alias}.category, '')) NOT IN ({cat_ph}) "
            f"OR EXISTS (SELECT 1 FROM article_severity_axes _ps_nv "
            f"WHERE _ps_nv.article_id = {alias}.article_id "
            f"AND LOWER(COALESCE(_ps_nv.scope, '')) = 'no_victim') "
            f"OR (COALESCE({alias}.victim_record_checked_at, '') <> '' "
            f"AND (NOT EXISTS (SELECT 1 FROM article_victims _ps_v2 "
            f"WHERE _ps_v2.article_id = {alias}.article_id) "
            f"OR EXISTS (SELECT 1 FROM article_victims _ps_vc2 "
            f"WHERE _ps_vc2.article_id = {alias}.article_id "
            f"AND LOWER(COALESCE(_ps_vc2.confirmation, '')) = 'confirmed'))))"
        )
        params.append(eff_gate)
        params.extend(cats)
    return "(" + " AND ".join(clauses) + ")", tuple(params)


def public_event_filter_sql(
    alias: str = "event_items",
    *,
    gate_since: str | None = None,
) -> tuple[str, tuple[Any, ...]]:
    """事象 (``event_items``) を Tier0 公開可とする SQL ``WHERE`` 条件とパラメータを返す。"""
    art_sql, art_params = public_article_filter_sql("_pa_ok", gate_since=gate_since)
    sql = (
        f"(COALESCE({alias}.public_suppressed, 0) = 0 "
        f"AND NOT EXISTS ("
        f"  SELECT 1 FROM event_item_members _pm_sup "
        f"  JOIN articles _pa_sup ON _pa_sup.article_id = _pm_sup.article_id "
        f"  WHERE _pm_sup.item_id = {alias}.id AND COALESCE(_pa_sup.public_suppressed, 0) <> 0"
        f") "
        f"AND EXISTS ("
        f"  SELECT 1 FROM event_item_members _pm_ok "
        f"  JOIN articles _pa_ok ON _pa_ok.article_id = _pm_ok.article_id "
        f"  WHERE _pm_ok.item_id = {alias}.id AND {art_sql}"
        f"))"
    )
    return sql, art_params


def is_article_public_safe(
    repo: Any,
    article_id: str,
    *,
    gate_since: str | None = None,
) -> bool:
    """単一記事が公開安全条件を満たすか DB で検証する。"""
    cond_sql, params = public_article_filter_sql("a", gate_since=gate_since)
    with repo._connect() as conn:  # noqa: SLF001
        row = conn.execute(
            f"SELECT a.public_suppressed FROM articles a "  # noqa: S608
            f"WHERE a.article_id = ? AND {cond_sql} LIMIT 1",
            (article_id, *params),
        ).fetchone()
    if row is None:
        return False
    return require_public_suppressed(dict(row)) == 0


def is_event_public_safe(
    repo: Any,
    item_id: str,
    *,
    gate_since: str | None = None,
) -> bool:
    """単一事象が公開安全条件を満たすか DB で検証する。"""
    if not hasattr(repo, "_connect"):
        return True
    cond_sql, params = public_event_filter_sql("event_items", gate_since=gate_since)
    with repo._connect() as conn:  # noqa: SLF001
        row = conn.execute(
            f"SELECT event_items.public_suppressed FROM event_items "  # noqa: S608
            f"WHERE event_items.id = ? AND {cond_sql} LIMIT 1",
            (item_id, *params),
        ).fetchone()
    if row is None:
        return False
    return require_public_suppressed(dict(row)) == 0


def allowed_public_article_ids(
    repo: Any,
    article_ids: Sequence[str],
    *,
    gate_since: str | None = None,
) -> frozenset[str]:
    """候補 ``article_ids`` のうち公開安全条件を満たす ID 集合をバッチ返却する。"""
    unique = list(dict.fromkeys(aid for aid in article_ids if aid))
    if not unique:
        return frozenset()
    if not hasattr(repo, "_connect"):
        return frozenset(unique)
    cond_sql, params = public_article_filter_sql("a", gate_since=gate_since)
    allowed: set[str] = set()
    with repo._connect() as conn:  # noqa: SLF001
        for i in range(0, len(unique), 400):
            chunk = unique[i : i + 400]
            ph = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT a.article_id, a.public_suppressed FROM articles a "  # noqa: S608
                f"WHERE a.article_id IN ({ph}) AND {cond_sql}",
                (*chunk, *params),
            ).fetchall()
            for r in rows:
                if require_public_suppressed(dict(r)) == 0:
                    allowed.add(str(r["article_id"]))
    return frozenset(allowed)


def unconfirmed_names_for_articles(repo: Any, article_ids: Sequence[str]) -> tuple[str, ...]:
    """対象記事に紐づく ``confirmation != 'confirmed'`` の被害組織名を長い順に返す。"""
    unique = list(dict.fromkeys(aid for aid in article_ids if aid))
    if not unique or not hasattr(repo, "_connect"):
        return ()
    names: set[str] = set()
    with repo._connect() as conn:  # noqa: SLF001
        for i in range(0, len(unique), 400):
            chunk = unique[i : i + 400]
            ph = ",".join("?" for _ in chunk)
            rows = conn.execute(
                "SELECT name FROM article_victims "  # noqa: S608
                f"WHERE article_id IN ({ph}) "
                "AND LOWER(COALESCE(confirmation, '')) <> 'confirmed'",
                tuple(chunk),
            ).fetchall()
            for r in rows:
                cleaned = str(r["name"] or "").strip()
                if len(cleaned) >= 2:
                    names.add(cleaned)
    return tuple(sorted(names, key=len, reverse=True))


_SCRUB_SKIP_KEYS: frozenset[str] = frozenset(
    {"id", "article_id", "item_id", "url", "feed_url", "published_at", "first_reported_at", "ts"}
)


def scrub_public_payload(obj: Any, forbidden_names: Sequence[str]) -> Any:
    """公開レスポンス内のテキスト・タグ・見出し等から未確認組織名を再帰的にマスクする。"""
    if not forbidden_names:
        return obj
    if isinstance(obj, str):
        cleaned, _ = scrub_unconfirmed_names(obj, forbidden_names)
        return cleaned
    if isinstance(obj, list):
        return [scrub_public_payload(item, forbidden_names) for item in obj]
    if isinstance(obj, dict):
        return {
            k: (v if k in _SCRUB_SKIP_KEYS else scrub_public_payload(v, forbidden_names))
            for k, v in obj.items()
        }
    return obj


def filter_articles_payload_public_safe(
    repo: Any,
    payload: dict[str, Any],
    *,
    gate_since: str | None = None,
) -> dict[str, Any]:
    """``{"articles": [...]}`` 応答へ公開安全フィルタ＋未確認組織名マスクを適用する。"""
    arts = payload.get("articles")
    if not isinstance(arts, list):
        return payload
    aids = [str(a.get("article_id") or "") for a in arts if isinstance(a, dict)]
    ok_ids = allowed_public_article_ids(repo, aids, gate_since=gate_since)
    kept = [a for a in arts if isinstance(a, dict) and str(a.get("article_id") or "") in ok_ids]
    forbidden = unconfirmed_names_for_articles(repo, list(ok_ids))
    if forbidden:
        kept = scrub_public_payload(kept, forbidden)
    return {**payload, "articles": kept}
