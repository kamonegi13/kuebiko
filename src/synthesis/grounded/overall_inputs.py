"""状況総括の「総括」(旗 SYNTHESIS_OVERALL_ASSESSMENT) の入力をコードで数える (決定論・純粋関数)。

設計: docs/synthesis_overall_assessment.md §3。LLM は総括の 2〜4 文だけを書き、数・名前・増減は
すべてここで決めた値から取る (関門は ``overall_gates``)。

- 期間ごとの「写し」(``WindowSnapshot``) = 動いた事案の件数を 地域 × 種別 / S3 / 日本 で数えたもの
  と、期間の根拠に現れた主体・手口の鍵。今期と前期間を同じ関数で作る。
- 件数の比較 (``CountDelta``) は最小件数の決まりを通ったものだけを「増加・減少」と呼ぶ。
  差が小さい・件数が少ない・前期間の長さが違う (日次の朝は 6.5 時間分) ものは傾向と呼ばない。
- 主体・手口の新規 / 再出現は、直前の期間に無く、直近 K 期間にも無い (新規) か有った (再出現)。
- 常設の問い (= 真の PIR) の動きは期間の終わり時点の改訂だけで数える (後の改訂を混ぜない)。
**記事の件数・言及量は使わない** (CLAUDE.md §7)。数えるのは事案 (同じ事象の判定を畳んだ単位)。
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal
from zoneinfo import ZoneInfo

from src.assessment.name_relevance import entity_names, normalize_name
from src.storage.repo_judgment_attrs import JudgmentAttrs
from src.synthesis.grounded.estimate import KeyJudgment
from src.synthesis.grounded.pattern_case import PatternCase, first_full_sentence
from src.synthesis.grounded.patterns import (
    KIND_LABEL,
    REGION_UNKNOWN,
    PatternPlan,
    moved_case_keys,
    region_label,
)

#: 「増加・減少」と呼ぶ最小の決まり: 大きい方が TREND_MIN_BASE 件以上、差が TREND_MIN_DIFF 件以上、
#: 比が TREND_MIN_RATIO 倍以上 (小さい方が 0 なら比は問わない)
TREND_MIN_BASE = 3
TREND_MIN_DIFF = 2
TREND_MIN_RATIO = 1.5
#: 今期の動いた事案がこれ未満なら「件数が少ない」(全体の確度は中確度まで)
SMALL_SAMPLE_CASES = 5
#: 前期間と今期の集計の長さ (時間) の比がこれ未満なら件数を比べない
COMPARABLE_HOURS_RATIO = 0.67
#: 前期間・今期のどちらかがこれ未満 (時間) の不完全な窓は件数を比べない
MIN_COMPARABLE_HOURS: Mapping[str, float] = {"daily": 16.0, "weekly": 120.0}
#: 国が判明している事案の割合が前後でこれ以上ずれたら、地域別の増減を比べない
REGION_SHARE_GAP: Final = 0.20
#: 新規 / 再出現を判定するために遡る期間の数
HISTORY_WINDOWS: Mapping[str, int] = {"daily": 7, "weekly": 4, "monthly": 3}
DEFAULT_HISTORY_WINDOWS = 4
PERIOD_LENGTH: Mapping[str, timedelta] = {"daily": timedelta(days=1), "weekly": timedelta(days=7)}
#: プロンプトに渡す新規 / 再出現の上限 (分類ごと)・S3 と日本の事案の例・常設の問いの上限
ENTITIES_MAX = 5
CASES_MAX = 5
STANDING_MAX = 6
ACTOR_TYPES = ("actor", "malware_family", "campaign")
VECTOR_LINK_TYPES = ("cve",)
TECHNIQUE_PREFIX = "technique"
PRODUCT_PREFIX = "product"
#: 常設の問いの「答えが動いた」改訂 (pir_brief と同じ)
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
CONF_JA: Mapping[str, str] = {"high": "高確度", "moderate": "中確度", "low": "低確度"}
_CONF_RANK: Mapping[str, int] = {"low": 0, "moderate": 1, "high": 2}
_RANK_CONF = ("low", "moderate", "high")
_JST = ZoneInfo("Asia/Tokyo")

Direction = Literal["up", "down", "flat", "none"]


@dataclass(frozen=True)
class WindowSnapshot:
    """1 期間の写し (件数と主体・手口の鍵)。"""

    period_start: datetime
    period_end: datetime
    total: int
    s3: int
    japan: int
    key_counts: tuple[tuple[str, int], ...] = ()
    entities: frozenset[str] = frozenset()
    claim_text: str = ""
    known_country: int = 0

    @property
    def hours(self) -> float:
        return max((self.period_end - self.period_start).total_seconds() / 3600, 0.0)

    def count(self, key: str) -> int:
        return dict(self.key_counts).get(key, 0)


@dataclass(frozen=True)
class CountDelta:
    label: str
    current: int
    previous: int | None
    direction: Direction
    is_trend: bool

    @property
    def word(self) -> str:
        if self.previous is None:
            return "比べない"
        if self.is_trend:
            return "増加" if self.direction == "up" else "減少"
        return "同数" if self.current == self.previous else "差は小さい"


@dataclass(frozen=True)
class EntityChange:
    category: Literal["actor", "vector"]
    key: str
    label: str
    status: Literal["new", "returning"]


@dataclass(frozen=True)
class StandingMove:
    question: str
    move: str
    reason: str
    confidence: str
    answer: str

    @property
    def japan(self) -> bool:
        return "日本" in self.question


@dataclass(frozen=True)
class PatternLine:
    label: str
    count: int
    s3: int
    region: str = ""


@dataclass(frozen=True)
class OverallInputs:
    period_type: str
    period_label: str
    #: 前期間の記録があり、集計の長さがそろうか
    comparable: bool
    previous_note: str
    history_windows: int
    total: CountDelta
    keys: tuple[CountDelta, ...]
    s3: CountDelta
    japan: CountDelta
    patterns: tuple[PatternLine, ...]
    s3_cases: tuple[str, ...]
    japan_cases: tuple[str, ...]
    #: 今期の日本の事案のうち S3 の数 (題の一覧は上限で切るので別に数える)
    japan_s3: int
    entities: tuple[EntityChange, ...]
    standing: tuple[StandingMove, ...]
    standing_total: int
    confidence: str
    small_sample: bool
    #: 題だけでなく要旨・手口・製品を添えた 1 行明細 (プロンプトと裏付け用。空可)
    s3_details: tuple[str, ...] = ()
    japan_details: tuple[str, ...] = ()

    @property
    def deltas(self) -> tuple[CountDelta, ...]:
        return (self.total, *self.keys, self.s3, self.japan)

    @property
    def has_trend(self) -> bool:
        return any(d.is_trend for d in self.deltas)

    def trend_directions(self) -> frozenset[str]:
        return frozenset(d.direction for d in self.deltas if d.is_trend)


def key_label(region: str, kind: str) -> str:
    return region_label(region, KIND_LABEL[kind])


def region_comparable(cur: WindowSnapshot, prev: WindowSnapshot | None) -> bool:
    """国が判明している割合の差が ``REGION_SHARE_GAP`` 未満なら地域別の比較を許す。"""
    if prev is None or cur.total == 0 or prev.total == 0:
        return False
    return abs(cur.known_country / cur.total - prev.known_country / prev.total) < REGION_SHARE_GAP


def _entity_keys(
    links: frozenset[str], techniques: frozenset[str], products: frozenset[str]
) -> set[str]:
    keys = {
        k
        for k in links
        if k.split(":", 1)[0] in (*ACTOR_TYPES, *VECTOR_LINK_TYPES) and entity_names([k])
    }
    keys |= {f"{TECHNIQUE_PREFIX}:{t}" for t in techniques}
    keys |= {f"{PRODUCT_PREFIX}:{p}" for p in products if p.strip()}
    return keys


def case_entities(case: PatternCase) -> set[str]:
    return _entity_keys(case.links, case.techniques, case.products)


def snapshot(
    judgments: Sequence[KeyJudgment],
    attrs: Mapping[str, JudgmentAttrs],
    *,
    period_start: datetime,
    period_end: datetime,
) -> WindowSnapshot:
    """期間の判定と属性 → 写し。主体・手口は期間の全判定 (継続中も含む) の根拠から集める。"""
    cases = moved_case_keys(judgments, attrs)
    keys = Counter(key_label(region, kind) for _, region, kind in cases if kind is not None)
    entities: set[str] = set()
    for a in attrs.values():
        entities |= _entity_keys(a.links, a.techniques, a.products)
    return WindowSnapshot(
        period_start=period_start,
        period_end=period_end,
        total=len(cases),
        s3=sum(c.is_s3 for c, _, _ in cases),
        japan=sum(c.is_japan for c, _, _ in cases),
        key_counts=tuple(sorted(keys.items())),
        entities=frozenset(entities),
        claim_text="\n".join(j.claim for j in judgments if j.claim),
        known_country=sum(c.is_japan or c.has_country for c, _, _ in cases),
    )


def classify(label: str, current: int, previous: int | None) -> CountDelta:
    """最小件数の決まりで増減を判定する。決まりを通らない差は傾向と呼ばない。"""
    if previous is None:
        return CountDelta(label, current, None, "none", False)
    diff = current - previous
    big, small = max(current, previous), min(current, previous)
    direction: Direction = "up" if diff > 0 else "down" if diff < 0 else "flat"
    is_trend = (
        abs(diff) >= TREND_MIN_DIFF
        and big >= TREND_MIN_BASE
        and (small == 0 or big / small >= TREND_MIN_RATIO)
    )
    return CountDelta(label, current, previous, direction if is_trend else "flat", is_trend)


def comparable_previous(
    current: WindowSnapshot, history: Sequence[WindowSnapshot], period_type: str
) -> tuple[WindowSnapshot | None, str]:
    """直前の期間の写しと、比べられないときの理由 (表示用)。"""
    if not history:
        return None, "前期間の記録が無いため比べない"
    prev = history[0]
    step = PERIOD_LENGTH.get(period_type)
    if step is not None and prev.period_start != current.period_start - step:
        return None, "直前の期間の記録が無いため比べない"
    hours = sorted((prev.hours, current.hours))
    if hours[1] > 0 and hours[0] / hours[1] < COMPARABLE_HOURS_RATIO:
        return None, (
            f"集計の長さが違う (前期間 {prev.hours:.0f} 時間・今期 {current.hours:.0f} 時間)"
            " ため比べない"
        )
    min_hours = MIN_COMPARABLE_HOURS.get(period_type)
    if min_hours is not None and (prev.hours < min_hours or current.hours < min_hours):
        return None, (
            f"集計が短い (前期間 {prev.hours:.0f} 時間・今期 {current.hours:.0f} 時間) ため比べない"
        )
    day = prev.period_start.astimezone(_JST).date().isoformat()
    return prev, f"前期間 = {day} からの {prev.hours:.0f} 時間分"


def _ordered_cases(plan: PatternPlan) -> list[PatternCase]:
    return sorted(plan.all_cases(), key=lambda c: (-c.weight, c.rank))


def _entity_label(
    key: str,
    technique_names: Mapping[str, str],
    actor_names: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    kind, value = key.split(":", 1)
    if kind == TECHNIQUE_PREFIX:
        return "vector", f"{value} {technique_names.get(value, '')}".strip()
    if kind in ACTOR_TYPES:
        names = actor_names or {}
        display = names.get(value) or names.get(value.lower()) or value
        return "actor", display
    return "vector", value


def _norm_entity_id(key: str) -> str:
    kind, _, value = key.partition(":")
    norm = normalize_name(value) or value.lower()
    ns = "actor" if kind in ACTOR_TYPES else kind
    return f"{ns}:{norm}"


def _mentioned_in_claims(label: str, text: str) -> bool:
    """判定本文に同じエンティティ名が既に現れていれば True (表記ゆれ・未リンク対策)。"""
    token = label.strip()
    if len(token) < 3 or not text:
        return False
    if token.isascii():
        pat = rf"(?<![A-Za-z0-9]){re.escape(token)}(?![A-Za-z0-9])"
        return re.search(pat, text, re.I) is not None
    return token.lower() in text.lower()


def entity_changes(
    plan: PatternPlan,
    history: Sequence[WindowSnapshot],
    technique_names: Mapping[str, str],
    actor_names: Mapping[str, str] | None = None,
) -> tuple[EntityChange, ...]:
    """今期の動いた事案の主体・手口のうち、直前の期間に無いもの (新規 / 再出現)。重い事案の順。"""
    if not history:
        return ()
    prev_norm = {_norm_entity_id(k) for k in history[0].entities}
    earlier_norm = {_norm_entity_id(k) for h in history[1:] for k in h.entities}
    prev_claims = history[0].claim_text
    earlier_claims = "\n".join(h.claim_text for h in history[1:] if h.claim_text)
    seen_norm: set[str] = set()
    out: list[EntityChange] = []
    per_cat: Counter[str] = Counter()
    for case in _ordered_cases(plan):
        # 大文字を含む表記を先に採用する (bravox / BravoX の重複を統合しつつ可読表記を優先)
        for key in sorted(case_entities(case), key=lambda k: (k == k.lower(), k)):
            nid = _norm_entity_id(key)
            if nid in seen_norm or nid in prev_norm:
                continue
            cat, label = _entity_label(key, technique_names, actor_names)
            if cat == "actor" and _mentioned_in_claims(label, prev_claims):
                seen_norm.add(nid)
                continue
            seen_norm.add(nid)
            if per_cat[cat] >= ENTITIES_MAX:
                continue
            per_cat[cat] += 1
            seen_earlier = nid in earlier_norm or (
                cat == "actor" and _mentioned_in_claims(label, earlier_claims)
            )
            status: Literal["new", "returning"] = "returning" if seen_earlier else "new"
            out.append(EntityChange(cat, key, label, status))  # type: ignore[arg-type]
    # 主体 (アクター・マルウェア・キャンペーン) を先に、手口・製品を後に (各内は重い事案の順)
    return tuple(sorted(out, key=lambda e: e.category != "actor"))


def _parse(raw: object) -> datetime | None:
    try:
        ts = datetime.fromisoformat(str(raw or "").replace(" ", "T"))
    except ValueError:
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


def _card_move(card: Mapping[str, Any], since: datetime, until: datetime) -> StandingMove | None:
    """期間 (since, until] の改訂のうち最新の「動き」。文言だけの改訂は数えない。"""
    revs = sorted(
        (r for r in card.get("trajectory") or [] if isinstance(r, Mapping)),
        key=lambda r: int(r.get("rev") or 0),
    )
    found: Mapping[str, Any] | None = None
    prev: Mapping[str, Any] | None = None
    latest_in_time: Mapping[str, Any] | None = None
    for rev in revs:
        at = _parse(rev.get("at"))
        if at is None or at > until:
            break
        latest_in_time = rev
        wording_only = (
            str(rev.get("delta_type")) == "claim_revised"
            and prev is not None
            and bool(rev.get("claim_head"))
            and rev.get("claim_head") == prev.get("claim_head")
        )
        if str(rev.get("delta_type")) in MOVED_DELTAS and at > since and not wording_only:
            found = rev
        prev = rev
    if found is None or latest_in_time is None:
        return None
    from src.digest.pir_brief import Move

    return StandingMove(
        question=str(card.get("question") or ""),
        move=Move(at="", delta_type=str(found.get("delta_type")), reason="").label,
        reason=first_full_sentence(str(found.get("reason") or "")),
        confidence=CONF_JA.get(str(latest_in_time.get("confidence")), ""),
        answer=str(latest_in_time.get("claim_head") or ""),
    )


def standing_moves(
    cards: Sequence[Mapping[str, Any]], *, since: datetime, until: datetime
) -> tuple[tuple[StandingMove, ...], int]:
    """常設の問いの posture カード → (期間に答えが動いた問い, 評価済みの問いの数)。"""
    assessed = [c for c in cards if c.get("assessed")]
    moves = [m for c in assessed if (m := _card_move(c, since, until)) is not None]
    return tuple(moves[:STANDING_MAX]), len(assessed)


def overall_confidence(plan: PatternPlan, *, small_sample: bool) -> str:
    """全体の確度 = 動いた事案の確度の中央値 (下側)。件数が少なければ中確度まで。"""
    ranks = sorted(_CONF_RANK.get(c.confidence, 0) for c in plan.all_cases())
    if not ranks:
        return CONF_JA["low"]
    rank = ranks[(len(ranks) - 1) // 2]
    if small_sample:
        rank = min(rank, _CONF_RANK["moderate"])
    return CONF_JA[_RANK_CONF[rank]]


_DETAIL_CLAIM_MAX = 180
_DETAIL_EXTRAS_MAX = 3


def _case_detail_line(case: PatternCase, technique_names: Mapping[str, str]) -> str:
    """題に claim 第 1 文・製品・手口名を添えた 1 行明細 (件数比較は含めない)。"""
    parts: list[str] = [case.title]
    claim_head = first_full_sentence(case.claims[0]) if case.claims else ""
    if claim_head and claim_head not in case.title and case.title not in claim_head:
        snippet = claim_head[:_DETAIL_CLAIM_MAX].rstrip()
        if len(claim_head) > _DETAIL_CLAIM_MAX:
            snippet += "…"
        parts.append(snippet)
    extras: list[str] = []
    for prod in sorted(case.products)[:_DETAIL_EXTRAS_MAX]:
        if prod.strip():
            extras.append(prod.strip())
    for tech in sorted(case.techniques)[:_DETAIL_EXTRAS_MAX]:
        tname = technique_names.get(tech, "").strip()
        if tname:
            extras.append(tname)
    if extras:
        parts.append(f"関係: {' / '.join(extras[:_DETAIL_EXTRAS_MAX])}")
    return " — ".join(parts)


def build_overall_inputs(
    *,
    plan: PatternPlan,
    current: WindowSnapshot,
    history: Sequence[WindowSnapshot],
    standing: Sequence[StandingMove],
    standing_total: int,
    period_type: str,
    period_label: str,
    technique_names: Mapping[str, str] | None = None,
    actor_names: Mapping[str, str] | None = None,
) -> OverallInputs:
    prev, note = comparable_previous(current, history, period_type)
    reg_prev = prev if region_comparable(current, prev) else None
    unknown_labels = {key_label(REGION_UNKNOWN, k) for k in KIND_LABEL}
    prev_keys = {k for k, _ in prev.key_counts} if prev else set()
    keys = sorted(({k for k, _ in current.key_counts} | prev_keys) - unknown_labels)
    ordered = _ordered_cases(plan)
    small = current.total < SMALL_SAMPLE_CASES
    tnames = technique_names or {}
    s3_list = [c for c in ordered if c.is_s3][:CASES_MAX]
    jp_list = [c for c in ordered if c.is_japan][:CASES_MAX]
    return OverallInputs(
        period_type=period_type,
        period_label=period_label,
        comparable=prev is not None,
        previous_note=note,
        history_windows=len(history),
        total=classify("動いた事案の総数", current.total, prev.total if prev else None),
        keys=tuple(
            classify(k, current.count(k), reg_prev.count(k) if reg_prev else None) for k in keys
        ),
        s3=classify("深刻度 S3 の事案", current.s3, prev.s3 if prev else None),
        japan=classify("日本の事案", current.japan, reg_prev.japan if reg_prev else None),
        patterns=tuple(
            PatternLine(region_label(p.region, p.kind_label), p.count, p.s3_count, p.region)
            for p in plan.patterns
        ),
        s3_cases=tuple(c.title for c in s3_list),
        japan_cases=tuple(c.title for c in jp_list),
        japan_s3=sum(c.is_s3 and c.is_japan for c in ordered),
        entities=entity_changes(plan, history, tnames, actor_names),
        standing=tuple(standing),
        standing_total=standing_total,
        confidence=overall_confidence(plan, small_sample=small),
        small_sample=small,
        s3_details=tuple(_case_detail_line(c, tnames) for c in s3_list),
        japan_details=tuple(_case_detail_line(c, tnames) for c in jp_list),
    )


__all__ = [
    "CountDelta",
    "EntityChange",
    "OverallInputs",
    "PatternLine",
    "StandingMove",
    "WindowSnapshot",
    "build_overall_inputs",
    "classify",
    "comparable_previous",
    "entity_changes",
    "overall_confidence",
    "snapshot",
    "standing_moves",
]
