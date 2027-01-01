"""Step A3 + 2027-01-01 根治 v3: Tier0 公開面 fail-closed クエリ・マスク・パージ世代 SSoT。

- **主防御 (SQL 層)**: ``LIMIT/OFFSET`` 前で ``public_suppressed=0``・Grok/ransomware.live 除外・
  ``claimed_only`` 除外・被害確認条件 (F3 単一 SSoT)・切替時刻 ``PUBLIC_VICTIM_GATE_SINCE``
  (F6 厳格検証・``datetime()`` 統一比較) を強制する。
- **補助防御 (自由文マスク)**: F1 (英数字境界)・F4 (自記事＋同一事象の全構成記事、遮断分含む)・
  F7 (confirmed 保護語付き 1 パス最長一致)・M1 (項目単位バッチ集約、N+1 禁止)・M2 (公開可構成記事の
  confirmed 控除)・M3 (国名/無名一般語の完全一致除外) を 1 箇所で提供する。
- **fail-closed 徹底 (F5)**: ``_connect`` を持たない repo や不正 payload を無条件許可しない。
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import Request, Response

from src.cti.source_basis import classify_source_tier, load_reliability_patterns
from src.export.public_safety_filter import (
    VICTIM_INCIDENT_CATEGORIES,
    VictimConfirmation,
    is_non_org_victim_name,
    is_public_confirmed_victim,
    normalize_org_name,
    scrub_unconfirmed_names,
)
from src.logging_config import get_logger
from src.storage.config_store import get_config, save_config
from src.tools import env
from src.ui.read_only_policy import request_auth_state

_log = get_logger(__name__)

PUBLIC_SAFE_HEADER = "X-Public-Safe-Applied"
PUBLIC_PURGE_EPOCH_KEY = "public_purge_epoch"

_EPOCH_CACHE_TTL_SECONDS = 5.0
_epoch_cache: dict[str, tuple[float, int]] = {}
_FAIL_CLOSED_GATE_SINCE = "9999-12-31T23:59:59+00:00"

#: ``possible AND access_confirmed=1 AND role='subject'`` を実名許容できる信頼ティア (default-deny)
_TRUSTED_PUBLIC_TIERS: frozenset[str] = frozenset({"official", "research", "news"})


@dataclass(frozen=True)
class MaskSpec:
    """1 記事 / 1 事象に対するマスク語と確定保護語 (F7)。"""

    forbidden: tuple[str, ...] = ()
    protected: tuple[str, ...] = ()

    @property
    def active(self) -> bool:
        return bool(self.forbidden)


def _require_connectable_repo(repo: Any) -> None:
    """F5: ``_connect`` を持たない repo を fail-open させず明示エラーにする。"""
    if repo is None or not hasattr(repo, "_connect"):
        raise TypeError("public_safe verification requires a repository with _connect()")


def normalize_gate_since(raw: str) -> str:
    """F6: ``PUBLIC_VICTIM_GATE_SINCE`` を厳格検証し正規化 UTC ISO8601 を返す。

    空文字は移行前モード (``""``)。不正値は黙って無効化せず fail-closed (未来時刻) に倒す。
    """
    val = str(raw or "").strip()
    if not val:
        return ""
    try:
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
    except ValueError:
        _log.error("public_victim_gate_since_invalid", raw=val)
        return _FAIL_CLOSED_GATE_SINCE
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat()


def public_victim_gate_since() -> str:
    """切替時刻 (正規化 ISO8601 UTC、``articles.created_at`` 比較用)。空文字なら移行前モード。"""
    return normalize_gate_since(env.flag("PUBLIC_VICTIM_GATE_SINCE", ""))


def is_trusted_public_source(feed_title: str, url: str = "") -> bool:
    """ソース信頼度 SSoT に基づき、``possible + access_confirmed`` を実名許容してよいか判定。"""
    ft = str(feed_title or "").strip()
    if ft.startswith("@") or ft.lower() in ("grok", "ransomware.live"):
        return False
    tier = classify_source_tier(ft, str(url or ""))
    return tier in _TRUSTED_PUBLIC_TIERS


def _untrusted_sql_guard(alias: str) -> tuple[str, tuple[Any, ...]]:
    """``source_reliability.yaml`` SSoT 由来の低信頼ソース除外 SQL 句 (ハードコード禁止)。"""
    pat = load_reliability_patterns()
    bad_titles = tuple(
        sorted(set(pat.social_titles) | set(pat.adversary_official_titles) | {"ransomware.live"})
    )
    bad_hosts = tuple(sorted(set(pat.social_hosts) | set(pat.adversary_official_hosts)))
    parts: list[str] = [f"SUBSTR(TRIM(COALESCE({alias}.feed_title, '')), 1, 1) <> '@'"]
    params: list[Any] = []
    if bad_titles:
        ph = ",".join("?" for _ in bad_titles)
        parts.append(f"LOWER(COALESCE({alias}.feed_title, '')) NOT IN ({ph})")
        params.extend(bad_titles)
    for host in bad_hosts:
        parts.append(f"INSTR(LOWER(COALESCE({alias}.url, '')), ?) = 0")
        params.append(host)
    return "(" + " AND ".join(parts) + ")", tuple(params)


def _public_confirmed_victim_sql(
    victim_alias: str,
    article_alias: str,
) -> tuple[str, tuple[Any, ...]]:
    """F3 単一 SSoT: ``article_victims`` 行が公開許容される SQL 条件とパラメータ。"""
    trust_sql, trust_params = _untrusted_sql_guard(article_alias)
    sql = (
        f"(LOWER(COALESCE({victim_alias}.confirmation, '')) = 'confirmed' "
        f"OR (LOWER(COALESCE({victim_alias}.confirmation, '')) = 'possible' "
        f"AND COALESCE({victim_alias}.access_confirmed, 0) = 1 "
        f"AND LOWER(COALESCE({victim_alias}.role, '')) = 'subject' "
        f"AND {trust_sql}))"
    )
    return sql, trust_params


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
    """単一記事を Tier0 公開可とする SQL ``WHERE`` 条件とパラメータを返す (F3/F6 準拠)。"""
    eff_gate = (
        public_victim_gate_since() if gate_since is None else normalize_gate_since(gate_since)
    )
    vc1_sql, vc1_params = _public_confirmed_victim_sql("_ps_vc", alias)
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
            f"WHERE _ps_vc.article_id = {alias}.article_id AND {vc1_sql}))"
        ),
    ]
    params: list[Any] = list(vc1_params)
    if eff_gate:
        cats = tuple(sorted(VICTIM_INCIDENT_CATEGORIES))
        cat_ph = ",".join("?" for _ in cats)
        vc2_sql, vc2_params = _public_confirmed_victim_sql("_ps_vc2", alias)
        clauses.append(
            f"(datetime({alias}.created_at) < datetime(?) "
            f"OR LOWER(COALESCE({alias}.category, '')) NOT IN ({cat_ph}) "
            f"OR EXISTS (SELECT 1 FROM article_severity_axes _ps_nv "
            f"WHERE _ps_nv.article_id = {alias}.article_id "
            f"AND LOWER(COALESCE(_ps_nv.scope, '')) = 'no_victim') "
            f"OR (COALESCE({alias}.victim_record_checked_at, '') <> '' "
            f"AND (NOT EXISTS (SELECT 1 FROM article_victims _ps_v2 "
            f"WHERE _ps_v2.article_id = {alias}.article_id) "
            f"OR EXISTS (SELECT 1 FROM article_victims _ps_vc2 "
            f"WHERE _ps_vc2.article_id = {alias}.article_id AND {vc2_sql}))))"
        )
        params.append(eff_gate)
        params.extend(cats)
        params.extend(vc2_params)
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
    """単一記事が公開安全条件を満たすか DB で検証する (F5 fail-closed)。"""
    _require_connectable_repo(repo)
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
    """単一事象が公開安全条件を満たすか DB で検証する (F5 fail-closed)。"""
    _require_connectable_repo(repo)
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
    """候補 ``article_ids`` のうち公開安全条件を満たす ID 集合をバッチ返却する (F5)。"""
    unique = list(dict.fromkeys(aid for aid in article_ids if aid))
    if not unique:
        return frozenset()
    _require_connectable_repo(repo)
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


def _fetch_victim_rows_batch(
    repo: Any, article_ids: Sequence[str]
) -> dict[str, list[dict[str, Any]]]:
    """複数記事の被害行＋出典/軸メタを一括取得する (N+1 禁止)。"""
    unique = list(dict.fromkeys(aid for aid in article_ids if aid))
    if not unique:
        return {}
    _require_connectable_repo(repo)
    by_aid: dict[str, list[dict[str, Any]]] = {}
    with repo._connect() as conn:  # noqa: SLF001
        for i in range(0, len(unique), 400):
            chunk = unique[i : i + 400]
            ph = ",".join("?" for _ in chunk)
            rows = conn.execute(
                "SELECT av.article_id, av.name, av.role, av.confirmation, "  # noqa: S608
                "       COALESCE(av.access_confirmed, 0) AS access_confirmed, "
                "       COALESCE(a.feed_title, '') AS feed_title, "
                "       COALESCE(a.url, '') AS url, "
                "       COALESCE(a.public_suppressed, 0) AS public_suppressed, "
                "       COALESCE(ax.confirmation, '') AS ax_confirmation "
                "FROM article_victims av "
                "LEFT JOIN articles a ON a.article_id = av.article_id "
                "LEFT JOIN article_severity_axes ax ON ax.article_id = av.article_id "
                f"WHERE av.article_id IN ({ph})",
                tuple(chunk),
            ).fetchall()
            for r in rows:
                d = dict(r)
                by_aid.setdefault(str(d["article_id"]), []).append(d)
    return by_aid


def _expand_event_siblings_batch(
    repo: Any,
    article_ids: Sequence[str],
) -> dict[str, set[str]]:
    """F4: 各記事に「自記事＋同一事象の全構成記事 (遮断分含む)」集合を一括解決する。"""
    unique = list(dict.fromkeys(aid for aid in article_ids if aid))
    expanded: dict[str, set[str]] = {aid: {aid} for aid in unique}
    if not unique:
        return expanded
    _require_connectable_repo(repo)
    item_ids: set[str] = set()
    aid_to_items: dict[str, set[str]] = {}
    with repo._connect() as conn:  # noqa: SLF001
        for i in range(0, len(unique), 400):
            chunk = unique[i : i + 400]
            ph = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT item_id, article_id FROM event_item_members WHERE article_id IN ({ph})",  # noqa: S608
                tuple(chunk),
            ).fetchall()
            for r in rows:
                iid = str(r["item_id"])
                aid = str(r["article_id"])
                item_ids.add(iid)
                aid_to_items.setdefault(aid, set()).add(iid)
        if not item_ids:
            return expanded
        item_to_members: dict[str, set[str]] = {}
        item_list = list(item_ids)
        for i in range(0, len(item_list), 400):
            chunk = item_list[i : i + 400]
            ph = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT item_id, article_id FROM event_item_members WHERE item_id IN ({ph})",  # noqa: S608
                tuple(chunk),
            ).fetchall()
            for r in rows:
                item_to_members.setdefault(str(r["item_id"]), set()).add(str(r["article_id"]))
    for aid, iids in aid_to_items.items():
        for iid in iids:
            expanded[aid].update(item_to_members.get(iid, ()))
    return expanded


def _build_mask_spec_from_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    public_ok_ids: frozenset[str] | None = None,
) -> MaskSpec:
    """被害行群から単一 SSoT で ``MaskSpec`` を組み立てる (M2/M3/M4/F3/F7)。"""
    protected_raw: set[str] = set()
    protected_norm: set[str] = set()
    candidate_unconfirmed: list[str] = []

    for r in rows:
        name = str(r.get("name") or "").strip()
        if len(name) < 2 or is_non_org_victim_name(name):
            continue
        aid = str(r.get("article_id") or "")
        feed_title = str(r.get("feed_title") or "")
        url = str(r.get("url") or "")
        ax_conf = str(r.get("ax_confirmation") or "").strip().lower()
        suppressed = int(r.get("public_suppressed") or 0) != 0
        article_public = (
            (not suppressed)
            and feed_title.strip().lower() not in ("grok", "ransomware.live")
            and ax_conf != "claimed_only"
            and (public_ok_ids is None or aid in public_ok_ids)
        )
        trusted = article_public and is_trusted_public_source(feed_title, url)
        vc = VictimConfirmation(
            org_name=name,
            confirmation=str(r.get("confirmation") or ""),
            access_confirmed=bool(r.get("access_confirmed")),
            role=str(r.get("role") or "subject"),
            trusted_source=trusted,
        )
        # M2: confirmed 控除は「公開可構成記事の行」に限る
        if article_public and is_public_confirmed_victim(vc):
            protected_raw.add(name)
            protected_norm.add(normalize_org_name(name))
        else:
            candidate_unconfirmed.append(name)

    forbidden_set = {
        name for name in candidate_unconfirmed if normalize_org_name(name) not in protected_norm
    }
    return MaskSpec(
        forbidden=tuple(sorted(forbidden_set, key=len, reverse=True)),
        protected=tuple(sorted(protected_raw, key=len, reverse=True)),
    )


def public_mask_specs_for_articles(
    repo: Any,
    article_ids: Sequence[str],
    *,
    gate_since: str | None = None,
) -> dict[str, MaskSpec]:
    """記事一覧用: 各記事＋同一事象の全構成記事 (遮断分含む) の MaskSpec を一括算出 (M1/F4)。"""
    unique = list(dict.fromkeys(aid for aid in article_ids if aid))
    if not unique:
        return {}
    _require_connectable_repo(repo)
    siblings = _expand_event_siblings_batch(repo, unique)
    all_needed = list({sid for s in siblings.values() for sid in s})
    rows_by_aid = _fetch_victim_rows_batch(repo, all_needed)
    ok_ids = allowed_public_article_ids(repo, all_needed, gate_since=gate_since)
    specs: dict[str, MaskSpec] = {}
    for aid in unique:
        scoped_rows = [r for sid in siblings[aid] for r in rows_by_aid.get(sid, ())]
        specs[aid] = _build_mask_spec_from_rows(scoped_rows, public_ok_ids=ok_ids)
    return specs


def public_mask_specs_for_events(
    repo: Any,
    event_members: Mapping[str, Sequence[str]],
    *,
    gate_since: str | None = None,
) -> dict[str, MaskSpec]:
    """事象一覧用: 各事象に全構成記事 (遮断分含む) の MaskSpec を一括算出 (M1/M2/F4, N+1 ゼロ)。"""
    if not event_members:
        return {}
    _require_connectable_repo(repo)
    all_aids = list({aid for mids in event_members.values() for aid in mids if aid})
    if not all_aids:
        return {eid: MaskSpec() for eid in event_members}
    rows_by_aid = _fetch_victim_rows_batch(repo, all_aids)
    ok_ids = allowed_public_article_ids(repo, all_aids, gate_since=gate_since)
    specs: dict[str, MaskSpec] = {}
    for eid, mids in event_members.items():
        scoped_rows = [r for aid in mids for r in rows_by_aid.get(aid, ())]
        specs[eid] = _build_mask_spec_from_rows(scoped_rows, public_ok_ids=ok_ids)
    return specs


def public_mask_spec_for_articles(
    repo: Any,
    article_ids: Sequence[str],
    *,
    gate_since: str | None = None,
) -> MaskSpec:
    """単一グループ (1 事象の詳細や 1 記事詳細) の MaskSpec を返す。"""
    unique = list(dict.fromkeys(aid for aid in article_ids if aid))
    if not unique:
        return MaskSpec()
    _require_connectable_repo(repo)
    rows_by_aid = _fetch_victim_rows_batch(repo, unique)
    ok_ids = allowed_public_article_ids(repo, unique, gate_since=gate_since)
    scoped_rows = [r for aid in unique for r in rows_by_aid.get(aid, ())]
    return _build_mask_spec_from_rows(scoped_rows, public_ok_ids=ok_ids)


def unconfirmed_names_for_articles(repo: Any, article_ids: Sequence[str]) -> tuple[str, ...]:
    """後方互換ヘルパ: 対象記事集合の未確認被害組織名を単一 SSoT で返す (F5 fail-closed)。"""
    return public_mask_spec_for_articles(repo, article_ids).forbidden


_SCRUB_SKIP_KEYS: frozenset[str] = frozenset(
    {"id", "article_id", "item_id", "url", "feed_url", "published_at", "first_reported_at", "ts"}
)


def scrub_public_payload(
    obj: Any,
    forbidden_names: Sequence[str],
    *,
    protected_names: Sequence[str] = (),
) -> Any:
    """公開レスポンス内のテキスト・タグ・見出し等から未確認組織名を再帰的にマスクする (F1/F7)。"""
    if not forbidden_names:
        return obj
    if isinstance(obj, str):
        cleaned, _ = scrub_unconfirmed_names(obj, forbidden_names, protected_names=protected_names)
        return cleaned
    if isinstance(obj, list):
        return [
            scrub_public_payload(item, forbidden_names, protected_names=protected_names)
            for item in obj
        ]
    if isinstance(obj, dict):
        return {
            k: (
                v
                if k in _SCRUB_SKIP_KEYS
                else scrub_public_payload(v, forbidden_names, protected_names=protected_names)
            )
            for k, v in obj.items()
        }
    return obj


def filter_articles_payload_public_safe(
    repo: Any,
    payload: dict[str, Any],
    *,
    gate_since: str | None = None,
) -> dict[str, Any]:
    """``{"articles": [...]}`` 応答へ公開安全フィルタ＋記事単位マスク (F4/M1/F5) を適用する。"""
    _require_connectable_repo(repo)
    arts = payload.get("articles")
    if not isinstance(arts, list):
        raise TypeError("payload['articles'] must be a list for public_safe filtering")
    aids = [str(a.get("article_id") or "") for a in arts if isinstance(a, dict)]
    ok_ids = allowed_public_article_ids(repo, aids, gate_since=gate_since)
    kept = [a for a in arts if isinstance(a, dict) and str(a.get("article_id") or "") in ok_ids]
    specs = public_mask_specs_for_articles(
        repo, [str(a.get("article_id") or "") for a in kept], gate_since=gate_since
    )
    scrubbed = [
        scrub_public_payload(
            a,
            specs[str(a.get("article_id") or "")].forbidden,
            protected_names=specs[str(a.get("article_id") or "")].protected,
        )
        if specs.get(str(a.get("article_id") or ""), MaskSpec()).active
        else a
        for a in kept
    ]
    return {**payload, "articles": scrubbed}
