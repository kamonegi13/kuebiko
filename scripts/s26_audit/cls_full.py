# ruff: noqa: E501 — 審査役に渡す日本語の文 (文面を変えるとキャッシュのキーが変わる)
"""s26 の教師の全件監査 (11-13 夜): triage / pir / pir_focus の 3 課題。

学習に使った dataset_s26_rb3_sirword の行を全件読み (標本ではない)、
  extract : 3 課題の行を items.jsonl に切り出す (id = 課題:input_sha 先頭16:出力 sha 先頭12)
  det     : 決定論の検査を全行に (det.jsonl + det_summary.json)
  audit   : Opus (claude-opus-5-5 / medium) で全行の中身を判定 (audit.jsonl、再開可能 = adjudication_cache)
  confirm : audit の「重い」指摘を別の呼び出しで確かめる (confirm.jsonl)
  fix     : 確かめた違反の行を Opus に最小の修正をさせ、同じ決定論の検査・契約に通す (fix.jsonl)
本文・出力はログに出さない (件数と id だけ)。dataset は変更しない。

    .venv/bin/python -m scripts.s26_audit.cls_full extract
    .venv/bin/python -m scripts.s26_audit.cls_full det
    .venv/bin/python -m scripts.s26_audit.cls_full audit [--task triage] [--limit N] [--conc 6]
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib
import json
import re
import sys
import unicodedata
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "data" / "mlx" / "dataset_s26_rb3_sirword"
OUT = ROOT / "data" / "eval" / "s26_teacher_audit" / "cls_full"
LEDGER = ROOT / "data" / "eval" / "adjudication_ledger.jsonl"
UNTRANS_WT = Path("/path/to/kuebiko-wt")
TASKS = ("triage", "pir", "pir_focus")
JUDGE = "claude-opus-5-5"
EFFORT = "medium"
ITEM = "S26-TEACHER-FULL-AUDIT-CLS"
_TASK_RE = re.compile(r"\[task: (\w+)\]")
TRIAGE_REASON_MAX = 200
PIR_REASON_MAX = 40


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text("utf-8").split("\n") if x.strip()]


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")


def task_of(row: dict[str, Any]) -> str:
    u = " ".join(m["content"] for m in row["messages"] if m["role"] != "assistant")
    m = _TASK_RE.search(u)
    return m.group(1) if m else "none"


# ------------------------------------------------------------------ extract


def cmd_extract() -> None:
    items = []
    for split in ("train", "valid"):
        for i, r in enumerate(read_jsonl(DATASET / f"{split}.jsonl")):
            t = task_of(r)
            if t not in TASKS:
                continue
            user = "\n\n".join(m["content"] for m in r["messages"][:-1])
            out = r["messages"][-1]["content"]
            isha = str(r.get("meta", {}).get("input_sha") or sha(user))
            items.append({
                "id": f"{t}:{isha[:16]}:{sha(out)[:12]}", "task": t, "split": split, "line": i,
                "input_sha": isha, "output_sha256": sha(out), "meta": r.get("meta", {}),
                "input": user, "output": out,
            })
    write_jsonl(OUT / "items.jsonl", items)
    print(Counter((x["task"], x["split"]) for x in items))


# ------------------------------------------------------------------ det

META_PHRASES = ["訂正", "以下が", "以下は", "(訳)", "（訳）", "注:", "注：", "申し訳", "I cannot", "I can't", "ご要望", "作成しました",
                "承知", "了解しました", "以上です", "要点:", "要点：", "回答:", "出力:", "Note:", "ご確認"]
LEAK_PHRASES = ["[task:", "## ", "判定基準", "出力ルール", "判定ルール", "match した article", "収集要求 (SIR)", "あなたは"]
CVE_RE = re.compile(r"CVE-\d{4}-\d{4,7}", re.I)
IP_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
HASH_RE = re.compile(r"\b[0-9a-fA-F]{32,64}\b")
URL_RE = re.compile(r"https?://[^\s)）」』>\]]+")
NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
KANA_RE = re.compile(r"[ぁ-ゖァ-ヺ]")
LATIN_RE = re.compile(r"[A-Za-z]")
SENT_SPLIT = re.compile(r"(?<=[。！？])")


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s)


_UNTRANS_MOD: Any = None


def _untranslated(text: str) -> str | None:
    """worktree の検出器をファイルから読み込む (src パッケージは本 repo のものが先に import されるため)。"""
    global _UNTRANS_MOD
    if _UNTRANS_MOD is None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("translation_untranslated_wt", UNTRANS_WT / "src/cti/translation_untranslated.py")
        assert spec and spec.loader
        _UNTRANS_MOD = importlib.util.module_from_spec(spec)
        sys.modules["translation_untranslated_wt"] = _UNTRANS_MOD
        spec.loader.exec_module(_UNTRANS_MOD)
    m = _UNTRANS_MOD.find_untranslated(text)
    return None if m is None else str(getattr(m, "kind", "yes"))


def _text_fields(task: str, out: str) -> tuple[list[str], dict[str, Any] | None, list[str]]:
    """出力の日本語であるべき文字列と JSON と契約違反。"""
    errs: list[str] = []
    if task == "pir_focus":
        return [out], None, errs
    try:
        obj = json.loads(out)
    except json.JSONDecodeError:
        return [out], None, ["JSON 不完全"]
    if not isinstance(obj, dict):
        return [out], None, ["JSON がオブジェクトでない"]
    want = {"importance", "reason"} if task == "triage" else {"matched", "reason"}
    if set(obj) != want:
        errs.append(f"キー不一致 {sorted(set(obj) ^ want)}")
    reason = str(obj.get("reason") or "")
    if not reason.strip():
        errs.append("reason 空")
    if task == "triage":
        if obj.get("importance") not in ("high", "medium", "low"):
            errs.append("importance 値域外")
        if len(reason) > TRIAGE_REASON_MAX:
            errs.append("reason 200 字超")
    else:
        if not isinstance(obj.get("matched"), bool):
            errs.append("matched が bool でない")
        if len(reason) > PIR_REASON_MAX:
            errs.append("reason 40 字超")
    return [reason], obj, errs


def det_check(task: str, inp: str, out: str) -> dict[str, list[str]]:
    texts, obj, contract = _text_fields(task, out)
    text = "\n".join(texts)
    hits: dict[str, list[str]] = {}
    if contract:
        hits["契約"] = contract
    meta = [p for p in META_PHRASES if p in text]
    if meta:
        hits["前置き・メタ文"] = meta
    leak = [p for p in LEAK_PHRASES if p in text]
    if leak:
        hits["プロンプト漏れ"] = leak
    if task == "pir_focus":
        lines = [ln for ln in text.split("\n") if ln.strip()]
        if any(re.match(r"\s*([-*・•]|\d+[.)．])\s", ln) or ln.lstrip().startswith("#") for ln in lines):
            hits.setdefault("契約", []).append("箇条書き・見出し")
    u = _untranslated(text)
    if u:
        hits["日本語でない段落"] = [u]
    eng = []
    for s in SENT_SPLIT.split(text):
        s2 = URL_RE.sub("", s)
        if not KANA_RE.search(s2) and len(LATIN_RE.findall(s2)) >= 25:
            eng.append(s2.strip()[:0] + f"len={len(s2.strip())}")
    if eng:
        hits["英語のまま"] = eng
    sents = [s.strip() for s in SENT_SPLIT.split(text) if len(s.strip()) >= 12]
    dup = [k for k, v in Counter(sents).items() if v >= 2]
    paras = [p.strip() for p in text.split("\n") if len(p.strip()) >= 12]
    dupp = [k for k, v in Counter(paras).items() if v >= 2]
    if dup or dupp:
        hits["文の繰り返し"] = [f"文{len(dup)}・段落{len(dupp)}"]
    end = text.rstrip()[-1:] if text.strip() else ""
    if task in ("triage", "pir_focus") and end not in "。」）)":
        hits["途中で切れた疑い"] = [f"末尾={end!r}"]
    ninp = _norm(inp)
    ninp_nc = ninp.replace(",", "").replace("，", "")
    ntext = _norm(text)
    miss = []
    for rx, label in ((CVE_RE, "CVE"), (IP_RE, "IP"), (HASH_RE, "hash"), (URL_RE, "URL")):
        for m in rx.findall(ntext):
            if m.lower() not in ninp.lower():
                miss.append(label)
    for m in NUM_RE.findall(ntext):
        n = m.replace(",", "")
        if len(n.replace(".", "")) < 2:
            continue
        if n not in ninp_nc:
            miss.append(f"数値{n}")
    if miss:
        hits["入力に無い識別子・数値"] = miss
    return hits


def cmd_det() -> None:
    items = read_jsonl(OUT / "items.jsonl")
    rows, cnt = [], Counter()
    by_input = Counter((x["task"], x["input_sha"]) for x in items)
    by_pair = Counter((x["task"], x["input_sha"], x["output_sha256"]) for x in items)
    for it in items:
        h = det_check(it["task"], it["input"], it["output"])
        if by_input[(it["task"], it["input_sha"])] > 1:
            h["重複行 (同じ入力)"] = [f"{by_input[(it['task'], it['input_sha'])]} 行" + ("・出力も同じ" if by_pair[(it["task"], it["input_sha"], it["output_sha256"])] > 1 else "・出力は違う")]
        rows.append({"id": it["id"], "task": it["task"], "hits": h})
        for k in h:
            cnt[(it["task"], k)] += 1
    write_jsonl(OUT / "det.jsonl", rows)
    summ: dict[str, dict[str, int]] = {}
    for (t, k), v in sorted(cnt.items()):
        summ.setdefault(t, {})[k] = v
    for t in TASKS:
        summ.setdefault(t, {})["_rows"] = sum(1 for x in items if x["task"] == t)
        summ[t]["_rows_any_hit"] = sum(1 for r in rows if r["task"] == t and r["hits"])
    (OUT / "det_summary.json").write_text(json.dumps(summ, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(summ, ensure_ascii=False, indent=1))


# ------------------------------------------------------------------ audit (Opus)

Kind = Literal["ラベル・判定の誤り", "理由とラベルの矛盾", "入力に無い事実", "行為者・対象の誤り", "数値・日付の誤り",
               "確度の格上げ", "否定の反転", "契約違反", "前置き・メタ文・漏れ", "繰り返し", "日本語の崩れ", "その他"]


class Finding(BaseModel):
    kind: Kind
    severity: Literal["重い", "軽い"]
    quote: str
    material: str
    reason: str


class Audit(BaseModel):
    label_status: Literal["正しい", "境界", "誤り", "該当なし"]
    correct_label: str
    findings: list[Finding]
    overall: Literal["問題なし", "軽い", "重い"]
    note: str


TASK_NOTES = {
    "triage": """## この課題 (triage)
出力は {"importance": "high|medium|low", "reason": "..."} の JSON。reason は 200 字以内。入力のプロンプトにある判定基準
(high / medium / low の項目) が唯一の物差しです。タイトルと概要だけから判定する課題なので、材料は入力のタイトル・概要だけです。
- label_status: importance が基準に照らして正しいか。基準の文からどちらとも言えるなら「境界」(違反にしない)。明らかに誤りなら「誤り」で correct_label に正しい値
- 理由とラベルの矛盾: reason の論理が importance と食い違う (例: reason が high の項目に当たると書きながら medium)。重い
- 入力に無い事実: reason がタイトル・概要に無い具体的事実 (件数・CVE・帰属・被害・悪用の有無等) を挙げる。重い
- 基準の項目を誤って当てはめた記述 (例: 単一組織を「複数組織」と書く) は行為者・対象の誤り/ラベルの誤り""",
    "pir": """## この課題 (pir)
出力は {"matched": true|false, "reason": "..."} の JSON。reason は 40 字以内。入力の SIR の関心事・判定基準・判定ルールが物差しです。
- label_status: matched が SIR の判定基準・判定ルール (主題かどうか) に照らして正しいか。どちらとも言えるなら「境界」。明らかに誤りなら「誤り」で correct_label に true/false
- 理由とラベルの矛盾: reason が matched と食い違う (例: 主題だと書きながら false)。重い
- 入力に無い事実: reason が記事 (タイトル・概要・本文抜粋) に無い事実を挙げる。重い
- reason が 40 字を超える・空は契約違反""",
    "pir_focus": """## この課題 (pir_focus)
出力は平叙文の要点本文 (見出し・前置き・箇条書き禁止)。入力の「出力ルール」が契約です。材料は入力に並ぶ article の見出し・要約だけ。
- SIR に効く article の重要な事実を落とす (重要な欠落) は「その他」(程度で重さ)。SIR に当たらない article を「本 SIR には該当しない」と明示していないのは契約違反 (軽い)
- SIR に明らかに効く article を「該当しない」とした、または明らかに効かない article を該当として要約した、はラベル・判定の誤り (重い)。境界なら違反にしない
- 複数 article の数値・事例を 1 つの事実に混ぜる、article に無い一般論・評価・注意喚起を足す、留保表現 (とされる・推定) を断定にする、は重い
- 同じ事実の言い直し・同じ文の繰り返し・定型文の多用は「繰り返し」(程度で重さ)
- label_status は該当/非該当の振り分け全体について。correct_label は "n/a" """,
}

AUDIT_RUBRIC = """あなたは CTI のツールの学習データ (教師の出力) を全件監査する審査役です。1 行について「入力」(指示と材料) と
「教師の出力」を読み、教師の出力の誤りを挙げます。入力の指示 (判定基準・出力の形) は教師が従うべき契約です。

## 違反の種類 (kind)
- ラベル・判定の誤り: 入力の基準に照らして判定・ラベルが**明らかに**誤り (重い)。どちらとも言える境界は違反にしない
- 理由とラベルの矛盾: 理由の論理が判定と食い違う (重い)
- 入力に無い事実: 入力の材料のどこにも無い具体的な事実 (固有名詞・数値・帰属・出来事・被害・悪用の有無)。読み手を誤らせるものは重い
- 行為者・対象の誤り / 数値・日付の誤り / 確度の格上げ (材料の「とされる・主張・可能性」を断定) / 否定の反転: 重い
- 契約違反: 出力の形・欄・字数・禁止事項に反する。下流が誤って使うものは重い、形だけは軽い
- 前置き・メタ文・漏れ: 「以下が…」「訂正」等の前置き・注釈、指示文やプロンプトの断片が出力に入る
- 繰り返し: 同じ文・同じ事実の言い直し
- 日本語の崩れ: 日本語として崩れた文、日本語であるべき所が英語等のまま (固有名詞・IoC を原綴で残すのは正しい)
- その他: 上に当てはまらない内容の誤り
- 材料から筋の通る言い換え・推論は違反にしない。一般知識で正しい補足でも、材料に無い具体的事実なら「入力に無い事実」

## 書き方
- 違反は 1 箇所につき 1 件。quote は教師の出力の逐語 (40 字以内)、material は入力の逐語 (60 字以内、無ければ「なし」)、reason は 80 字以内
- overall: 重い違反が 1 つでもあれば「重い」、軽いだけなら「軽い」、無ければ「問題なし」
- note は全体の所見を 1 文 (60 字以内)
"""


def rubric_for(task: str) -> str:
    return AUDIT_RUBRIC + "\n" + TASK_NOTES[task] + f"\n<!-- s26-cls-full-audit-v1:{task} -->"


QUESTION = "次の行の教師の出力を、入力に照らして監査してください。"


def _ac() -> Any:
    for p in (str(ROOT / "data" / "mlx"), str(ROOT)):
        if p not in sys.path:
            sys.path.insert(0, p)
    return importlib.import_module("adjudication_cache")


class Budget:
    def __init__(self, limit: int) -> None:
        self.limit, self.used, self.hits, self.failed, self.refused = limit, 0, 0, 0, 0


class StopError(RuntimeError):
    pass


async def call(question: str, inputs: dict[str, Any], schema: type[BaseModel], rubric: str, budget: Budget, max_tokens: int) -> BaseModel | None:
    ac = _ac()
    for attempt in range(3):
        q = question if attempt == 0 else f"{question} [再試行 {attempt}]"
        key = ac.make_key(q, inputs, schema, rubric=rubric, judge=JUDGE, effort=EFFORT)
        cached = ac._state.get_cached(key, ac.CACHE_PATH)  # noqa: SLF001
        if cached is not None:
            budget.hits += 1
            return schema.model_validate(cached["result"])
        if budget.used >= budget.limit:
            raise StopError(f"上限 {budget.limit}")
        budget.used += 1
        try:
            res = await ac.adjudicate(q, inputs, schema, rubric=rubric, judge=JUDGE, effort=EFFORT, max_tokens=max_tokens)
        except ac.LimitReached as exc:
            if any(m in str(exc) for m in ("refusal", "拒否", "分類器", "classifier")):
                ac._state.streak = 0  # noqa: SLF001
                budget.refused += 1
                return None
            raise StopError(f"連続失敗: {str(exc)[:200]}") from exc
        if res is not None:
            return res
    budget.failed += 1
    return None


def _ledger(stage: str, b: Budget) -> None:
    row = {"time": datetime.now(UTC).isoformat(), "item": ITEM, "stage": stage, "judge": JUDGE, "effort": EFFORT,
           "opus_calls_charged": b.used, "budget_limit": b.limit, "cache_hits": b.hits, "n_failed": b.failed, "refused": b.refused}
    print(json.dumps(row, ensure_ascii=False))
    for p in (LEDGER, OUT / "opus_ledger.jsonl"):
        with p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _merge_write(path: Path, results: list[dict[str, Any]]) -> None:
    done = {r["id"]: r for r in read_jsonl(path)} if path.exists() else {}
    for r in results:
        if r["ok"] or r["id"] not in done:
            done[r["id"]] = r
    write_jsonl(path, [done[k] for k in sorted(done)])


async def run_audit(items: list[dict[str, Any]], conc: int, budget: Budget) -> None:
    sem = asyncio.Semaphore(conc)
    results: list[dict[str, Any]] = []
    n = [0]

    async def one(it: dict[str, Any]) -> None:
        inputs = {"課題": it["task"], "入力": it["input"], "教師の出力": it["output"]}
        mt = 6000 if it["task"] == "pir_focus" else 3000
        async with sem:
            v = await call(QUESTION, inputs, Audit, rubric_for(it["task"]), budget, mt)
        results.append({"id": it["id"], "task": it["task"], "ok": v is not None, "result": v.model_dump() if v else None})
        n[0] += 1
        if n[0] % 50 == 0:
            print(f"{n[0]}/{len(items)} used={budget.used} hits={budget.hits}", flush=True)
            _merge_write(OUT / "audit.jsonl", results)

    try:
        await asyncio.gather(*[one(i) for i in items])
    finally:
        _merge_write(OUT / "audit.jsonl", results)


def cmd_audit(a: argparse.Namespace) -> int:
    items = read_jsonl(OUT / "items.jsonl")
    if a.task:
        items = [x for x in items if x["task"] == a.task]
    done = {r["id"] for r in read_jsonl(OUT / "audit.jsonl") if r["ok"]} if (OUT / "audit.jsonl").exists() else set()
    items = [x for x in items if x["id"] not in done]
    seen: set[str] = set()
    items = [x for x in items if not (x["id"] in seen or seen.add(x["id"]))]  # type: ignore[func-returns-value]
    if a.limit:
        items = items[: a.limit]
    print("対象", len(items))
    b = Budget(a.budget)
    code = 0
    try:
        asyncio.run(run_audit(items, a.conc, b))
    except StopError as exc:
        print("止めた:", exc)
        code = 2
    finally:
        _ledger(f"audit:{a.task or 'all'}", b)
    return code


# ------------------------------------------------------------------ confirm / fix


class ConfirmItem(BaseModel):
    id: str
    verdict: Literal["重い違反", "軽い違反", "違反でない"]
    reason: str


class Confirm(BaseModel):
    items: list[ConfirmItem]
    label_verdict: Literal["元のラベルが正しい", "境界", "元のラベルが誤り", "該当なし"]
    correct_label: str


CONFIRM_RUBRIC = """あなたは CTI の学習データの監査の指摘を確かめる審査役です。別の審査役が教師の出力に出した指摘の一つ一つについて、
入力 (指示と材料) と教師の出力を読み、本当に違反かを独立に判定します。入力の指示 (判定基準・出力の形) が教師の契約です。
- 重い違反: 明らかなラベル・判定の誤り、理由とラベルの矛盾、材料に無い具体的事実、行為者・対象・数値/日付の誤り、確度の格上げ、否定の反転、下流を誤らせる契約違反
- 軽い違反: 小さい読み違い、形だけの契約違反、軽い繰り返し・崩れ
- 違反でない: 材料に照らして正しい、筋の通る言い換え・推論、基準の境界の判定、引用が出力に無い
指摘ごとに id をそのまま写し、reason は 60 字以内。
label_verdict: 教師の主な判定 (triage は importance、pir は matched、pir_focus は該当/非該当の振り分け) が基準に照らして
正しいか。どちらとも言えるなら「境界」。「元のラベルが誤り」のときだけ correct_label に正しい値 (triage: high/medium/low、pir: true/false)、
それ以外は correct_label に教師の値をそのまま (pir_focus は "n/a")。
<!-- s26-cls-full-confirm-v1 -->"""

FIX_RUBRIC = """あなたは CTI のツールの学習データ (教師の出力) を直す編集者です。入力 (指示と材料) と教師の出力、確かめ済みの違反の一覧を読み、
**違反の箇所だけ**を直した教師の出力の全文を返します。
- 違反でない部分は一字も変えない (言い回しの改善・追加はしない)
- 入力の指示 (出力の形・字数・禁止事項) を守る。材料に無い事実を足さない。留保表現は残す
- triage: {"importance": "...", "reason": "..."} の JSON 1 つ (reason 200 字以内)。ラベルの誤りが確かめ済みなら importance を正しい値にし、reason をその判定に合うよう最小限直す
- pir: {"matched": true|false, "reason": "..."} の JSON 1 つ (reason 40 字以内)
- pir_focus: 平叙文の要点本文のみ (見出し・前置き・箇条書きなし)
- fixed_output は出力の全文 (JSON の課題は JSON の文字列そのもの)。直せない (材料が足りない等) なら fixed_output を空文字にし、can_fix=false
- change は直した内容を 80 字以内で
<!-- s26-cls-full-fix-v1 -->"""


class Fix(BaseModel):
    can_fix: bool
    fixed_output: str
    change: str


def _items_by_id() -> dict[str, dict[str, Any]]:
    return {x["id"]: x for x in read_jsonl(OUT / "items.jsonl")}


async def _gather(coros: list[Any], path: Path, results: list[dict[str, Any]]) -> None:
    try:
        await asyncio.gather(*coros)
    finally:
        _merge_write(path, results)


def cmd_confirm(a: argparse.Namespace) -> int:
    items = _items_by_id()
    audits = [r for r in read_jsonl(OUT / "audit.jsonl") if r["ok"]]
    targets = [r for r in audits if r["result"]["findings"] or r["result"]["label_status"] == "誤り"]
    done = {r["id"] for r in read_jsonl(OUT / "confirm.jsonl") if r["ok"]} if (OUT / "confirm.jsonl").exists() else set()
    targets = [r for r in targets if r["id"] not in done]
    print("確認の対象", len(targets))
    b = Budget(a.budget)
    sem = asyncio.Semaphore(a.conc)
    results: list[dict[str, Any]] = []

    async def one(r: dict[str, Any]) -> None:
        it = items[r["id"]]
        res = r["result"]
        fs = [{"id": f"指摘{n + 1}", "kind": f["kind"], "severity": f["severity"], "quote": f["quote"], "reason": f["reason"]} for n, f in enumerate(res["findings"])]
        if res["label_status"] == "誤り":
            fs.append({"id": f"指摘{len(fs) + 1}", "kind": "ラベル・判定の誤り", "severity": "重い", "quote": "(主な判定)", "reason": f"正しくは {res['correct_label']} とする指摘"})
        inputs = {"課題": it["task"], "入力": it["input"], "教師の出力": it["output"], "指摘": fs}
        async with sem:
            v = await call("次の指摘それぞれが、材料に照らして本当に違反かを確かめてください。", inputs, Confirm, CONFIRM_RUBRIC, b, 3000)
        results.append({"id": r["id"], "task": it["task"], "ok": v is not None, "findings": fs, "result": v.model_dump() if v else None})

    code = 0
    try:
        asyncio.run(_gather([one(r) for r in targets], OUT / "confirm.jsonl", results))
    except StopError as exc:
        print("止めた:", exc)
        code = 2
    finally:
        _ledger("confirm", b)
    return code


def confirmed_violations(c: dict[str, Any]) -> list[dict[str, Any]]:
    res = c["result"]
    v = {i["id"]: i for i in res["items"]}
    out = []
    for f in c["findings"]:
        ci = v.get(f["id"])
        if ci and ci["verdict"] != "違反でない":
            out.append({**f, "confirmed": ci["verdict"], "confirm_reason": ci["reason"]})
    return out


def validate_fixed(task: str, inp: str, old: str, new: str, want_label: str | None) -> list[str]:
    errs: list[str] = []
    if not new.strip():
        return ["空"]
    h = det_check(task, inp, new)
    h_old = det_check(task, inp, old)
    for k, v in h.items():
        if k == "入力に無い識別子・数値":
            newmiss = [x for x in v if x not in h_old.get(k, [])]
            if newmiss:
                errs.append(f"{k}:{newmiss}")
        else:
            errs.append(f"{k}:{v}")
    if task in ("triage", "pir") and want_label is not None and not errs:
        obj = json.loads(new)
        got = obj["importance"] if task == "triage" else str(obj["matched"]).lower()
        if got != want_label:
            errs.append(f"ラベルが確認と違う ({got} != {want_label})")
    if new == old:
        errs.append("変更なし")
    return errs


def _label_of(task: str, out: str) -> str | None:
    if task == "pir_focus":
        return None
    obj = json.loads(out)
    return obj["importance"] if task == "triage" else str(obj["matched"]).lower()


def cmd_fix(a: argparse.Namespace) -> int:
    items = _items_by_id()
    confs = [c for c in read_jsonl(OUT / "confirm.jsonl") if c["ok"]]
    done = {r["id"] for r in read_jsonl(OUT / "fix.jsonl") if r["ok"]} if (OUT / "fix.jsonl").exists() else set()
    targets = []
    for c in confs:
        viol = confirmed_violations(c)
        lv = c["result"]["label_verdict"]
        if not viol and lv != "元のラベルが誤り":
            continue
        if c["id"] in done:
            continue
        targets.append((c, viol))
    print("直す対象", len(targets))
    b = Budget(a.budget)
    sem = asyncio.Semaphore(a.conc)
    results: list[dict[str, Any]] = []

    async def one(c: dict[str, Any], viol: list[dict[str, Any]]) -> None:
        it = items[c["id"]]
        old_label = _label_of(it["task"], it["output"])
        want = old_label
        if c["result"]["label_verdict"] == "元のラベルが誤り" and it["task"] != "pir_focus":
            want = str(c["result"]["correct_label"]).strip().lower()
        vlist = [{"kind": f["kind"], "重さ": f["confirmed"], "quote": f["quote"], "reason": f["confirm_reason"] or f["reason"]} for f in viol if f["kind"] != "ラベル・判定の誤り"]
        if want != old_label:
            vlist.append({"kind": "ラベル・判定の誤り", "重さ": "重い違反", "quote": "(主な判定)", "reason": f"正しい判定は {want}"})
        inputs = {"課題": it["task"], "入力": it["input"], "教師の出力": it["output"], "確かめ済みの違反": vlist}
        mt = 6000 if it["task"] == "pir_focus" else 2000
        errs: list[str] = []
        v = None
        for attempt in range(2):
            q = "確かめ済みの違反の箇所だけを直した教師の出力の全文を返してください。" + ("" if attempt == 0 else f" 前の修正は検査で止まった: {'; '.join(errs)[:200]}")
            async with sem:
                v = await call(q, inputs, Fix, FIX_RUBRIC, b, mt)
            if v is None or not v.can_fix:  # type: ignore[attr-defined]
                break
            errs = validate_fixed(it["task"], it["input"], it["output"], v.fixed_output, want)  # type: ignore[attr-defined]
            if not errs:
                break
        results.append({"id": c["id"], "task": it["task"], "ok": v is not None, "want_label": want, "old_label": old_label,
                        "violations": vlist, "result": v.model_dump() if v else None, "check_errors": errs,
                        "passed": bool(v is not None and v.can_fix and not errs)})  # type: ignore[attr-defined]

    code = 0
    try:
        asyncio.run(_gather([one(c, v) for c, v in targets], OUT / "fix.jsonl", results))
    except StopError as exc:
        print("止めた:", exc)
        code = 2
    finally:
        _ledger("fix", b)
    return code


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["extract", "det", "audit", "confirm", "fix"])
    ap.add_argument("--task", choices=TASKS)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--conc", type=int, default=6)
    ap.add_argument("--budget", type=int, default=4000)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if a.stage == "extract":
        cmd_extract()
    elif a.stage == "det":
        cmd_det()
    elif a.stage == "audit":
        return cmd_audit(a)
    elif a.stage == "confirm":
        return cmd_confirm(a)
    else:
        return cmd_fix(a)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
