"""文ごとの裏付けの判定 v2 の判定集を組む (事前登録 docs/replay_prereg/claim_support_probe_v2.md §2)。

ホストで実行 (DB は ``docker exec postgres psql`` で読むだけ、LLM・Opus は呼ばない)::

    uv run python scripts/claim_probe_v2/build_gold.py

出力 (data/ は gitignore): ``data/eval/claim_probe_v2/items.jsonl`` と ``manifest.json``。
既存の正解 (S5・台帳 v1/v2) は既存のラベルをそのまま写す。新しい層 (事象ニュース・日次の要点) は
ラベルなし (``label`` = None) で書き、``label_gold.py`` が Opus で付ける。
"""

from __future__ import annotations

import ast
import hashlib
import json
import random
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.digest import focus_v6  # noqa: E402
from src.digest.pir_daily_focus import split_claim_sentences  # noqa: E402
from src.eventnews.generator import _PROMPT_MEMBER_HEAD, parse_prompt_member_texts  # noqa: E402

OUT = ROOT / "data" / "eval" / "claim_probe_v2"
SEED = 20261128
N_EN = 100
N_DF = 60
BRIEF_IDS = (320, 338)  # 朝のブリーフ 11-19〜11-28 (shadow の採点がある期間)
EN_SINCE = "2026-11-17"

# 台帳の盲検 (11-18、Opus) で「支えない」とされた文の id (セッションの記録から復元、§2.1)
LEDGER_V1_UNSUP = set(
    "002 003 006 007 013 017 022 025 026 029 030 043 044 047 049 052 053 055 056 057 058 "
    "060 065 066 070 071 072 080 081 085 087".split()
)
LEDGER_V2_UNSUP = set(
    "004 005 010 014 015 021 028 029 030 031 035 036 040 043 044 046 048 051 054 055 057 "
    "059 062 068 069 071 072 080".split()
)


def psql(sql: str) -> list[str]:
    out = subprocess.run(
        ["docker", "exec", "postgres", "psql", "-U", "kuebiko", "-d", "kuebiko", "-At", "-c", sql],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [ln for ln in out.split("\n") if ln.strip()]


def _maybe_list(v: Any) -> list[Any]:
    return v if isinstance(v, list) else ast.literal_eval(v)


def split_block(block: str) -> dict[str, str]:
    """台帳の blocks の 1 件 (``[記事N] [imp] 題 (媒体)\\n  要約: …``) を title/text に分ける。"""
    head, _, rest = block.partition("\n")
    text = rest.strip()
    if text.startswith("要約:"):
        text = text[len("要約:") :].strip()
    return {"head": head.strip(), "text": text}


def ledger_items() -> list[dict[str, Any]]:
    items = []
    for ver, path, unsup, split in (
        ("v1", ROOT / "data/eval/ledger_claim_support/key.jsonl", LEDGER_V1_UNSUP, "calib"),
        ("v2", ROOT / "data/eval/ledger_claim_support/v2/key.jsonl", LEDGER_V2_UNSUP, "measure"),
    ):
        for line in path.open(encoding="utf-8"):
            r = json.loads(line)
            blocks = _maybe_list(r["blocks"])
            items.append(
                {
                    "id": f"ledger_{ver}:{r['id']}",
                    "source": "ledger",
                    "split": split,
                    "sentence": r["sentence"],
                    "evidence": [split_block(b) for b in blocks],
                    "cited": None,
                    "label": "unsupported" if r["id"] in unsup else "supported",
                    "label_source": f"opus_1118_{ver}",
                }
            )
    return items


def s5_items() -> list[dict[str, Any]]:
    claims = {c["claim_id"]: c for c in json.load(open(ROOT / "data/eval/s5_claims.json"))}
    items = []
    for line in open(ROOT / "data/eval/s5_claims_gold.jsonl", encoding="utf-8"):
        g = json.loads(line)
        c = claims[g["claim_id"]]
        ev = []
        for i, m in enumerate(c["matches"], start=1):
            ev.append(
                {
                    "head": f"[記事{i}] [{m.get('importance')}] {m['title']} ({m.get('feed_title')})",
                    "text": m.get("summary") or "",
                }
            )
        label = "boundary" if g["boundary"] else ("supported" if g["supported"] else "unsupported")
        items.append(
            {
                "id": f"s5:{g['claim_id']}",
                "source": "s5",
                "split": "calib",
                "sentence": c["sentence"],
                "evidence": ev,
                "cited": None,
                "label": label,
                "label_source": "opus_1011_s5",
            }
        )
    return items


def _member_heads(prompt: str) -> dict[int, str]:
    body = prompt.split("\n## 識別子カタログ", 1)[0]
    return {int(h.group(1)): h.group(0) for h in _PROMPT_MEMBER_HEAD.finditer(body)}


def en_items(rng: random.Random) -> list[dict[str, Any]]:
    rows = psql(
        "select json_build_object('item',item_id,'ver',version,'body',body_json,'prompt',prompt_text)"
        " from event_item_versions where model='kuebiko-sft:n20rd' and prompt_version='eventnews-v7'"
        f" and generated_at >= '{EN_SINCE}' and prompt_text is not null order by item_id, version"
    )
    versions = [json.loads(r) for r in rows]
    rng.shuffle(versions)
    items: list[dict[str, Any]] = []
    skipped = 0
    for v in versions:
        if len(items) >= N_EN:
            break
        texts = parse_prompt_member_texts(v["prompt"])
        heads = _member_heads(v["prompt"])
        facts = json.loads(v["body"]).get("facts") or []
        cand = []
        for fi, f in enumerate(facts):
            idx = f.get("source_index")
            if not isinstance(idx, int) or idx not in texts:
                continue
            for si, s in enumerate(split_claim_sentences(str(f.get("text") or ""))):
                cand.append((fi, si, s, idx))
        if not cand:
            skipped += 1
            continue
        fi, si, s, idx = cand[rng.randrange(len(cand))]
        items.append(
            {
                "id": f"en:{v['item']}:v{v['ver']}:f{fi}:s{si}",
                "source": "en",
                "split": "measure",
                "sentence": s,
                "evidence": [{"head": heads[idx], "text": texts[idx]}],
                "cited": 1,
                "label": None,
                "label_source": None,
                "n_members": len(texts),
            }
        )
    print(f"en: versions={len(versions)} sampled={len(items)} skipped_no_fact={skipped}")
    return items


def df_items(rng: random.Random) -> list[dict[str, Any]]:
    lo, hi = BRIEF_IDS
    briefs = [
        json.loads(r)
        for r in psql(
            "select json_build_object('id',id,'gen',generated_at,'pir',payload::jsonb->'pir')"
            f" from daily_briefs where slot='morning' and id between {lo} and {hi} order by id"
        )
    ]
    # shadow のログ (ts|json)。突き合わせは pir_id と文の数 (ブリーフの生成前 1 時間の中)
    logs = []
    for ln in psql(
        "select ts || '|' || line from run_logs where line like '%daily_focus_claim_gate_shadow\"%'"
        " order by ts"
    ):
        ts, _, rest = ln.partition("|")
        d = json.loads(rest[rest.find("{") :])
        if d.get("event") == "daily_focus_claim_gate_shadow":
            d["ts"] = ts
            logs.append(d)
    from datetime import datetime, timedelta

    def parse_ts(s: str) -> datetime:
        s = s.replace("T", " ")
        return datetime.fromisoformat(s + ":00" if s.endswith("+00") else s)

    eligible: list[dict[str, Any]] = []
    flagged: list[dict[str, Any]] = []
    excl = {"not_applicable": 0, "match_not_unique": 0, "refetched_after": 0}
    for b in briefs:
        gen = parse_ts(b["gen"])
        window = [d for d in logs if timedelta(0) <= gen - parse_ts(d["ts"]) <= timedelta(hours=1)]
        for sec_idx, sec in enumerate(b["pir"] or []):
            summary = (sec.get("summary") or "").strip()
            if not summary:
                continue
            sents = split_claim_sentences(summary)
            log = next(
                (d for d in window if d["sentence_count"] == len(sents) and not d.get("_u")), None
            )
            if log is not None:
                log["_u"] = 1
            ev = []
            ok = True
            for i, m in enumerate(sec.get("matches") or [], start=1):
                rows = psql(
                    "select json_build_object('aid',article_id,'summary',summary,'feed',feed_title,"
                    "'imp',importance,'bf',body_fetched_at) from articles where url = "
                    + _q(m["url"])
                    + " and title = "
                    + _q(m["title"])
                    + " and status='posted' and duplicate_of is null"
                    + f" and created_at <= '{b['gen']}'::timestamptz"
                    + f" and created_at >= '{b['gen']}'::timestamptz - interval '48 hours'"
                    + " order by created_at desc"
                )
                arts = [json.loads(r) for r in rows]
                if len({a["aid"] for a in arts}) != 1:
                    ok = False
                    excl["match_not_unique"] += 1
                    break
                a = arts[0]
                if a["bf"] and parse_ts(a["bf"]) > gen:
                    ok = False
                    excl["refetched_after"] += 1
                    break
                ev.append(
                    {
                        "head": f"[記事{i}] [{m.get('importance')}] {m['title']} ({m.get('feed')})",
                        "text": a["summary"] or "",
                    }
                )
            if not ok or not ev:
                continue
            failed = set(log["failed_index"]) if log else set()
            for si, s in enumerate(sents):
                if focus_v6.is_not_applicable(s):
                    excl["not_applicable"] += 1
                    continue
                it = {
                    "id": f"df:{b['id']}:{sec_idx}:{si}",
                    "source": "df",
                    "split": "measure",
                    "sentence": s,
                    "evidence": ev,
                    "cited": None,
                    "label": None,
                    "label_source": None,
                }
                (flagged if si in failed else eligible).append(it)
    rng.shuffle(eligible)
    for it in flagged:
        it["source"] = "df_flagged"
        it["split"] = "flagged"
    print(f"df: eligible={len(eligible)} flagged={len(flagged)} excl={excl}")
    return eligible[:N_DF] + flagged


def _q(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rng_en = random.Random(SEED)
    rng_df = random.Random(SEED + 1)
    items = s5_items() + ledger_items() + en_items(rng_en) + df_items(rng_df)
    path = OUT / "items.jsonl"
    with path.open("w", encoding="utf-8") as fh:
        for it in items:
            fh.write(json.dumps(it, ensure_ascii=False) + "\n")
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    counts: dict[str, int] = {}
    for it in items:
        k = f"{it['source']}/{it['split']}/{it['label']}"
        counts[k] = counts.get(k, 0) + 1
    manifest = {"items_sha256": sha, "seed": SEED, "counts": counts}
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
