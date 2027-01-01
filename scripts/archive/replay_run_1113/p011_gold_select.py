"""P0-11-GOLD の文の選び出し (prereg docs/replay_prereg/pir_focus_claim.md §2-§4, §7, §10)。

DB は read-only の SELECT のみ。LLM・Opus は呼ばない。
    uv run python -m scripts.replay_run_1113.p011_gold_select
"""

from __future__ import annotations

import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.replay.pair_llm_off_run import closure_components, psql
from scripts.replay._closure import R18_VERSION, component_diagnostics
from scripts.replay._gate import require_prereg
from src.assessment.evidence_verify import normalize_for_match
from src.digest.focus_v6 import is_not_applicable
from src.digest.pir_daily_focus import split_claim_sentences
from src.eventnews.pair_features import _bigrams

REPO = Path("/path/to/kuebiko")
OUT = REPO / "data/eval/pir_focus_fresh_1104"
START_T = "2026-10-26 11:22:01.479298+00"
END_LABEL = "2026-11-12"
MAX_SHARE = 0.30
QUOTA = {"low": 45, "mid": 30, "high": 15}
SEED_SELECT = 20261113

BRIEFS = f"""
WITH briefs AS (
  SELECT DISTINCT ON (period_label) id, period_label, generated_at, payload::jsonb AS p
    FROM daily_briefs
   WHERE slot = 'morning'
     AND generated_at >= TIMESTAMPTZ '{START_T}'
     AND period_label <= '{END_LABEL}'
     AND payload IS NOT NULL
   ORDER BY period_label, generated_at DESC, id DESC
)
"""


def sections() -> list[dict[str, Any]]:
    sql = BRIEFS + """
SELECT row_to_json(r) FROM (
SELECT b.id AS brief_id, b.period_label, b.generated_at AS t, s.ord - 1 AS section_idx,
       s.sec->>'title' AS sir_title, s.sec->>'summary' AS focus_text, s.sec->'matches' AS matches
  FROM briefs b CROSS JOIN LATERAL jsonb_array_elements(b.p->'pir') WITH ORDINALITY AS s(sec, ord)
 WHERE coalesce(btrim(s.sec->>'summary'), '') <> '' ) r;"""
    return psql(sql)


def all_briefs() -> list[dict[str, Any]]:
    return psql(BRIEFS + "SELECT row_to_json(r) FROM (SELECT id, period_label, generated_at,"
                " jsonb_array_length(coalesce(p->'pir','[]'::jsonb)) AS n_sec FROM briefs ORDER BY 2) r;")


def match_rows() -> list[dict[str, Any]]:
    sql = BRIEFS + """
, ms AS (
  SELECT b.id AS brief_id, b.generated_at AS t, s.ord - 1 AS section_idx, mm.ord - 1 AS midx, mm.m AS m
    FROM briefs b CROSS JOIN LATERAL jsonb_array_elements(b.p->'pir') WITH ORDINALITY AS s(sec, ord)
    CROSS JOIN LATERAL jsonb_array_elements(coalesce(s.sec->'matches','[]'::jsonb)) WITH ORDINALITY AS mm(m, ord)
   WHERE coalesce(btrim(s.sec->>'summary'), '') <> ''
)
SELECT row_to_json(r) FROM (
SELECT ms.brief_id, ms.section_idx, ms.midx, a.article_id, a.title, a.summary, a.created_at,
       a.body_fetched_at, ms.t
  FROM ms LEFT JOIN articles a
    ON a.url = ms.m->>'url' AND a.title = ms.m->>'title'
   AND lower(coalesce(a.importance,'')) = lower(coalesce(ms.m->>'importance',''))
   AND coalesce(a.feed_title,'') = coalesce(ms.m->>'feed','')
   AND a.status = 'posted' AND a.duplicate_of IS NULL
   AND a.created_at <= ms.t AND a.created_at >= ms.t - interval '48 hours' ) r;"""
    return psql(sql)


def read_jsonl(p: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def contamination_article_ids() -> tuple[set[str], dict[str, int]]:
    """§7: s5 の 80 key が引いた記事 + 較正 2 集合の記事。"""
    ev = REPO / "data/eval"
    gold = read_jsonl(ev / "s5_claims_gold.jsonl")
    keys = {g["key"] for g in gold}
    items = json.loads((ev / "c3_items.json").read_text(encoding="utf-8"))
    s5: set[str] = set()
    it_iter = items.values() if isinstance(items, dict) else items
    for it in it_iter:
        if it.get("key") in keys:
            s5 |= {m["article_id"] for m in it.get("matches", []) if m.get("article_id")}
    cal: set[str] = set()
    for f in ("probe_calib/pir_focus_claim_judge.jsonl", "probe_calib/extra/pir_focus_claim_extra.jsonl"):
        for r in read_jsonl(ev / f):
            cal |= {m["article_id"] for m in r.get("matches", []) if m.get("article_id")}
    s5_dates = {k.split(":")[0] for k in keys}
    return s5 | cal, {"s5_articles": len(s5), "calib_articles": len(cal), "s5_keys": len(keys)} | {
        "s5_dates": sorted(s5_dates)[:1] + sorted(s5_dates)[-1:]}  # type: ignore[dict-item]


def overlap(sentence: str, articles: list[dict[str, Any]]) -> float | None:
    b_s = _bigrams(normalize_for_match(sentence))
    if not b_s:
        return None
    best = 0.0
    for a in articles:
        b_a = _bigrams(normalize_for_match(f"{a['title']}\n{a['summary'] or ''}"))
        best = max(best, len(b_s & b_a) / len(b_s))
    return best


def main() -> int:
    started = datetime.now(UTC)
    if started < datetime(2026, 11, 12, 15, 0, tzinfo=UTC):
        raise SystemExit("window not closed (before 2026-11-13 00:00 JST)")
    rec = require_prereg("pir_focus_claim", REPO, run_started_at=started)
    OUT.mkdir(parents=True, exist_ok=True)
    briefs = all_briefs()
    secs = sections()
    mrows = match_rows()
    n_sections_total = sum(b["n_sec"] for b in briefs)
    excl: Counter[str] = Counter()
    excl["sections_with_empty_summary"] = n_sections_total - len(secs)
    # 引いた記事の照合
    by_sec: dict[tuple[int, int], dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for r in mrows:
        by_sec[(r["brief_id"], r["section_idx"])][r["midx"]].append(r)
    cand: list[dict[str, Any]] = []
    sec_ok: dict[tuple[int, int], list[dict[str, Any]]] = {}
    t_of: dict[tuple[int, int], datetime] = {}
    for s in secs:
        key = (s["brief_id"], s["section_idx"])
        t = datetime.fromisoformat(s["t"])
        t_of[key] = t
        arts: list[dict[str, Any]] = []
        ok = True
        stale = False
        for midx, rows in by_sec[key].items():
            ids = {x["article_id"] for x in rows if x["article_id"]}
            if len(ids) != 1:
                ok = False
                break
            latest = max((x for x in rows if x["article_id"]), key=lambda x: x["created_at"])
            if latest["body_fetched_at"] and datetime.fromisoformat(latest["body_fetched_at"]) > t:
                stale = True
            arts.append(latest)
        # 同じ記事が複数の match に出た場合は 1 件にまとめる
        uniq = {a["article_id"]: a for a in arts}
        if not ok or not arts:
            excl["section_match_not_unique_or_missing"] += 1
            excl["sentences_in_non_unique_sections"] += len(split_claim_sentences(s["focus_text"]))
            continue
        if stale:
            excl["section_body_refetched_after_t"] += 1
            continue
        sec_ok[key] = list(uniq.values())
        for i, sent in enumerate(split_claim_sentences(s["focus_text"])):
            if is_not_applicable(sent):
                excl["sentence_not_applicable"] += 1
                continue
            cand.append({"brief_id": s["brief_id"], "section_idx": s["section_idx"], "sentence_idx": i,
                         "period_label": s["period_label"], "sentence": sent, "t": s["t"]})
    # 語の重なり
    elig: list[dict[str, Any]] = []
    for c in cand:
        o = overlap(c["sentence"], sec_ok[(c["brief_id"], c["section_idx"])])
        if o is None:
            excl["sentence_bigram_empty"] += 1
            continue
        elig.append({**c, "overlap": o})
    # 汚染 (§7)
    train_ids, cinfo = contamination_article_ids()
    s5_dates = {k for k in ()}
    base = sorted({a["article_id"] for arts in sec_ok.values() for a in arts} | train_ids)
    comp, universe = closure_components(base)
    share = component_diagnostics(comp)
    train_comps = {comp.get(a, a) for a in train_ids}
    sec_contam = {k for k, arts in sec_ok.items() if any(comp.get(a["article_id"], a["article_id"]) in train_comps for a in arts)}
    kept = []
    for e in elig:
        if (e["brief_id"], e["section_idx"]) in sec_contam:
            excl["sentence_contaminated_r18"] += 1
            continue
        kept.append(e)
    excl["sections_contaminated_r18"] = len(sec_contam)
    n = len(kept)
    ov_sorted = sorted(e["overlap"] for e in kept)
    q1, q2 = ov_sorted[n // 3], ov_sorted[(2 * n) // 3]
    for e in kept:
        e["band"] = "low" if e["overlap"] < q1 else ("mid" if e["overlap"] < q2 else "high")
    bands = {b: sorted((e for e in kept if e["band"] == b),
                       key=lambda e: (e["brief_id"], e["section_idx"], e["sentence_idx"])) for b in QUOTA}
    N_h = {b: len(v) for b, v in bands.items()}
    window_ok = n >= 270
    rng = random.Random(SEED_SELECT)
    shuffled = {}
    for b in ("low", "mid", "high"):
        v = list(bands[b])
        rng.shuffle(v)
        shuffled[b] = v
    take = dict(QUOTA)
    short = 0
    # 判断 (prereg §4 の文言が自己矛盾: 「1 つ低い帯へ」と「低の不足は中へ」)。mid が空の本件は本文どおり低い帯へ足す
    if N_h["mid"] < take["mid"]:
        short = take["mid"] - N_h["mid"]
        take["mid"] = N_h["mid"]
        take["low"] += short
    if N_h["low"] < take["low"]:
        extra = take["low"] - N_h["low"]
        take["low"] = N_h["low"]
        take["mid"] += extra
    if N_h["high"] < take["high"]:
        extra = take["high"] - N_h["high"]
        take["high"] = N_h["high"]
        take["mid"] += extra
    sample = []
    for b in ("low", "mid", "high"):
        for pos, e in enumerate(shuffled[b][: take[b]]):
            arts = sec_ok[(e["brief_id"], e["section_idx"])]
            sample.append({**e, "weight": N_h[b] / max(1, take[b]),
                           "articles": [{"article_id": a["article_id"], "title": a["title"], "summary": a["summary"] or "",
                                         "sha256": hashlib.sha256((a["title"] + "\n" + (a["summary"] or "")).encode()).hexdigest()}
                                        for a in arts],
                           "shuffle_pos": pos})
    # 置換用の予備 (列の次の文)
    reserve = {b: shuffled[b][take[b]:take[b] + 12] for b in shuffled}
    with (OUT / "sample.jsonl").open("w", encoding="utf-8") as fh:
        for s in sample:
            fh.write(json.dumps(s, ensure_ascii=False) + "\n")
    with (OUT / "reserve.jsonl").open("w", encoding="utf-8") as fh:
        for b, v in reserve.items():
            for e in v:
                arts = sec_ok[(e["brief_id"], e["section_idx"])]
                fh.write(json.dumps({**e, "weight": N_h[b] / max(1, take[b]),
                                     "articles": [{"article_id": a["article_id"], "title": a["title"], "summary": a["summary"] or "",
                                                   "sha256": hashlib.sha256((a["title"] + "\n" + (a["summary"] or "")).encode()).hexdigest()}
                                                  for a in arts]}, ensure_ascii=False) + "\n")
    sha = hashlib.sha256((OUT / "sample.jsonl").read_bytes()).hexdigest()
    manifest = {
        "name": "p011_gold_select", "prereg": rec.__dict__, "r18_version": R18_VERSION,
        "brief_ids": [b["id"] for b in briefs], "n_briefs": len(briefs),
        "sections_total": n_sections_total, "sections_with_summary": len(secs),
        "sentences_candidates_pre_overlap": len(cand), "eligible_after_all": n,
        "exclusions": dict(excl), "contamination_info": cinfo,
        "q1": q1, "q2": q2, "N_h": N_h, "n_h": take, "shortfall_moved": short,
        "seeds": {"select": SEED_SELECT, "order": 20261114},
        "closure": {"universe": universe, "n_components": share[0], "largest": share[1],
                    "largest_share": share[2], "max_share": MAX_SHARE, "share_breached": share[2] > MAX_SHARE},
        "window_ok_ge_270": window_ok, "sample_sha256": sha,
        "period_labels": sorted({b["period_label"] for b in briefs}),
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(manifest, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
