# ruff: noqa: E501
"""意味の関門 v1 の測定の材料を作る (ホスト、DB は読むだけ、LLM なし)。

    uv run python scripts/semantic_gates_v1/build_items.py --data /Users/.../auto-post/data

出力 (data/eval/semantic_gates_v1/): scope_gold.jsonl (正解つき)・scope_pop.jsonl (直近 3 日)・
direction_pop.jsonl (10-01〜11-28 の向きのある改訂)。事前登録 docs/replay_prereg/semantic_gates_v1.md §1.2・§1.5・§2.1。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.semantic_gates.claim_direction import DIRECTIONAL_HYPOTHESES  # noqa: E402

_PSQL = [
    "docker",
    "exec",
    "-e",
    "PGOPTIONS=-c default_transaction_read_only=on",
    "postgres",
    "psql",
    "-U",
    "kuebiko",
    "-d",
    "kuebiko",
    "-v",
    "ON_ERROR_STOP=1",
    "-Atc",
]
_ART_COLS = (
    "a.article_id, a.title, coalesce(a.summary,''), coalesce(a.original_title,''), coalesce(a.url,''),"
    " coalesce(a.category,''), coalesce(k.kind,''), left(coalesce(a.body,''),1500)"
)
_NAMES = (
    "article_id",
    "title",
    "summary",
    "original_title",
    "url",
    "category",
    "kind",
    "body_head",
)


def _copy(sql: str) -> list[list[str]]:
    out = subprocess.run(
        [*_PSQL, f"COPY ({sql}) TO STDOUT WITH (FORMAT csv)"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return list(csv.reader(io.StringIO(out)))


def _articles(where: str) -> list[dict[str, str]]:
    sql = (
        f"SELECT DISTINCT ON (a.article_id) {_ART_COLS} FROM articles a"
        f" LEFT JOIN article_kinds k ON k.article_id = a.article_id WHERE {where}"
        " ORDER BY a.article_id, a.id DESC"
    )
    return [dict(zip(_NAMES, r, strict=True)) for r in _copy(sql)]


def _quote(ids: list[str]) -> str:
    return ",".join("'" + i.replace("'", "''") + "'" for i in ids)


def _gold(data: Path) -> dict[str, tuple[str, bool]]:
    out: dict[str, tuple[str, bool]] = {}
    for f in ("U2/gold.json", "U2/gold2.json"):
        for aid, v in json.loads((data / "eval" / f).read_text()).items():
            if v["label"] in ("roundup", "single"):
                out[aid] = ("u2", v["label"] == "roundup")
    for aid, v in json.loads((data / "eval/roundup_acc_1128/labels.json").read_text()).items():
        p1, p2 = v.get("p1"), v.get("p2")
        if p1 and p2 and p1["roundup"] == p2["roundup"]:
            out[aid] = ("acc1128", bool(p1["roundup"]))
    return out


def _fallback(data: Path) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    for f in ("U2/sample.json", "U2/sample2.json"):
        for x in json.loads((data / "eval" / f).read_text()):
            rows[x["article_id"]] = {"title": x["title"], "summary": x.get("summary") or ""}
    for line in (data / "eval/roundup_acc_1128/items.jsonl").read_text().splitlines():
        x = json.loads(line)
        rows[x["article_id"]] = {"title": x["title"], "summary": x.get("summary") or ""}
    return rows


#: s27 の範囲の教師 (article_scope) に使った記事 id。評価の標本に入れない (教師と評価を分ける)。
TEACHER_USED_IDS = "mlx/s27_teacher/scope/used_article_ids.json"


def _teacher_used(data: Path) -> set[str]:
    path = data / TEACHER_USED_IDS
    if not path.exists():
        return set()
    return set(json.loads(path.read_text())["ids"])


def _write(path: Path, rows: list[dict[str, object]]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    print(path.name, len(rows), hashlib.sha256(path.read_bytes()).hexdigest())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    a = ap.parse_args()
    out = a.data / "eval" / "semantic_gates_v1"
    out.mkdir(parents=True, exist_ok=True)
    gold = _gold(a.data)
    db = {r["article_id"]: r for r in _articles(f"a.article_id IN ({_quote(sorted(gold))})")}
    fb = _fallback(a.data)
    rows: list[dict[str, object]] = []
    for aid in sorted(gold):
        src, pos = gold[aid]
        r = db.get(aid) or {**dict.fromkeys(_NAMES, ""), "article_id": aid, **fb.get(aid, {})}
        rows.append({**r, "set": src, "gold_multi": pos, "from_db": aid in db})
    _write(out / "scope_gold.jsonl", rows)
    pop = _articles(
        "a.created_at >= '2026-11-25T00:00:00Z' AND a.created_at < '2026-11-28T00:00:00Z'"
        " AND a.summary IS NOT NULL AND a.summary <> ''"
    )
    used = _teacher_used(a.data)
    pop = [r for r in pop if r["article_id"] not in used]
    _write(out / "scope_pop.jsonl", [dict(r) for r in pop])
    hyps = _quote(sorted(DIRECTIONAL_HYPOTHESES))
    drows = _copy(
        "SELECT situation_id, rev, leading_hypothesis, claim, created_at FROM situation_revisions"
        " WHERE created_at >= '2026-10-01' AND created_at < '2026-11-29'"
        f" AND leading_hypothesis IN ({hyps}) ORDER BY id"
    )
    _write(
        out / "direction_pop.jsonl",
        [
            {"id": f"{s}#r{r}", "hypothesis": h, "claim": c, "created_at": t}
            for s, r, h, c, t in drows
        ],
    )


if __name__ == "__main__":
    main()
