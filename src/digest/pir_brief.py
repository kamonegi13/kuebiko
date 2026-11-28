"""PIR ブリーフ — 常設の問いへの「いまの答え」を朝ブリーフに載せる (段D、2026-09-29)。

SIR (状況総括・事象ニュース) は「窓の中で何が届いたか」= 流れを語る。PIR ブリーフは
「決まった問いへの答えが、いまどうなっているか」= 状態を語る。読み手は毎朝同じ問いを
同じ順で読み、**動いた問いだけ理由つきで読み、動かない問いは 1 行で鮮度を確かめる**。

- 冒頭は「本日、N 問中 M 問の答えが動いた」。静穏日に 0 問と明示できることが要件
  (「静か≠安全」— 古いことでなく、古いと分からないことが危険)
- 「動いた」= 直近 ``window_hours`` の改訂のうち delta が動きの種類のもの。最新の改訂だけを
  見ると (a) 6 日前の更新がいつまでも「動いた」に数えられ、(b) 朝の拡大のあと夜に「継続」で
  上書きされた問いを取りこぼす (実データで両方あった)
- 決定論・LLM 呼出なし。データ源は ``build_standing_posture`` (問いの面 API と同じ射影)

設計: docs/pir_brief_design.md。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from src.vocab.registry import get_vocabulary

#: 「答えが動いた」と見なす delta (継続・収束の予告・未追跡は動いていない)。
MOVED_DELTAS = frozenset(
    {
        "opened",
        "hypothesis_flip",
        "strengthened",
        "weakened",
        "escalated",
        "reopened",
        "claim_revised",
    }
)
DEFAULT_WINDOW_HOURS = 24
_CONF_JA: dict[str, str] = {"high": "高確度", "moderate": "中確度", "low": "低確度"}
#: 動かない問いの 1 行で答えを切る長さ (全文は Web の問いの面で読む)。
_STILL_CLAIM_CHARS = 60
_COMPACT_CLAIM_CHARS = 90
_SEP = "━━━━━━━━━━"


@dataclass(frozen=True)
class Move:
    """窓の中の 1 回の動き。"""

    at: str
    delta_type: str
    reason: str
    #: 窓の中で同じ種類・同じ理由の改訂が重なった回数 (毎時の再評価が同じ理由で
    #: 改訂を重ねる — 3 行並べても情報は増えない)
    count: int = 1

    @property
    def label(self) -> str:
        vocab = get_vocabulary("delta_type")
        return vocab.label_for(self.delta_type) if vocab else self.delta_type


@dataclass(frozen=True)
class QuestionStatus:
    situation_id: str
    question: str
    claim: str
    confidence: str
    moves: tuple[Move, ...]
    fired_indicators: tuple[str, ...]
    missing_evidence: tuple[str, ...]
    days_since_evidence: int | None
    open_indicators: int
    #: 最新の改訂が「見立てだけ動いて結論文は未改訂」— 文面が前回の見立てのまま
    claim_unrevised: bool = False

    @property
    def confidence_label(self) -> str:
        return _CONF_JA.get(self.confidence, self.confidence)


@dataclass(frozen=True)
class PirBrief:
    total: int
    moved: tuple[QuestionStatus, ...]
    still: tuple[QuestionStatus, ...]
    unassessed: int
    window_hours: int


def _parse_ts(raw: object) -> datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        ts = datetime.fromisoformat(text.replace(" ", "T"))
    except ValueError:
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


_ID_TOKEN = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")


def _labelize(text: str) -> str:
    """理由の文にある仮説の内部 id (``trend_worsening`` 等) を日本語の表示名へ。

    台帳は delta_note に「見立て trend_worsening→trend_flat」と id のまま書く。生の enum を
    読み手に見せない (UI 文言規約)。辞書に無い語はそのまま残す。
    """
    from src.synthesis.grounded.hypotheses import get_hypothesis

    def one(m: re.Match[str]) -> str:
        hyp = get_hypothesis(m.group(0))
        return hyp.label if hyp else m.group(0)

    return _ID_TOKEN.sub(one, text)


def _wording_only(rev: dict[str, Any], prev: dict[str, Any] | None) -> bool:
    """``claim_revised`` で答えの第 1 文が前の改訂と同じ = 文言 (根拠の差し替え) だけの改訂。

    出力監査 11-28 P10: 常設の問いの 2 週間の動き 16 件中 14 件が claim_revised で、多くは
    第 2 文の「最近の関連報告」の差し替えだった。前の改訂が窓に無い・第 1 文が無いときは
    従来どおり動いたに数える。
    """
    if str(rev.get("delta_type") or "") != "claim_revised" or prev is None:
        return False
    head, before = rev.get("claim_head"), prev.get("claim_head")
    return bool(head) and head == before


def _moves_in_window(card: dict[str, Any], since: datetime) -> tuple[Move, ...]:
    moves: list[Move] = []
    earlier: dict[str, Any] | None = None
    for rev in card.get("trajectory") or []:
        delta = str(rev.get("delta_type") or "")
        at = _parse_ts(rev.get("at"))
        wording_only = _wording_only(rev, earlier)
        earlier = rev
        if delta not in MOVED_DELTAS or at is None or at < since or wording_only:
            continue
        reason = _labelize(str(rev.get("reason") or rev.get("note") or "").strip())
        moves.append(Move(at=str(rev.get("at")), delta_type=delta, reason=reason))
    # 新しい順 (読み手は最新の動きから読む)。同じ種類・同じ理由は最新の 1 件にまとめる
    merged: dict[tuple[str, str], Move] = {}
    for m in reversed(moves):
        key = (m.delta_type, m.reason)
        prev = merged.get(key)
        merged[key] = replace(prev, count=prev.count + 1) if prev else m
    return tuple(merged.values())


#: 台帳 (stateful._delta_note) が見立て反転で結論文が前回と同一のときに付ける注記。
UNREVISED_CLAIM_MARKER = "結論文は未改訂"
CLAIM_UNREVISED_NOTICE = "※ 見立ては変わったが、この文面は前回の見立てのまま (書き直し待ち)"


def _latest_claim_unrevised(card: dict[str, Any]) -> bool:
    revs = [r for r in card.get("trajectory") or [] if isinstance(r, dict)]
    if not revs:
        return False
    latest = max(revs, key=lambda r: int(r.get("rev") or 0))
    return UNREVISED_CLAIM_MARKER in str(latest.get("note") or "")


def _status(card: dict[str, Any], since: datetime, now: datetime) -> QuestionStatus:
    last = _parse_ts(card.get("last_evidence_at"))
    return QuestionStatus(
        situation_id=str(card.get("situation_id") or ""),
        question=str(card.get("question") or ""),
        claim=str(card.get("claim") or "").strip(),
        confidence=str(card.get("confidence") or ""),
        moves=_moves_in_window(card, since),
        fired_indicators=tuple(str(x) for x in card.get("fired_indicators") or []),
        missing_evidence=tuple(str(x) for x in card.get("missing_evidence") or []),
        days_since_evidence=max((now - last).days, 0) if last else None,
        open_indicators=sum(
            1 for i in card.get("indicators") or [] if str(i.get("status")) == "open"
        ),
        claim_unrevised=_latest_claim_unrevised(card),
    )


def build_pir_brief(
    cards: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    window_hours: int = DEFAULT_WINDOW_HOURS,
) -> PirBrief:
    """posture カード列 → PIR ブリーフ (純粋関数)。問いの順は入力順を保つ。"""
    now = now or datetime.now(UTC)
    since = now - timedelta(hours=window_hours)
    assessed = [c for c in cards if c.get("assessed")]
    statuses = [_status(c, since, now) for c in assessed]
    return PirBrief(
        total=len(cards),
        moved=tuple(s for s in statuses if s.moves),
        still=tuple(s for s in statuses if not s.moves),
        unassessed=len(cards) - len(assessed),
        window_hours=window_hours,
    )


def headline(brief: PirBrief) -> str:
    """冒頭の 1 行。"""
    text = f"本日、{brief.total} 問中 {len(brief.moved)} 問の答えが動いた"
    if brief.unassessed:
        text += f" (未評価 {brief.unassessed} 問)"
    return text


def _freshness(s: QuestionStatus) -> str:
    if s.days_since_evidence is None:
        return "証拠の日付不明"
    if s.days_since_evidence == 0:
        return "証拠は本日"
    return f"最後の証拠から {s.days_since_evidence} 日"


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _format_moved(s: QuestionStatus) -> list[str]:
    lines = [f"▶ {s.question}", f"  答え ({s.confidence_label}): {s.claim}"]
    if s.claim_unrevised:
        lines.append(f"  {CLAIM_UNREVISED_NOTICE}")
    for m in s.moves:
        times = f" (24 時間で {m.count} 回)" if m.count > 1 else ""
        lines.append(f"  {m.label}: {m.reason}{times}" if m.reason else f"  {m.label}{times}")
    if s.fired_indicators:
        lines.append(f"  観測された指標: {' / '.join(s.fired_indicators)}")
    if s.missing_evidence:
        lines.append(f"  まだ分からないこと: {s.missing_evidence[0]}")
    return lines


def _format_still(s: QuestionStatus) -> str:
    unrevised = " ※前回の見立てのまま" if s.claim_unrevised else ""
    return (
        f"・{s.question} — {_clip(s.claim, _STILL_CLAIM_CHARS)} ({s.confidence_label}・"
        f"{_freshness(s)}・待っている指標 {s.open_indicators}){unrevised}"
    )


def format_pir_brief_full(brief: PirBrief) -> str:
    """Web の日次ブリーフ (全文) 用。問いが 1 つも無ければ空文字。"""
    if brief.total == 0:
        return ""
    lines = ["■ PIR ブリーフ (常設の問いへの答え)", headline(brief)]
    for s in brief.moved:
        lines += ["", *_format_moved(s)]
    if brief.still:
        lines += ["", "動いていない問い:"]
        lines += [_format_still(s) for s in brief.still]
    return "\n".join(lines)


def format_pir_brief_compact(brief: PirBrief) -> str:
    """Discord の要点用。動いた問いだけを 1 行ずつ (動かない問いは Web で)。"""
    if brief.total == 0:
        return ""
    lines = [f"**PIR** {headline(brief)}"]
    for s in brief.moved:
        move = s.moves[0]
        why = f" — {move.reason}" if move.reason else ""
        lines.append(f"・{s.question}: {move.label}{why}")
        lines.append(f"　→ {_clip(s.claim, _COMPACT_CLAIM_CHARS)} ({s.confidence_label})")
        if s.claim_unrevised:
            lines.append(f"　{CLAIM_UNREVISED_NOTICE}")
    return "\n".join(lines)


def _status_payload(s: QuestionStatus) -> dict[str, Any]:
    return {
        "situation_id": s.situation_id,
        "question": s.question,
        "claim": s.claim,
        "confidence": s.confidence,
        "moves": [
            {
                "at": m.at,
                "delta_type": m.delta_type,
                "label": m.label,
                "reason": m.reason,
                "count": m.count,
            }
            for m in s.moves
        ],
        "fired_indicators": list(s.fired_indicators),
        "missing_evidence": list(s.missing_evidence),
        "days_since_evidence": s.days_since_evidence,
        "open_indicators": s.open_indicators,
        "claim_unrevised": s.claim_unrevised,
    }


def pir_brief_payload(brief: PirBrief) -> dict[str, Any]:
    """Web 構造描画用の payload (daily_briefs.payload["pir_brief"])。"""
    return {
        "headline": headline(brief),
        "total": brief.total,
        "moved_count": len(brief.moved),
        "unassessed": brief.unassessed,
        "window_hours": brief.window_hours,
        "moved": [_status_payload(s) for s in brief.moved],
        "still": [_status_payload(s) for s in brief.still],
    }


def collect_pir_brief(*, now: datetime | None = None) -> PirBrief:
    """DB から常設の問いを読んでブリーフを組む (朝ブリーフの runner 用)。"""
    from src.ui.services.standing_posture import build_standing_posture

    return build_pir_brief(build_standing_posture(now=now), now=now)


__all__ = [
    "MOVED_DELTAS",
    "Move",
    "PirBrief",
    "QuestionStatus",
    "build_pir_brief",
    "collect_pir_brief",
    "format_pir_brief_compact",
    "format_pir_brief_full",
    "headline",
    "pir_brief_payload",
]
