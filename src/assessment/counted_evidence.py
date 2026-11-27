"""台帳の「数える根拠」の厳格な定義 (``LEDGER_COUNTED_EVIDENCE``、2026-11-28)。

評価に使われていない行 (neutral・未評価の割当・weak) が、常設の問いの確度の上限 (日本の直接の根拠)・
posture カードの件数・近さの内訳に数えられていた (本番の標本の適合率: 全行 51.7% / 評価に使われた
supports・contradicts の行 96%、docs/replay_prereg/ledger_assign_polarity_1128.md)。

- ``0`` (既定) = 従来どおり (全行)
- ``shadow`` = 従来の値を返し、厳格な値も計算してログ ``ledger_counted_evidence_shadow``
  (場所・situation id・前後の数だけ、本文なし) に残す
- ``1`` = 厳格な行だけを数える

SQL 断片の SSoT は ``situation_store_marks.COUNTED_EVIDENCE_TEMPLATE``。
"""

from __future__ import annotations

import os
from collections.abc import Callable

from src.assessment.situation_store_marks import COUNTED_EVIDENCE_TEMPLATE
from src.logging_config import get_logger

_log = get_logger(__name__)

COUNTED_EVIDENCE_EVENT = "ledger_counted_evidence_shadow"
_ENV = "LEDGER_COUNTED_EVIDENCE"
_MODES = ("0", "shadow", "1")


def counted_evidence_clause(alias: str = "") -> str:
    """厳格な行の WHERE 断片。``alias`` は表の別名 (例 ``"e"``)。空なら列名のまま。"""
    return COUNTED_EVIDENCE_TEMPLATE.format(a=f"{alias}." if alias else "")


def counted_evidence_mode() -> str:
    """``0`` / ``shadow`` / ``1``。未設定・不正は ``0``。"""
    raw = os.environ.get(_ENV, "0").strip()
    return raw if raw in _MODES else "0"


def resolve_counted[T](
    site: str,
    situation_id: str,
    compute: Callable[[bool], T],
    summarize: Callable[[T], dict[str, int]],
) -> T:
    """旗に応じた値を返す。``compute(strict)`` は厳格な行だけで数えるかを受け取る。

    shadow では従来の値を返しつつ厳格な値も計算して前後をログに残す (厳格側の失敗は握る)。
    """
    mode = counted_evidence_mode()
    if mode == "1":
        return compute(True)
    legacy = compute(False)
    if mode != "shadow":
        return legacy
    try:
        strict = compute(True)
    except Exception as exc:  # noqa: BLE001 — 影の計算で本処理を止めない
        _log.warning("ledger_counted_evidence_shadow_failed", site=site, error=type(exc).__name__)
        return legacy
    before, after = summarize(legacy), summarize(strict)
    _log.info(
        COUNTED_EVIDENCE_EVENT,
        site=site,
        situation_id=situation_id,
        before=before,
        after=after,
        changed=before != after,
    )
    return legacy
