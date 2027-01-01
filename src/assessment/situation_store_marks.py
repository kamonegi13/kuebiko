"""情勢台帳の読み書きのうち 2026-09-27 に足したもの (situation_store.py の 800 行超過を増やさない)。

- 弱い証拠の印 (weak_at) と、印を付けるための規則割当の読み出し
- 台帳の型 (track) と、型の判定に使う記事の主題
- 記事ごとの情勢 (記事画面から台帳への導線)

``SituationStore`` が継承する mixin。``self._repo`` (RunHistoryRepository) を前提にする。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.storage.run_history import RunHistoryRepository

#: 強規則の許可リスト SSoT (NULL や未知値は安全側に下位・弱扱いとする)。
STRONG_ASSIGNED_BY: frozenset[str] = frozenset(
    {"seed", "anchor", "standing", "standing_declarative", "llm", "dup_rescue"}
)

#: 規則単独の弱割当種別 (観測行としては残すが、dormant 割当・優先順位で分離する)。
WEAK_ASSIGNED_BY: frozenset[str] = frozenset({"token", "nation"})

#: SQL の IN 句に埋め込む強規則リテラル列 (定数 SSoT)。
STRONG_SQL_LIST: str = ", ".join(f"'{k}'" for k in sorted(STRONG_ASSIGNED_BY))


def strong_first_order_sql(alias: str = "") -> str:
    """強規則 (0) を弱規則・未知値・NULL (1) より先頭に並べる SQL ORDER BY 断片。"""
    col = f"{alias}.assigned_by" if alias else "assigned_by"
    return f"CASE WHEN {col} IN ({STRONG_SQL_LIST}) THEN 0 ELSE 1 END ASC"


#: 評価 (ACH・総括・深掘り) の読み取りから弱い証拠を外す条件
NOT_WEAK = "weak_at IS NULL"

#: 「数える根拠」の厳格な定義 の SQL 断片の SSoT。
#: 非 weak ∧ 評価済み (ACH が読んで採用した) ∧ 支持・反証の向きがある行。neutral・未引用の割当は
#: 数えない。``{a}`` は列名の前置 (別名 + ``.`` または空)。使う側は ``counted_evidence``。
COUNTED_EVIDENCE_TEMPLATE = (
    "{a}weak_at IS NULL AND {a}assessed_at IS NOT NULL"
    " AND {a}polarity IN ('supports', 'contradicts')"
)


class SituationMarksMixin:
    """弱い証拠・台帳の型・記事ごとの情勢。"""

    _repo: RunHistoryRepository

    def situations_for_article(self, article_id: str) -> list[dict[str, str]]:
        """この記事を証拠にしている情勢 (弱い証拠・統合済みの墓標は除く)。記事画面の導線用。"""
        with self._repo._connect() as conn:  # noqa: SLF001
            rows = conn.execute(
                "SELECT s.situation_id, s.title, s.status, s.track, e.polarity, e.assessed_at"
                " FROM situation_evidence e JOIN situations s ON s.situation_id = e.situation_id"
                " WHERE e.article_id=? AND e.weak_at IS NULL"
                " AND (s.merged_into IS NULL OR s.merged_into = '')"
                " ORDER BY s.last_evidence_at DESC",
                (article_id,),
            ).fetchall()
        return [
            {
                "situation_id": str(r["situation_id"]),
                "title": str(r["title"]),
                "status": str(r["status"]),
                "track": str(r["track"] or ""),
                # 評価済み (ACH が引用) の行だけ向きが意味を持つ。未評価は空
                "polarity": str(r["polarity"]) if r["assessed_at"] else "",
            }
            for r in rows
        ]

    def set_track(self, situation_id: str, track: str) -> None:
        """台帳の型を記録する ('actor' / 'campaign')。"""
        with self._repo._connect() as conn:  # noqa: SLF001
            conn.execute(
                "UPDATE situations SET track=? WHERE situation_id=?", (track, situation_id)
            )

    def subjects_for_articles(self, article_ids: list[str]) -> dict[str, tuple[str, str, str]]:
        """記事ごとの主題 (subject_actor_ids, source, confidence)。台帳の型の判定用。"""
        if not article_ids:
            return {}
        ph = ",".join("?" for _ in article_ids)
        with self._repo._connect() as conn:  # noqa: SLF001
            rows = conn.execute(
                "SELECT article_id, subject_actor_ids, subject_actor_source,"  # noqa: S608
                f" subject_actor_confidence FROM articles WHERE article_id IN ({ph})",
                list(article_ids),
            ).fetchall()
        return {
            str(r["article_id"]): (
                str(r["subject_actor_ids"] or ""),
                str(r["subject_actor_source"] or ""),
                str(r["subject_actor_confidence"] or ""),
            )
            for r in rows
        }

    def unmarked_evidence_by_rule(
        self, situation_ids: list[str], *, rules: Sequence[str]
    ) -> dict[str, list[str]]:
        """規則 (assigned_by) で入った未印の証拠 ({situation_id: [article_id]})。弱い印の採点用。"""
        if not situation_ids or not rules:
            return {}
        ph = ",".join("?" for _ in situation_ids)
        rph = ",".join("?" for _ in rules)
        with self._repo._connect() as conn:  # noqa: SLF001
            rows = conn.execute(
                "SELECT situation_id, article_id FROM situation_evidence"  # noqa: S608 — ph は ? 固定
                f" WHERE situation_id IN ({ph}) AND assigned_by IN ({rph}) AND {NOT_WEAK}"
                " ORDER BY situation_id, article_id",
                [*situation_ids, *rules],
            ).fetchall()
        out: dict[str, list[str]] = {}
        for r in rows:
            out.setdefault(str(r["situation_id"]), []).append(str(r["article_id"]))
        return out

    def mark_weak(self, pairs: list[tuple[str, str]], *, weak_at: str) -> int:
        """(situation_id, article_id) の証拠に弱い印を刻む (未印の行のみ・冪等)。件数を返す。"""
        n = 0
        with self._repo._connect() as conn:  # noqa: SLF001
            for sid, aid in pairs:
                cur = conn.execute(
                    "UPDATE situation_evidence SET weak_at=?"
                    " WHERE situation_id=? AND article_id=? AND weak_at IS NULL",
                    (weak_at, sid, aid),
                )
                n += max(0, int(cur.rowcount or 0))
        return n

    def counted_evidence_ids_by_strength(self, situation_id: str) -> tuple[set[str], set[str]]:
        """厳格な証拠行を (強規則 article_id 集合, 弱規則/未知 article_id 集合) に分けて返す。"""
        from src.assessment.counted_evidence import counted_evidence_clause

        sql = (
            "SELECT article_id, assigned_by FROM situation_evidence"
            f" WHERE situation_id = ? AND {counted_evidence_clause()}"  # noqa: S608 — 定数断片
        )
        with self._repo._connect() as conn:  # noqa: SLF001
            rows = conn.execute(sql, [situation_id]).fetchall()
        strong: set[str] = set()
        weak: set[str] = set()
        for r in rows:
            aid = str(r["article_id"])
            if str(r["assigned_by"] or "") in STRONG_ASSIGNED_BY:
                strong.add(aid)
            else:
                weak.add(aid)
        return strong, weak

    def assigned_article_ids(self) -> set[str]:
        """割当済み article_id 集合 (dormant×非強規則×未読は除外し再評価経路へ戻す — R3)。"""
        sql = (
            "SELECT DISTINCT e.article_id"
            " FROM situation_evidence e"
            " LEFT JOIN situations s ON s.situation_id = e.situation_id"
            " WHERE NOT ("
            "   s.status = 'dormant'"
            "   AND e.read_at IS NULL"
            f"  AND (e.assigned_by IS NULL OR e.assigned_by NOT IN ({STRONG_SQL_LIST}))"  # noqa: S608
            " )"
        )
        with self._repo._connect() as conn:  # noqa: SLF001
            rows = conn.execute(sql).fetchall()
        return {str(r["article_id"]) for r in rows}

    def unread_evidence(
        self,
        statuses: tuple[str, ...] = ("active", "dormant"),
        *,
        per_situation_limit: int = 20,
    ) -> dict[str, list[str]]:
        """未読割当記事 ({situation_id: [article_id 強規則優先・新しい順]})。

        dormant 情勢は強規則未読のみ返し、ROW_NUMBER() で情勢あたり上限を SQL 側で絞る (R3)。
        """
        ph = ",".join("?" for _ in statuses)
        order_expr = strong_first_order_sql("e")
        sql = (
            "SELECT situation_id, article_id FROM ("
            "  SELECT e.situation_id, e.article_id,"
            f"   ROW_NUMBER() OVER (PARTITION BY e.situation_id ORDER BY {order_expr},"  # noqa: S608
            "   e.added_at DESC) AS rn"
            "  FROM situation_evidence e"
            "  JOIN situations s ON s.situation_id = e.situation_id"
            f" WHERE s.status IN ({ph}) AND e.read_at IS NULL AND e.{NOT_WEAK}"  # noqa: S608
            f"   AND (s.status != 'dormant' OR e.assigned_by IN ({STRONG_SQL_LIST}))"  # noqa: S608
            ") ranked WHERE rn <= ? ORDER BY situation_id, rn ASC"
        )
        with self._repo._connect() as conn:  # noqa: SLF001
            rows = conn.execute(sql, [*statuses, int(per_situation_limit)]).fetchall()
        out: dict[str, list[str]] = {}
        for r in rows:
            out.setdefault(str(r["situation_id"]), []).append(str(r["article_id"]))
        return out
