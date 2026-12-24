# ruff: noqa: E501
"""S26 要約 (summary) 教師の全件の決定論の検査 (11-13 夜、s26 教師の全件監査)。

対象 = data/mlx/dataset_s26_rb3_sirword の [task: summary] 全行 (train+valid)。dataset は読むだけ。
出力 (本文は書かない — 行の id・型・字数・sha だけ):
  data/eval/s26_teacher_audit/summary_full/rows.jsonl   行の索引 (id・origin・入力/出力の sha256)
  data/eval/s26_teacher_audit/summary_full/det.jsonl    行ごとの検出 (型・欄)
  data/eval/s26_teacher_audit/summary_full/det_summary.json  型別の件数 + 対処の欄の定型の頻度

    .venv/bin/python -m scripts.s26_audit.summary_full.det [--dataset DIR]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
DATASET = ROOT / "data/mlx/dataset_s26_rb3_sirword"
OUT = ROOT / "data/eval/s26_teacher_audit/summary_full"
UNTRANS_WT = Path("/path/to/kuebiko-wt")

TITLE_RE = re.compile(r"【記事タイトル】\n(.*?)\n\n【記事 ソース】\n(.*?)\n【記事 本文】\n", re.S)
BODY_END = "\n\n---\n\n# フィールド別の判定基準"

KEYS = {"analyst_note", "category", "importance", "involved_countries", "iocs", "malware_families", "mitre_evidence", "mitre_techniques", "remediation", "summary", "title_ja", "tools", "victim_city", "victim_country", "victim_orgs", "victim_sector"}
CATEGORIES = {"geopolitical", "incident", "breach", "other", "malware", "advisory", "vulnerability", "apt", "policy", "research", "apt_leak"}
TEXT_FIELDS = ("title_ja", "summary", "analyst_note", "remediation")

META_RE = re.compile(r"訂正|以下が|以下は.{0,10}(要約|訳|JSON)|\(訳\)|（訳）|^注[:：]|\n注[:：]|申し訳|I cannot|I can't|ご要望|作成しました|要約しました|出力します|承知しました|かしこまりました|As an AI|```|\[task:|【記事|# フィールド別|判定基準|出力例")
SENT_SPLIT = re.compile(r"(?<=[。！？!?])\s*|\n+")
KANA = re.compile(r"[ぁ-ゖァ-ヺ]")
CVE_RE = re.compile(r"CVE-\d{4}-\d{4,7}", re.I)
IP_RE = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
HASH_RE = re.compile(r"(?<![0-9a-fA-F])(?:[0-9a-fA-F]{64}|[0-9a-fA-F]{40}|[0-9a-fA-F]{32})(?![0-9a-fA-F])")
URL_RE = re.compile(r"https?://[^\s\"'」）)]+")
YEAR_RE = re.compile(r"(?<!\d)(19\d{2}|20\d{2})(?=年|/|-)")
NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
SENT_END = ("。", ")", "）", "」", "!", "?", "！", "？", ".", "』")


def sha(t: str) -> str:
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def material(user: str) -> tuple[str, str, str]:
    m = TITLE_RE.search(user)
    if not m:
        return "", "", user
    body = user[m.end() : user.rindex(BODY_END)] if BODY_END in user else user[m.end() :]
    return m.group(1), m.group(2), body


def sentences(text: str) -> list[str]:
    return [s.strip() for s in SENT_SPLIT.split(text or "") if s and s.strip()]


def norm(s: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s)).lower()


def template_of(s: str) -> str:
    """定型の照合用: 英数字の語・数字を X に潰す (製品名・版番号の違いを同じ型に寄せる)。"""
    s = unicodedata.normalize("NFKC", s)
    s = CVE_RE.sub("CVE", s)
    s = re.sub(r"[A-Za-z0-9][A-Za-z0-9._\-/+:]*", "X", s)
    s = re.sub(r"(X\s*)+", "X", s)
    return re.sub(r"\s+", "", s)


def ident_issues(out: dict[str, Any], src: str) -> list[str]:
    srcn = norm(src)
    srcdigits = re.sub(r"[,\s]", "", unicodedata.normalize("NFKC", src))
    texts = " ".join(str(out.get(k) or "") for k in TEXT_FIELDS) + " " + " ".join(map(str, out.get("iocs") or []))
    issues = []
    for c in set(CVE_RE.findall(texts)):
        if c.lower() not in srcn:
            issues.append(f"cve:{c}")
    for ip in set(IP_RE.findall(texts)):
        if ip not in src and ip.replace(".", "[.]") not in src:
            issues.append("ip")
    for h in set(HASH_RE.findall(texts)):
        if h.lower() not in src.lower():
            issues.append("hash")
    for u in set(URL_RE.findall(texts)):
        if norm(u.rstrip(".,、。")) not in srcn:
            issues.append("url")
    for y in set(YEAR_RE.findall(texts)):
        if y not in src:
            issues.append(f"year:{y}")
    for n in set(NUM_RE.findall(texts)):
        d = n.replace(",", "")
        if len(re.sub(r"\D", "", d)) >= 3 and d not in srcdigits and not re.fullmatch(r"(19|20)\d{2}", d):
            issues.append("num3")
    return issues


def english_left(field: str, text: str) -> bool:
    for s in sentences(text):
        letters = len(re.findall(r"[A-Za-z]", s))
        if letters >= 40 and not KANA.search(s) and letters > 0.6 * len(s):
            return True
    return False


def check_row(out: dict[str, Any], title: str, feed: str, body: str, find_untranslated: Any) -> list[str]:
    f: list[str] = []
    keys = set(out)
    if keys != KEYS:
        f.append("contract:keys")
    if out.get("importance") not in ("high", "medium", "low"):
        f.append("contract:importance")
    if out.get("category") not in CATEGORIES:
        f.append("contract:category")
    for k in ("iocs", "mitre_techniques", "malware_families", "tools", "involved_countries", "victim_orgs", "mitre_evidence"):
        if not isinstance(out.get(k), list):
            f.append(f"contract:list:{k}")
    for k in TEXT_FIELDS:
        v = out.get(k)
        if v is not None and not isinstance(v, str):
            f.append(f"contract:type:{k}")
        if isinstance(v, str) and k != "analyst_note" and not v.strip():
            f.append(f"contract:empty:{k}")
    if not str(out.get("summary") or "").strip():
        f.append("contract:summary_empty")
    rem = out.get("remediation")
    if isinstance(rem, str) and rem.strip():
        rs = sentences(rem)
        if len(rs) > 2:
            f.append("rem:over_2_sentences")
        if len(rem) > 160:
            f.append("rem:over_160_chars")
        if "\n" in rem or re.search(r"(^|\n)\s*[・\-*•]|①|②|\(1\)|（1）|1\)", rem):
            f.append("rem:list_form")
    note = out.get("analyst_note")
    if isinstance(note, str) and "\n" in note.strip():
        f.append("note:multiline")
    # メタ文・プロンプトの断片
    for k in TEXT_FIELDS:
        if META_RE.search(str(out.get(k) or "")):
            f.append(f"meta:{k}")
    # 日本語でない段落
    for k in ("summary", "analyst_note", "remediation", "title_ja"):
        v = str(out.get(k) or "")
        if v and find_untranslated(v):
            f.append(f"untranslated:{k}")
        if v and english_left(k, v):
            f.append(f"english_left:{k}")
    # 繰り返し (欄の中・欄の間)
    allsent: list[tuple[str, str]] = []
    for k in ("summary", "analyst_note", "remediation"):
        ss = [norm(s) for s in sentences(str(out.get(k) or "")) if len(norm(s)) >= 12]
        cnt = Counter(ss)
        if any(v >= 2 for v in cnt.values()):
            f.append(f"repeat:sentence_in:{k}")
        allsent += [(k, s) for s in set(ss)]
        paras = [norm(p) for p in str(out.get(k) or "").split("\n\n") if len(norm(p)) >= 12]
        if len(paras) != len(set(paras)):
            f.append(f"repeat:paragraph_in:{k}")
    by = defaultdict(set)
    for k, s in allsent:
        by[s].add(k)
    if any(len(v) >= 2 for v in by.values()):
        f.append("repeat:sentence_across_fields")
    # 欄どうしのほぼ同文 (remediation が analyst_note・summary の文とほぼ同じ)
    if isinstance(rem, str) and isinstance(note, str) and rem and note and norm(rem) == norm(note):
        f.append("repeat:rem_equals_note")
    # 途中で切れた
    for k in ("summary", "analyst_note", "remediation"):
        v = str(out.get(k) or "").strip()
        if v and not v.endswith(SENT_END):
            f.append(f"truncated:{k}")
    # 入力に無い識別子
    src = f"{title}\n{feed}\n{body}"
    f += [f"ident:{x}" for x in ident_issues(out, src)]
    # 箇条の水増し: 配列の重複
    for k in ("iocs", "mitre_techniques", "malware_families", "tools", "victim_orgs", "involved_countries"):
        v = out.get(k) or []
        if len(v) != len({json.dumps(x, ensure_ascii=False) for x in v}):
            f.append(f"repeat:list_dup:{k}")
    return f


def load_rows(ds: Path) -> list[dict[str, Any]]:
    rows = []
    for split in ("train", "valid"):
        for i, line in enumerate((ds / f"{split}.jsonl").read_text("utf-8").splitlines()):
            if not line.strip():
                continue
            r = json.loads(line)
            if not r["messages"][0]["content"].startswith("[task: summary]"):
                continue
            rows.append({"id": f"{split}:{i}", "split": split, "line": i, "row": r})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=str(DATASET))
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    sys.path.insert(0, str(UNTRANS_WT))
    from src.cti.translation_untranslated import find_untranslated

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = load_rows(Path(args.dataset))
    idx, det = [], []
    type_counts: Counter[str] = Counter()
    rows_with: Counter[str] = Counter()
    by_input: Counter[str] = Counter()
    rem_exact: Counter[str] = Counter()
    rem_tmpl: Counter[str] = Counter()
    rem_sent: Counter[str] = Counter()
    rem_sent_tmpl: Counter[str] = Counter()
    note_sent_tmpl: Counter[str] = Counter()
    for d in rows:
        r = d["row"]
        user, asst = r["messages"][0]["content"], r["messages"][-1]["content"]
        by_input[sha(user)] += 1
        m = r.get("meta") or {}
        idx.append({"id": d["id"], "origin": m.get("origin"), "user_sha": sha(user), "out_sha": sha(asst), "meta_input_sha": m.get("input_sha"), "source_row_key": m.get("source_row_key"), "body_sha": m.get("body_sha")})
        try:
            out = json.loads(asst)
        except json.JSONDecodeError:
            det.append({"id": d["id"], "findings": ["contract:json"]})
            type_counts["contract:json"] += 1
            continue
        title, feed, body = material(user)
        fs = check_row(out, title, feed, body, find_untranslated)
        det.append({"id": d["id"], "origin": m.get("origin"), "findings": fs})
        for x in fs:
            type_counts[x] += 1
        for x in {x.split(":")[0] + ":" + x.split(":")[1] if x.count(":") >= 1 else x for x in fs}:
            rows_with[x] += 1
        rem = out.get("remediation")
        if isinstance(rem, str) and rem.strip():
            rem_exact[norm(rem)] += 1
            rem_tmpl[template_of(rem)] += 1
            for s in sentences(rem):
                rem_sent[norm(s)] += 1
                rem_sent_tmpl[template_of(s)] += 1
        for s in sentences(str(out.get("analyst_note") or "")):
            note_sent_tmpl[template_of(s)] += 1
    dup_inputs = sum(1 for v in by_input.values() if v > 1)
    n_rem = sum(rem_exact.values())

    def top(c: Counter[str], k: int = 25) -> list[dict[str, Any]]:
        # 定型の型 (英数字を X に潰した形) は本文の固有名詞を含まないので件数とともに残す
        return [{"count": v, "pattern": p[:80]} for p, v in c.most_common(k) if v >= 2]

    summary = {
        "dataset": str(args.dataset),
        "n_rows": len(rows),
        "origins": Counter(i["origin"] for i in idx),
        "duplicate_inputs": dup_inputs,
        "finding_rows_by_type": dict(sorted(rows_with.items(), key=lambda x: -x[1])),
        "finding_counts_detailed": dict(sorted(type_counts.items(), key=lambda x: -x[1])),
        "rows_with_any": sum(1 for x in det if x["findings"]),
        "remediation": {
            "non_null": n_rem,
            "null": len(rows) - n_rem,
            "exact_dup_groups": sum(1 for v in rem_exact.values() if v > 1),
            "rows_in_exact_dup_groups": sum(v for v in rem_exact.values() if v > 1),
            "template_dup_groups": sum(1 for v in rem_tmpl.values() if v > 1),
            "rows_in_template_dup_groups": sum(v for v in rem_tmpl.values() if v > 1),
            "sentence_reused_ge2_distinct": sum(1 for v in rem_sent.values() if v > 1),
            "top_sentence_templates": top(rem_sent_tmpl, 40),
            "top_whole_templates": top(rem_tmpl, 20),
        },
        "analyst_note_top_sentence_templates": top(note_sent_tmpl, 25),
    }
    (out_dir / "rows.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in idx), "utf-8")
    (out_dir / "det.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in det), "utf-8")
    (out_dir / "det_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({k: summary[k] for k in ("n_rows", "origins", "duplicate_inputs", "rows_with_any", "finding_rows_by_type")}, ensure_ascii=False, indent=1))
    print(json.dumps({k: v for k, v in summary["remediation"].items() if not k.startswith("top")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
