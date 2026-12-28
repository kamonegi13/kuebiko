"""DA-01: grounded_estimate の判定根拠記事から PMESII 軸別の関連事案を導出する。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from src.storage.records import ArticleRecord

AXIS_COLUMNS: tuple[tuple[str, str], ...] = (
    ("P", "pmesii_p"),
    ("M", "pmesii_m"),
    ("E", "pmesii_e"),
    ("S", "pmesii_s"),
    ("I-infra", "pmesii_i_infra"),
    ("I-cyber", "pmesii_i_cyber"),
    ("P-env", "pmesii_p_env"),
)
MAX_EVENTS_PER_AXIS = 8


def collect_judgment_article_ids(judgments: Sequence[Mapping[str, Any]]) -> list[str]:
    """判定の evidence に登場する一意な article_id 一覧を返す。"""
    ids: set[str] = set()
    for j in judgments:
        for ev in j.get("evidence") or ():
            if isinstance(ev, Mapping) and ev.get("article_id"):
                ids.add(str(ev["article_id"]))
    return sorted(ids)


def derive_axis_events(
    judgments: Sequence[Mapping[str, Any]],
    articles: Mapping[str, ArticleRecord],
) -> dict[str, list[dict[str, Any]]]:
    """判定と記事の PMESII 軸から ``axes_evidence`` 互換の辞書を組み立てる。

    - 判定を順に、その ``evidence`` を順に見る。``articles`` に無い記事は飛ばす。
    - 記事が真を持つ軸ごとに ``{"label": article.title, "summary": claim, "article_ids": [aid]}``
      を追加する (本文抜粋 ``excerpt`` は使わない)。
    - 同じ軸で同じ記事は 1 回、各軸最大 ``MAX_EVENTS_PER_AXIS`` 件。空の軸は鍵を作らない。
    """
    out: dict[str, list[dict[str, Any]]] = {}
    seen_per_axis: dict[str, set[str]] = {}
    for judgment in judgments:
        claim = str(judgment.get("claim") or "")
        for ev in judgment.get("evidence") or ():
            if not isinstance(ev, Mapping):
                continue
            aid_raw = ev.get("article_id")
            if not aid_raw:
                continue
            aid = str(aid_raw)
            art = articles.get(aid)
            if art is None:
                continue
            for axis_label, attr in AXIS_COLUMNS:
                if not getattr(art, attr, False):
                    continue
                bucket = out.setdefault(axis_label, [])
                seen = seen_per_axis.setdefault(axis_label, set())
                if aid in seen or len(bucket) >= MAX_EVENTS_PER_AXIS:
                    continue
                seen.add(aid)
                bucket.append(
                    {
                        "label": art.title,
                        "summary": claim,
                        "article_ids": [aid],
                    }
                )
    return out
