"""事象内の孤立記事 (別出来事混入の信号) を既存 pair probe から検出する (IN-18)。

新しい LLM 呼び出しは行わない。``event_pair_probe`` に保存済みの対の問いの確率
(``QUESTION_VERSION_V3``) だけを使い、ほかのどの記事とも ``P(同一)+P(包含) >= 0.5`` を
満たさない記事を検出する。
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from src.eventnews.pair_probe_v3 import QUESTION_VERSION_V3
from src.storage.repo_pair_judge_v2 import pair_key

#: 「同じ出来事」とみなす P(同一)+P(包含) の下限 (IN-18)。
SAME_MIN = 0.5


def _lookup_prob(
    p_same: Mapping[tuple[str, str], float],
    a: str,
    b: str,
) -> float | None:
    if (a, b) in p_same:
        return float(p_same[(a, b)])
    if (b, a) in p_same:
        return float(p_same[(b, a)])
    return None


def isolated_members(
    ids: Sequence[str],
    newest: str,
    p_same: Mapping[tuple[str, str], float],
) -> tuple[str, ...]:
    """記事 3 本以上の項目で、最新の記事を除き、ほかの半分以上と対の答えがあり、
    そのどれとも P(同一)+P(包含) が 0.5 未満の記事。全部が孤立なら空を返す。
    """
    unique_ids = list(dict.fromkeys(ids))
    if len(unique_ids) < 3:
        return ()

    candidates = [aid for aid in unique_ids if aid != newest]
    found: list[str] = []
    for aid in candidates:
        others = [other for other in unique_ids if other != aid]
        probed = [p for other in others if (p := _lookup_prob(p_same, aid, other)) is not None]
        if not probed or len(probed) * 2 < len(others):
            continue
        if all(p < SAME_MIN for p in probed):
            found.append(aid)

    if len(found) >= len(candidates):
        return ()
    return tuple(found)


def max_same_prob(
    aid: str,
    ids: Sequence[str],
    p_same: Mapping[tuple[str, str], float],
) -> float | None:
    """記事 ``aid`` と他のメンバー間の P(同一)+P(包含) の最大値 (記録用)。"""
    vals = [
        p for other in ids if other != aid and (p := _lookup_prob(p_same, aid, other)) is not None
    ]
    return max(vals) if vals else None


def load_pair_same_probs(
    repo: Any,
    ids: Sequence[str],
    *,
    question_version: str = QUESTION_VERSION_V3,
) -> dict[tuple[str, str], float]:
    """``event_pair_probe`` から該当メンバー対の P(同一)+P(包含) を読む (LLM 不使用)。"""
    unique_ids = list(dict.fromkeys(ids))
    if len(unique_ids) < 3 or not hasattr(repo, "_connect"):
        return {}
    key_to_pair: dict[str, tuple[str, str]] = {}
    for i, a in enumerate(unique_ids):
        for b in unique_ids[i + 1 :]:
            key_to_pair[pair_key(a, b)] = (a, b)
    if not key_to_pair:
        return {}

    out: dict[tuple[str, str], float] = {}
    keys = list(key_to_pair)
    try:
        with repo._connect() as conn:  # noqa: SLF001
            for offset in range(0, len(keys), 500):
                chunk = keys[offset : offset + 500]
                marks = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    "SELECT pair_key, p_def_json FROM event_pair_probe"
                    f" WHERE question_version = ? AND pair_key IN ({marks})"  # noqa: S608
                    "   AND p_def_json IS NOT NULL"
                    " ORDER BY created_at DESC",
                    (question_version, *chunk),
                ).fetchall()
                for row in rows:
                    pk = str(row["pair_key"])
                    pair = key_to_pair.get(pk)
                    if pair is None or pair in out:
                        continue
                    try:
                        p_def = json.loads(str(row["p_def_json"]))
                    except (TypeError, ValueError):
                        continue
                    if not isinstance(p_def, dict):
                        continue
                    p_same = float(p_def.get("同一", 0.0) or 0.0) + float(
                        p_def.get("包含", 0.0) or 0.0
                    )
                    out[pair] = p_same
    except Exception:  # noqa: BLE001 — 補助信号の読取失敗で生成を止めない
        return {}
    return out
