"""相違欄を見せるときの振り分け: 「どの記事も特定していない」(不在) の行は不明点として出す。

保存の形 (``FactItem``) は種別を持たない。eventnews-v8 / v9-slim では不在の行は必ず出典の番号 0、
食い違いの行は必ず 1 以上 (``DiscrepancyV8.to_plain`` と関門の異媒体検査) なので番号で見分けられる。
**v7 以前は出典の番号が任意**で、番号 0 の行にも本物の食い違いがあるため振り分けない。

保存データは変えない (不在の行と不明点の重なりを後から測れるように残す)。詳細 API の 2 面
(運用画面・公開面) がここを通す。docs/design/discrepancy_check_redesign_1226.md §5.9。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.tools.n20_flags import eventnews_conflict_rows_on

#: 「出典の番号 0 = 不在の行」が保証される版 (anchored_generator の V8 / V9_SLIM)
ABSENCE_BY_SOURCE_INDEX_VERSIONS: frozenset[str] = frozenset({"eventnews-v8", "eventnews-v9-slim"})


def _is_absence(row: Any) -> bool:
    return isinstance(row, Mapping) and int(row.get("source_index") or 0) <= 0


def split_absence_rows(prompt_version: str, body: Mapping[str, Any]) -> tuple[list[Any], list[Any]]:
    """(食い違いの行, 不明点) を返す。

    v7 以前は、出典 0 の行にも本物の食い違いがある。見分けられないので、
    旗 EVENTNEWS_CONFLICT_ROWS が 0 の間は全部隠す。
    """
    rows = list(body.get("discrepancies") or [])
    unknowns = list(body.get("unknowns") or [])
    if prompt_version not in ABSENCE_BY_SOURCE_INDEX_VERSIONS:
        return (rows, unknowns) if eventnews_conflict_rows_on() else ([], unknowns)
    conflicts = [row for row in rows if not _is_absence(row)]
    absence_texts = [str(row.get("text", "")) for row in rows if _is_absence(row)]
    added = [t for t in dict.fromkeys(absence_texts) if t and t not in unknowns]
    return conflicts, [*unknowns, *added]
