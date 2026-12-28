"""CT-03 事象ニュースの古い人数と日付なし但し書きの決定論内容関門 (M13)。"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal

from src.content_gates.spec import CheckHit, CheckSpec
from src.eventnews.models import EventNewsDraft

_JST = timezone(timedelta(hours=9))

CountClass = Literal["dead", "injured", "missing", "detained"]

MIN_NEWER = timedelta(hours=12)
CAVEAT_AGE = timedelta(hours=24)

_CLASS_LABELS_JA: dict[CountClass, str] = {
    "dead": "死者",
    "injured": "負傷者",
    "missing": "行方不明者",
    "detained": "拘束者",
}

_NUMBER_WORDS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(rf"\b{word}\b", re.IGNORECASE), str(num))
    for word, num in (
        ("twenty", 20),
        ("nineteen", 19),
        ("eighteen", 18),
        ("seventeen", 17),
        ("sixteen", 16),
        ("fifteen", 15),
        ("fourteen", 14),
        ("thirteen", 13),
        ("twelve", 12),
        ("eleven", 11),
        ("ten", 10),
        ("nine", 9),
        ("eight", 8),
        ("seven", 7),
        ("six", 6),
        ("five", 5),
        ("four", 4),
        ("three", 3),
        ("two", 2),
    )
)

_N = r"(\d{1,3}(?:,\d{3})+|\d+)"
_EN_FILLER = r"(?:people |civilians |others |persons |were |have been |been |are )*"
_CLASS_PATTERNS: dict[CountClass, tuple[re.Pattern[str], ...]] = {
    "dead": (
        re.compile(rf"(?:死者|死亡|犠牲)[^0-9。、\n]{{0,6}}{_N}\s*(?:人|名)"),
        re.compile(rf"{_N}\s*(?:人|名)(?:以上|超)?(?:が|の)?(?:死者|死亡|犠牲)"),
        re.compile(
            rf"(?<![\d.,-]){_N}\s+{_EN_FILLER}(?:killed|dead|deaths?|died)\b",
            re.IGNORECASE,
        ),
        re.compile(
            rf"\b(?:killed|killing|death toll[^.\n]{{0,20}}?)\s+(?:at least |to |of )*{_N}\b"
            r"(?!\s*(?:%|percent|km|miles|hours|days|years|,\d))",
            re.IGNORECASE,
        ),
    ),
    "injured": (
        re.compile(rf"(?:負傷|けが)[^0-9。、\n]{{0,6}}{_N}\s*(?:人|名)"),
        re.compile(rf"{_N}\s*(?:人|名)(?:以上|超)?(?:が|の)?(?:負傷|けが)"),
        re.compile(
            rf"(?<![\d.,-]){_N}\s+{_EN_FILLER}(?:injured|wounded|injuries)\b",
            re.IGNORECASE,
        ),
    ),
    "missing": (
        re.compile(rf"(?:行方不明)[^0-9。、\n]{{0,6}}{_N}\s*(?:人|名)"),
        re.compile(rf"{_N}\s*(?:人|名)(?:以上|超)?(?:が|の)?(?:行方不明)"),
        re.compile(
            rf"(?<![\d.,-]){_N}\s+{_EN_FILLER}(?:missing)\b",
            re.IGNORECASE,
        ),
    ),
    "detained": (
        re.compile(rf"(?:拘束|逮捕)[^0-9。、\n]{{0,6}}{_N}\s*(?:人|名)"),
        re.compile(rf"{_N}\s*(?:人|名)(?:以上|超)?(?:が|の)?(?:拘束|逮捕)"),
        re.compile(
            rf"(?<![\d.,-]){_N}\s+{_EN_FILLER}(?:arrested|detained)\b",
            re.IGNORECASE,
        ),
    ),
}

_UNSETTLED = re.compile(
    r"未確認|確認されていない|確認できていない|公表していない|明らかにしていない|"
    r"明らかになっていない|不明|調査中|調査を(?:続け|進め)|開示していない|特定されていない"
)
_HAS_DATE = re.compile(r"\d{1,2}\s*月\s*\d{1,2}\s*日|時点")

SPEC_COUNT_SUPERSEDE = CheckSpec(
    name="event_count_supersede",
    product="event_news",
    fields=("headline", "bluf", "key_points"),
    failure="superseded",
    compares="主張の人数と、各記事の人数・時刻",
    action="rewrite",
    mode_env="EVENTNEWS_COUNT_SUPERSEDE",
    where="src.eventnews.runner:_generate_version",
    checker="src.content_gates.event_supersede:count_supersede_hits",
    lexical="死亡・負傷・不明・拘束の 4 種、日英 — 公的な発表が数える区分だけ。固有名詞が無い",
)

SPEC_CAVEAT_ASOF = CheckSpec(
    name="event_caveat_asof",
    product="event_news",
    fields=("caveats",),
    failure="superseded",
    compares="但し書きの出典の時刻と、最新の記事の時刻",
    action="prefix",
    mode_env="EVENTNEWS_CAVEAT_ASOF",
    where="src.eventnews.runner:_generate_version",
    checker="src.content_gates.event_supersede:caveat_asof_hits",
    lexical="「未確認・調査中」型の 12 語 — 但し書きの文型。動きが日時の前置きだけで害が小さい",
)


@dataclass(frozen=True)
class DatedText:
    """プロンプトの記事番号・錨時刻・根拠テキストの 3 点組。"""

    index: int
    anchor_ts: datetime
    text: str


@dataclass(frozen=True)
class SupersedeFinding:
    """古い人数 1 件の検出詳細 (CheckHit + 書き直し用メタ)。"""

    hit: CheckHit
    count_class: CountClass
    old_value: int
    old_ts: datetime
    new_value: int
    new_ts: datetime
    new_index: int


def _normalize_number_words(text: str) -> str:
    out = text
    for pat, repl in _NUMBER_WORDS:
        out = pat.sub(repl, out)
    return out


def casualty_counts(text: str) -> dict[CountClass, frozenset[int]]:
    """テキスト中の死傷・行方不明・拘束の人数を区分ごとに抽出する。"""
    if not text:
        return {k: frozenset() for k in _CLASS_PATTERNS}
    norm = _normalize_number_words(text)
    out: dict[CountClass, frozenset[int]] = {}
    for cls, patterns in _CLASS_PATTERNS.items():
        vals: set[int] = set()
        for pat in patterns:
            for m in pat.finditer(norm):
                raw = m.group(1).replace(",", "")
                try:
                    n = int(raw)
                except ValueError:
                    continue
                if n <= 0 or 1990 <= n <= 2030 or n >= 100_000:
                    continue
                vals.add(n)
        out[cls] = frozenset(vals)
    return out


def _detect_supersede(
    draft: EventNewsDraft,
    sources: Sequence[DatedText],
) -> list[SupersedeFinding]:
    if not sources:
        return []
    src_counts = [(s, casualty_counts(s.text)) for s in sources]
    fields: list[tuple[str, str]] = [
        ("headline", draft.headline),
        ("bluf", draft.bluf),
        *((f"key_points[{i}]", kp) for i, kp in enumerate(draft.key_points)),
    ]
    findings: list[SupersedeFinding] = []
    for fname, ftext in fields:
        if not ftext:
            continue
        fcounts = casualty_counts(ftext)
        for cls, vals in fcounts.items():
            if not vals:
                continue
            v = max(vals)
            matching_ts = [s.anchor_ts for s, sc in src_counts if v in sc[cls]]
            if not matching_ts:
                continue
            t0 = max(matching_ts)
            newer_candidates: list[tuple[int, datetime, int]] = []
            for s, sc in src_counts:
                if s.anchor_ts < t0 + MIN_NEWER or not sc[cls]:
                    continue
                max_s = max(sc[cls])
                if max_s > v:
                    newer_candidates.append((max_s, s.anchor_ts, s.index))
            if not newer_candidates:
                continue
            v1, t1, idx1 = max(newer_candidates)
            hit = CheckHit(
                field_name=fname,
                rule=f"count_superseded:{cls}",
                before=ftext,
                after=None,
                detail=f"{cls}:{v}->{v1} src=[{idx1}]",
            )
            findings.append(
                SupersedeFinding(
                    hit=hit,
                    count_class=cls,
                    old_value=v,
                    old_ts=t0,
                    new_value=v1,
                    new_ts=t1,
                    new_index=idx1,
                )
            )
    return findings


def count_supersede_hits(
    draft: EventNewsDraft,
    sources: Sequence[DatedText],
) -> list[CheckHit]:
    """見出し・BLUF・要点の古い人数を検出して CheckHit 一覧を返す。"""
    return [f.hit for f in _detect_supersede(draft, sources)]


def supersede_rewrite_hints(
    draft: EventNewsDraft,
    sources: Sequence[DatedText],
) -> tuple[list[CheckHit], list[str]]:
    """古い人数の当たりと、書き直しプロンプトに足す指示行を返す。"""
    findings = _detect_supersede(draft, sources)
    hits = [f.hit for f in findings]
    hints: list[str] = []
    seen_hints: set[tuple[CountClass, int, int, int]] = set()
    for f in findings:
        key = (f.count_class, f.old_value, f.new_value, f.new_index)
        if key in seen_hints:
            continue
        seen_hints.add(key)
        t0_jst = f.old_ts.astimezone(_JST)
        t1_jst = f.new_ts.astimezone(_JST)
        label = _CLASS_LABELS_JA[f.count_class]
        hints.append(
            f"「{label} {f.old_value} 人」は {t0_jst.month}月{t0_jst.day}日 時点の数です。"
            f"{t1_jst.month}月{t1_jst.day}日 の記事 [{f.new_index}] は"
            f" {f.new_value} 人としています。"
            "見出し・BLUF・要点は新しい数を使い、古い数を書くときは時点を付けてください。"
        )
    return hits, hints


def apply_count_supersede_drop(
    draft: EventNewsDraft,
    hits: Sequence[CheckHit],
) -> tuple[EventNewsDraft, list[CheckHit], list[CheckHit]]:
    """書き直し後も残った古い人数を落とす (要点=行drop、BLUF=文drop、見出し=維持)。

    返り値: ``(更新後 draft, 適用した hits, 適用しなかった hits (見出し))``
    """
    if not hits:
        return draft, [], []
    drop_kp_indices: set[int] = set()
    bluf_classes: set[CountClass] = set()
    applied_hits: list[CheckHit] = []
    unapplied_hits: list[CheckHit] = []

    for hit in hits:
        if hit.field_name == "headline":
            unapplied_hits.append(hit)
        elif hit.field_name == "bluf":
            cls_name = hit.rule.split(":", 1)[-1]
            if cls_name == "dead":
                bluf_classes.add("dead")
            elif cls_name == "injured":
                bluf_classes.add("injured")
            elif cls_name == "missing":
                bluf_classes.add("missing")
            elif cls_name == "detained":
                bluf_classes.add("detained")
            applied_hits.append(hit)
        elif hit.field_name.startswith("key_points[") and hit.field_name.endswith("]"):
            with contextlib.suppress(ValueError):
                drop_kp_indices.add(int(hit.field_name[len("key_points[") : -1]))
            applied_hits.append(hit)

    new_kps = [kp for i, kp in enumerate(draft.key_points) if i not in drop_kp_indices]
    new_bluf = draft.bluf
    if bluf_classes and draft.bluf:
        parts = draft.bluf.split("。")
        kept_parts: list[str] = []
        for idx, part in enumerate(parts):
            if not part and idx == len(parts) - 1:
                continue
            cc = casualty_counts(part)
            if any(cc[c] for c in bluf_classes):
                continue
            kept_parts.append(part)
        if kept_parts:
            rebuilt = "。".join(kept_parts)
            if draft.bluf.endswith("。") and not rebuilt.endswith("。"):
                rebuilt += "。"
            new_bluf = rebuilt
        else:
            new_bluf = ""

    updated = draft.model_copy(update={"key_points": new_kps, "bluf": new_bluf})
    return updated, applied_hits, unapplied_hits


def caveat_asof_hits(
    draft: EventNewsDraft,
    sources: Sequence[DatedText],
) -> list[CheckHit]:
    """最新の記事より 24 時間以上古い出典の未確定但し書きに日時前置きを付ける。"""
    if not sources or not draft.caveats:
        return []
    by_idx = {s.index: s for s in sources}
    newest_ts = max(s.anchor_ts for s in sources)
    hits: list[CheckHit] = []
    for i, cav in enumerate(draft.caveats):
        src = by_idx.get(cav.source_index)
        if src is None:
            continue
        age = newest_ts - src.anchor_ts
        if age < CAVEAT_AGE:
            continue
        if not _UNSETTLED.search(cav.text) or _HAS_DATE.search(cav.text):
            continue
        jst = src.anchor_ts.astimezone(_JST)
        after = f"{jst.month}月{jst.day}日の記事の時点では、{cav.text}"
        hits.append(
            CheckHit(
                field_name=f"caveats[{i}]",
                rule="caveat_asof",
                before=cav.text,
                after=after,
                detail=f"src=[{cav.source_index}] age_h={int(age.total_seconds() // 3600)}",
            )
        )
    return hits


def apply_caveat_asof(
    draft: EventNewsDraft,
    hits: Sequence[CheckHit],
) -> EventNewsDraft:
    """caveat_asof_hits の after を但し書きへ反映する (StoredFactItem の追加欄を保持)。"""
    if not hits:
        return draft
    by_idx: dict[int, str] = {}
    for hit in hits:
        if hit.after and hit.field_name.startswith("caveats[") and hit.field_name.endswith("]"):
            try:
                by_idx[int(hit.field_name[len("caveats[") : -1])] = hit.after
            except ValueError:
                continue
    if not by_idx:
        return draft
    new_caveats = [
        cav.model_copy(update={"text": by_idx[i]}) if i in by_idx else cav
        for i, cav in enumerate(draft.caveats)
    ]
    return draft.model_copy(update={"caveats": new_caveats})
