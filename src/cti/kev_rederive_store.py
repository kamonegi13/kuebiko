"""``kev_rederive_shadow`` の読み書き (P1 shadow)。本文を持たない。"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from src.cti.kev_rederive import Rederived

_CHUNK = 400


class _Repo(Protocol):
    def _connect(self) -> Any: ...


def _as_utc(raw: object) -> datetime:
    dt = raw if isinstance(raw, datetime) else datetime.fromisoformat(str(raw))
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def record(repo: _Repo, rows: Sequence[Rederived], *, rederived_at: datetime) -> None:
    """再導出の結果を残す。同じ (記事, KEV 状態) は最初の 1 回だけ。"""
    if not rows:
        return
    stamp = _as_utc(rederived_at).isoformat()
    with repo._connect() as conn:  # noqa: SLF001
        for r in rows:
            conn.execute(
                "INSERT OR IGNORE INTO kev_rederive_shadow (article_id, state_sig, old_severity,"
                " old_basis, new_severity, new_basis, new_relevant, posted_channel, rederived_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    r.article_id,
                    r.state_sig,
                    r.old_severity,
                    r.old_basis,
                    r.new_severity,
                    r.new_basis,
                    1 if r.new_relevant else 0,
                    r.posted_channel,
                    stamp,
                ),
            )


def processed_sigs(repo: _Repo, article_ids: Sequence[str]) -> dict[str, set[str]]:
    """記事 id → 再導出済みの KEV 状態の署名の集合。"""
    out: dict[str, set[str]] = defaultdict(set)
    with repo._connect() as conn:  # noqa: SLF001
        for i in range(0, len(article_ids), _CHUNK):
            chunk = list(article_ids[i : i + _CHUNK])
            marks = ",".join("?" for _ in chunk)
            for r in conn.execute(
                "SELECT article_id, state_sig FROM kev_rederive_shadow"  # noqa: S608
                f" WHERE article_id IN ({marks})",
                tuple(chunk),
            ).fetchall():
                out[str(r["article_id"])].add(str(r["state_sig"]))
    return dict(out)


def fetch_recent(repo: _Repo, *, since: datetime) -> list[Rederived]:
    with repo._connect() as conn:  # noqa: SLF001
        rows = conn.execute(
            "SELECT article_id, state_sig, old_severity, old_basis, new_severity, new_basis,"
            " new_relevant, posted_channel FROM kev_rederive_shadow WHERE rederived_at >= ?",
            (_as_utc(since).isoformat(),),
        ).fetchall()
    return [
        Rederived(
            article_id=str(r["article_id"]),
            state_sig=str(r["state_sig"]),
            old_severity=r["old_severity"],
            old_basis=str(r["old_basis"] or ""),
            new_severity=r["new_severity"],
            new_basis=str(r["new_basis"] or ""),
            new_relevant=bool(r["new_relevant"]),
            posted_channel=r["posted_channel"],
        )
        for r in rows
    ]
