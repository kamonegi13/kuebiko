"""日本への言及・根拠判定の共通 SSoT モジュール (G-11 / KB-0-06)。

v8_gate / revision_grounding / claim_guard (および Stage 1 以降の V11) が
バラバラに持っていた日本判定をここへ集約する。

Stage 0 契約 (H1):
- 旗 ``KB_JAPAN_EVIDENCE`` の既定は ``"0"``。
- ``"0"`` (または ``kb is None``) では現行動作 (``_CJK_RE`` 含む) を 100% 再現し、出力不変を保つ。
- Stage 1 で ``KB_JAPAN_EVIDENCE=1`` かつ ``kb`` が渡されたとき、漢字ヒューリスティックを
  決定論 KB 解決 (``kb.is_japan_entity``) へ切り替える。
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Literal, Protocol

from src.cti.japan_relevance import japan_claim_relevance
from src.cti.nation_gazetteer import nations_in_text
from src.tools import env

#: 入力に日本への言及があるかを見る語彙 (v8_gate IN-02 / V01 gate)。
#: 単独の「国内」は他国の国内事情 (例: トルコ国内) に誤爆するため含めない。
JAPAN_MENTION_RE: re.Pattern[str] = re.compile(r"日本|邦人|Japan|JPCERT|IPA|NISC", re.IGNORECASE)

#: 既定 (KB_JAPAN_EVIDENCE=0) での互換ヒューリスティック (revision_grounding 由来)。
_LEGACY_CJK_RE: re.Pattern[str] = re.compile(r"[ぁ-んァ-ヶ一-龥]")

_KB_JAPAN_EVIDENCE_ENV = "KB_JAPAN_EVIDENCE"
JapanEvidenceMode = Literal["0", "shadow", "1"]


class JapanEntityChecker(Protocol):
    """Stage 1 の KnowledgeResolver が満たす最小プロトコル (循環 import 回避)。"""

    def is_japan_entity(self, raw_name: str) -> bool: ...


def kb_japan_evidence_mode() -> JapanEvidenceMode:
    """``KB_JAPAN_EVIDENCE`` の現在値 (既定 ``"0"``)。未知の値は ``"0"`` へ倒す。"""
    raw = env.flag(_KB_JAPAN_EVIDENCE_ENV, "0").strip().lower()
    if raw == "shadow":
        return "shadow"
    if raw == "1":
        return "1"
    return "0"


def has_japan_mention(text: str) -> bool:
    """``text`` に日本への明示言及 (JAPAN_MENTION_RE) があるか。"""
    return bool(text) and JAPAN_MENTION_RE.search(text) is not None


def claim_has_japan_subject(claim: str, *, kb: JapanEntityChecker | None = None) -> bool:
    """claim が日本を当事者として主題に含むか (claim_guard 共通入口)。"""
    if japan_claim_relevance(claim, ()) == "party":
        return True
    if kb_japan_evidence_mode() == "1" and kb is not None:
        return kb.is_japan_entity(claim)
    return False


def has_japan_link_evidence(
    *,
    claim: str,
    anchors: Iterable[str],
    entity_keys: Iterable[str],
    evidence_text: str,
    jp_keys: frozenset[str],
    evidence_prefix_chars: int,
    kb: JapanEntityChecker | None = None,
) -> bool:
    """証拠・anchor・claim に日本との接点があるか (revision_grounding 共通入口)。

    ``KB_JAPAN_EVIDENCE=0`` (既定) または ``kb is None`` では従来の ``_LEGACY_CJK_RE``
    判定をそのまま再現する。``KB_JAPAN_EVIDENCE=1`` かつ ``kb`` 注入時は、
    ``victim_org:`` anchor の漢字ヒューリスティックを ``kb.is_japan_entity()`` へ置換する。
    """
    anchor_list = list(anchors)
    keys = {*entity_keys, *anchor_list}
    if keys & jp_keys or japan_claim_relevance(claim, keys) != "none":
        return True

    use_kb = kb_japan_evidence_mode() == "1" and kb is not None
    if use_kb and kb is not None:
        for k in anchor_list:
            if k.startswith("victim_org:"):
                org = k.partition(":")[2].strip()
                if org and kb.is_japan_entity(org):
                    return True
    elif any(k.startswith("victim_org:") and _LEGACY_CJK_RE.search(k) for k in anchor_list):
        return True

    return "JP" in nations_in_text(evidence_text[:evidence_prefix_chars])
