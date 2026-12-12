"""統合の旗・設定の読み取り (``eventnews_merge_job`` から切り出し、2026-12-12)。

振る舞いは切り出し前と同じ (環境変数を読むだけ)。``eventnews_merge_job`` が再輸出する
ので、既存の呼び出し・テストは ``eventnews_merge_job.<名前>`` のまま使える。
"""

from __future__ import annotations

import os
from datetime import timedelta
from typing import TYPE_CHECKING

from src.cti.roundup_detector import report_period
from src.eventnews.merge import MIN_EDGES_BETWEEN_ITEMS
from src.eventnews.models import MemberArticle
from src.logging_config import get_logger
from src.ui.services.eventnews_focus_job import focus_gate_mode

if TYPE_CHECKING:
    from src.ui.services.eventnews_merge_job import MergeInputs

_log = get_logger(__name__)

#: 統合の対にする記事対の時間差の上限 (日)。0 で無制限。
#: ⭐ 09-21 に「判定が十分厳しいので不要」として外した (全期間の実測: 30 日の上限と無制限の差は
#:   畳む事象 1,015 対 1,038 = 2%)。だが判定が緩む方向 (ML のずれ・ハブへの吸収) では時間の
#:   安全弁が無く、数か月前の事象まで吸収しうる (2026-10-22 の全体見直し)。30 日だと 2% を失うので、
#:   正しい統合をほぼ失わず被害の上限になる 60 日にした (旧 7 日は 599/1,038 で狭すぎた)。
DEFAULT_MAX_GAP_DAYS = 60
MAX_GAP_ENV = "EVENTNEWS_MERGE_MAX_GAP_DAYS"
#: 1 時間あたりに作る要約埋込の上限 (1 件 ≈ 0.1 秒)。未作成は全メンバーの約半数 (3,500 件規模) で、
#: 数時間かけて埋まる。上限を超えた分は翌時間以降に持ち越す。
DEFAULT_EMBED_FILL_CAP = 500
EMBED_FILL_CAP_ENV = "EVENTNEWS_MERGE_EMBED_FILL_CAP"
REAL_KIND_ENV = "EVENTNEWS_MERGE_REAL_KIND"


def singleton_rescue_enabled() -> bool:
    """記事 1 件の事象の救済 (既定 ON)。

    EVENTNEWS_SINGLETON_RESCUE=0 で従来の本数の規則だけに戻す。
    """
    return os.environ.get("EVENTNEWS_SINGLETON_RESCUE", "1") != "0"


#: 頻出の名前の共有を候補にする本文の近さの下限 (2026-10-02 の測定: 0.80 で 14 日 34 組承認・
#: 目視 30 組で誤り 0。0.85 は誤りが変わらず候補が 1/3 になるだけ)
FREQUENT_ENTITY_MIN_COS = 0.80


def cve_gate_enabled() -> bool:
    """主題の CVE が食い違う事象どうしを統合しない (既定 OFF、EVENTNEWS_MERGE_CVE_GATE=1)。"""
    return os.environ.get("EVENTNEWS_MERGE_CVE_GATE", "0") == "1"


def bulletin_bridge_gate_enabled() -> bool:
    """一括の勧告を CVE 結合の橋にしない (既定 OFF、EVENTNEWS_MERGE_BULLETIN_BRIDGE_GATE=1)。"""
    return os.environ.get("EVENTNEWS_MERGE_BULLETIN_BRIDGE_GATE", "0") == "1"


#: 勧告のハブへの吸収の関門 (2026-11-11、``eventnews.hub_split``)。0 / shadow (既定) / 1
HUB_SPLIT_FLAG = "EVENTNEWS_MERGE_HUB_SPLIT"
HUB_SPLIT_OFF = "0"
HUB_SPLIT_SHADOW = "shadow"
HUB_SPLIT_ON = "1"


def hub_split_mode() -> str:
    """``EVENTNEWS_MERGE_HUB_SPLIT`` の解釈。未設定・読めない値は shadow (止めない側)。"""
    raw = os.environ.get(HUB_SPLIT_FLAG, HUB_SPLIT_SHADOW).strip().lower()
    if raw in ("1", "on", "true"):
        return HUB_SPLIT_ON
    if raw in ("0", "off", "false"):
        return HUB_SPLIT_OFF
    return HUB_SPLIT_SHADOW


#: I-5 / I-6 の旗 (``_tri_flag`` 経由で読むため ``*_ENV`` 定数で registry の走査に載せる)
CLOSURE_RECHECK_ENV = "EVENTNEWS_MERGE_CLOSURE_RECHECK"
HUB_RESCUE_BLOCK_ENV = "EVENTNEWS_MERGE_HUB_RESCUE_BLOCK"


def _tri_flag(name: str) -> str:
    """``0`` / ``shadow`` / ``1`` (未設定・読めない値は 0)。"""
    raw = os.environ.get(name, "0").strip().lower()
    if raw in ("1", "on", "true"):
        return "1"
    return "shadow" if raw == "shadow" else "0"


def closure_recheck_mode() -> str:
    """``EVENTNEWS_MERGE_CLOSURE_RECHECK`` (I-5、2026-11-20): 推移で結んだ群を照合し直す。"""
    return _tri_flag(CLOSURE_RECHECK_ENV)


def hub_rescue_block_mode() -> str:
    """``EVENTNEWS_MERGE_HUB_RESCUE_BLOCK`` (I-6、2026-11-20): ハブへの辺 1 本の救済を止める。"""
    return _tri_flag(HUB_RESCUE_BLOCK_ENV)


def hub_gate_enabled() -> bool:
    """ハブ事象の主題でない CVE を橋にしない (EVENTNEWS_MERGE_HUB_GATE=1)。"""
    return os.environ.get("EVENTNEWS_MERGE_HUB_GATE", "0") == "1"


def report_period_gate_enabled() -> bool:
    """月だけが違う月次レポートどうしを統合しない (EVENTNEWS_MERGE_REPORT_PERIOD_GATE=1)。"""
    return os.environ.get("EVENTNEWS_MERGE_REPORT_PERIOD_GATE", "0") == "1"


def report_periods_of(inputs: MergeInputs) -> dict[str, str] | None:
    if not report_period_gate_enabled():
        return None
    periods = {aid: p for aid, m in inputs.members.items() if (p := report_period(m.title))}
    return periods or None


def frequent_merge_enabled() -> bool:
    """頻出の名前の共有を統合の候補にする (既定 ON)。EVENTNEWS_MERGE_FREQUENT=0 で止める。"""
    return os.environ.get("EVENTNEWS_MERGE_FREQUENT", "1") != "0"


#: 頻出の名前 + 時刻の近さの候補 (2026-11-21、docs/replay_prereg/merge_frequent_recent.md)。
#: 既定は事前登録の最も狭い範囲 (P 0.85・24h)。採った範囲は .env で渡す
FREQUENT_RECENT_ENV = "EVENTNEWS_MERGE_FREQUENT_RECENT"
FREQUENT_RECENT_DEFAULT_GAP_HOURS = 24.0
FREQUENT_RECENT_DEFAULT_MIN_PROBA = 0.85


def frequent_recent_mode() -> str:
    """``0`` (既定 = 従来) / ``shadow`` (記録だけ) / ``1`` (統合に使う)。"""
    return _tri_flag(FREQUENT_RECENT_ENV)


def _float_env(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    try:
        value = float(raw) if raw else default
    except ValueError:
        _log.warning("eventnews_merge_bad_float_env", name=name)
        return default
    return value if value > 0 else default


def frequent_recent_gap() -> timedelta:
    hours = _float_env(f"{FREQUENT_RECENT_ENV}_GAP_HOURS", FREQUENT_RECENT_DEFAULT_GAP_HOURS)
    return timedelta(hours=hours)


def frequent_recent_min_proba() -> float:
    return _float_env(f"{FREQUENT_RECENT_ENV}_MIN_P", FREQUENT_RECENT_DEFAULT_MIN_PROBA)


def real_kind_enabled() -> bool:
    """統合の ML 特徴に種別を実値で渡し、要約埋込の欠けを埋める (EVENTNEWS_MERGE_REAL_KIND=1)。

    既定 OFF = 09-21 の検証時の形 (種別は全件 "other"・欠けた要約埋込は本文 cos で代用)。
    pair ML の学習時は種別も要約埋込も実値だったので、戻すと学習時の分布に近づく。
    """
    return os.environ.get(REAL_KIND_ENV, "0") == "1"


def kind_of(member: MemberArticle, use_real_kind: bool) -> str:
    """ML に渡す種別。未分類・無効は学習時の退避先 "other"。"""
    if not use_real_kind:
        return "other"
    return member.kind or "other"


def max_gap() -> timedelta | None:
    """統合の辺に許す記事対の時間差の上限。0 は無制限 (None)、不正な値は既定。"""
    raw = os.environ.get(MAX_GAP_ENV, str(DEFAULT_MAX_GAP_DAYS)).strip()
    days = int(raw) if raw.isdigit() else DEFAULT_MAX_GAP_DAYS
    return timedelta(days=days) if days > 0 else None


def embed_fill_cap() -> int:
    raw = os.environ.get(EMBED_FILL_CAP_ENV, str(DEFAULT_EMBED_FILL_CAP)).strip()
    return int(raw) if raw.isdigit() and int(raw) > 0 else DEFAULT_EMBED_FILL_CAP


#: 1 経路の計画では意味を持たない設定 (flags_json の値は今の設定のままで、適用していない)。
#: 頻出の名前・単独事象の救済・辺の本数・時刻の近さの経路・種別の実値は今の ML の経路の仕組み。
ONE_PATH_NOT_APPLIED = (
    "frequent",
    "singleton_rescue",
    "min_edges",
    "frequent_recent",
    "real_kind",
    "hub_rescue_block",
)


def merge_flag_snapshot(*, one_path_applied: bool = False) -> dict[str, object]:
    """この回の統合の判定を左右した設定 (判断記録の ``flags_json`` に残す)。"""
    gap = max_gap()
    snapshot: dict[str, object] = {
        "cve_gate": cve_gate_enabled(),
        "bulletin_bridge_gate": bulletin_bridge_gate_enabled(),
        "hub_gate": hub_gate_enabled(),
        "report_period_gate": report_period_gate_enabled(),
        "frequent": frequent_merge_enabled(),
        "singleton_rescue": singleton_rescue_enabled(),
        "real_kind": real_kind_enabled(),
        "max_gap_days": None if gap is None else gap.days,
        "min_edges": MIN_EDGES_BETWEEN_ITEMS,
        "focus_gate": focus_gate_mode(),
        "hub_split": hub_split_mode(),
        "frequent_recent": frequent_recent_mode(),
    }
    if one_path_applied:  # 旗 1 で 1 経路の計画を使った回だけ (0・shadow は鍵を足さない)
        snapshot["one_path"] = "1"
        snapshot["one_path_not_applied"] = list(ONE_PATH_NOT_APPLIED)
    return snapshot
