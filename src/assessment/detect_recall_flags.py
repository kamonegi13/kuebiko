"""detect の分けた形の書き手の上限の補充定数 (4 旗は 2026-12-25 に常時 ON に焼き込み済み)。"""

from __future__ import annotations

#: 書き手の上限の追加分 (止まった・見送った回の数がこれを超えても足さない)
WRITER_CAP_REFILL_MAX = 3
