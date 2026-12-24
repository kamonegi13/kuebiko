"""RP-2 群の単位 (prereg §5.3) の再生。DB は read-only SELECT のみ。Opus・LLM なし。"""
from __future__ import annotations

import base64, json, sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, "/path/to/kuebiko")
from scripts.replay._gate import require_prereg  # noqa: E402
from scripts.replay.pair_llm_off_run import chunks, psql, q  # noqa: E402
from src.eventnews import grouping, pair_model  # noqa: E402
from src.eventnews.grouping import build_join_entities, join_entity_key  # noqa: E402
from src.eventnews.models import JOIN_ENTITY_TYPES, ItemState, MemberArticle  # noqa: E402

REPO = Path("/path/to/kuebiko")
OUT = REPO / "data/eval/rp2_pair_llm_off"
PERIODS = {
    "p1_s23i_1010_1026": ("2026-10-10T00:34:00+00:00", "2026-10-26T11:22:59+00:00"),
    "p2_s23i_1029_1112": ("2026-10-29T00:12:00+00:00", "2026-11-12T15:00:00+00:00"),
}


def rows_of(a: str, b: str) -> list[dict]:
    return psql("SELECT row_to_json(t) FROM (SELECT observed_at,left_id,right_id,features_json,llm_same FROM event_pair_shadow"
                f" WHERE llm_same IS NOT NULL AND observed_at>='{a}' AND observed_at<='{b}' ORDER BY observed_at, id) t;")


def fetch_articles(ids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for ch in chunks(ids, 400):
        for r in psql(
            "SELECT row_to_json(t) FROM (SELECT x.article_id, x.title, x.url, coalesce(x.feed_title,'') feed_title,"
            " coalesce(x.feed_url,'') feed_url, coalesce(x.summary,'') summary, x.importance, x.category, x.status,"
            " x.anchor_ts, encode(e.vector,'base64') vec, e.dim, k.kind FROM ("
            " SELECT DISTINCT ON (article_id) article_id, title, url, feed_title, feed_url, summary, importance, category, status,"
            " CASE WHEN published_at IS NOT NULL AND published_at <= created_at THEN published_at ELSE created_at END anchor_ts"
            f" FROM articles WHERE article_id IN (VALUES {q(ch)}) ORDER BY article_id, created_at) x"
            " JOIN article_embeddings e ON e.url=x.url"
            " LEFT JOIN LATERAL (SELECT kind FROM article_kinds WHERE article_id=x.article_id ORDER BY created_at DESC LIMIT 1) k ON true) t;"
        ):
            out[r["article_id"]] = r
    return out


def fetch_entities(ids: list[str]) -> list[tuple[str, str, str]]:
    raw = []
    types = "(" + ",".join(f"'{t}'" for t in JOIN_ENTITY_TYPES) + ")"
    for ch in chunks(ids, 400):
        for r in psql(f"SELECT row_to_json(t) FROM (SELECT article_id, entity_type, lower(trim(value)) v FROM article_entities"
                      f" WHERE article_id IN (VALUES {q(ch)}) AND entity_type IN {types} AND length(trim(value))>=4) t;"):
            raw.append((r["article_id"], r["entity_type"], r["v"]))
    return raw


def replay(period: str, model, rows: list[dict], arts: dict[str, dict], raw_ents) -> dict:
    names = model.feature_names[:-2]
    dec = {"on": defaultdict(dict), "off": defaultdict(dict)}
    prob = {"on": defaultdict(dict), "off": defaultdict(dict)}
    first_obs: dict[str, str] = {}
    short = 0
    for r in rows:
        f = json.loads(r["features_json"])
        if any(n not in f for n in names):
            short += 1
            continue
        feats = [float(f[n]) for n in names]
        c, m = r["left_id"], r["right_id"]
        first_obs.setdefault(c, r["observed_at"])
        key = frozenset((c, m))
        on_full = [*feats, float(r["llm_same"]), 1.0]
        off_full = [*feats, 0.0, 0.0]
        for arm, full, avail in (("on", on_full, True), ("off", off_full, False)):
            p = model.probability(full)
            prob[arm][c][key] = p
            dec[arm][c][key] = p >= (model.threshold_llm_on if avail else model.threshold_llm_off)
    ids = sorted({a for r in rows for a in (r["left_id"], r["right_id"])} & set(arts))
    counts: dict[tuple[str, str], set[str]] = defaultdict(set)
    for aid, et, v in raw_ents:
        if aid in arts:
            counts[join_entity_key(et, v)].add(aid)
    ents = build_join_entities([x for x in raw_ents if x[0] in arts], {k: len(v) for k, v in counts.items()})
    mem: dict[str, MemberArticle] = {}
    vec: dict[str, np.ndarray] = {}
    for aid in ids:
        a = arts[aid]
        v = np.frombuffer(base64.b64decode(a["vec"]), dtype=np.float32)
        if v.shape[0] != a["dim"]:
            continue
        ts = datetime.fromisoformat(a["anchor_ts"])
        ts = ts if ts.tzinfo else ts.replace(tzinfo=UTC)
        vec[aid] = v / np.linalg.norm(v)
        mem[aid] = MemberArticle(aid, a["title"], a["url"], a["feed_title"], a["feed_url"],
                                 a["url"].split("/")[2] if "://" in a["url"] else "", a["importance"] or "",
                                 a["category"] or "", a["status"] or "", ts, a["summary"], "",
                                 ents.get(aid, frozenset()), kind=a["kind"] or "")
    order = sorted((c for c in first_obs if c in mem), key=lambda c: (first_obs[c], c))
    state = {}
    for arm in ("on", "off"):
        items: dict[str, ItemState] = {}
        members: dict[str, list[MemberArticle]] = {}
        placed: dict[str, tuple[str, ...] | None] = {}
        for c in order:
            cand = mem[c]
            snap = list(items.values())
            mm = {i: tuple(ms) for i, ms in members.items()}
            asg = grouping.assign_article(cand, vec[c], snap, mm, vec, cand.anchor_ts, dec[arm][c], prob[arm][c])
            if asg.target_item_id is None:
                iid = f"i:{c}"
                items[iid] = ItemState(iid, cand.anchor_ts, cand.anchor_ts, "new", cand.importance, 0, (c,))
                members[iid] = [cand]
                placed[c] = None
            else:
                it = items[asg.target_item_id]
                placed[c] = tuple(sorted(m.article_id for m in members[it.item_id]))
                members[it.item_id].append(cand)
                items[it.item_id] = ItemState(it.item_id, min(it.first_reported_at, cand.anchor_ts),
                                              max(it.last_reported_at, cand.anchor_ts), "updated", it.importance, 0,
                                              (*it.member_ids, c))
        state[arm] = placed
    units = []
    for c in order:
        a, b = state["on"][c], state["off"][c]
        if a != b:
            direction = "off_only_absorbs" if a is None else ("on_only_absorbs" if b is None else "both_absorb_differently")
            units.append({"period": period, "article": c, "on_target": a, "off_target": b, "direction": direction})
    return {"n_pair_rows": len(rows), "short_features": short, "n_candidates": len(order), "units": units,
            "on_absorbed": sum(1 for v in state["on"].values() if v), "off_absorbed": sum(1 for v in state["off"].values() if v)}


def main() -> int:
    started = datetime.now(UTC)
    if started < datetime(2026, 11, 12, 15, 0, tzinfo=UTC):
        raise SystemExit("window not closed")
    rec = require_prereg("pair_llm_off", REPO, run_started_at=started)
    model = pair_model.load_model(str(REPO / "config/models/pair_model.json"))
    res = {}
    for name, (a, b) in PERIODS.items():
        rows = rows_of(a, b)
        ids = sorted({x for r in rows for x in (r["left_id"], r["right_id"])})
        arts = fetch_articles(ids)
        raw = fetch_entities(sorted(arts))
        res[name] = replay(name, model, rows, arts, raw)
        res[name]["n_articles_with_vec"] = len(arts)
        print(name, {k: v for k, v in res[name].items() if k != "units"}, Counter(u["direction"] for u in res[name]["units"]), flush=True)
    (OUT / "group_units.json").write_text(json.dumps(res, ensure_ascii=False))
    (OUT / "group_manifest.json").write_text(json.dumps({"prereg": rec.__dict__, "periods": PERIODS,
        "pair_model_sha256": __import__("hashlib").sha256((REPO / "config/models/pair_model.json").read_bytes()).hexdigest()}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
