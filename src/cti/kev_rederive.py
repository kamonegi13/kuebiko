"""KEV 入り後の深刻度の再導出 — 純ロジック (P1 shadow、2026-12-13)。

``article_importance_v2`` は未処理か rule_version 違いの行だけを導出するので、記事を書いた後に
KEV 入りしても深刻度が更新されない (KEV 掲載より前の記事 307 本のうち 177 本が S3 でない、実測)。
本番の値は書き換えず、再導出した結果との差を別の表に残して「何が変わるか」を測る。
設計と判定は docs/replay_prereg/vuln_notability_1213.md §8.3。
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Final

_RANK: Final = {"S3": 3, "S2": 2, "S1": 1}
#: 速報として push する channel (これらに既に出ていれば見逃しではない)。
_PUSHED_CHANNELS: Final = frozenset({"alert", "vuln"})


@dataclass(frozen=True)
class Rederived:
    article_id: str
    state_sig: str
    old_severity: str | None
    old_basis: str
    new_severity: str | None
    new_basis: str
    new_relevant: bool
    posted_channel: str | None


@dataclass(frozen=True)
class RederiveSummary:
    n: int
    up: int
    down: int
    same: int
    #: S3 に上がり、関連性があり、まだ alert / vuln に出ていなかった記事 (見逃しの候補)。
    up_unalerted_relevant: int


def state_sig(kev_cves: Mapping[str, date | None]) -> str:
    """記事の主題 CVE の KEV 状態の署名。状態が変わらない限り同じ値 (再導出の重複を避ける)。"""
    text = ",".join(
        f"{c.upper()}@{d.isoformat() if d else ''}" for c, d in sorted(kev_cves.items())
    )
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def change_kind(old: str | None, new: str | None) -> str:
    a, b = _RANK.get(old or "", 0), _RANK.get(new or "", 0)
    if b > a:
        return "up"
    return "down" if b < a else "same"


def summarize(rows: Iterable[Rederived]) -> RederiveSummary:
    items = list(rows)
    kinds = [change_kind(r.old_severity, r.new_severity) for r in items]
    missed = sum(
        1
        for r, k in zip(items, kinds, strict=True)
        if k == "up"
        and r.new_severity == "S3"
        and r.new_relevant
        and (r.posted_channel or "") not in _PUSHED_CHANNELS
    )
    return RederiveSummary(
        n=len(items),
        up=kinds.count("up"),
        down=kinds.count("down"),
        same=kinds.count("same"),
        up_unalerted_relevant=missed,
    )
