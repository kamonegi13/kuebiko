"""要約の識別子が本文に在るかの影の記録 (``SUMMARY_IDENTIFIER_CHECK``、C6、2026-12-17)。

要約・BLUF・analyst_note・見出し (和訳) に出る版番号・CVE・IP・ハッシュ・ドメインが
**本文 (+ 原題 + 参照先の本文) に無い**件数を型別に数え、ログ ``summary_identifier_ungrounded``
(記事 id・型・件数のみ。値も本文も出さない) に残す。**出力は変えない**。

識別子の抽出と境界つきの照合は事象ニュースの照合と同じ部品 (``tools.identifier_match``、
版の抽出器 v2 の旗も ``EVENTNEWS_VERSION_EXTRACT_V2`` と共有) を再利用し、辞書は作らない。
本文が空・保存上限に当たった (途中切れ) ときは照合しない。旗は ``0`` (既定) / ``shadow``。
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

from src.logging_config import get_logger
from src.pipeline.body_limits import MAX_STORED_BODY_CHARS
from src.tools.identifier_match import (
    Identifier,
    contains_identifier,
    extract_identifiers,
    normalize_identifier,
)

SUMMARY_IDENTIFIER_CHECK_ENV = "SUMMARY_IDENTIFIER_CHECK"
EVENT_NAME = "summary_identifier_ungrounded"
#: ``eventnews.identifier_gate.VERSION_V2_ENV`` と同じ名前 (eventnews 境界のため複製、テストで固定)
VERSION_V2_ENV = "EVENTNEWS_VERSION_EXTRACT_V2"

#: 照合する種別 (固有名詞・アクター ID は表記ゆれが多く、要約が正規化して書くので見ない)
CHECKED_KINDS = frozenset({"cve", "ip", "hash", "version", "domain", "cvss"})
#: 1 記事で照合する識別子の上限 (本文の正規化を識別子ごとに行うため)
MAX_IDENTIFIERS = 30

_log = get_logger(__name__)


@dataclass(frozen=True)
class UngroundedCounts:
    by_kind: tuple[tuple[str, int], ...]

    @property
    def total(self) -> int:
        return sum(n for _, n in self.by_kind)


def summary_identifier_check_enabled() -> bool:
    return os.environ.get(SUMMARY_IDENTIFIER_CHECK_ENV, "0").strip() == "shadow"


def _version_v2() -> bool:
    """事象ニュースのカタログと同じ旗 (eventnews を import せず env の名前だけ共有する)。"""
    return os.environ.get(VERSION_V2_ENV, "0").strip() == "1"


def is_body_checkable(body: str) -> bool:
    """本文が空・保存上限に当たった (途中切れの疑い) なら照合しない。"""
    return bool(body.strip()) and len(body) < MAX_STORED_BODY_CHARS


def count_ungrounded_identifiers(
    fields: Mapping[str, str | None], material: str, *, version_v2: bool = False
) -> UngroundedCounts:
    """``fields`` の識別子のうち ``material`` に無いものを型別に数える (純関数)。"""
    text = "\n".join(v for v in fields.values() if v)
    seen: list[Identifier] = [
        i for i in extract_identifiers(text, version_v2=version_v2) if i.kind in CHECKED_KINDS
    ][:MAX_IDENTIFIERS]
    if not seen:
        return UngroundedCounts(())
    haystack = normalize_identifier(material)
    counts: dict[str, int] = {}
    for ident in seen:
        if not contains_identifier(haystack, ident):
            counts[ident.kind] = counts.get(ident.kind, 0) + 1
    return UngroundedCounts(tuple(sorted(counts.items())))


def record_summary_identifier_shadow(
    *,
    article_id: str,
    fields: Mapping[str, str | None],
    body: str,
    title: str = "",
    extra_material: str = "",
) -> None:
    """旗が shadow のときだけ照合し、裏付けの無い識別子があればログに出す (例外は握る)。"""
    if not summary_identifier_check_enabled() or not is_body_checkable(body):
        return
    try:
        result = count_ungrounded_identifiers(
            fields, f"{title}\n{body}\n{extra_material}", version_v2=_version_v2()
        )
        if result.total:
            _log.info(
                EVENT_NAME,
                article_id=article_id,
                total=result.total,
                **{f"n_{k}": n for k, n in result.by_kind},
            )
    except Exception as e:  # noqa: BLE001 — 影の記録で要約を止めない
        _log.warning("summary_identifier_check_failed", article_id=article_id, error=str(e))
