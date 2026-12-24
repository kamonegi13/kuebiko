"""RP-2 群の単位の Opus 裁定 (prereg §5.3)。2 回独立・同時 3・ロック。"""
from __future__ import annotations

import asyncio, hashlib, json, random, sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

import httpx

sys.path.insert(0, "/path/to/kuebiko")
from scripts.replay._lock import adjudication_lock  # noqa: E402
from scripts.replay.pair_llm_off_run import chunks, psql, q  # noqa: E402

OUT = Path("data/eval/rp2_pair_llm_off")
LEDGER = Path("data/eval/adjudication_ledger.jsonl")
BRIDGE = "http://127.0.0.1:8010/v1/generate"
SEED = 20261102
MAX_UNITS = 150
MAX_MEMBERS_PER_ARM = 6
DEF = ("「同じ事象」の定義: 1 つの事象 = 1 つの事案 (ある行為者または原因による、ある対象へのひとまとまりの出来事) についての報道の束。"
       "同じ事案の別媒体・別言語の報道、同じ事案の第 n 報 (影響範囲・帰属・当局の警告・事後分析など新しい局面) は【同じ事象】。"
       "脆弱性の修正 (告知・パッチ) とその悪用・KEV 追加、行政指導・処分・声明など事案から派生した別の主体の出来事、同じ行為者の別の作戦、"
       "同じ書式の別の被害者、週次・日次のまとめ記事、一括の勧告は【別の事象】。")


def key(u): return f"{u['period']}|{u['article']}"


def pick(units):
    units = sorted(units, key=key)
    if len(units) <= MAX_UNITS:
        return units, {}
    strata = defaultdict(list)
    for u in units:
        strata[(u["direction"], u["period"])].append(u)
    rng = random.Random(SEED)
    quota = {k: round(MAX_UNITS * len(v) / len(units)) for k, v in strata.items()}
    while sum(quota.values()) > MAX_UNITS:
        quota[max(quota, key=quota.get)] -= 1
    while sum(quota.values()) < MAX_UNITS:
        quota[max(quota, key=lambda k: len(strata[k]) - quota[k])] += 1
    out = []
    info = {}
    for k, v in sorted(strata.items()):
        v = list(v); rng.shuffle(v)
        for u in v[: quota[k]]:
            out.append({**u, "weight": len(v) / quota[k]})
        info["|".join(k)] = {"N": len(v), "n": quota[k]}
    return out, info


def fetch(ids):
    out = {}
    for ch in chunks(sorted(ids), 400):
        for r in psql("SELECT row_to_json(t) FROM (SELECT DISTINCT ON (article_id) article_id, title, coalesce(summary,'') summary,"
                      " CASE WHEN published_at IS NOT NULL AND published_at <= created_at THEN published_at ELSE created_at END ts"
                      f" FROM articles WHERE article_id IN (VALUES {q(ch)}) ORDER BY article_id, created_at) t;"):
            out[r["article_id"]] = r
    return out


def line(tag, a):
    return f"[{tag}] 公開日: {a['ts'][:10]}\n  見出し: {a['title']}\n  要約: {a['summary']}"


def build(u, arts, rng):
    def cap(t):
        if not t: return []
        return sorted(t, key=lambda i: arts[i]["ts"])[:MAX_MEMBERS_PER_ARM]
    on, off = cap(u["on_target"]), cap(u["off_target"])
    shown = sorted(set(on) | set(off))
    rng.shuffle(shown)
    tags = {a: f"M{i+1}" for i, a in enumerate(shown)}
    prompt = (DEF + "\n\n新着の記事 A と、既存の記事 M1..Mk があります。各 M について「A と同じ事象か」を上の定義で判定してください。"
              "時点 A の公開日までの情報だけで判断すること。\n\n" + line("A", arts[u["article"]]) + "\n\n"
              + "\n".join(line(tags[a], arts[a]) for a in shown)
              + '\n\n出力は JSON のみ: {"members": [{"id": "M1", "same_event": true|false}, ...], "reason": "短く"}')
    return prompt, tags, on, off


async def call(client, sem, prompt, log):
    async with sem:
        body = {"prompt": prompt, "model": "opus", "timeout_seconds": 600, "effort": "medium"}
        for _ in range(3):
            try:
                r = await client.post(BRIDGE, json=body)
                if r.status_code == 200:
                    t = str(r.json().get("text") or "")
                    d = json.loads(t[t.find("{"): t.rfind("}") + 1])
                    return {m["id"]: bool(m["same_event"]) for m in d["members"]}
                if r.status_code == 429:
                    log.append("429"); await asyncio.sleep(60)
            except Exception as ex:  # noqa: BLE001
                log.append(type(ex).__name__)
        return None


async def run():
    res = json.loads((OUT / "group_units.json").read_text())
    units = [u for p in res.values() for u in p["units"]]
    chosen, info = pick(units)
    ids = {u["article"] for u in chosen} | {a for u in chosen for t in (u["on_target"], u["off_target"]) if t for a in t}
    arts = fetch(ids)
    rng = random.Random(SEED + 1)
    jobs = []
    for u in chosen:
        prompt, tags, on, off = build(u, arts, rng)
        jobs.append((u, prompt, tags, on, off))
    client = httpx.AsyncClient(timeout=httpx.Timeout(700.0))
    sem = asyncio.Semaphore(3)
    log: list[str] = []
    out_rows = []
    rep_results = []
    for rep in (1, 2):
        rep_results.append(await asyncio.gather(*[call(client, sem, j[1], log) for j in jobs]))
    calls = len(jobs) * 2
    for (u, _p, tags, on, off), r1, r2 in zip(jobs, *rep_results):
        inv = {v: k for k, v in tags.items()}
        row = {"unit": key(u), "period": u["period"], "direction": u["direction"], "weight": u.get("weight", 1.0), "reps": []}
        for r in (r1, r2):
            if r is None:
                row["reps"].append(None); continue
            def wrong(group):
                return bool(group) and any(not r.get(tags[a], True) for a in group)
            row["reps"].append({"wrong_on": wrong(on), "wrong_off": wrong(off), "all_members": {inv_k: v for inv_k, v in r.items()}})
        out_rows.append(row)
    (OUT / "group_adjudications.json").write_text(json.dumps({"strata": info, "n_total_units": len(units), "rows": out_rows, "failures": log}, ensure_ascii=False))
    with LEDGER.open("a") as fh:
        fh.write(json.dumps({"time": datetime.now(UTC).isoformat(), "item": "RP-2-GROUP", "stage": "group_adjudicate", "judge": "claude-opus-5-5",
                             "effort": "medium", "rubric": "rp2_group_same_event_v1", "opus_calls_charged": calls, "budget_limit": 300,
                             "n_units": len(jobs), "n_fail_calls": sum(1 for rr in rep_results for x in rr if x is None)}, ensure_ascii=False) + "\n")
    print("done", calls, len(log))


if __name__ == "__main__":
    with adjudication_lock(Path("data/eval/adjudication_rp2.lock"), owner="RP-2-GROUP"):
        asyncio.run(run())
