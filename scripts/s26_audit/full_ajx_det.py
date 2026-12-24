# ruff: noqa: E501
"""s26 全件監査: axes / judgment / ach / ach_aux の決定論の検査 (全行)。

    .venv/bin/python -m scripts.s26_audit.full_ajx_det            # dataset の全行 → data/eval/s26_full_audit/ajx/det.jsonl
    check_output(task, user, assistant) は修正の検証 (full_ajx_fix) からも使う。

型 (findings の code):
  json_*            JSON として読めない・前後に余計な文字・途中で切れた
  schema:*          sft_gate_schemas の契約 + 課題ごとの追加の契約 (範囲・件数・欄の空・入力に無い id)
  meta_text         前置き・注釈・メタ文 (「訂正」「以下が」「注:」「申し訳」「I cannot」等)
  leak              指示文・課題の印・プロンプトの断片の漏れ
  untranslated:*    日本語であるべき欄に日本語でない段落 (find_untranslated) / 英語のまま (en)
  repeat_sentence   12 字以上の同じ文が 2 回以上 / 同じ項目の重複
  ident_not_in_input:*  入力に無い識別子 (CVE・IP・ハッシュ・URL・数値・日付) — 候補 (Opus が確かめる)
  excerpt_not_verbatim  ACH の evidence.excerpt が新着ソース本文に逐語で無い
  dup_input         同じ入力 (key) が複数行
本文・出力は書き出さない (行 id・型・欄名・短い値の型だけ)。
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from typing import Any

from scripts.s26_audit.full_ajx_common import OUT, ROOT, ach_aux_form, load_rows, user_of

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from sft_gate_schemas import SCHEMA_CHECKS  # noqa: E402


def _load_untranslated() -> Any:
    """worktree (auto-post-wt-untrans) の検出器をファイルの位置で読む (本流の src にはまだ無い)。"""
    import importlib.util

    path = "/path/to/kuebiko-wt/src/cti/translation_untranslated.py"
    spec = importlib.util.spec_from_file_location("translation_untranslated_wt", path)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules["translation_untranslated_wt"] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod.find_untranslated


find_untranslated = _load_untranslated()

_KANA = re.compile(r"[ぁ-ゖァ-ヺ]")
_ASCII_ALPHA = re.compile(r"[A-Za-z]")
META_START = re.compile(r"^\s*(訂正|以下が|以下は|以下に|注[:：]|※注|申し訳|承知|了解|はい[、。]|Here is|Here's|Note:|Sure)")
META_ANY = re.compile(r"(申し訳|I cannot|I can't|I'm sorry|ご要望|作成しました|出力します|回答します|As an AI|（訳）|\(訳\)|以下が日本語訳|訂正:)")
LEAK = re.compile(r"(\[task:|<!--|\{\{|\{%|rubric|ルーブリック|プロンプト|教師|Opus|Claude|審査役|手順\s*[1-6１-６]\)|出力 JSON|指示に従)")
SENT_SPLIT = re.compile(r"(?<=[。！？!?])|\n|(?<=\.)\s")
JUDGMENT_ENUMS = {
    "editorial_stance": {"factual_report", "analytical", "opinion", "propaganda", "unknown"},
    "article_type": {"breaking", "advisory", "recap", "tutorial", "research", "press", "opinion"},
    "intent": {"espionage", "financial", "prepositioning", "disruption", "influence", "hacktivism", "coercion", "deterrence", "territorial", "subversion", "diplomacy", "unknown"},
    "confidence": {"high", "medium", "low"},
    "subject_confidence": {"high", "medium", "low"},
    "event_date_basis": {None, "occurred", "detected", "disclosed", "relative"},
}
JUDGMENT_KEYS = ["editorial_stance", "article_type", "intent", "confidence", "rationale", "technical", "event_date", "event_date_basis", "compromise_date", "i_infra", "subject_actor_id", "subject_confidence", "named_primary_actor", "subject_rationale"]
ATTR_BASIS = {"govt_confirmed", "vendor_confirmed", "victim_disclosed", "researcher_assessed", "tooling_similarity", "claimed_by_actor", "state_media_claim", "unattributed", "speculation"}
POLARITY = {"supports", "contradicts", "neutral"}
CLAIM_FORBIDDEN = re.compile(r"(新着|今回|今期|記事|ソース|根拠)")
STRUCTURAL_MARK = "claim_type: structural (問いへの答えは状態評価)"
MONTHS = {m: i + 1 for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"])}
MONTHS.update({m[:3]: v for m, v in list(MONTHS.items())})
MONTHS["sept"] = 9


def _f(code: str, field: str = "", note: str = "") -> dict[str, str]:
    return {"code": code, "field": field, "note": note[:80]}


# ------------------------------------------------------------------ 共通の文の検査


def _is_english(text: str) -> bool:
    t = re.sub(r"https?://\S+", "", text)
    letters = len(_ASCII_ALPHA.findall(t))
    nonspace = len(re.sub(r"\s", "", t))
    return not _KANA.search(t) and nonspace >= 20 and letters / max(nonspace, 1) >= 0.5


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in SENT_SPLIT.split(text) if s and len(s.strip()) >= 12]


def text_checks(fields: list[tuple[str, str]], japanese: bool = True) -> list[dict[str, str]]:
    """fields = [(欄名, 文)]。前置き・漏れ・未翻訳・英語・文の繰り返し。"""
    out: list[dict[str, str]] = []
    seen: Counter[str] = Counter()
    for name, text in fields:
        if not isinstance(text, str) or not text.strip():
            continue
        if META_START.search(text) or META_ANY.search(text):
            out.append(_f("meta_text", name))
        if LEAK.search(text):
            out.append(_f("leak", name, LEAK.search(text).group(1)))  # type: ignore[union-attr]
        if japanese:
            u = find_untranslated(text)
            if u:
                out.append(_f(f"untranslated:{u.kind}", name))
            elif _is_english(text):
                out.append(_f("untranslated:en", name))
        for s in _sentences(text):
            seen[re.sub(r"\s+", "", s)] += 1
    for s, n in seen.items():
        if n >= 2:
            out.append(_f("repeat_sentence", "", f"{n} 回 / {len(s)} 字"))
    return out


def list_dup(name: str, items: Any) -> list[dict[str, str]]:
    if not isinstance(items, list):
        return []
    norm = [re.sub(r"\s+", "", str(x)) for x in items]
    return [_f("repeat_sentence", name, "項目の重複") for x, n in Counter(norm).items() if n >= 2 and x]


# ------------------------------------------------------------------ 識別子


def _norm_num(s: str) -> str:
    s = s.translate(str.maketrans("０１２３４５６７８９，．", "0123456789,."))
    return s.replace(",", "")


def _input_dates(user: str) -> set[tuple[int, int]]:
    u = user.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    md: set[tuple[int, int]] = set()
    for y, m, d in re.findall(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})", u):
        md.add((int(m), int(d)))
    for m, d in re.findall(r"(\d{1,2})月\s*(\d{1,2})日", u):
        md.add((int(m), int(d)))
    for m, d in re.findall(r"(?<![\d-])(\d{2})-(\d{2})(?![\d-])", u):
        md.add((int(m), int(d)))
    for mon, d in re.findall(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b", u):
        if mon.lower() in MONTHS:
            md.add((MONTHS[mon.lower()], int(d)))
    for d, mon in re.findall(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([A-Za-z]{3,9})\b", u):
        if mon.lower() in MONTHS:
            md.add((MONTHS[mon.lower()], int(d)))
    return md


def ident_checks(text: str, user: str, field: str = "") -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    nu = _norm_num(user)
    lu = user.lower()
    for cve in set(re.findall(r"CVE-\d{4}-\d{3,7}", text, re.I)):
        if cve.upper() not in user.upper():
            out.append(_f("ident_not_in_input:cve", field))
    for ip in set(re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text)):
        if ip not in user:
            out.append(_f("ident_not_in_input:ip", field))
    for h in set(re.findall(r"\b[a-fA-F0-9]{32,64}\b", text)):
        if h.lower() not in lu:
            out.append(_f("ident_not_in_input:hash", field))
    for url in set(re.findall(r"https?://[^\s\"'」）)]+", text)):
        if url.rstrip(".,") not in user:
            out.append(_f("ident_not_in_input:url", field))
    dates = _input_dates(user)
    t = text.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    for m, d in re.findall(r"(\d{1,2})月\s*(\d{1,2})日", t):
        if (int(m), int(d)) not in dates:
            out.append(_f("ident_not_in_input:date", field, f"{m}月{d}日"))
    for y in set(re.findall(r"(?<!\d)((?:19|20)\d{2})(?:年|-|/)", t)):
        if y not in nu:
            out.append(_f("ident_not_in_input:year", field, y))
    stripped = re.sub(r"(?:19|20)\d{2}[年\-/]\d{1,2}(?:[月\-/]\d{1,2}日?)?|\d{1,2}月\s*\d{1,2}日|CVE-\d{4}-\d+|\b\d{1,3}(?:\.\d{1,3}){3}\b", " ", _norm_num(t), flags=re.I)
    for num in set(re.findall(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w.])", stripped)):
        if len(num.replace(".", "")) < 2:
            continue
        if num not in nu:
            out.append(_f("ident_not_in_input:number", field, num))
    return out


# ------------------------------------------------------------------ 課題ごと


def _parse(assistant: str) -> tuple[Any, list[dict[str, str]]]:
    s = assistant.strip()
    try:
        return json.loads(s), ([] if s == assistant else [_f("json_whitespace")])
    except json.JSONDecodeError:
        pass
    try:
        obj, end = json.JSONDecoder().raw_decode(s)
        return obj, [_f("json_trailing_text", "", f"{len(s) - end} 字")]
    except json.JSONDecodeError:
        i = s.find("{")
        if i > 0:
            try:
                obj, _ = json.JSONDecoder().raw_decode(s[i:])
                return obj, [_f("json_leading_text", "", f"{i} 字")]
            except json.JSONDecodeError:
                pass
    return None, [_f("json_unparseable" if s.endswith("}") else "json_truncated")]


def check_axes(user: str, out: Any) -> list[dict[str, str]]:
    return [_f(f"schema:{e}") for e in SCHEMA_CHECKS["axes"](out)]


def check_judgment(user: str, out: Any) -> list[dict[str, str]]:
    if not isinstance(out, dict):
        return [_f("schema:not_object")]
    f: list[dict[str, str]] = []
    f += [_f("schema:extra_key", k) for k in out if k not in JUDGMENT_KEYS]
    f += [_f("schema:missing_key", k) for k in JUDGMENT_KEYS if k not in out]
    for k, allowed in JUDGMENT_ENUMS.items():
        if k in out and out[k] not in allowed:
            f.append(_f("schema:out_of_range", k, str(out[k])))
    if not isinstance(out.get("i_infra"), bool):
        f.append(_f("schema:not_bool", "i_infra"))
    ed = out.get("event_date")
    if ed is not None and not re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", str(ed)):
        f.append(_f("schema:date_format", "event_date"))
    cd = out.get("compromise_date")
    if cd is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(cd)):
        f.append(_f("schema:date_format", "compromise_date"))
    basis = out.get("event_date_basis")
    if ed is None and basis not in (None, "relative"):
        f.append(_f("schema:basis_without_date", "event_date_basis"))
    if ed is not None and basis in (None, "relative"):
        f.append(_f("schema:date_without_basis", "event_date_basis"))
    rep = re.search(r"報道日: (\d{4}-\d{2}-\d{2})", user)
    if ed and rep and str(ed)[: len(rep.group(1))] > rep.group(1) and len(str(ed)) == 10:
        f.append(_f("schema:event_after_report", "event_date"))
    if ed and len(str(ed)) == 10:
        y, m, d = map(int, str(ed).split("-"))
        if (m, d) not in _input_dates(user):
            f.append(_f("ident_not_in_input:date", "event_date"))
    if cd and len(str(cd)) == 10:
        y, m, d = map(int, str(cd).split("-"))
        if (m, d) not in _input_dates(user):
            f.append(_f("ident_not_in_input:date", "compromise_date"))
    cm = re.search(r"候補 \(記事に登場した既知アクター\): (.*)", user)
    cands = set() if not cm or "候補なし" in cm.group(1) else {c.strip() for c in cm.group(1).split(",") if c.strip()}
    sid = out.get("subject_actor_id") or ""
    if sid and sid not in cands:
        f.append(_f("schema:subject_not_in_candidates", "subject_actor_id"))
    if out.get("article_type") == "recap" and sid:
        f.append(_f("schema:recap_with_subject", "subject_actor_id"))
    if (out.get("intent") == "unknown") != (out.get("rationale") is None):
        f.append(_f("schema:rationale_vs_unknown", "rationale"))
    for k, lim in (("rationale", 80), ("subject_rationale", 80)):
        v = out.get(k)
        if isinstance(v, str) and len(v) > lim * 1.25:
            f.append(_f("schema:too_long", k, f"{len(v)} 字"))
    if not sid and not (out.get("subject_rationale") or "").strip():
        f.append(_f("schema:empty_subject_rationale", "subject_rationale"))
    npa = out.get("named_primary_actor") or ""
    if npa and npa.lower() not in user.lower():
        f.append(_f("ident_not_in_input:actor_name", "named_primary_actor"))
    if re.search(r"(CISA|FBI|NSA|CERT|Cyber Command|Microsoft|Google|Mandiant|CrowdStrike|Kaspersky|ESET|Palo Alto|Unit 42|Russian|Chinese|North Korean|hackers)", npa, re.I):
        f.append(_f("schema:named_actor_forbidden_type", "named_primary_actor"))
    texts = [(k, out.get(k)) for k in ("rationale", "subject_rationale")]
    f += text_checks(texts)  # type: ignore[arg-type]
    f += text_checks([("technical", out.get("technical"))], japanese=False)  # type: ignore[list-item]
    for k in ("rationale", "subject_rationale", "technical"):
        if isinstance(out.get(k), str):
            f += ident_checks(out[k], user, k)
    return f


def _sources_block(user: str) -> str:
    for start in ("【新着ソース本文】", "【ソース本文】"):
        s = user.find(start)
        if s >= 0:
            e = user.find("【手順】", s)
            return user[s : e if e > 0 else len(user)]
    return user


def _ach_common(user: str, out: dict[str, Any], *, standing_check: bool) -> list[dict[str, str]]:
    from src.assessment.evidence_verify import excerpt_is_supported

    f: list[dict[str, str]] = []
    menu = re.findall(r"^\s*- ([a-z_]+) \(", user, re.M)
    src_idx = {int(n) for n in re.findall(r"^--- \[(\d+)\]", user, re.M)}
    sources = _sources_block(user)
    parts = re.split(r"^--- \[(\d+)\]", sources, flags=re.M)
    blocks = {int(parts[j]): parts[j + 1] for j in range(1, len(parts) - 1, 2)}
    ev = out.get("evidence")
    if not isinstance(ev, list):
        f.append(_f("schema:evidence_not_list", "evidence"))
        ev = []
    if "evidence は判定に最も効く 6 件まで" in user and len(ev) > 6:
        f.append(_f("schema:evidence_over_6", "evidence", str(len(ev))))
    for i, e in enumerate(ev):
        if not isinstance(e, dict):
            f.append(_f("schema:evidence_item", f"evidence[{i}]"))
            continue
        if "article_id" in e:
            f.append(_f("schema:evidence_article_id", f"evidence[{i}]"))
        extra = set(e) - {"index", "attribution_basis", "excerpt", "polarity", "article_id"}
        if extra:
            f.append(_f("schema:evidence_extra_key", f"evidence[{i}]", ",".join(sorted(extra))))
        if src_idx and e.get("index") not in src_idx:
            f.append(_f("schema:evidence_index_not_in_input", f"evidence[{i}]", str(e.get("index"))))
        if e.get("attribution_basis") not in ATTR_BASIS:
            f.append(_f("schema:attribution_basis_out_of_range", f"evidence[{i}]", str(e.get("attribution_basis"))))
        if e.get("polarity") not in POLARITY:
            f.append(_f("schema:polarity_out_of_range", f"evidence[{i}]"))
        if not excerpt_is_supported(str(e.get("excerpt") or ""), sources):
            f.append(_f("excerpt_not_verbatim", f"evidence[{i}]"))
        elif e.get("index") in blocks and not excerpt_is_supported(str(e.get("excerpt") or ""), blocks[e.get("index")]):
            f.append(_f("schema:excerpt_not_in_indexed_source", f"evidence[{i}]"))
    hyps = out.get("hypotheses")
    if isinstance(hyps, list):
        ids = [h.get("hypothesis") for h in hyps if isinstance(h, dict)]
        if menu and set(ids) != set(menu):
            f.append(_f("schema:hypotheses_vs_menu", "hypotheses", f"欠け {len(set(menu) - set(ids))} 余分 {len(set(ids) - set(menu))}"))
        if len(ids) != len(set(ids)):
            f.append(_f("schema:hypotheses_dup", "hypotheses"))
        for h in hyps:
            if not isinstance(h, dict) or not all(isinstance(h.get(k), int) and h.get(k) >= 0 for k in ("consistent", "inconsistent")):
                f.append(_f("schema:hypothesis_counts", "hypotheses"))
                break
        if menu and out.get("leading_hypothesis") not in menu:
            f.append(_f("schema:leading_not_in_menu", "leading_hypothesis"))
    else:
        f.append(_f("schema:hypotheses_not_list", "hypotheses"))
    for k in ("key_assumptions", "missing_evidence", "indicators"):
        v = out.get(k)
        if not isinstance(v, list) or not (1 <= len(v) <= 3):
            f.append(_f("schema:list_1_3", k, str(len(v)) if isinstance(v, list) else "not_list"))
        f += list_dup(k, v)
    if standing_check and STRUCTURAL_MARK in user and out.get("claim_type") != "structural":
        f.append(_f("schema:claim_type_not_structural", "claim_type"))
    texts: list[tuple[str, str]] = [("implication", out.get("implication") or "")]
    for k in ("key_assumptions", "missing_evidence", "indicators"):
        texts += [(k, str(x)) for x in out.get(k) or []]
    if "claim" in out:
        texts.append(("claim", out.get("claim") or ""))
    f += text_checks(texts)
    for name, t in texts:
        f += ident_checks(t, user, name)
    return f


def check_ach(user: str, out: Any) -> list[dict[str, str]]:
    if not isinstance(out, dict):
        return [_f("schema:not_object")]
    f = [_f(f"schema:{e}") for e in SCHEMA_CHECKS["ach"](out)]
    f += _ach_common(user, out, standing_check=True)
    claim = out.get("claim") or ""
    if not claim.strip():
        f.append(_f("schema:empty_claim", "claim"))
    if "2 文まで" in user and len([s for s in re.split(r"(?<=[。！？])", claim) if s.strip()]) > 2:
        f.append(_f("schema:claim_over_2_sentences", "claim"))
    if "claim には新着" in user and CLAIM_FORBIDDEN.search(claim):
        f.append(_f("schema:claim_meta_word", "claim", CLAIM_FORBIDDEN.search(claim).group(1)))  # type: ignore[union-attr]
    q = re.search(r"継続追跡中の情勢\*\*「(.+?)」", user)
    if q and re.sub(r"[\s。？?]", "", q.group(1)) == re.sub(r"[\s。？?]", "", claim):
        f.append(_f("schema:claim_is_question", "claim"))
    prev_ind = set(re.findall(r"「([^」]+)」", (re.search(r"監視指標[^\n]*", user) or re.search("$^", "")).group(0))) if re.search(r"監視指標[^\n]*", user) else set()
    for x in out.get("fired_indicators") or []:
        if str(x) not in prev_ind:
            f.append(_f("schema:fired_indicator_not_in_input", "fired_indicators"))
    if not isinstance(out.get("scope_expanded"), bool):
        f.append(_f("schema:scope_expanded_not_bool", "scope_expanded"))
    return f


def check_ach_aux(user: str, out: Any) -> list[dict[str, str]]:
    if not isinstance(out, dict):
        return [_f("schema:not_object")]
    f = [_f(f"schema:{e}") for e in SCHEMA_CHECKS["ach_aux"](out)]
    form = ach_aux_form(out)
    if form == "claim_rewrite":
        claim = out.get("claim") or ""
        prev = re.search(r"- 前回の claim: (.*)", user)
        if prev and re.sub(r"\s", "", prev.group(1)) == re.sub(r"\s", "", claim):
            f.append(_f("schema:claim_same_as_previous", "claim"))
        if len([s for s in re.split(r"(?<=[。！？])", claim) if s.strip()]) > 1:
            f.append(_f("schema:claim_over_1_sentence", "claim"))
        if "claim には新着" in user and CLAIM_FORBIDDEN.search(claim):
            f.append(_f("schema:claim_meta_word", "claim", CLAIM_FORBIDDEN.search(claim).group(1)))  # type: ignore[union-attr]
        f += text_checks([("claim", claim)])
        f += ident_checks(claim, user, "claim")
        return f
    if form == "adversarial":
        want = re.findall(r"^\[([^\]]+)\] 主張:", user, re.M)
        got = [r.get("judgment_id") for r in out.get("reviews") or [] if isinstance(r, dict)]
        if want and sorted(got) != sorted(want):
            f.append(_f("schema:review_ids_vs_input", "reviews", f"入力 {len(want)} 出力 {len(got)}"))
        texts = [("strongest_counter", str(r.get("strongest_counter") or "")) for r in out.get("reviews") or [] if isinstance(r, dict)]
        for r in out.get("reviews") or []:
            if isinstance(r, dict) and not str(r.get("strongest_counter") or "").strip():
                f.append(_f("schema:empty_counter", "strongest_counter"))
            if isinstance(r, dict) and r.get("recommended_leading") and not r.get("refutes_leading"):
                f.append(_f("schema:recommended_without_refute", "recommended_leading"))
        f += text_checks(texts)
        for name, t in texts:
            f += ident_checks(t, user, name)
        return f
    return f + _ach_common(user, out, standing_check=False)


CHECKS = {"axes": check_axes, "judgment": check_judgment, "ach": check_ach, "ach_aux": check_ach_aux}


def check_output(task: str, user: str, assistant: str) -> list[dict[str, str]]:
    out, f = _parse(assistant)
    if out is None:
        return f
    return f + CHECKS[task](user, out)


def main() -> int:
    rows = load_rows()
    by_key: dict[str, list[str]] = defaultdict(list)
    for d in rows:
        by_key[d["key"]].append(d["id"])
    OUT.mkdir(parents=True, exist_ok=True)
    tally: Counter[tuple[str, str]] = Counter()
    rows_hit: Counter[str] = Counter()
    lines = []
    for d in rows:
        r = d["row"]
        f = check_output(d["task"], user_of(r), r["messages"][-1]["content"])
        if len(by_key[d["key"]]) > 1:
            f.append(_f("dup_input", "", ",".join(x for x in by_key[d["key"]] if x != d["id"])))
        for x in f:
            tally[(d["task"], x["code"])] += 1
        if f:
            rows_hit[d["task"]] += 1
        lines.append(json.dumps({"id": d["id"], "task": d["task"], "key": d["key"], "findings": f}, ensure_ascii=False))
    (OUT / "det.jsonl").write_text("\n".join(lines) + "\n", "utf-8")
    n = Counter(d["task"] for d in rows)
    for t in n:
        print(f"== {t}: 行 {n[t]}・検査に当たった行 {rows_hit[t]}")
        for (tt, code), v in sorted(tally.items()):
            if tt == t:
                print(f"   {code}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
