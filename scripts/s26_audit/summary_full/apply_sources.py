# ruff: noqa: E501, RUF001, RUF002, RUF003
"""overlay の直しを要約の教師の元ファイルに欄単位で当てる (.bak_20261113_summaryfull を先に作る)。

元ファイル = origin ごと (rewrite / thin_s25 / orig_title / linked_s25)。origin=original (dataset_s22 の継承) は
元ファイルが他課題と共有の dataset_s22 なので当てない (組み立ての overlay だけで直る)。
欄の今の値が直す前の値なら差し替え、直した値なら何もしない、どちらでもなければ当てない (件数を数える)。
importance と、組み立てで上書きされる欄の食い違いは overlay が組み立て時に欄単位で吸収する。

    .venv/bin/python -m scripts.s26_audit.summary_full.apply_sources [--write]
"""

from __future__ import annotations

import argparse
import json
import shutil
from collections import Counter
from typing import Any

from scripts.s26_audit import common as c

TEACHER = c.ROOT / "data/mlx/teacher"
SOURCES = {
    "rewrite": ["summary_s24.jsonl"],
    "thin_s25": ["summary_s25_thin.jsonl"],
    "orig_title": ["summary_s24b_orig.jsonl"],
    "linked_s25": ["summary_s26_linked_v3y.jsonl", "summary_s26_linked_v3x.jsonl"],
}
OVERLAY = c.ROOT / "data/mlx/s26_summary_full_fix.jsonl"
BAK = ".bak_20261113_summaryfull"


def _key(meta: dict[str, Any]) -> str:
    return f"{meta['source_row_key']}:{meta['body_sha'][:12]}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--prev", help="前の版の overlay (元ファイルに既に当てた版)。欄の今の値がその版の値でも差し替える")
    args = ap.parse_args()
    rows = {}
    from scripts.s26_audit.summary_full.det import DATASET, load_rows

    for d in load_rows(DATASET):
        rows[d["id"]] = d["row"]
    ov = [json.loads(x) for x in OVERLAY.read_text("utf-8").splitlines() if x.strip()]
    prev: dict[str, dict[str, Any]] = {}
    if args.prev:
        for x in (c.ROOT / args.prev).read_text("utf-8").splitlines():
            if x.strip():
                e = json.loads(x)
                prev[e["fix"]["row_id_rb3_sirword"]] = json.loads(e["assistant"])
    stats: Counter[str] = Counter()
    for origin, files in SOURCES.items():
        fixes = {_key(rows[e["fix"]["row_id_rb3_sirword"]]["meta"]): e for e in ov if e["fix"]["origin"] == origin}
        for name in files:
            path = TEACHER / name
            src = c.read_jsonl(path)
            out = []
            for r in src:
                e = fixes.get(_key(r["meta"]))
                if e is None:
                    out.append(r)
                    continue
                cur = json.loads(r["messages"][-1]["content"])
                new = json.loads(e["assistant"])
                patched = dict(cur)
                pv = prev.get(e["fix"]["row_id_rb3_sirword"])
                # 前の版で直して今回は元に戻した欄 (changed_fields から外れた欄) も、元の値に戻す
                fields = list(e["fix"]["changed_fields"]) + ([k for k in pv if k not in e["fix"]["changed_fields"] and cur.get(k) == pv[k] and pv[k] != new.get(k)] if pv else [])
                for k in fields:
                    if cur.get(k) == new[k]:
                        stats[f"{name}: 既に直っている欄"] += 1
                    elif cur.get(k) == e["old_fields"].get(k, new[k]) or (e["fix"]["row_id_rb3_sirword"] in prev and cur.get(k) == prev[e["fix"]["row_id_rb3_sirword"]].get(k)):
                        patched[k] = new[k]
                        stats[f"{name}: 直した欄"] += 1
                    else:
                        stats[f"{name}: 元の値が違い当てない欄 ({k})"] += 1
                if patched != cur:
                    stats[f"{name}: 直した行"] += 1
                    r = {**r, "messages": [*r["messages"][:-1], {**r["messages"][-1], "content": json.dumps(patched, ensure_ascii=False)}],
                         "meta": {**r["meta"], "output_fix": {**e["fix"], "applied_to_source": True}}}
                out.append(r)
            stats[f"{name}: overlay の該当"] = sum(_key(r["meta"]) in fixes for r in src)
            if args.write:
                bak = path.with_name(path.name + BAK)
                if not bak.exists():
                    shutil.copy2(path, bak)
                path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out), "utf-8")
    for k, v in sorted(stats.items()):
        print(k, v)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
