"""出力の上限で途中で切れた状況総括の判定 (2026-11-28)。

週次の状況総括は 9〜10 週、比重節 (6,000 字) だけが書かれ後ろの節 (継続中の判定・波及・SIR)
が空のまま投稿されていた (11-19 監査 D1 P0-2a)。過去分は作り直さず履歴として残し、
画面と書き出しに注記を出す (利用者判断 11-28)。

**列は足さず既存の節から決定論で導く**: 比重節があり、継続中の判定・波及・SIR の 3 節が
そろって空なら切れている。正常な総括でこの 3 節が同時に空になることは本番の 218 件で
無かった (該当は上限到達の 10 件のみ)。1 節だけ空の総括 (SIR なし等) は対象外。
"""

from __future__ import annotations

from typing import Any, Protocol

TRUNCATED_NOTE = "この版は出力の上限で途中で切れています (後の節が欠けています)"


class _Sections(Protocol):
    weight_section: str
    cog_section: str
    spillover_section: str
    pir_section: str


def is_synthesis_truncated(rec: _Sections) -> bool:
    """比重節だけが書かれ、後ろの 3 節 (継続中の判定・波及・SIR) がすべて空なら True。"""
    if not (rec.weight_section or "").strip():
        return False
    later = (rec.cog_section, rec.spillover_section, rec.pir_section)
    return all(not (s or "").strip() for s in later)


def truncation_fields(rec: _Sections) -> dict[str, Any]:
    """API 応答へ重ねる欄。切れていなければ ``truncated: False`` だけ。"""
    if not is_synthesis_truncated(rec):
        return {"truncated": False}
    return {"truncated": True, "truncated_note": TRUNCATED_NOTE}
