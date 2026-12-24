# ruff: noqa: E501
"""決定論の検査を全行に (ioc_verify / dedup_judge / org_identity / detect_claim / kind / pair / 知識 QA)。

    .venv/bin/python -m scripts.s26_audit.full_aux_carry_det [--dataset DIR]
出力: data/eval/s26_full_audit/aux_carry/det.jsonl (鍵・型・件数のみ。本文なし) と det_summary.json。
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from scripts.s26_audit import full_aux_carry_common as C

META_RE = re.compile(r"訂正|以下(が|は|に)|\(訳\)|（訳）|注[:：]|申し訳|I cannot|I can't|ご要望|作成しました|承知しました|了解しました|お答えします|回答します|Here is|Sure,|As an AI|```")
LEAK_RE = re.compile(r"\[task:|【記事|【塊の|【既に追跡|【書き方】|## 判定基準|## 候補リスト|出力 JSON|JSON のみ|判定してください|答えてください|<候補番号>|<1文 or 空>")
CVE_RE = re.compile(r"CVE-\d{4}-\d{4,7}", re.I)
IP_RE = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
HASH_RE = re.compile(r"\b[0-9a-fA-F]{32,64}\b")
URL_RE = re.compile(r"https?://[^\s\"'<>）)」]+")
NUM_RE = re.compile(r"\d[\d,，]*(?:\.\d+)?")
DATE_RE = re.compile(r"\d{4}[-/年]\d{1,2}(?:[-/月]\d{1,2}日?)?|\d{1,2}月\d{1,2}日")
#: (11-13 別担当の点検の型) 仮名の混じる日本語の文に残った中国語の語。find_untranslated (段落単位) では拾えないので語で数える。
#: 入力 (記事の題・名前) にそのまま在る語は原文表記の引用なので数えない
ZH_WORDS = ("漏洞", "修補", "修补", "駭客", "黑客", "軟體", "软件", "資安", "网络", "網絡", "數據", "数据", "資料外洩", "勒索軟體", "勒索软件", "用戶", "用户", "信息", "攻擊", "攻击", "釣魚", "钓鱼", "惡意", "恶意", "伺服器", "服务器", "與", "這", "們", "說", "讓", "還", "於是", "该", "這個", "这个", "并且", "以及其")
SENT_SPLIT = re.compile(r"(?<=[。！？!?])|\n")

SCHEMAS: dict[str, dict[str, Any]] = {
    "dedup_judge": {"keys": {"verdict", "reason"}, "enum": ("verdict", {"duplicate", "different", "unclear"})},
    "org_identity": {"keys": {"answer"}, "enum": ("answer", {"Yes", "No"})},
    "detect_claim": {"keys": {"claim", "domain", "skip_reason"}, "enum": ("domain", {"political", "military", "economic", "social", "infrastructure", "information", "cyber_incident", "geopolitical", "tech"})},
    "kind": {"keys": {"kind"}, "enum": ("kind", {"advisory", "exploitation", "breach", "stats", "roundup", "other"})},
    "pair": {"keys": {"same_event", "reason"}, "enum": None},
    "ioc_verify": {"keys": {"decisions"}, "enum": None},
}
JA_FIELDS = {"dedup_judge": ["reason"], "detect_claim": ["claim", "skip_reason"], "pair": ["reason"]}


def norm_num(s: str) -> str:
    return s.replace(",", "").replace("，", "")


def repeated_sentences(text: str) -> int:
    sents = [s.strip() for s in SENT_SPLIT.split(text) if len(s.strip()) >= 12]
    c = Counter(sents)
    paras = [p.strip() for p in text.split("\n\n") if len(p.strip()) >= 12]
    return sum(v - 1 for v in c.values() if v > 1) + sum(v - 1 for v in Counter(paras).values() if v > 1)


def english_ratio(s: str) -> float:
    letters = re.findall(r"[A-Za-z]", s)
    ja = re.findall(r"[぀-ヿ㐀-鿿]", s)
    return len(letters) / max(1, len(letters) + 2 * len(ja))


def unknown_ids(inp: str, out: str) -> dict[str, int]:
    res: dict[str, int] = {}
    low_in = inp.lower()
    for name, rx in (("cve", CVE_RE), ("ip", IP_RE), ("hash", HASH_RE), ("url", URL_RE)):
        miss = [x for x in set(rx.findall(out)) if x.lower() not in low_in]
        if miss:
            res[name] = len(miss)
    nin = {norm_num(x) for x in NUM_RE.findall(inp)}
    miss_num = [x for x in set(NUM_RE.findall(out)) if len(norm_num(x)) >= 2 and norm_num(x) not in nin]
    if miss_num:
        res["number"] = len(miss_num)
    din = set(DATE_RE.findall(inp))
    miss_d = [x for x in set(DATE_RE.findall(out)) if x not in din]
    if miss_d:
        res["date"] = len(miss_d)
    return res


def check_ioc(inp: str, obj: Any, flags: dict[str, Any]) -> None:
    n = len(re.findall(r"^\d+\. type=", inp, re.M))
    ids_in = [int(x) for x in re.findall(r"^(\d+)\. type=", inp, re.M)]
    decs = obj.get("decisions") if isinstance(obj, dict) else None
    if not isinstance(decs, list):
        flags["contract"] = "decisions が list でない"
        return
    ids = []
    for d in decs:
        if not isinstance(d, dict) or set(d) != {"id", "action", "reason"}:
            flags["contract"] = "decision の欄が違う"
            return
        if d["action"] not in ("keep", "drop"):
            flags["contract"] = "action の値"
        if not str(d["reason"]).strip():
            flags["empty_reason"] = flags.get("empty_reason", 0) + 1
        if len(str(d["reason"])) > 50:
            flags["reason_over50"] = flags.get("reason_over50", 0) + 1
        if english_ratio(str(d["reason"])) > 0.6:
            flags["reason_english"] = flags.get("reason_english", 0) + 1
        ids.append(d["id"])
    if sorted(ids) != sorted(ids_in) or len(ids) != n:
        flags["contract"] = f"id の被覆が違う (候補 {n}・出力 {len(ids)})"
    reasons = [str(d["reason"]) for d in decs]
    rc = Counter(r for r in reasons if len(r) >= 12)
    rep = sum(v - 1 for v in rc.values() if v > 1)
    if rep:
        flags["reason_repeat"] = rep


def check_row(task: str, row: dict[str, Any], fu: Any) -> dict[str, Any]:
    inp = C.input_text(row)
    out = row["messages"][-1]["content"]
    flags: dict[str, Any] = {}
    if task == "none":
        if META_RE.search(out):
            flags["meta_phrase"] = True
        if repeated_sentences(out):
            flags["repeat"] = repeated_sentences(out)
        if not re.search(r"[.!?)\]\"”。]\s*$", out.strip()):
            flags["truncated"] = True
        if LEAK_RE.search(out):
            flags["prompt_leak"] = True
        return flags
    try:
        obj = json.loads(out)
    except json.JSONDecodeError:
        flags["json_invalid"] = True
        return flags
    sch = SCHEMAS[task]
    if not isinstance(obj, dict) or set(obj) != sch["keys"]:
        flags["contract"] = f"欄 {sorted(obj) if isinstance(obj, dict) else type(obj).__name__}"
    elif sch["enum"] and obj[sch["enum"][0]] not in sch["enum"][1]:
        flags["contract"] = f"{sch['enum'][0]} の値"
    if task == "ioc_verify":
        check_ioc(inp, obj, flags)
    if task == "pair" and isinstance(obj, dict) and not isinstance(obj.get("same_event"), bool):
        flags["contract"] = "same_event が bool でない"
    if task == "detect_claim" and isinstance(obj, dict):
        cl, sk = str(obj.get("claim", "")), str(obj.get("skip_reason", ""))
        if bool(cl.strip()) == bool(sk.strip()):
            flags["contract"] = "claim と skip_reason の片方だけ、になっていない"
        if cl and cl.count("。") > 1:
            flags["multi_sentence"] = cl.count("。")
        if cl and not cl.rstrip().endswith("。"):
            flags["claim_no_period"] = True
        if len(cl) > 200:
            flags["claim_over200"] = len(cl)
        if re.search(r"再浮上|再燃|相次", cl) and not re.search(r"再浮上|再燃|相次", inp.split("【塊の記事】")[-1]):
            flags["eval_word_not_in_input"] = True
        if re.search(r"が報じ|によると", cl):
            flags["outlet_attribution"] = True
    text_fields = []
    if isinstance(obj, dict):
        for f in JA_FIELDS.get(task, []):
            v = obj.get(f)
            if isinstance(v, str) and v.strip():
                text_fields.append(v)
        if task == "ioc_verify":
            text_fields += [str(d.get("reason", "")) for d in obj.get("decisions", []) if isinstance(d, dict)]
    jt = "\n".join(text_fields)
    if jt:
        if META_RE.search(jt):
            flags["meta_phrase"] = True
        if LEAK_RE.search(jt):
            flags["prompt_leak"] = True
        if fu(jt) is not None:
            flags["untranslated"] = True
        zh = [w for w in ZH_WORDS if w in jt and w not in inp]
        if zh:
            flags["zh_word"] = len(zh)
        for f in text_fields:
            if len(f) >= 20 and english_ratio(f) > 0.6:
                flags["english_field"] = flags.get("english_field", 0) + 1
        if task != "ioc_verify" and repeated_sentences(jt):
            flags["repeat"] = repeated_sentences(jt)
        ids = unknown_ids(inp, jt)
        if ids:
            flags["unknown_ids"] = ids
    return flags


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=None)
    ap.add_argument("--out", default="det")
    a = ap.parse_args()
    if a.dataset:
        C.DATASET = C.ROOT / a.dataset
    fu = C.untranslated_detector()
    rows = C.load_rows()
    C.OUT.mkdir(parents=True, exist_ok=True)
    per_task: dict[str, Counter[str]] = defaultdict(Counter)
    inputs_seen: dict[str, list[str]] = defaultdict(list)
    out_rows = []
    for it in rows:
        flags = check_row(it["task"], it["row"], fu)
        inputs_seen[C.out_sha(C.input_text(it["row"]))].append(it["key"])
        per_task[it["task"]]["rows"] += 1
        for k, v in flags.items():
            if k == "unknown_ids":
                for kk in v:
                    per_task[it["task"]][f"unknown_ids.{kk}"] += 1
            else:
                per_task[it["task"]][k if k != "contract" else "contract"] += 1
        out_rows.append({"task": it["task"], "key": it["key"], "split": it["split"], "line": it["line"], "flags": flags})
    dups = {k: v for k, v in inputs_seen.items() if len(v) > 1}
    (C.OUT / f"{a.out}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out_rows), "utf-8")
    summary = {"per_task": {t: dict(c) for t, c in per_task.items()}, "duplicate_inputs": len(dups)}
    (C.OUT / f"{a.out}_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
