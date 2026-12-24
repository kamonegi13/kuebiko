# ruff: noqa: E501
"""s26 全件監査 (axes / judgment / ach / ach_aux): 監査・直し・読み直しの結果をまとめ、overlay と外す候補と集計を書く。

    .venv/bin/python -m scripts.s26_audit.full_ajx_finalize [--write]
--write で data/mlx/s26_teacher/fix_overlay_ajx.jsonl (前の版は .bak_<日付>) と OUT/exclude_candidates.json・OUT/summary.json を書く。
採用の条件: 直した出力が (1) JSON で読め契約の検査に新しい違反が無い (2) 読み直しで重い指摘が無い (1 回目の読み直しで
重いが残れば 2 回目の直し + 読み直し)。本文・出力は表示しない (件数・型だけ)。
"""

from __future__ import annotations

import argparse
import json
import shutil
from collections import Counter
from datetime import UTC, date, datetime
from typing import Any

from scripts.s26_audit.full_ajx_common import OUT, OVERLAY, TEACHER, is_article_id_finding, load_rows, read_jsonl, sha, strip_article_id, user_of
from scripts.s26_audit.full_ajx_det import check_output

#: 直した後に新しく現れてはいけない決定論の型 (識別子の候補は Opus の読み直しが確かめる)
BLOCKING = ("json_", "schema:", "excerpt_not_verbatim", "meta_text", "untranslated:", "repeat_sentence")


def _load(name: str) -> dict[str, dict[str, Any]]:
    p = OUT / f"{name}.jsonl"
    return {r["id"]: r for r in read_jsonl(p)} if p.exists() else {}


def _codes(findings: list[dict[str, str]]) -> Counter[str]:
    return Counter(f"{f['code']}|{f['field']}" for f in findings if f["code"].startswith(BLOCKING))


def new_blocking(task: str, user: str, old: str, new: str) -> list[str]:
    before, after = _codes(check_output(task, user, old)), _codes(check_output(task, user, new))
    return sorted((after - before).elements())


def reorder_like(old: str, new: str) -> str:
    """直した JSON の欄の順を元の出力に揃える (同じ欄の集合のときだけ)。"""
    try:
        o, n = json.loads(old), json.loads(new)
    except json.JSONDecodeError:
        return new
    if isinstance(o, dict) and isinstance(n, dict) and set(o) == set(n):
        n = {k: n[k] for k in o}
    return json.dumps(n, ensure_ascii=False)


def _source_sha_map() -> dict[str, str]:
    """dataset の入力の sha → 教師の元ファイルの出力の sha (据え置きの例は組み立てで claim_type を直しているので違う)。"""
    out: dict[str, str] = {}
    for p in TEACHER.glob("*_evfix_noupdate.jsonl"):
        for r in read_jsonl(p):
            out[sha(user_of(r))] = sha(r["messages"][-1]["content"])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    rows = {d["id"]: d for d in load_rows()}
    audit, fix, verify, fix2, verify2 = (_load(n) for n in ("audit", "fix", "verify", "fix2", "verify2"))
    src_sha = _source_sha_map()
    summary: dict[str, Any] = {}
    overlay: list[dict[str, Any]] = []
    exclude: list[dict[str, Any]] = []
    per_task: dict[str, Counter[str]] = {}
    kinds: dict[str, Counter[str]] = {}
    for i, d in rows.items():
        t = d["task"]
        c = per_task.setdefault(t, Counter())
        k = kinds.setdefault(t, Counter())
        c["行"] += 1
        old = d["row"]["messages"][-1]["content"]
        base = strip_article_id(t, old)  # ach の evidence[].article_id は決定論で外す (全行)
        au = audit.get(i)
        result: tuple[str, str, list[str], int, str] | None = None  # (新しい出力, 種別, 指摘の型, 確認された数, note)
        if not au or not au.get("ok"):
            c["監査 未了・失敗"] += 1
        else:
            fs = au["result"]["findings"]
            fs_opus = [f for f in fs if not is_article_id_finding(f)]
            if not fs:
                c["Opus: 問題なし"] += 1
            else:
                c["Opus: 重い" if any(f["severity"] == "重い" for f in fs) else "Opus: 軽いのみ"] += 1
                for f in fs:
                    k[f"{f['severity']}:{f['kind']}"] += 1
            fx = fix.get(i)
            if fx and fx.get("findings") is not None:
                fs_opus = fx["findings"]  # 直しの段に渡した指摘 (Opus の指摘 + 決定論の検査の注入、article_id を除く)
            if fs_opus and (not fx or not fx.get("ok")):
                c["直し 未了・失敗"] += 1
            elif fs_opus:
                confirmed = [x for x in fx["result"]["items"] if x["verdict"] == "違反"]
                kinds_s = sorted({f"{f['severity']}:{f['kind']}" for f in fs_opus})
                if not confirmed:
                    c["直しの確認で違反なし (Opus の直しなし)"] += 1
                else:
                    cand = None
                    for f_res, v_res in ((fx, verify.get(i)), (fix2.get(i), verify2.get(i))):
                        if not f_res or not f_res.get("fixed"):
                            continue
                        new = reorder_like(base, f_res["fixed"])
                        if new_blocking(t, user_of(d["row"]), old, new):
                            c["直しが決定論の検査に新しく当たった (1 回分)"] += 1
                            continue
                        if v_res and v_res.get("ok") and v_res.get("output_sha") == sha(f_res["fixed"]) and not any(ff["severity"] == "重い" for ff in v_res["result"]["findings"]):
                            cand = (new, f_res)
                            break
                    if cand is None:
                        reason = "直せない (材料不足)" if not fx.get("fixed") else "直しても読み直しで重い指摘が残る / 決定論の検査に当たる"
                        c["外す候補"] += 1
                        exclude.append({"id": i, "task": t, "key": d["key"], "reason": reason, "finding_kinds": kinds_s,
                                        "fix_note": (fx["result"] or {}).get("note", "")[:200]})
                    else:
                        result = (cand[0], "opus", kinds_s, len(confirmed), cand[1]["result"]["note"][:200])
        if result is None and base != old:
            result = (base, "deterministic", ["軽い:形式・契約の違反 (evidence[].article_id)"], 0, "契約に無い evidence[].article_id を外した")
        if result is None:
            continue
        new, how, kinds_s, n_conf, note = result
        if sha(new) == sha(old):
            c["直しの結果が元と同じ"] += 1
            continue
        c["直した (Opus)" if how == "opus" else "直した (article_id を外しただけ)"] += 1
        meta = d["row"].get("meta") or {}
        rec = {"task": t, "input_sha": d["key"], "user_sha": sha(user_of(d["row"])), "old_assistant_sha256": sha(old), "assistant": new,
               "fix": {"kind": f"s26_full_audit:{how}", "fixed_by": "claude-opus-5-5/medium" if how == "opus" else "rule:strip_article_id",
                       "fixed_at": datetime.now(UTC).isoformat(timespec="seconds"), "finding_kinds": kinds_s, "n_confirmed": n_conf, "note": note}}
        if meta.get("input_sha_before_vnext"):
            rec["input_sha_before_vnext"] = meta["input_sha_before_vnext"]
        if rec["user_sha"] in src_sha and src_sha[rec["user_sha"]] != rec["old_assistant_sha256"]:
            rec["teacher_old_sha256"] = src_sha[rec["user_sha"]]
        overlay.append(rec)
    summary = {"per_task": {t: dict(v) for t, v in per_task.items()}, "finding_kinds": {t: dict(v) for t, v in kinds.items()},
               "overlay_rows": Counter(r["task"] for r in overlay), "exclude_candidates": Counter(r["task"] for r in exclude)}
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    if a.write:
        if OVERLAY.exists():
            shutil.copy2(OVERLAY, OVERLAY.with_name(OVERLAY.name + f".bak_{date.today():%Y%m%d}"))
        OVERLAY.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in sorted(overlay, key=lambda r: (r["task"], r["input_sha"]))), "utf-8")
        (OUT / "exclude_candidates.json").write_text(json.dumps(exclude, ensure_ascii=False, indent=1), "utf-8")
        (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), "utf-8")
        print("書いた:", OVERLAY, len(overlay), "行 / 外す候補", len(exclude))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
