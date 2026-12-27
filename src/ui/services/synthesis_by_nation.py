"""状況総括 (status_synthesis) の判定と関連事案を国別に構造化して返すサービス (脅威状況 段 2)。

現況の文章は国別に分かれていないため、次の SSoT 情報で国 (``cn``/``kp``/``ru``/``ir`` +
``cross``) へ決定的に振り分ける:

1. **判定 (``tradecraft.grounded_estimate.judgments``)**:
   - 台帳 ``SituationStore`` の ``anchors`` (``nation:CN`` 等)
   - ``STANDING_SEEDS`` の ``nation``
   - 根拠記事 (``evidence[*].article_id``) の ``article_entities``
     (``involved_country`` と、辞書ゲート済み国家系 ``actor`` → ``state_nation_map``)
2. **関連事案 (``axes_evidence``)**:
   - 根拠記事 (``article_ids``) の ``article_entities`` (上と同じ)
   - 記事 ID が無い / entity で国が決まらない場合のみ、見出し・要約の国名別名
     (``countries.yaml`` の表示名・長さ 2 以上の別名) で補助照合
3. いずれの注視 4 カ国にも当たらない項目は ``cross`` (横断) に入れる。
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from src.assessment.standing import STANDING_SEEDS
from src.cti.threat_actor_doctrine import STATE_NATIONS
from src.cti.vocab_sets import ADVERSARY_NATIONS
from src.logging_config import get_logger

_log = get_logger(__name__)

FOCUS_ORDER: tuple[str, ...] = ("cn", "kp", "ru", "ir")
assert frozenset(FOCUS_ORDER) == ADVERSARY_NATIONS
_NATION_META: dict[str, tuple[str, str]] = {
    "cn": ("CN", "中国"),
    "kp": ("KP", "北朝鮮"),
    "ru": ("RU", "ロシア"),
    "ir": ("IR", "イラン"),
    "cross": ("", "横断"),
}
_DEFAULT_ALIASES: dict[str, tuple[str, ...]] = {
    "cn": ("中国", "CN"),
    "kp": ("北朝鮮", "DPRK", "KP"),
    "ru": ("ロシア", "RU"),
    "ir": ("イラン", "IR"),
}
_SEED_NATION: dict[str, str] = {s.situation_id: s.nation for s in STANDING_SEEDS}
_MAX_EVENTS_PER_NATION = 12
_VALID_PERIODS = frozenset({"daily", "weekly", "monthly"})


@dataclass(frozen=True)
class _Maps:
    actor_nation: Mapping[str, str]
    aliases: Mapping[str, tuple[str, ...]]


def _load_maps() -> _Maps:
    """actor 辞書と国別別名を読む (テストでは差し替え可)。"""
    from src.cti.actor_normalizer import load_actor_aliases
    from src.cti.threat_actor_doctrine import state_nation_map

    actors = load_actor_aliases().actors
    actor_nation: dict[str, str] = {}
    for aid, nat in state_nation_map(actors).items():
        if nat in STATE_NATIONS:
            actor_nation[aid.lower()] = nat
    for actor in actors:
        nat = (actor.nation or "").strip().lower()
        if nat not in STATE_NATIONS:
            continue
        if actor.id.lower() not in actor_nation:
            continue
        actor_nation.setdefault(actor.canonical.lower(), nat)
        for alias in actor.aliases:
            actor_nation.setdefault(alias.lower(), nat)
    aliases: dict[str, tuple[str, ...]] = dict(_DEFAULT_ALIASES)
    try:
        import yaml

        from src.ui.services.geo_cyber_map import _COUNTRIES_YAML

        raw = yaml.safe_load(_COUNTRIES_YAML.read_text(encoding="utf-8")) or {}
        table = raw.get("countries", raw) if isinstance(raw, dict) else {}
        for code in FOCUS_ORDER:
            iso = code.upper()
            entry = table.get(iso) if isinstance(table, dict) else None
            if not isinstance(entry, dict):
                continue
            cand = [str(entry.get("ja") or ""), *(str(a) for a in (entry.get("aliases") or []))]
            cleaned = tuple(dict.fromkeys(x.strip() for x in cand if len(x.strip()) >= 2))
            if cleaned:
                aliases[code] = cleaned
    except Exception as e:  # noqa: BLE001 — 既定の別名で継続する
        _log.warning("synthesis_by_nation_aliases_fallback", error=type(e).__name__)
    return _Maps(actor_nation=actor_nation, aliases=aliases)


def _nations_from_entity_keys(keys: set[str], actor_nation: Mapping[str, str]) -> set[str]:
    out: set[str] = set()
    for k in keys:
        etype, sep, val = k.partition(":")
        if not sep:
            continue
        if etype == "involved_country":
            low = val.strip().lower()
            if low in STATE_NATIONS:
                out.add(low)
        elif etype == "actor":
            nat = actor_nation.get(val.strip().lower())
            if nat in STATE_NATIONS:
                out.add(nat)
    return out


def _nations_from_anchors(anchors: Sequence[str]) -> set[str]:
    out: set[str] = set()
    for a in anchors:
        etype, sep, val = str(a).partition(":")
        if sep and etype == "nation":
            low = val.strip().lower()
            if low in STATE_NATIONS:
                out.add(low)
    return out


def _nations_from_text(text: str, aliases: Mapping[str, tuple[str, ...]]) -> set[str]:
    out: set[str] = set()
    for code in FOCUS_ORDER:
        if any(alias in text for alias in aliases.get(code, ())):
            out.add(code)
    return out


def _collect_article_ids(
    judgments: Sequence[dict[str, Any]], axes_evidence: Mapping[str, Sequence[dict[str, Any]]]
) -> list[str]:
    ids: set[str] = set()
    for j in judgments:
        for ev in j.get("evidence") or []:
            if isinstance(ev, dict) and ev.get("article_id"):
                ids.add(str(ev["article_id"]))
    for entries in axes_evidence.values():
        for ent in entries:
            if isinstance(ent, dict):
                for aid in ent.get("article_ids") or []:
                    if aid:
                        ids.add(str(aid))
    return sorted(ids)


def _safe_json_dict(raw: Any) -> dict[str, Any]:
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, dict) else {}
    except (json.JSONDecodeError, ValueError):
        return {}


def _judgment_payload(
    j: dict[str, Any], *, matched_via: str, ledger_now: dict[str, Any] | None
) -> dict[str, Any]:
    raw_ev = j.get("evidence")
    evidence: list[Any] = raw_ev if isinstance(raw_ev, list) else []
    payload: dict[str, Any] = {
        "id": str(j.get("id") or ""),
        "claim": str(j.get("claim") or ""),
        "domain": str(j.get("domain") or ""),
        "leading_hypothesis": str(j.get("leading_hypothesis") or ""),
        "confidence": str(j.get("confidence") or ""),
        "confidence_basis": str(j.get("confidence_basis") or ""),
        "evidence_count": len(evidence),
        "indicators": [str(x) for x in (j.get("indicators") or []) if x],
        "missing_evidence": [str(x) for x in (j.get("missing_evidence") or []) if x],
        "matched_via": matched_via,
    }
    if ledger_now is not None:
        payload["ledger_now"] = ledger_now
    return payload


def _read_situation_meta(store: Any, sid: str) -> tuple[tuple[str, ...], dict[str, Any] | None]:
    if store is None or not sid.startswith("s-"):
        return (), None
    try:
        row = store.get_situation(sid)
        anchors = tuple(row.anchors) if row is not None else ()
        rev = store.latest_revision(sid)
        if rev is None:
            return anchors, None
        return anchors, {
            "rev": rev.rev,
            "leading_hypothesis": rev.leading_hypothesis,
            "confidence": rev.confidence,
            "updated_at": rev.created_at,
        }
    except Exception as e:  # noqa: BLE001 — 台帳参照の失敗で API 全体を落とさない
        _log.warning("synthesis_by_nation_store_failed", situation_id=sid, error=type(e).__name__)
        return (), None


def _empty_buckets() -> dict[str, dict[str, Any]]:
    return {
        key: {
            "iso": _NATION_META[key][0],
            "label": _NATION_META[key][1],
            "judgments": [],
            "events": [],
        }
        for key in (*FOCUS_ORDER, "cross")
    }


_MIN_EVIDENCE_SHARE = 0.4


def _count_evidence_nations(
    evidence: Sequence[Any],
    entity_map: Mapping[str, set[str]],
    actor_nation: Mapping[str, str],
) -> tuple[dict[str, int], dict[str, int]]:
    """根拠記事ごとに ``actor`` 帰属と ``involved_country`` 言及を別集計する。"""
    actor_counts: dict[str, int] = {}
    country_counts: dict[str, int] = {}
    for ev in evidence:
        if not isinstance(ev, dict) or not ev.get("article_id"):
            continue
        keys = entity_map.get(str(ev["article_id"]), set())
        seen_actor: set[str] = set()
        seen_country: set[str] = set()
        for k in keys:
            etype, sep, val = k.partition(":")
            if not sep:
                continue
            if etype == "actor":
                nat = actor_nation.get(val.strip().lower())
                if nat in STATE_NATIONS:
                    seen_actor.add(nat)
            elif etype == "involved_country":
                low = val.strip().lower()
                if low in STATE_NATIONS:
                    seen_country.add(low)
        for nat in seen_actor:
            actor_counts[nat] = actor_counts.get(nat, 0) + 1
        for nat in seen_country:
            country_counts[nat] = country_counts.get(nat, 0) + 1
    return actor_counts, country_counts


def _dominant_nations(
    counts: Mapping[str, int], *, min_share: float = _MIN_EVIDENCE_SHARE
) -> list[str]:
    """出現割合が閾値以上の主帰属国だけ返す (多国言及のばらまきを防止)。"""
    total = sum(counts.values())
    if total <= 0:
        return []
    return sorted(nat for nat, cnt in counts.items() if cnt / total >= min_share)


def _classify_judgment(
    j: dict[str, Any],
    *,
    sid: str,
    anchors: Sequence[str],
    entity_map: Mapping[str, set[str]],
    actor_nation: Mapping[str, str],
) -> tuple[list[str], str]:
    hits = _nations_from_anchors(anchors)
    if sid in _SEED_NATION:
        hits.add(_SEED_NATION[sid])
    if hits:
        return sorted(hits), "anchor"
    raw_ev = j.get("evidence")
    evidence: Sequence[Any] = raw_ev if isinstance(raw_ev, list) else ()
    actor_counts, country_counts = _count_evidence_nations(evidence, entity_map, actor_nation)
    # actor 帰属を優先 (記事内で他国に言及しただけの誤混入を避ける)
    primary = _dominant_nations(actor_counts) if actor_counts else _dominant_nations(country_counts)
    if primary:
        return primary, "evidence"
    return ["cross"], "none"


def _classify_event(
    ev: dict[str, Any],
    *,
    entity_map: Mapping[str, set[str]],
    maps: _Maps,
) -> tuple[list[str], str]:
    ev_hits: set[str] = set()
    for aid in ev.get("article_ids") or []:
        if aid:
            ev_hits |= _nations_from_entity_keys(entity_map.get(str(aid), set()), maps.actor_nation)
    if ev_hits:
        return sorted(ev_hits), "evidence"
    text_hits = _nations_from_text(
        f"{ev.get('label') or ''} {ev.get('summary') or ''}", maps.aliases
    )
    if text_hits:
        return sorted(text_hits), "text"
    return ["cross"], "none"


def _place_events(
    buckets: dict[str, dict[str, Any]],
    axes_evidence: Mapping[str, Sequence[dict[str, Any]]],
    *,
    entity_map: Mapping[str, set[str]],
    maps: _Maps,
) -> None:
    seen: dict[str, set[tuple[str, str]]] = {k: set() for k in buckets}
    for axis, entries in axes_evidence.items():
        for ent in entries:
            if not isinstance(ent, dict):
                continue
            label = str(ent.get("label") or "")
            summary = str(ent.get("summary") or "")
            targets, via = _classify_event(ent, entity_map=entity_map, maps=maps)
            for key in targets:
                dedup = (label, summary)
                if dedup in seen[key] or len(buckets[key]["events"]) >= _MAX_EVENTS_PER_NATION:
                    continue
                seen[key].add(dedup)
                buckets[key]["events"].append(
                    {
                        "axis": str(axis),
                        "label": label,
                        "summary": summary,
                        "article_ids": [str(a) for a in (ent.get("article_ids") or []) if a],
                        "matched_via": via,
                    }
                )


def structure_synthesis_by_nation(
    latest: Any,
    *,
    period_type: str,
    repo: Any,
    store: Any = None,
    maps: _Maps | None = None,
) -> dict[str, Any]:
    """``latest`` (``SynthesisRecord``) を国別の構造化 dict へ変換する (純粋寄り)。"""
    axes_raw = _safe_json_dict(getattr(latest, "axes_evidence", None))
    axes_evidence = {k: v for k, v in axes_raw.items() if isinstance(v, list)}
    tradecraft = _safe_json_dict(getattr(latest, "tradecraft", None))
    ge = tradecraft.get("grounded_estimate")
    raw_judgments = ge.get("judgments") if isinstance(ge, dict) else None
    judgments = [j for j in (raw_judgments or []) if isinstance(j, dict)]

    all_aids = _collect_article_ids(judgments, axes_evidence)
    entity_map = (
        repo.entity_keys_for_articles(all_aids, types=("involved_country", "actor"))
        if all_aids and repo is not None
        else {}
    )
    resolved_maps = maps if maps is not None else _load_maps()
    buckets = _empty_buckets()

    for j in judgments:
        sid = str(j.get("id") or "")
        anchors, ledger_now = _read_situation_meta(store, sid)
        if ledger_now is not None:
            ledger_now = {
                **ledger_now,
                "differs": bool(
                    ledger_now["leading_hypothesis"] != j.get("leading_hypothesis")
                    or ledger_now["confidence"] != j.get("confidence")
                ),
            }
        targets, via = _classify_judgment(
            j,
            sid=sid,
            anchors=anchors,
            entity_map=entity_map,
            actor_nation=resolved_maps.actor_nation,
        )
        payload = _judgment_payload(j, matched_via=via, ledger_now=ledger_now)
        for key in targets:
            buckets[key]["judgments"].append(payload)

    _place_events(buckets, axes_evidence, entity_map=entity_map, maps=resolved_maps)
    latest_payload: dict[str, Any] = {
        "headline": str(getattr(latest, "headline", "") or ""),
        "chain_section": str(getattr(latest, "chain_section", "") or ""),
        "spillover_section": str(getattr(latest, "spillover_section", "") or ""),
        "period_start": latest.period_start.isoformat(),
        "period_end": latest.period_end.isoformat(),
        "generated_at": latest.generated_at.isoformat(),
        "article_count": int(getattr(latest, "article_count", 0) or 0),
        "llm_model": str(getattr(latest, "llm_model", "") or ""),
    }
    overall_raw = tradecraft.get("overall_assessment")
    if isinstance(overall_raw, dict):
        latest_payload["overall"] = overall_raw
    return {
        "period_type": period_type,
        "has_data": True,
        "latest": latest_payload,
        "nations": buckets,
    }


def build_synthesis_by_nation(
    repo: Any, *, period_type: str = "weekly", store: Any = None
) -> dict[str, Any]:
    """DB から最新 ``status_synthesis`` を読んで国別に構造化して返す。"""
    norm_period = period_type if period_type in _VALID_PERIODS else "weekly"
    latest = repo.get_latest_synthesis(period_type=norm_period)
    if latest is None:
        return {"period_type": norm_period, "has_data": False, "nations": _empty_buckets()}
    if store is None:
        try:
            from src.assessment.situation_store import SituationStore

            store = SituationStore()
        except Exception as e:  # noqa: BLE001 — 台帳が使えなくても evidence 経由で分類する
            _log.warning("synthesis_by_nation_store_unavailable", error=type(e).__name__)
    return structure_synthesis_by_nation(latest, period_type=norm_period, repo=repo, store=store)


__all__ = [
    "FOCUS_ORDER",
    "build_synthesis_by_nation",
    "structure_synthesis_by_nation",
]
