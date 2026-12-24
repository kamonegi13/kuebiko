# ruff: noqa: E501
"""S26-REBUILD-2: 組み直しで新しく入った教師の行を Opus で盲検の監査 (S26-TEACHER-AUDIT の物差しを流用)。

対象 = 組み直しの dataset (最終形 = SIR の語の置き換えの後) のうち、新しい 4 本の教師の行:
  型 D の ACH (ach_capability_s26)・常設の問いの claim の書き直し (claim_rewrite_standing_s26)・
  detect の書き手 (detect_claim_s26)・組織名の判定 (org_identity_s26_v2q)。
行は meta.input_sha を各教師の file と照合して特定する。審査役には教師の名前・出どころを見せない (盲検)。
物差しは common.OTHER_RUBRIC / CONFIRM_RUBRIC (s26-teacher-audit-other-v1 / confirm-v1) をそのまま使う。

    .venv/bin/python -m scripts.s26_audit.rebuild2 design --dataset data/mlx/dataset_s26_rb2_sirword   # 標本を凍結
    .venv/bin/python -m scripts.s26_audit.rebuild2 run        # 1 回目 (Opus)。ロックが塞がっていれば 75 で終わる
    .venv/bin/python -m scripts.s26_audit.rebuild2 confirm    # 重い指摘の確認 (Opus)
    .venv/bin/python -m scripts.s26_audit.rebuild2 aggregate  # summary.json と drop.json (確認された重い違反の行の input_sha)

drop.json は build_dataset_s26.py の S26_REBUILD2_DROP に差す (rebuild2.sh の既定)。
出力は件数・率・id だけ (本文・教師の出力・組織名は書かない)。Opus の上限は OPUS_CAP 回 (キャッシュの命中は数えない)。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.s26_audit import common as c
from scripts.s26_audit.run import Budget, StopError, call

ITEM = "S26-REBUILD-2-AUDIT"
OUT = c.OUT_DIR / "rebuild2"
TEACHERS = {
    "ach_capability": "data/mlx/teacher/ach_capability_s26.jsonl",
    "claim_rewrite": "data/mlx/teacher/claim_rewrite_standing_s26.jsonl",
    "detect_claim": "data/mlx/teacher/detect_claim_s26.jsonl",
    "org_identity": "data/mlx/teacher/org_identity_s26_v2q.jsonl",
}
#: 標本の割り当て (計 60)。型 D は一度も監査されていない行 (2 回の再監査の標本の外) を全数、残りを無作為
ALLOC = {"claim_rewrite": 8, "detect_claim": 14, "org_identity": 14}
CAP_PRIOR_AUDITS = ("data/mlx/s26_teacher/ach_capability/audit_seed26.json", "data/mlx/s26_teacher/ach_capability/audit_seed28.json")
SAMPLE_TOTAL = 60
SEED = 20261111
OPUS_CAP = 120
LOCK_BUSY_EXIT = 75


def _teacher_index() -> dict[str, tuple[str, str]]:
    """input_sha → (教師の名前, 行の key)。"""
    idx: dict[str, tuple[str, str]] = {}
    for name, rel in TEACHERS.items():
        for r in c.read_jsonl(c.ROOT / rel):
            m = r.get("meta", {})
            key = str(m.get("key") or m.get("source_id") or m.get("pair_id") or m["input_sha"][:16])
            if name == "org_identity":
                key = f"{m.get('pair_id')}:{m.get('question')}"
            idx[str(m["input_sha"])] = (name, key)
    return idx


def _dataset_rows(ds: Path) -> list[dict[str, Any]]:
    out = []
    for split in ("train", "valid"):
        for i, r in enumerate(c.read_jsonl(ds / f"{split}.jsonl")):
            out.append({"split": split, "line": i, "row": r})
    return out


def cmd_design(ds: Path) -> int:
    if (OUT / "design.json").exists():
        raise SystemExit("design.json がある (凍結済み)。作り直すなら退避してから")
    idx = _teacher_index()
    pool: dict[str, list[dict[str, Any]]] = {k: [] for k in TEACHERS}
    for d in _dataset_rows(ds):
        hit = idx.get(str(d["row"].get("meta", {}).get("input_sha", "")))
        if hit:
            pool[hit[0]].append({"id": f"{d['split']}:{d['line']}", "teacher": hit[0], "key": hit[1], "task": c.task_of(d["row"]), "row_sha": c.row_sha(d["row"]), "input_sha": d["row"]["meta"]["input_sha"]})
    audited = {x["key"] for p in CAP_PRIOR_AUDITS for x in json.loads((c.ROOT / p).read_text("utf-8"))}
    rng = random.Random(SEED)
    cap_never = [x for x in pool["ach_capability"] if x["key"] not in audited]
    items = [{**x, "stratum": "ach_capability:never_audited"} for x in sorted(cap_never, key=lambda x: x["id"])]
    for name, n in ALLOC.items():
        cand = sorted(pool[name], key=lambda x: x["id"])
        items += [{**x, "stratum": name} for x in rng.sample(cand, min(n, len(cand)))]
    rest = SAMPLE_TOTAL - len(items)
    if rest > 0:  # 型 D の監査済みの行から残りを埋める (再監査の副の線超えを確かめる)
        cand = sorted((x for x in pool["ach_capability"] if x["key"] in audited), key=lambda x: x["id"])
        items += [{**x, "stratum": "ach_capability:audited_before"} for x in rng.sample(cand, min(rest, len(cand)))]
    OUT.mkdir(parents=True, exist_ok=True)
    body = "".join(json.dumps(i, ensure_ascii=False, sort_keys=True) + "\n" for i in items)
    (OUT / "items.jsonl").write_text(body, "utf-8")
    design = {
        "item": ITEM, "fixed_at": datetime.now(UTC).isoformat(), "dataset": str(ds.relative_to(c.ROOT)),
        "dataset_files_sha256": {f"{ds.relative_to(c.ROOT)}/{s}.jsonl": c.sha256_file(ds / f"{s}.jsonl") for s in ("train", "valid")},
        "teachers_sha256": {k: c.sha256_file(c.ROOT / v) for k, v in TEACHERS.items()},
        "population": {k: len(v) for k, v in pool.items()}, "sample": dict(Counter(i["stratum"] for i in items)),
        "items_jsonl_sha256": c.sha256_text(body), "seed": SEED, "judge": c.JUDGE, "effort": c.EFFORT_OTHER,
        "rubrics": {c.OTHER_RUBRIC_ID: c.sha256_text(c.OTHER_RUBRIC), c.CONFIRM_RUBRIC_ID: c.sha256_text(c.CONFIRM_RUBRIC)},
        "opus_cap": OPUS_CAP,
        "drop_rule": "1 回目の重い指摘を確認の段で「重い違反」と判定された行を落とす (行単位)",
        "lines": {"型 D の副の線": "重い違反 ≤ 0.2 件/例 (確認後、型 D の標本)", "全体": "確認された重い違反のある行の率を教師ごとに報告 (合否は付けない)"},
    }
    (OUT / "design.json").write_text(json.dumps(design, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({k: design[k] for k in ("population", "sample")}, ensure_ascii=False))
    return 0


def _load() -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, dict[str, Any]]]:
    d = json.loads((OUT / "design.json").read_text("utf-8"))
    for rel, sha in d["dataset_files_sha256"].items():
        if c.sha256_file(c.ROOT / rel) != sha:
            raise SystemExit(f"凍結後に dataset が変わった: {rel}")
    if d["rubrics"] != {c.OTHER_RUBRIC_ID: c.sha256_text(c.OTHER_RUBRIC), c.CONFIRM_RUBRIC_ID: c.sha256_text(c.CONFIRM_RUBRIC)}:
        raise SystemExit("物差しの文が凍結と違う")
    items = c.read_jsonl(OUT / "items.jsonl")
    if c.sha256_text("".join(json.dumps(i, ensure_ascii=False, sort_keys=True) + "\n" for i in items)) != d["items_jsonl_sha256"]:
        raise SystemExit("items.jsonl が凍結と違う")
    rows = {f"{x['split']}:{x['line']}": x["row"] for x in _dataset_rows(c.ROOT / d["dataset"])}
    for it in items:
        if c.row_sha(rows[it["id"]]) != it["row_sha"]:
            raise SystemExit(f"行の sha が凍結と違う: {it['id']}")
    return d, items, rows


def _inputs(it: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    m = c.other_material(row)
    return {"課題": it["task"], "入力": m["input"], "教師の出力": m["output"]}


def _used() -> int:
    p = OUT / "opus_ledger.jsonl"
    return sum(r["opus_calls_charged"] for r in c.read_jsonl(p)) if p.exists() else 0


async def _pass1(items: list[dict[str, Any]], rows: dict[str, dict[str, Any]], budget: Budget) -> list[dict[str, Any]]:
    sem = asyncio.Semaphore(4)
    rubric = f"{c.OTHER_RUBRIC}\n<!-- {c.OTHER_RUBRIC_ID} -->"
    out: list[dict[str, Any]] = []

    async def one(it: dict[str, Any]) -> None:
        async with sem:
            v = await call(c.QUESTIONS[("other", 1)], _inputs(it, rows[it["id"]]), c.OtherAudit, rubric=rubric, effort=c.EFFORT_OTHER, budget=budget, max_tokens=3000, dry=False)
        out.append({"id": it["id"], "ok": v is not None, "result": v.model_dump() if v else None})

    try:
        await asyncio.gather(*(one(i) for i in items))
    finally:
        _merge(out, "pass1.jsonl")
    return out


async def _confirm(items: list[dict[str, Any]], rows: dict[str, dict[str, Any]], budget: Budget) -> None:
    by = {i["id"]: i for i in items}
    targets = [r for r in c.read_jsonl(OUT / "pass1.jsonl") if r["ok"] and any(f["severity"] == "重い" for f in r["result"]["findings"])]
    rubric = f"{c.CONFIRM_RUBRIC}\n<!-- {c.CONFIRM_RUBRIC_ID} -->"
    sem = asyncio.Semaphore(4)
    out: list[dict[str, Any]] = []

    async def one(r: dict[str, Any]) -> None:
        heavy = [f for f in r["result"]["findings"] if f["severity"] == "重い"]
        findings = [{"id": f"指摘{n + 1}", "kind": f["kind"], "quote": f["quote"], "reason": f["reason"]} for n, f in enumerate(heavy)]
        async with sem:
            v = await call(c.QUESTIONS[("confirm", 1)], {**_inputs(by[r["id"]], rows[r["id"]]), "指摘": findings}, c.ConfirmVerdict, rubric=rubric, effort=c.EFFORT_OTHER, budget=budget, max_tokens=2000, dry=False)
        out.append({"id": r["id"], "n_heavy": len(heavy), "ok": v is not None, "result": v.model_dump() if v else None})

    try:
        await asyncio.gather(*(one(r) for r in targets))
    finally:
        _merge(out, "confirm.jsonl")
    print("確認の対象", len(targets))


def _merge(results: list[dict[str, Any]], name: str) -> None:
    path = OUT / name
    done = {r["id"]: r for r in c.read_jsonl(path)} if path.exists() else {}
    for r in results:
        if r["ok"] or r["id"] not in done:
            done[r["id"]] = r
    path.write_text("".join(json.dumps(done[k], ensure_ascii=False) + "\n" for k in sorted(done)), "utf-8")


def _ledger(stage: str, budget: Budget) -> None:
    row = {"time": datetime.now(UTC).isoformat(), "item": ITEM, "stage": stage, "judge": c.JUDGE, "effort": c.EFFORT_OTHER,
           "rubric": f"{c.OTHER_RUBRIC_ID} + {c.CONFIRM_RUBRIC_ID}", "opus_calls_charged": budget.used, "budget_limit": budget.limit,
           "cache_hits": budget.hits, "n_failed": budget.failed, "refused": budget.refused}
    print(json.dumps(row, ensure_ascii=False))
    c.append_jsonl(c.LEDGER, [row])
    c.append_jsonl(OUT / "opus_ledger.jsonl", [row])


def cmd_stage(stage: str) -> int:
    _d, items, rows = _load()
    budget = Budget(stage, OPUS_CAP - _used())
    sys.path.insert(0, str(c.ROOT))
    from scripts.replay._lock import AdjudicationLockBusyError, adjudication_lock

    try:
        with adjudication_lock(c.LOCK, owner=f"{ITEM}:{stage}"):
            try:
                if stage == "run":
                    asyncio.run(_pass1(items, rows, budget))
                else:
                    asyncio.run(_confirm(items, rows, budget))
            except StopError as exc:
                print("止めた:", exc)
                return 2
            finally:
                _ledger(stage, budget)
    except AdjudicationLockBusyError:
        print("裁定のロックが塞がっている")
        return LOCK_BUSY_EXIT
    return 0


def cmd_aggregate() -> int:
    d, items, _rows = _load()
    p1 = {r["id"]: r for r in c.read_jsonl(OUT / "pass1.jsonl")}
    cf = {r["id"]: r for r in c.read_jsonl(OUT / "confirm.jsonl")} if (OUT / "confirm.jsonl").exists() else {}
    per: dict[str, Counter[str]] = {}
    drop: list[str] = []
    dropped_ids: list[dict[str, str]] = []
    kinds: Counter[str] = Counter()
    for it in items:
        s = per.setdefault(it["teacher"], Counter())
        r = p1.get(it["id"])
        if not r or not r["ok"]:
            s["未完了"] += 1
            continue
        s["n"] += 1
        heavy = [f for f in r["result"]["findings"] if f["severity"] == "重い"]
        s["1回目の重い指摘"] += len(heavy)
        s["軽い指摘"] += sum(f["severity"] == "軽い" for f in r["result"]["findings"])
        s["境界"] += int(r["result"]["label_boundary"])
        if not heavy:
            continue
        conf = cf.get(it["id"])
        if not conf or not conf["ok"]:
            s["確認が未完了"] += 1
            continue
        verdicts = [x["verdict"] for x in conf["result"]["items"]]
        n_conf = sum(v == "重い違反" for v in verdicts)
        s["確認された重い違反"] += n_conf
        for f, v in zip(heavy, verdicts, strict=False):
            if v == "重い違反":
                kinds[f"{it['teacher']}:{f['kind']}"] += 1
        if n_conf:
            s["落とす行"] += 1
            drop.append(it["input_sha"])
            dropped_ids.append({"id": it["id"], "teacher": it["teacher"], "key": it["key"], "stratum": it["stratum"]})
    summary = {
        "item": ITEM, "made_at": datetime.now(UTC).isoformat(), "design_items_sha256": d["items_jsonl_sha256"],
        "per_teacher": {k: dict(v) for k, v in per.items()},
        "heavy_per_row": {k: (round(v["確認された重い違反"] / v["n"], 3) if v["n"] else None) for k, v in per.items()},
        "confirmed_kinds": dict(kinds), "dropped": dropped_ids, "opus_used": _used(),
    }
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), "utf-8")
    (OUT / "drop.json").write_text(json.dumps(sorted(drop)), "utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["design", "run", "confirm", "aggregate"])
    ap.add_argument("--dataset", default="data/mlx/dataset_s26_rb2_sirword")
    a = ap.parse_args()
    if a.stage == "design":
        return cmd_design(c.ROOT / a.dataset)
    if a.stage == "aggregate":
        return cmd_aggregate()
    return cmd_stage(a.stage)


if __name__ == "__main__":
    raise SystemExit(main())
