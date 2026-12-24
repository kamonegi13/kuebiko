"""S26-INHERITED-AUDIT の付け替え・外しを dataset のコピーへ当てる (元の dataset は変えない)。

    python -m scripts.s26_audit.apply_inherited_fixes --in-dir data/mlx/dataset_X --out-dir data/mlx/dataset_X_ia
行は meta.input_sha (無ければ入力の sha256) で照合する。fixes/replace.jsonl の行は教師の出力 (最後の assistant) を差し替え、
fixes/drop.json の鍵の行は外す。manifest.json の件数と合わなければ失敗する。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.s26_audit.common import ROOT, read_jsonl
from scripts.s26_audit.inherited import OUT, row_key

FIX = OUT / "fixes"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()
    src, dst = ROOT / a.in_dir, ROOT / a.out_dir
    if dst.exists():
        raise SystemExit(f"出力先がある: {dst}")
    repl = {r["key"]: r for r in read_jsonl(FIX / "replace.jsonl")}
    drop = set(json.loads((FIX / "drop.json").read_text("utf-8")))
    dst.mkdir(parents=True)
    n_rep = n_drop = 0
    for split in ("train", "valid"):
        out: list[str] = []
        for r in read_jsonl(src / f"{split}.jsonl"):
            k = row_key(r)
            if k in drop:
                n_drop += 1
                continue
            if k in repl:
                msgs = [*r["messages"][:-1], {**r["messages"][-1], "content": repl[k]["new_assistant"]}]
                r = {**r, "messages": msgs, "meta": {**r.get("meta", {}), "inherited_audit": "relabeled (S26-INHERITED-AUDIT)"}}
                n_rep += 1
            out.append(json.dumps(r, ensure_ascii=False))
        (dst / f"{split}.jsonl").write_text("".join(x + "\n" for x in out), "utf-8")
    m = json.loads((FIX / "manifest.json").read_text("utf-8"))
    if (n_rep, n_drop) != (len(m["replaced"]), len(m["dropped"])):
        print(f"警告: 当たった件数 (差し替え {n_rep}・外し {n_drop}) が manifest と違う (入力の dataset が別の版)")
        return 1
    print(f"差し替え {n_rep}・外し {n_drop} -> {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
