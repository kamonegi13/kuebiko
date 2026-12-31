"""レーン A1〜A4 / B 決定論判定器 & 10 戦域分類器 (Phase 1-13 / 1-14a)。

SSoT: ``config/cti/lanes_and_theatres.yaml``。
- 全記事に対し LLM 0 呼出で ``lanes``・``reason_tags``・``theatre``・``priority_rank``・
  ``eager_translate`` を算出する。
- ASCII 語彙は単語境界正規表現 (``\\b...\\b``) で照合し、``pla``→``plant`` や
  ``nato``→``senator`` の部分一致誤爆を構造的に防止する。
- 日次 UI 上限 (``daily_ui_cap``) と超過件数 (折りたたみ・A3 溢れ監視用) もここで提供する。
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from src.pipeline.geo_rescue_cues import geo_cue_reasons

_REPO_ROOT = Path(__file__).resolve().parents[2]
LANES_CONFIG_PATH = _REPO_ROOT / "config/cti/lanes_and_theatres.yaml"

#: 先行翻訳・速報優先の配信済チャンネル
PUSHED_CHANNELS: frozenset[str] = frozenset({"alert", "vuln", "japan_watch", "brief"})
_GEO_MIL_CATEGORIES: frozenset[str] = frozenset(
    {"geopolitical", "policy", "threat_actor", "apt", "espionage", "military"}
)


@dataclass(frozen=True)
class TheatreSpec:
    id: str
    label_ja: str
    patterns: tuple[re.Pattern[str], ...]
    countries: frozenset[str]


@dataclass(frozen=True)
class LaneConfig:
    daily_caps: Mapping[str, int]
    theatres: tuple[TheatreSpec, ...]
    valid_theatre_ids: frozenset[str]


@dataclass(frozen=True)
class LaneArticleInput:
    """レーン・戦域判定に必要な最小の決定論入力。"""

    title: str
    summary: str = ""
    feed_title: str = ""
    category: str = ""
    importance: str = ""
    posted_channel: str = ""
    routing_severity: str = ""
    routing_jp: str = ""
    victim_country_iso: str = ""
    involved_countries: frozenset[str] = frozenset()
    cves: frozenset[str] = frozenset()
    exploitation: str = ""
    confirmation: str = ""
    pmesii_m: bool = False
    pir_ids: tuple[str, ...] = ()
    epss_high_recent: bool = False
    epss_spike: bool = False
    watchlist_hits: tuple[str, ...] = ()


@dataclass(frozen=True)
class LaneClassification:
    """1 記事のレーン・戦域・先行翻訳対象判定結果。"""

    lanes: tuple[str, ...]
    reason_tags: tuple[str, ...]
    theatre: str
    subject_country_iso: str | None
    priority_rank: int
    eager_translate: bool

    def to_lanes_json(self) -> str:
        """``articles.lanes_json`` へ永続化するコンパクト JSON。"""
        return json.dumps(
            {
                "lanes": list(self.lanes),
                "tags": list(self.reason_tags),
                "rank": self.priority_rank,
                "eager_translate": self.eager_translate,
            },
            ensure_ascii=False,
        )


@dataclass(frozen=True)
class LaneCapSlice:
    """日次上限適用後の表示リストと超過件数。"""

    lane: str
    cap: int
    visible: tuple[Any, ...]
    overflow_count: int
    total_count: int


def _kw_pattern(kw: str) -> re.Pattern[str]:
    escaped = re.escape(kw)
    if kw.isascii():
        return re.compile(rf"\b{escaped}\b", re.IGNORECASE)
    return re.compile(escaped)


@lru_cache(maxsize=2)
def load_lane_config(path: Path = LANES_CONFIG_PATH) -> LaneConfig:
    """``config/cti/lanes_and_theatres.yaml`` を読み込みコンパイル済定義を返す。"""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    caps = {str(k): int(v["daily_ui_cap"]) for k, v in raw["lanes"].items()}
    theatres: list[TheatreSpec] = []
    for t in raw["theatres"]:
        tid = str(t["id"])
        pats = tuple(_kw_pattern(str(k)) for k in t.get("keywords", ()) if str(k).strip())
        ctries = frozenset(str(c).upper() for c in t.get("countries", ()) if str(c).strip())
        theatres.append(
            TheatreSpec(
                id=tid,
                label_ja=str(t.get("label_ja") or tid),
                patterns=pats,
                countries=ctries,
            )
        )
    return LaneConfig(
        daily_caps=caps,
        theatres=tuple(theatres),
        valid_theatre_ids=frozenset(t.id for t in theatres),
    )


def classify_theatre(
    title: str,
    summary: str = "",
    countries: Iterable[str] = (),
    *,
    config: LaneConfig | None = None,
) -> str:
    """10 戦域語彙 (固定 enum) を決定論で判定する。"""
    cfg = config or load_lane_config()
    hay = f"{title} {summary[:500]}"
    best_id = "none"
    best_hits = 0
    for spec in cfg.theatres:
        if spec.id == "none":
            continue
        hits = sum(1 for pat in spec.patterns if pat.search(hay))
        if hits > best_hits:
            best_hits = hits
            best_id = spec.id
    if best_hits > 0:
        return best_id
    ctry_set = {str(c).upper() for c in countries if str(c).strip()}
    for spec in cfg.theatres:
        if spec.id in ("none", "global_transregional"):
            continue
        if ctry_set & spec.countries:
            return spec.id
    return "none"


def classify_article_lanes(
    art: LaneArticleInput,
    *,
    kev_cves: frozenset[str] = frozenset(),
    high_pir_ids: frozenset[str] | None = None,
    config: LaneConfig | None = None,
) -> LaneClassification:
    """1 記事のレーン A1〜A4 / B・理由タグ・戦域・先行翻訳対象を算出する。"""
    lanes: list[str] = []
    tags: list[str] = []
    v_iso = art.victim_country_iso.strip().upper()
    r_jp = art.routing_jp.strip().lower()
    ch = art.posted_channel.strip().lower()
    imp = art.importance.strip().lower()
    cat = art.category.strip().lower()
    r_sev = art.routing_severity.strip().upper()
    conf = art.confirmation.strip().lower()

    # A1: 国内実害・重要インフラ・波及
    if v_iso == "JP" or r_jp in ("affected", "targeted") or ch == "japan_watch":
        lanes.append("A1")
        if conf == "claimed_only" or art.feed_title.strip().lower() == "ransomware.live":
            tags.append("A1:jp_claimed_only")
        else:
            tags.append("A1:jp_harm")

    # A2: 悪用中・KEV・JPCERT 緊急脆弱性・軽量 EPSS・資産ウォッチリスト (Step C / 4B)
    is_kev = bool({c.upper() for c in art.cves} & kev_cves)
    is_jpcert = "jpcert" in art.feed_title.casefold()
    is_itw = art.exploitation.strip().lower() == "in_the_wild"
    has_watchlist = bool(art.watchlist_hits)
    if is_kev or is_jpcert or is_itw or art.epss_spike or art.epss_high_recent or has_watchlist:
        lanes.append("A2")
        if is_kev:
            tags.append("A2:kev")
        elif is_jpcert:
            tags.append("A2:jpcert")
        elif is_itw:
            tags.append("A2:in_the_wild")
        elif has_watchlist:
            tags.append("A2:watchlist")
        elif art.epss_spike:
            tags.append("A2:epss_spike")
        else:
            tags.append("A2:epss_high")

    # A3: 海外軍事・安全保障 & サイバー地政学連関
    has_geo = bool(geo_cue_reasons(art.title, art.summary[:400]))
    if (art.pmesii_m and imp in ("high", "critical")) or (has_geo and cat in _GEO_MIL_CATEGORIES):
        lanes.append("A3")
        tags.append("A3:mil_geo_nexus")

    # A4: 海外大規模事案・新規 TTP
    if imp == "critical" or r_sev == "S3":
        lanes.append("A4")
        tags.append("A4:global_s3")

    # B: 組織固有 PIR/SIR
    if art.pir_ids:
        lanes.append("B")
        for pid in art.pir_ids[:3]:
            tags.append(f"B:{pid}")

    all_countries = set(art.involved_countries)
    if v_iso:
        all_countries.add(v_iso)
    theatre = classify_theatre(art.title, art.summary, all_countries, config=config)
    subject_iso = v_iso or (sorted(all_countries)[0] if len(all_countries) == 1 else None)

    # 優先順位 (小さいほど上位: A1/A2=1, A4=2, A3=3, B=4, none=9)
    if "A1" in lanes or "A2" in lanes:
        rank = 1
    elif "A4" in lanes:
        rank = 2
    elif "A3" in lanes:
        rank = 3
    elif "B" in lanes:
        rank = 4
    else:
        rank = 9

    # Phase 0 実測補正: 配信済または high/critical の高優先枠のみ先行翻訳 (~15-18%)
    has_a = any(ln.startswith("A") for ln in lanes)
    has_high_b = (
        any(pid in high_pir_ids for pid in art.pir_ids)
        if high_pir_ids is not None
        else bool(art.pir_ids)
    )
    eager = ch in PUSHED_CHANNELS or (imp in ("high", "critical") and (has_a or has_high_b))

    return LaneClassification(
        lanes=tuple(lanes),
        reason_tags=tuple(tags),
        theatre=theatre,
        subject_country_iso=subject_iso,
        priority_rank=rank,
        eager_translate=eager,
    )


def apply_daily_lane_cap[T](
    lane: str,
    items: Sequence[T],
    *,
    config: LaneConfig | None = None,
) -> LaneCapSlice:
    """レーン別日次上限を適用し、表示分と超過件数 (折りたたみ・監視用) を返す。"""
    cfg = config or load_lane_config()
    cap = cfg.daily_caps.get(lane, 15)
    visible = tuple(items[:cap])
    overflow = max(0, len(items) - cap)
    return LaneCapSlice(
        lane=lane,
        cap=cap,
        visible=visible,
        overflow_count=overflow,
        total_count=len(items),
    )


__all__ = [
    "LANES_CONFIG_PATH",
    "PUSHED_CHANNELS",
    "LaneArticleInput",
    "LaneCapSlice",
    "LaneClassification",
    "LaneConfig",
    "TheatreSpec",
    "apply_daily_lane_cap",
    "classify_article_lanes",
    "classify_theatre",
    "load_lane_config",
]
