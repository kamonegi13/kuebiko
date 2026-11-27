#!/usr/bin/env python3
# ruff: noqa: E501
"""EVAL-S26-SYN の ACH 30 情勢と汎化の腕の記事の集合を凍結する (prereg docs/replay_prereg/s26_eval_syn.md)。

ホストの .venv で、リポジトリの根 (この worktree) から:

    export DATABASE_URL=$(docker exec kuebiko printenv DATABASE_URL | sed -E 's#@[^/]+/#@127.0.0.1:5433/#')
    export LLM_USAGE_LOCAL=0 KUEBIKO_ROOT=$PWD
    /path/to/kuebiko/.venv/bin/python scripts/s26_eval_syn/freeze_sets.py \\
        --out /path/to/kuebiko/data/eval/s26_eval_syn [--supply]

DB は SELECT のみ。乱数種と窓は prereg §2〜§4 の値を下の定数に固定する。
出力: ach30.json (層ごとの順序つき一覧 = 本採用 10 + 予備 10)・gen_questions.json (問い 12 と改訂の区切り)・
gen_evidence.json (問いごとの収穫の全件)・exclusion_article_ids.json (型 D の教師から外す記事の和集合)・manifest.json (sha256)。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from harvest import fetch_candidates, harvest  # noqa: E402

SEED = 20261110
JST = timedelta(hours=9)
# ACH 30 情勢: 改訂の時刻 (revision.created_at) が [10-29 00:00 JST, 11-10 00:00 JST)。
# 10-28 09:43 UTC が s26 の常設の問いの教師 (ach_standing_s25_fin) の最も新しい改訂。
ACH_START = datetime(2026, 10, 28, 15, 0, tzinfo=UTC)
ACH_END = datetime(2026, 11, 9, 15, 0, tzinfo=UTC)
ACH_PER_STRATUM = 10
ACH_RESERVE_PER_STRATUM = 10
STRATA = ("actor", "campaign", "standing")
MAX_NEW_SOURCES = 8  # stateful._MAX_NEW_SOURCES_PER_UPDATE
MAX_PRIOR_EXCERPTS = 5  # incremental._PRIOR_EXCERPTS_MAX
# 汎化の腕: 事象時刻 [09-11 00:00 JST, 11-10 00:00 JST) の 60 日を 20 日ずつ 3 区間 (改訂 1〜3)。
GEN_START = datetime(2026, 9, 10, 15, 0, tzinfo=UTC)
GEN_SEGMENT_DAYS = 20
GEN_SEGMENTS = 3


def _leaf(p: str, op: str, v: Any) -> dict[str, Any]:
    return {"property": p, "op": op, "value": v}


def _both(a: str, b: str) -> list[dict[str, Any]]:
    return [_leaf("involved_country", "in", [a]), _leaf("involved_country", "in", [b])]


_NON_CYBER = ["geopolitical", "policy"]

#: 汎化の腕の問い。型ごとに本採用 3 + 予備 1 (role)。スロットはデータ (§6e)。
GEN_QUESTIONS: list[dict[str, Any]] = [
    # 型 X エスカレーション軌道
    {
        "key": "x-ir-us-cyber",
        "frame_id": "escalation",
        "role": "primary",
        "slots": {"subject": "ir", "counterpart": "US", "stage": "cyber_destructive"},
        "evidence_condition": {
            "all": [
                _leaf("actor_nation", "in", ["ir"]),
                _leaf("involved_country", "in", ["US", "IL"]),
            ]
        },
    },
    {
        "key": "x-ru-ua-cyber",
        "frame_id": "escalation",
        "role": "primary",
        "slots": {"subject": "ru", "counterpart": "UA", "stage": "cyber_destructive"},
        "evidence_condition": {
            "all": [_leaf("actor_nation", "in", ["ru"]), _leaf("involved_country", "in", ["UA"])]
        },
    },
    {
        "key": "x-cn-us-cyber",
        "frame_id": "escalation",
        "role": "primary",
        "slots": {"subject": "cn", "counterpart": "US", "stage": "cyber_destructive"},
        "evidence_condition": {
            "all": [_leaf("actor_nation", "in", ["cn"]), _leaf("involved_country", "in", ["US"])]
        },
    },
    {
        "key": "x-cn-tw-info",
        "frame_id": "escalation",
        "role": "reserve",
        "slots": {"subject": "cn", "counterpart": "TW", "stage": "information"},
        "evidence_condition": {
            "all": [_leaf("actor_nation", "in", ["cn"]), _leaf("involved_country", "in", ["TW"])]
        },
    },
    # 型 P 波及 (直接腕に対象国 = 日本の言及を必ず置く、question_frame の注記)
    {
        "key": "p-us-export-jp",
        "frame_id": "propagation",
        "role": "primary",
        "slots": {
            "origin": "US",
            "policy": "export_control",
            "target_country": "JP",
            "target_scope": "critical_infrastructure",
        },
        "evidence_condition": {"all": [*_both("US", "JP"), _leaf("category", "in", _NON_CYBER)]},
    },
    {
        "key": "p-cn-supply-jp",
        "frame_id": "propagation",
        "role": "primary",
        "slots": {
            "origin": "CN",
            "policy": "supply_chain_compromise",
            "target_country": "JP",
            "target_scope": "critical_infrastructure",
        },
        "evidence_condition": {
            "all": [
                _leaf("actor_nation", "in", ["cn"]),
                {
                    "any": [
                        _leaf("victim_country", "eq", "JP"),
                        _leaf("involved_country", "in", ["JP"]),
                    ]
                },
            ]
        },
    },
    {
        "key": "p-ru-sanction-jp",
        "frame_id": "propagation",
        "role": "primary",
        "slots": {
            "origin": "RU",
            "policy": "sanction",
            "target_country": "JP",
            "target_scope": "energy",
        },
        "evidence_condition": {"all": [*_both("RU", "JP"), _leaf("category", "in", _NON_CYBER)]},
    },
    {
        "key": "p-cn-infra-jp",
        "frame_id": "propagation",
        "role": "reserve",
        "slots": {
            "origin": "CN",
            "policy": "infrastructure_influence",
            "target_country": "JP",
            "target_scope": "critical_infrastructure",
        },
        "evidence_condition": {"all": [*_both("CN", "JP"), _leaf("category", "in", _NON_CYBER)]},
    },
    # 型 S 支援・連携
    {
        "key": "s-kp-ru-military",
        "frame_id": "alignment",
        "role": "primary",
        "slots": {"subject": "KP", "counterpart": "RU", "support": "military_support"},
        "evidence_condition": {"all": _both("KP", "RU")},
    },
    {
        "key": "s-cn-ru-tech",
        "frame_id": "alignment",
        "role": "primary",
        "slots": {"subject": "CN", "counterpart": "RU", "support": "technology_transfer"},
        "evidence_condition": {"all": _both("CN", "RU")},
    },
    {
        "key": "s-ir-ru-military",
        "frame_id": "alignment",
        "role": "primary",
        "slots": {"subject": "IR", "counterpart": "RU", "support": "military_support"},
        "evidence_condition": {"all": _both("IR", "RU")},
    },
    {
        "key": "s-cn-kp-diplomatic",
        "frame_id": "alignment",
        "role": "reserve",
        "slots": {"subject": "CN", "counterpart": "KP", "support": "diplomatic_cover"},
        "evidence_condition": {"all": _both("CN", "KP")},
    },
]
#: 対照 (学習に在る型 A・E・H、本番の問いそのもの。証拠条件は本番の config_store の値を読む)。
CONTROL_SITUATIONS = {
    "presence": "s-standing-prepos-cn",
    "trend": "s-standing-q-f2d6409132cf",
    "threshold": "s-standing-q-a02eafcafa67",
}


def _sha_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _dump(p: Path, obj: Any) -> None:
    p.write_text(
        json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=False) + "\n", encoding="utf-8"
    )


def _iso(ts: Any) -> datetime:
    dt = datetime.fromisoformat(str(ts))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _s26_train_ach_keys() -> tuple[set[str], set[str]]:
    """s26 train の ach / ach_aux 行の meta.key と記事 id。"""
    root = Path("/path/to/kuebiko/data/mlx/dataset_s26")
    keys: set[str] = set()
    ids: set[str] = set()
    for line in (root / "train.jsonl").open(encoding="utf-8"):
        r = json.loads(line)
        head = r["messages"][0]["content"][:20]
        if "[task: ach" not in head:
            continue
        m = r.get("meta") or {}
        if m.get("key"):
            keys.add(str(m["key"]))
        ids |= {str(a) for a in (m.get("article_ids") or [])}
    return keys, ids


def select_ach30() -> tuple[list[dict[str, Any]], Counter[str]]:
    from src.storage.db_backend import connect
    from src.storage.run_history import DEFAULT_DB_PATH

    train_keys, train_ids = _s26_train_ach_keys()
    stats: Counter[str] = Counter()
    conn = connect(DEFAULT_DB_PATH)
    try:
        sits = {
            str(r[0]): (r[1] or r[2])
            for r in conn.execute("SELECT situation_id, track, kind FROM situations").fetchall()
        }
        revs = [
            dict(r)
            for r in conn.execute(
                "SELECT situation_id, rev, created_at FROM situation_revisions ORDER BY situation_id, rev"
            ).fetchall()
        ]
        ev = [
            dict(r)
            for r in conn.execute(
                "SELECT situation_id, article_id, polarity, excerpt, added_at, assessed_at FROM situation_evidence"
                " WHERE weak_at IS NULL"
            ).fetchall()
        ]
    finally:
        conn.close()
    ev_by: dict[str, list[dict[str, Any]]] = {}
    for e in ev:
        e["assessed_at"] = e["assessed_at"] or e["added_at"]
        ev_by.setdefault(str(e["situation_id"]), []).append(e)
    rev_by: dict[str, list[dict[str, Any]]] = {}
    for r in revs:
        rev_by.setdefault(str(r["situation_id"]), []).append(r)
    pool: dict[str, dict[str, list[dict[str, Any]]]] = {s: {} for s in STRATA}
    for sid, rs in sorted(rev_by.items()):
        stratum = sits.get(sid)
        if stratum not in STRATA:
            continue
        for i, r in enumerate(rs):
            t = _iso(r["created_at"])
            if not (ACH_START <= t < ACH_END) or i == 0:
                continue
            stats[f"{stratum}: 窓内の改訂 (prior あり)"] += 1
            prior = rs[i - 1]
            p_at = _iso(prior["created_at"])
            evs = ev_by.get(sid, [])
            window = sorted(
                (e for e in evs if p_at < _iso(e["assessed_at"]) <= t),
                key=lambda e: str(e["added_at"]),
                reverse=True,
            )
            if not window:
                stats[f"{stratum}: 除外 新着なし"] += 1
                continue
            new_ids = [str(e["article_id"]) for e in window[:MAX_NEW_SOURCES]]
            if f"{sid}:r{r['rev']}" in train_keys or set(new_ids) & train_ids:
                stats[f"{stratum}: 除外 s26 train の ACH と記事/改訂を共有"] += 1
                continue
            pe = [e for e in evs if _iso(e["assessed_at"]) <= p_at and e["excerpt"]]
            pe.sort(
                key=lambda e: (
                    0 if e["polarity"] in ("supports", "contradicts") else 1,
                    -_iso(e["assessed_at"]).timestamp(),
                )
            )
            prior_ids = [str(e["article_id"]) for e in pe[:MAX_PRIOR_EXCERPTS]]
            pool[stratum].setdefault(sid, []).append(
                {
                    "key": f"{sid}:r{r['rev']}",
                    "situation_id": sid,
                    "rev": int(r["rev"]),
                    "prior_rev": int(prior["rev"]),
                    "created_at": str(r["created_at"]),
                    "new_article_ids": new_ids,
                    "prior_excerpt_article_ids": prior_ids,
                }
            )
    rng = random.Random(SEED)
    chosen: list[dict[str, Any]] = []
    # 枠: 常設の問いは候補の全情勢 (最大 10)、actor 10、campaign = 30 − 両者 (不足は母集団の最も大きい campaign が受ける)
    quota = {"standing": min(ACH_PER_STRATUM, len(pool["standing"])), "actor": ACH_PER_STRATUM}
    quota["campaign"] = 3 * ACH_PER_STRATUM - quota["standing"] - quota["actor"]
    for stratum in STRATA:
        sids = sorted(pool[stratum])
        stats[f"{stratum}: 候補の情勢"] = len(sids)
        order = rng.sample(sids, len(sids))
        n_take = quota[stratum] + ACH_RESERVE_PER_STRATUM
        for rank, sid in enumerate(order[:n_take]):
            cands = sorted(pool[stratum][sid], key=lambda x: x["rev"])
            pick = cands[rng.randrange(len(cands))]
            chosen.append(
                {
                    **pick,
                    "stratum": stratum,
                    "rank": rank,
                    "role": "primary" if rank < quota[stratum] else "reserve",
                }
            )
    return chosen, stats


def _control_questions() -> list[dict[str, Any]]:
    from src.assessment.question_store import list_questions

    by_sid = {str(q.get("situation_id")): q for q in list_questions()}
    out = []
    for frame, sid in CONTROL_SITUATIONS.items():
        q = by_sid.get(sid)
        out.append(
            {
                "key": f"ctl-{frame}",
                "frame_id": frame,
                "role": "control",
                "situation_id": sid,
                "slots": dict((q or {}).get("slots") or {}),
                "evidence_condition": (q or {}).get("evidence_condition"),
                "seed_rules": q is None,
            }
        )
    return out


def _seed_harvest(sid: str, cands: list[Any]) -> list[tuple[Any, str]]:
    """seed (R1-R3) の問いの収穫 (本番の harvest_standing_evidence の seed 経路と同じ規則)。"""
    from src.assessment.standing import STANDING_SEEDS, _actor_lookup, _match_rules
    from src.assessment.standing_scope import scope_for_seed
    from src.storage.run_history import RunHistoryRepository

    seed = next(s for s in STANDING_SEEDS if s.situation_id == sid)
    repo = RunHistoryRepository()
    ids = [c.article_id for c in cands]
    ents: dict[str, set[str]] = {}
    for i in range(0, len(ids), 2000):
        ents.update(
            repo.entity_keys_for_articles(ids[i : i + 2000], types=("actor", "involved_country"))
        )
    sc = scope_for_seed()
    nbk = _actor_lookup(sc.state_only)
    out = []
    for c in cands:
        rule = _match_rules(
            c.row,
            ents.get(c.article_id, set()),
            nation=seed.nation,
            nation_by_key=nbk,
            actor_only=sc.state_only,
        )
        if rule:
            out.append((c, rule))
    return out


def gen_sets() -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    end = GEN_START + timedelta(days=GEN_SEGMENT_DAYS * GEN_SEGMENTS)
    cands = fetch_candidates(GEN_START, end)
    qs = GEN_QUESTIONS + _control_questions()
    evidence: dict[str, list[dict[str, Any]]] = {}
    for q in qs:
        if q.get("seed_rules"):
            hits = _seed_harvest(str(q["situation_id"]), cands)
        else:
            hits = harvest(q, cands)
        rows = []
        for c, rule in hits:
            seg = int((c.event_ts - GEN_START).total_seconds() // (GEN_SEGMENT_DAYS * 86400)) + 1
            rows.append(
                {
                    "article_id": c.article_id,
                    "event_ts": c.event_ts.isoformat(),
                    "segment": seg,
                    "rule": rule,
                }
            )
        evidence[q["key"]] = rows
        q["supply_by_segment"] = dict(sorted(Counter(r["segment"] for r in rows).items()))
    return qs, evidence


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--supply", action="store_true", help="供給だけを表示して書き出さない")
    a = ap.parse_args()
    out = Path(a.out)
    qs, evidence = gen_sets()
    for q in qs:
        print(q["key"], q["role"], q["supply_by_segment"])
    if a.supply:
        return 0
    ach, stats = select_ach30()
    for k, v in sorted(stats.items()):
        print(k, v)
    out.mkdir(parents=True, exist_ok=True)
    excl: set[str] = set()
    for x in ach:
        excl |= set(x["new_article_ids"]) | set(x["prior_excerpt_article_ids"])
    for rows in evidence.values():
        excl |= {r["article_id"] for r in rows}
    _dump(out / "ach30.json", ach)
    _dump(out / "gen_questions.json", qs)
    _dump(out / "gen_evidence.json", evidence)
    _dump(out / "exclusion_article_ids.json", sorted(excl))
    man = {
        "seed": SEED,
        "ach_window_utc": [ACH_START.isoformat(), ACH_END.isoformat()],
        "gen_window_utc": [
            GEN_START.isoformat(),
            (GEN_START + timedelta(days=GEN_SEGMENT_DAYS * GEN_SEGMENTS)).isoformat(),
        ],
        "ach_counts": dict(Counter(f"{x['stratum']}:{x['role']}" for x in ach)),
        "ach_selection_stats": dict(stats),
        "gen_supply": {q["key"]: q["supply_by_segment"] for q in qs},
        "exclusion_article_ids": len(excl),
        "files": {
            n: _sha_file(out / n)
            for n in (
                "ach30.json",
                "gen_questions.json",
                "gen_evidence.json",
                "exclusion_article_ids.json",
            )
        },
        "made_at": datetime.now(UTC).isoformat(),
    }
    _dump(out / "manifest.json", man)
    print(
        json.dumps({k: v for k, v in man.items() if k != "ach_selection_stats"}, ensure_ascii=False)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
