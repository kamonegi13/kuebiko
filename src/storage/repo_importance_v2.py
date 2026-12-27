"""重要度の再設計の記録 (2026-10-03、``src/cti/importance_v2.py``)。

材料 (記事の種類・深刻度の軸・CVE・関与国・SIR の該当) を保存済みの値から集め、導出結果を
``article_importance_v2`` に 1 記事 1 行で残す。いまの ``articles.importance`` は触らない。
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from src.cti.importance_v2 import (
    ImportanceInputs,
    ImportanceV2,
    build_inputs,
    legacy_level_filter_to_severity,
)
from src.storage.importance_level_sql import (
    min_level_subquery_for_event,
    severity_relevance_sql,
)

_CHUNK = 400
_ENTITY_TYPES = ("cve", "involved_country", "mentioned_country", "pir")

#: 記録の対象 = 投稿済みの記事のうち、未記録か古い版の記録のもの (深刻度の軸は無くてもよい —
#: 軸が無い記事は ``ImportanceInputs.axes={}`` で ``derive()`` に渡り、日本との関係・関連性は
#: 軸と無関係に計算される。軸が付いている記事の深刻さの導出結果はこの変更で変わらない)。
#: articles は同じ article_id が複数行ありうるので最新の 1 行に絞る (ROW_NUMBER が両 DB で可搬)
_PENDING_SQL = """
SELECT article_id, title, category, article_type, victim_country_iso, summary, body, event_kind,
       victim_sector_canonical FROM (
    SELECT a.article_id, a.title, a.category, a.article_type, a.victim_country_iso,
           a.summary, a.body, a.victim_sector_canonical,
           COALESCE(k.kind, '') AS event_kind,
           ROW_NUMBER() OVER (PARTITION BY a.article_id ORDER BY a.created_at DESC) AS rn
    FROM articles a
    LEFT JOIN article_importance_v2 v ON v.article_id = a.article_id
    LEFT JOIN article_kinds k ON k.article_id = a.article_id
    WHERE a.status = 'posted' AND a.created_at >= ?
      AND (v.article_id IS NULL OR v.rule_version <> ?)
) t WHERE rn = 1
LIMIT ?
"""

#: 指定した記事の材料 (記録済みかは問わない)。列は _PENDING_SQL と同じ。
#: {marks} は IN 用の ?,?,… を埋める
_BY_IDS_SQL = """
SELECT article_id, title, category, article_type, victim_country_iso, summary, body, event_kind,
       victim_sector_canonical FROM (
    SELECT a.article_id, a.title, a.category, a.article_type, a.victim_country_iso,
           a.summary, a.body, a.victim_sector_canonical,
           COALESCE(k.kind, '') AS event_kind,
           ROW_NUMBER() OVER (PARTITION BY a.article_id ORDER BY a.created_at DESC) AS rn
    FROM articles a
    LEFT JOIN article_kinds k ON k.article_id = a.article_id
    WHERE a.status = 'posted' AND a.article_id IN ({marks})
) t WHERE rn = 1
"""


class ImportanceV2Mixin:
    """``RunHistoryRepository`` に混ぜる読み書き。"""

    def pending_importance_inputs(
        self: Any, *, since: str, rule_version: str, limit: int
    ) -> dict[str, ImportanceInputs]:
        """記録すべき記事の材料を集める (記事 id → 材料)。"""
        with self._connect() as conn:
            rows = conn.execute(_PENDING_SQL, (since, rule_version, limit)).fetchall()
        result: dict[str, ImportanceInputs] = self._inputs_from_rows(rows)
        return result

    def importance_inputs_for_ids(
        self: Any, article_ids: Sequence[str]
    ) -> dict[str, ImportanceInputs]:
        """指定した投稿済み記事の材料を、本番と同じ組み立てで集める (記録済みかは問わない)。

        KEV 入り後の再導出 (shadow) が使う。今の KEV の集合で組むので、記事を書いた後に
        KEV 入りした CVE も ``on_kev`` に反映される。
        """
        rows: list[Any] = []
        with self._connect() as conn:
            for i in range(0, len(article_ids), _CHUNK):
                chunk = list(article_ids[i : i + _CHUNK])
                marks = ",".join("?" * len(chunk))
                rows.extend(
                    conn.execute(
                        _BY_IDS_SQL.format(marks=marks),
                        tuple(chunk),
                    ).fetchall()
                )
        result: dict[str, ImportanceInputs] = self._inputs_from_rows(rows)
        return result

    def _inputs_from_rows(self: Any, rows: Sequence[Any]) -> dict[str, ImportanceInputs]:
        from src.tools.kev_client import get_kev_cve_set
        from src.tools.nvd_client import max_cvss

        if not rows:
            return {}
        ids = [str(r["article_id"]) for r in rows]
        axes = self.get_severity_axes(ids)
        ents = self._importance_entities(ids)
        kev = get_kev_cve_set()
        out: dict[str, ImportanceInputs] = {}
        for r in rows:
            aid = str(r["article_id"])
            e = ents.get(aid, {})
            cves = sorted(e.get("cve", set()))
            text = f"{r['summary'] or ''}\n{r['body'] or ''}"
            out[aid] = build_inputs(
                category=str(r["category"] or ""),
                article_type=str(r["article_type"] or ""),
                axes=axes.get(aid, {}),
                cves=cves,
                kev=kev,
                year=datetime.now(UTC).year,
                victim_country=str(r["victim_country_iso"] or ""),
                involved_countries=e.get("involved_country", set()),
                mentioned_countries=e.get("mentioned_country", set()),
                sir_ids=e.get("pir", set()),
                text=text,
                stored_max_cvss=max_cvss(cves),
                title=str(r["title"] or ""),
                event_kind=str(r["event_kind"] or ""),
                summary=str(r["summary"] or ""),
                victim_sector=str(r["victim_sector_canonical"] or ""),
            )
        return out

    def _importance_entities(
        self: Any, article_ids: Sequence[str]
    ) -> dict[str, dict[str, set[str]]]:
        out: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        types_ph = ",".join("?" * len(_ENTITY_TYPES))
        with self._connect() as conn:
            for i in range(0, len(article_ids), _CHUNK):
                chunk = list(article_ids[i : i + _CHUNK])
                ph = ",".join("?" * len(chunk))
                for r in conn.execute(
                    "SELECT article_id, entity_type, value FROM article_entities "  # noqa: S608
                    f"WHERE entity_type IN ({types_ph}) AND article_id IN ({ph})",
                    (*_ENTITY_TYPES, *chunk),
                ).fetchall():
                    et, v = str(r["entity_type"]), str(r["value"])
                    out[str(r["article_id"])][et].add(v if et == "pir" else v.upper())
        return out

    def save_importance_v2(self: Any, article_id: str, rec: ImportanceV2) -> None:
        """記録する (同じ記事は最新の版で上書き)。"""
        values = (
            article_id,
            rec.severity,
            rec.severity_basis,
            rec.strategic_weight,
            rec.jp,
            ",".join(rec.nations),
            ",".join(rec.sir_ids),
            1 if rec.relevant else 0,
            rec.rule_version,
            datetime.now(UTC).isoformat(),
        )
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO article_importance_v2 (article_id, severity, severity_basis,"
                " strategic_weight, jp, nations, sir_ids, relevant, rule_version, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(article_id) DO UPDATE SET severity=excluded.severity,"
                " severity_basis=excluded.severity_basis,"
                " strategic_weight=excluded.strategic_weight, jp=excluded.jp,"
                " nations=excluded.nations, sir_ids=excluded.sir_ids,"
                " relevant=excluded.relevant, rule_version=excluded.rule_version,"
                " created_at=excluded.created_at",
                values,
            )

    def jp_relation_article_ids(self: Any, jp_filter: str) -> set[str]:
        """「日本との関係」facet の値を満たす記事 id の全集合 (検索の post-filter 用)。

        ``jp_filter``: "targeted_affected"=標的・被害のみ / "mentioned"=言及以上。
        """
        if jp_filter == "targeted_affected":
            sql = "SELECT article_id FROM article_importance_v2 WHERE jp IN ('targeted','affected')"
        elif jp_filter == "mentioned":
            sql = "SELECT article_id FROM article_importance_v2 WHERE jp <> 'none'"
        else:
            return set()
        with self._connect() as conn:
            rows = conn.execute(sql).fetchall()
        return {str(r["article_id"]) for r in rows}

    def severity_filter_article_ids(
        self: Any, min_severity: str, relevant_only: bool, include_strategic: bool
    ) -> set[str]:
        """深刻さ・関連性・戦略上の重みの 3 独立 facet (2026-10-04) を満たす記事 id の全集合

        (検索の post-filter 用)。意味論の SSoT は
        ``src/storage/importance_level_sql.py:severity_relevance_sql``。
        """
        cond = severity_relevance_sql(min_severity, relevant_only, include_strategic)
        if cond is None:
            return set()
        sql = f"SELECT article_id FROM article_importance_v2 WHERE {cond}"  # noqa: S608
        with self._connect() as conn:
            rows = conn.execute(sql).fetchall()
        return {str(r["article_id"]) for r in rows}

    def level_filter_article_ids(self: Any, level_filter: str) -> set[str]:
        """旧 1 本化 facet ``level_filter`` (top/notable/relevant) 版。後方互換のみ (非推奨)。

        新規コードは ``severity_filter_article_ids`` を直接使うこと。
        """
        min_severity, relevant_only, include_strategic = legacy_level_filter_to_severity(
            level_filter
        )
        ids: set[str] = self.severity_filter_article_ids(
            min_severity, relevant_only, include_strategic
        )
        return ids

    def jp_relation_by_article(self: Any, article_ids: Sequence[str]) -> dict[str, str]:
        """記事 id → 日本との関係 (``article_importance_v2.jp``)。無い記事は含めない。

        News / 事象ニュースの一覧 API が「日本との関係」表示・ミラー書き出し用に使う。
        """
        ids = list(dict.fromkeys(article_ids))
        if not ids:
            return {}
        out: dict[str, str] = {}
        with self._connect() as conn:
            for i in range(0, len(ids), _CHUNK):
                chunk = ids[i : i + _CHUNK]
                ph = ",".join("?" * len(chunk))
                for r in conn.execute(
                    "SELECT article_id, jp FROM article_importance_v2 "  # noqa: S608
                    f"WHERE article_id IN ({ph})",
                    tuple(chunk),
                ).fetchall():
                    out[str(r["article_id"])] = str(r["jp"])
        return out

    def importance_v2_by_article(
        self: Any, article_ids: Sequence[str]
    ) -> dict[str, dict[str, Any]]:
        """記事 id → {"severity": str|None, "relevant": bool, "strategic_weight": str|None}。

        無い記事は含めない。重要度 6 段階 (``importance_level()``) と ``level_filter``
        ("notable" の軸なし heavy 救済) を一覧 API が表示・クライアント側で再現するための
        材料。レベルそのものはここでは出さない — Python 側 (``importance_level()``) を
        呼ぶのは呼び手の責務 (SSoT を 1 箇所に保つ)。
        """
        ids = list(dict.fromkeys(article_ids))
        if not ids:
            return {}
        out: dict[str, dict[str, Any]] = {}
        with self._connect() as conn:
            for i in range(0, len(ids), _CHUNK):
                chunk = ids[i : i + _CHUNK]
                ph = ",".join("?" * len(chunk))
                for r in conn.execute(
                    "SELECT article_id, severity, relevant, strategic_weight "  # noqa: S608
                    f"FROM article_importance_v2 WHERE article_id IN ({ph})",
                    tuple(chunk),
                ).fetchall():
                    out[str(r["article_id"])] = {
                        "severity": r["severity"],
                        "relevant": bool(r["relevant"]),
                        "strategic_weight": r["strategic_weight"],
                    }
        return out

    def importance_v2_crosstab(self: Any, *, since: str) -> list[dict[str, Any]]:
        """いまの重要度 × 新しい値の件数 (比較の画面用)。"""
        sql = """
        SELECT importance, severity, strategic_weight, relevant, COUNT(*) AS n FROM (
            SELECT a.importance, v.severity, v.strategic_weight, v.relevant,
                   ROW_NUMBER() OVER (PARTITION BY a.article_id ORDER BY a.created_at DESC) AS rn
            FROM articles a JOIN article_importance_v2 v ON v.article_id = a.article_id
            WHERE a.status = 'posted' AND a.created_at >= ?
        ) t WHERE rn = 1
        GROUP BY importance, severity, strategic_weight, relevant
        """
        with self._connect() as conn:
            rows = conn.execute(sql, (since,)).fetchall()
        return [
            {
                "importance": str(r["importance"] or ""),
                "severity": r["severity"],
                "strategic_weight": r["strategic_weight"],
                "relevant": bool(r["relevant"]),
                "count": int(r["n"]),
            }
            for r in rows
        ]

    def update_importance_tiers(self: Any, article_ids: Sequence[str]) -> tuple[int, int]:
        """対象記事の ``importance_tier`` と該当事象の ``best_level`` を更新する (AN-05)。

        戻り値: ``(更新した記事 id 数, 更新した事象 id 数)``。
        """
        from src.cti.importance_tier import effective_tier

        ids = list(dict.fromkeys(str(aid) for aid in article_ids if aid))
        if not ids:
            return (0, 0)
        articles_updated = 0
        affected_items: set[str] = set()
        with self._connect() as conn:
            for i in range(0, len(ids), _CHUNK):
                chunk = ids[i : i + _CHUNK]
                ph = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    "SELECT a.id, a.article_id, a.importance, v.severity, v.relevant"  # noqa: S608
                    " FROM articles a"
                    " LEFT JOIN article_importance_v2 v ON v.article_id = a.article_id"
                    f" WHERE a.article_id IN ({ph})",
                    tuple(chunk),
                ).fetchall()
                updates: list[tuple[str, int]] = []
                updated_aids: set[str] = set()
                for r in rows:
                    tier = effective_tier(
                        str(r["importance"] or ""),
                        r["severity"],
                        bool(r["relevant"]),
                    )
                    if tier:
                        updates.append((tier, int(r["id"])))
                        updated_aids.add(str(r["article_id"]))
                if updates:
                    conn.executemany(
                        "UPDATE articles SET importance_tier = ? WHERE id = ?",
                        updates,
                    )
                    articles_updated += len(updated_aids)
                for mr in conn.execute(
                    f"SELECT DISTINCT item_id FROM event_item_members WHERE article_id IN ({ph})",  # noqa: S608
                    tuple(chunk),
                ).fetchall():
                    affected_items.add(str(mr["item_id"]))

            item_list = sorted(affected_items)
            events_updated = 0
            best_sql = min_level_subquery_for_event("event_items.id")
            for i in range(0, len(item_list), _CHUNK):
                chunk = item_list[i : i + _CHUNK]
                ph = ",".join("?" for _ in chunk)
                cur = conn.execute(
                    f"UPDATE event_items SET best_level = {best_sql} WHERE id IN ({ph})",  # noqa: S608
                    tuple(chunk),
                )
                events_updated += int(cur.rowcount or 0)
        return (articles_updated, events_updated)
