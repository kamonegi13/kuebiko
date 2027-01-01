"""P0-11-GOLD の Opus 裁定 (prereg §5)。bridge 直。1 文 1 回、同時 3、ロック。"""
from __future__ import annotations

import asyncio, hashlib, json, random, sys, time
from datetime import UTC, datetime
from pathlib import Path

import httpx

sys.path.insert(0, "/path/to/kuebiko")
from scripts.replay._lock import adjudication_lock  # noqa: E402
from data.mlx.measure_S5 import INSTRUCT  # noqa: E402  (S5 と同じ文面)

OUT = Path("data/eval/pir_focus_fresh_1104")
LEDGER = Path("data/eval/adjudication_ledger.jsonl")
BRIDGE = "http://127.0.0.1:8010/v1/generate"
FMT = '\n\n出力は JSON のみ: {"supported": bool, "evidence_article": int|null, "boundary": bool, "reason": str}'


def block(arts):
    out = []
    for i, a in enumerate(arts, 1):
        out.append(f"[記事{i}] {a['title']}")  # importance/feed は sample に無いため下で補う
    return out


def prompt(e):
    lines = []
    for i, a in enumerate(e["articles"], 1):
        lines.append(f"[記事{i}] [{a['importance']}] {a['title']} ({a['feed_title']})")
        if a["summary"]:
            lines.append(f"  要約: {a['summary']}")
    return "\n".join(lines) + f"\n\n## 判定対象の文\n{e['sentence']}" + INSTRUCT + FMT


def parse(t):
    s, e = t.find("{"), t.rfind("}")
    d = json.loads(t[s:e + 1])
    assert isinstance(d["supported"], bool) and isinstance(d["boundary"], bool)
    return d


async def call(client, sem, e):
    async with sem:
        body = {"prompt": prompt(e), "model": "opus", "timeout_seconds": 600, "effort": "medium"}
        for _ in range(3):
            try:
                r = await client.post(BRIDGE, json=body)
                if r.status_code == 200:
                    return parse(str(r.json().get("text") or ""))
                if r.status_code == 429:
                    await asyncio.sleep(60)
            except Exception as ex:  # noqa: BLE001
                print("fail", type(ex).__name__, str(ex)[:80], file=sys.stderr)
        return None


def enrich(rows):
    from scripts.replay.pair_llm_off_run import psql
    ids = sorted({a["article_id"] for r in rows for a in r["articles"]})
    vals = ",".join("('" + i.replace("'", "''") + "')" for i in ids)
    got = {}
    for r in psql("SELECT row_to_json(t) FROM (SELECT DISTINCT ON (a.article_id) a.article_id, lower(coalesce(a.importance,'')) AS importance,"
                  " coalesce(a.feed_title,'') AS feed_title FROM articles a JOIN (VALUES " + vals + ") v(id) ON a.article_id=v.id"
                  " WHERE a.status='posted' AND a.duplicate_of IS NULL ORDER BY a.article_id, a.created_at DESC) t;"):
        got[r["article_id"]] = r
    for r in rows:
        for a in r["articles"]:
            a["importance"], a["feed_title"] = got[a["article_id"]]["importance"], got[a["article_id"]]["feed_title"]
    return rows


async def run():
    sample = [json.loads(x) for x in (OUT / "sample.jsonl").read_text().splitlines()]
    reserve = [json.loads(x) for x in (OUT / "reserve.jsonl").read_text().splitlines()]
    sample = enrich(sample)
    reserve = enrich(reserve)
    random.Random(20261114).shuffle(sample)
    client = httpx.AsyncClient(timeout=httpx.Timeout(700.0))
    sem = asyncio.Semaphore(3)
    calls = 0
    gold, replaced = [], 0
    results = await asyncio.gather(*[call(client, sem, e) for e in sample])
    calls += len(sample)
    # sample.jsonl は importance/feed を持たない場合に備えキー補完済みであること
    pending_reserve = [r for r in reserve]
    for e, v in zip(sample, results):
        if v is None:
            # 置換: 同じ帯の予備の次
            for j, r in enumerate(pending_reserve):
                if r["band"] == e["band"]:
                    pending_reserve.pop(j)
                    v = await call(client, sem, r)
                    calls += 1
                    replaced += 1
                    e = r
                    break
        if v is None:
            continue
        gold.append({"id": f"{e['brief_id']}:{e['section_idx']}:{e['sentence_idx']}", "band": e["band"], "weight": e["weight"],
                     "overlap": e["overlap"], "period_label": e["period_label"], "brief_id": e["brief_id"],
                     "sentence_sha256": hashlib.sha256(e["sentence"].encode()).hexdigest(),
                     "judge": "claude-opus-5-5", "effort": "medium", "rubric_version": "s5_v1_20261011_claim_level",
                     **v})
    (OUT / "gold.jsonl").write_text("".join(json.dumps(g, ensure_ascii=False) + "\n" for g in gold))
    row = {"time": datetime.now(UTC).isoformat(), "item": "P0-11-GOLD", "stage": "adjudicate", "judge": "claude-opus-5-5",
           "effort": "medium", "rubric": "s5_v1_20261011_claim_level", "opus_calls_charged": calls, "budget_limit": 90 + 9,
           "n_items": len(gold), "replaced": replaced}
    with LEDGER.open("a") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(row)


if __name__ == "__main__":
    with adjudication_lock(Path("data/eval/adjudication_p011gold.lock"), owner="P0-11-GOLD"):
        asyncio.run(run())
