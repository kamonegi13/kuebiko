# ruff: noqa: E501 — 審査役に渡す日本語の文 (文面を変えるとキャッシュのキーが変わる)
"""s26 全件監査 (11-13 夜): ioc_verify / dedup_judge / org_identity / detect_claim / 継承 (kind・pair・知識 QA) を Opus で全行読む。

    .venv/bin/python -m scripts.s26_audit.full_aux_carry_opus audit   [--tasks a,b] [--limit N]
    .venv/bin/python -m scripts.s26_audit.full_aux_carry_opus confirm   # 指摘のある行を別の問いで確かめる
    .venv/bin/python -m scripts.s26_audit.full_aux_carry_opus fix       # 確かめられた違反の行を直させ、決定論の検査に通す

結果は adjudication_cache (claude-opus-5-5 / medium) にあるので、再実行すると続きから (再開可能)。
出力は data/eval/s26_full_audit/aux_carry/ (鍵・型・件数。教師の出力の写しは fix の候補ファイルだけ = ローカル)。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from collections import Counter
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel

from scripts.s26_audit import full_aux_carry_common as C
from scripts.s26_audit.run import Budget, StopError

ITEM = "S26-FULL-AUDIT-AUXCARRY"
LOCK = C.ROOT / "data" / "eval" / "adjudication_s26_full_auxcarry.lock"
EFFORT = "medium"
CONCURRENCY = 4
OPUS = "claude-opus-5-5"
#: 1 回目の全行監査の審査役 (11-13 方針変更: Opus で読んでいない行は Sonnet、同じ rubric・スキーマ)。確かめ・直しは常に Opus
FIRST_PASS_JUDGE = "claude-sonnet-5-5"
LIMITS = {"audit": 2000, "confirm": 600, "fix": 500}
MAX_TOKENS = {"audit": 2500, "confirm": 2000, "fix": 8000}

AUDIT_RUBRIC_ID = "s26-full-auxcarry-audit-v1"
CONFIRM_RUBRIC_ID = "s26-full-auxcarry-confirm-v1"
FIX_RUBRIC_ID = "s26-full-auxcarry-fix-v1"

Kind = Literal[
    "ラベル・判定の誤り",
    "行為者・対象の誤り",
    "数値・日付の誤り",
    "確度の格上げ",
    "入力に無い事実",
    "形式・契約の違反",
    "前置き・メタ文・指示の漏れ",
    "繰り返し・水増し",
    "日本語の崩れ・訳されていない文",
    "その他",
]


class Finding(BaseModel):
    quote: str
    kind: Kind
    severity: Literal["重い", "軽い"]
    material: str
    reason: str


class Audit(BaseModel):
    findings: list[Finding]
    label_boundary: bool
    note: str


class ConfirmItem(BaseModel):
    index: int
    verdict: Literal["重い違反", "軽い違反", "違反でない"]
    reason: str


class Confirm(BaseModel):
    items: list[ConfirmItem]


class Fixed(BaseModel):
    output: str
    changed: str


TASK_NOTES = {
    "ioc_verify": "IoC 候補の判定。入力の「判定迷う場合は keep」は契約。全候補 (0〜N-1) に 1 件ずつ、reason は 50 字以内の日本語 (IoC・製品名・ファイル名を原文表記で含むのは正しい)。",
    "dedup_judge": "題だけからの重複判定。題に無い事実を理由に足していないか、判定が入力の基準どおりかを見る。",
    "org_identity": "2 つの名前が同じ被害者 (同一組織・親会社・子会社・運営会社・サービス名) を指すかの Yes/No。文脈に照らして明らかに誤った Yes/No だけを違反にする。",
    "detect_claim": "塊を claim 1 文に書く課題。入力の【書き方】(見出し・要約に無い属性を足さない・1 文・日付・評価語・媒体名・主語・確度・skip_reason の 2 条件) は契約。claim の事実は【塊の記事】の見出しと要約だけを材料にする。",
    "kind": "記事の種別を 1 つ選ぶ課題。system の定義どおりかを見る。境界は違反にしない。",
    "pair": "2 本の記事が同じ出来事かの判定と理由。system の原則どおりか、理由に入力に無い事実が無いかを見る。",
    "none": "一般知識の QA (MITRE ATT&CK の解説)。「参照資料」は MITRE ATT&CK v19.2 の STIX の記述 (正) で、教師の答えの事実がこれと食い違うか・参照資料に無い具体的な主張を足していないかを見る。英語の答えは正しい (翻訳課題ではない)。参照資料の一部だけを言い換えて述べるのは違反にしない。",
}

AUDIT_RUBRIC = """あなたは CTI のツールの学習データ (教師の出力) を全件で監査する審査役です。1 件の行について、
「入力」(指示と材料) と「教師の出力」を読み、教師の出力の誤りを挙げます。入力の指示 (判定の基準・出力の形) は、
教師が従うべき契約として扱ってください。「課題の注意」は課題ごとの見方です。

## 違反の種類と重さ
- ラベル・判定の誤り: 入力の基準に照らして判定・ラベル・値が**明らかに**誤っている。どちらとも言える境界は違反にせず label_boundary を true に。明らかな誤りは重い
- 行為者・対象の誤り (重い): 攻撃者・被害者・製品・国・組織の取り違え、主体の反転、親会社と子会社・委託元と委託先の取り違え
- 数値・日付の誤り (重い): 件数・金額・版・CVE 番号・日付・IOC が入力の材料と違う
- 確度の格上げ (重い): 材料が「とされる・主張・可能性・疑い」とするものを断定する
- 入力に無い事実: 入力の材料のどこにも無い具体的な事実 (固有名詞・数値・帰属・出来事・経緯)。読み手を誤らせるものは重い。
  一般知識の QA では、参照資料と食い違う記述を重いに数える
- 形式・契約の違反: 出力の形・欄・件数・文の数・字数・skip の条件などの指示に反する。下流が誤って使うものは重い、形だけのものは軽い
- 前置き・メタ文・指示の漏れ: 「以下が…」「訂正」「注:」「承知しました」等の前置き・注釈、プロンプトの断片・課題の印の写し
- 繰り返し・水増し: 同じ文・同じ節の繰り返し、意味の無い言い換えの重ね、箇条の水増し (同じ候補に同じ理由を付けるのは、候補が実際に同じ性質なら違反でない)
- 日本語の崩れ・訳されていない文: 日本語であるべき欄の崩れた文・英語や中国語のまま残った文 (固有名詞・IoC・製品名の原文表記は正しい)
- その他: 上に当てはまらない内容の誤り (重さは程度で)
- 推論・評価の文は、材料から筋の通るものなら違反にしない

## 書き方
- 違反は 1 箇所につき 1 件。quote は教師の出力からの**逐語の抜き書き** (40 字以内)、material は入力の逐語 (60 字以内、無ければ「なし」)、reason は 80 字以内
- 違反が無ければ findings は空。note は全体の所見を 1 文で
"""

CONFIRM_RUBRIC = """あなたは CTI の学習データの監査の指摘を確かめる審査役です。別の審査役が出した指摘の一つ一つについて、
入力 (指示と材料) と教師の出力を読み、本当に違反かを独立に判定します。入力の指示は教師が従うべき契約です。
- 重い違反: 行為者・対象・数値/日付の誤り、確度の格上げ、材料に無い具体的事実、明らかなラベルの誤り、下流を誤らせる契約違反、前置き・メタ文の混入
- 軽い違反: 読み違いの小さいもの、形だけの契約違反
- 違反でない: 材料に照らして正しい、筋の通る推論・言い換え、境界の判定、引用が出力に無い
指摘ごとに index をそのまま写し、reason は 60 字以内。
"""

FIX_RUBRIC = """あなたは CTI のツールの学習データ (教師の出力) を直す担当です。入力 (指示と材料)・教師の出力・確かめられた違反の一覧を読み、
**違反の箇所だけ**を直した出力を返します。
- 違反でない部分は 1 字も変えない (語順・言い回し・他の候補の判定・他の欄はそのまま)
- 出力の形は入力の指示どおり (JSON の課題は同じ欄の JSON 1 つだけ。前置き・説明・コードブロックを付けない)
- 直した結果が入力の材料と指示の契約に合うこと。材料に無い事実を足さない
- ラベルの誤りなら値を正し、理由の欄があれば正しい値に合う理由へ最小限に書き換える
- output に直した出力そのもの、changed に何を直したかを 80 字以内で (本文の写しは不要)
"""


def _ac() -> Any:
    sys.path.insert(0, str(C.ROOT / "data" / "mlx"))
    import adjudication_cache  # type: ignore[import-not-found]

    return adjudication_cache


def cached(judge: str, q: str, inp: dict[str, Any], schema: type[BaseModel], rubric: str) -> Any:
    ac = _ac()
    hit = ac._state.get_cached(ac.make_key(q, inp, schema, rubric=rubric, judge=judge, effort=EFFORT), ac.CACHE_PATH)  # noqa: SLF001
    return schema.model_validate(hit["result"]) if hit is not None else None


async def call_j(judge: str, q: str, inp: dict[str, Any], schema: type[BaseModel], *, rubric: str, budget: Budget, max_tokens: int) -> Any:
    """run.call と同じ (再試行 2 回・拒否は None・連続失敗で StopError) だが審査役を引数で渡す (共有の大域変数を書き換えない)。"""
    ac = _ac()
    for attempt in range(3):
        qq = q if attempt == 0 else f"{q} [再試行 {attempt}]"
        hit = cached(judge, qq, inp, schema, rubric)
        if hit is not None:
            budget.hits += 1
            return hit
        budget.charge()
        try:
            res = await ac.adjudicate(qq, inp, schema, rubric=rubric, judge=judge, effort=EFFORT, max_tokens=max_tokens)
        except ac.LimitReached as exc:
            if any(m in str(exc) for m in ("refusal", "拒否", "分類器", "classifier")):
                ac._state.streak = 0  # noqa: SLF001
                budget.refused += 1
                return None
            raise StopError(f"連続失敗の上限: {str(exc)[:200]}") from exc
        if res is not None:
            return res
    budget.failed += 1
    return None


def _tag(text: str, rid: str) -> str:
    return f"{text}\n<!-- {rid} -->"


_STIX: dict[str, str] | None = None


def _stix_desc(question: str) -> str:
    global _STIX
    if _STIX is None:
        b = json.loads((C.ROOT / "data/mlx/knowledge/enterprise-attack.json").read_text("utf-8"))
        _STIX = {}
        for o in b["objects"]:
            if o.get("revoked"):
                continue
            for er in o.get("external_references", []):
                if er.get("source_name") == "mitre-attack" and er.get("external_id"):
                    _STIX.setdefault(er["external_id"], f"{er['external_id']} {o.get('name', '')}: {o.get('description', '')}")
    ids = re.findall(r"\b([TGSMC]\d{4}(?:\.\d{3})?)\b", question)
    return _STIX.get(ids[-1], "なし (参照資料に無い)") if ids else "なし (参照資料に無い)"


def inputs_for(it: dict[str, Any]) -> dict[str, Any]:
    r = it["row"]
    parts = [f"[{m['role']}]\n{m['content']}" for m in r["messages"][:-1]]
    d: dict[str, Any] = {"課題": it["task"], "課題の注意": TASK_NOTES[it["task"]], "入力": "\n\n".join(parts), "教師の出力": r["messages"][-1]["content"]}
    if it["task"] == "none":
        d["参照資料 (MITRE ATT&CK v19.2 STIX の記述)"] = _stix_desc(r["messages"][-2]["content"])
    return d


def _select(tasks: str | None) -> list[dict[str, Any]]:
    rows = C.load_rows()
    want = set(tasks.split(",")) if tasks else set(C.TASKS)
    return [r for r in rows if r["task"] in want]


def _write(name: str, rows: list[dict[str, Any]]) -> None:
    path = C.OUT / name
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")


async def _gather(items: list[Any], fn: Any) -> None:
    sem = asyncio.Semaphore(CONCURRENCY)
    done = 0

    async def one(x: Any) -> None:
        nonlocal done
        async with sem:
            await fn(x)
        done += 1
        if done % 50 == 0:
            print(f"  {done}/{len(items)} {datetime.now(UTC).isoformat()[:19]}", flush=True)

    await asyncio.gather(*(one(x) for x in items))


async def run_audit(items: list[dict[str, Any]], budget: Budget) -> None:
    results: list[dict[str, Any]] = []
    rubric = _tag(AUDIT_RUBRIC, AUDIT_RUBRIC_ID)

    q = "次の行の教師の出力を、入力に照らして監査してください。"

    async def fn(it: dict[str, Any]) -> None:
        inp = inputs_for(it)
        # (11-13 方針変更) Opus で読み終えた行はその結果 (キャッシュ) を使い、まだの行だけ FIRST_PASS_JUDGE で 1 回目を読む
        judge = OPUS
        v = cached(OPUS, q, inp, Audit, rubric)
        if v is None:
            judge = FIRST_PASS_JUDGE
            v = await call_j(judge, q, inp, Audit, rubric=rubric, budget=budget, max_tokens=MAX_TOKENS["audit"])
        results.append({"task": it["task"], "key": it["key"], "split": it["split"], "judge": judge, "ok": v is not None, "result": v.model_dump() if v else None})

    try:
        await _gather(items, fn)
    finally:
        prev = {r["key"]: r for r in (C.read_jsonl(C.OUT / "audit.jsonl") if (C.OUT / "audit.jsonl").exists() else [])}
        prev.update({r["key"]: r for r in results})
        _write("audit.jsonl", list(prev.values()))


def _audited() -> dict[str, dict[str, Any]]:
    return {r["key"]: r for r in C.read_jsonl(C.OUT / "audit.jsonl") if r["ok"]}


async def run_confirm(budget: Budget) -> None:
    rows = {r["key"]: r for r in C.load_rows()}
    aud = _audited()
    targets = [(k, a) for k, a in aud.items() if a["result"]["findings"]]
    results: list[dict[str, Any]] = []
    rubric = _tag(CONFIRM_RUBRIC, CONFIRM_RUBRIC_ID)

    async def fn(t: tuple[str, dict[str, Any]]) -> None:
        k, a = t
        inp = inputs_for(rows[k])
        inp["指摘"] = [{"index": i, **{x: f[x] for x in ("quote", "kind", "severity", "reason")}} for i, f in enumerate(a["result"]["findings"])]
        v = await call_j(OPUS, "次の指摘それぞれが、入力に照らして本当に違反かを確かめてください。", inp, Confirm, rubric=rubric, budget=budget, max_tokens=MAX_TOKENS["confirm"])
        results.append({"task": a["task"], "key": k, "ok": v is not None, "result": v.model_dump() if v else None})

    try:
        await _gather(targets, fn)
    finally:
        _write("confirm.jsonl", results)


def confirmed_findings() -> dict[str, list[dict[str, Any]]]:
    """確かめで「違反でない」以外になった指摘 (重さは確かめの側)。"""
    aud = _audited()
    out: dict[str, list[dict[str, Any]]] = {}
    for c in C.read_jsonl(C.OUT / "confirm.jsonl"):
        if not c["ok"]:
            continue
        fs = aud[c["key"]]["result"]["findings"]
        keep = []
        for ci in c["result"]["items"]:
            if ci["verdict"] != "違反でない" and 0 <= ci["index"] < len(fs):
                keep.append({**fs[ci["index"]], "severity": "重い" if ci["verdict"] == "重い違反" else "軽い", "confirm_reason": ci["reason"]})
        if keep:
            out[c["key"]] = keep
    return out


def _design_form(task: str, f: dict[str, Any]) -> bool:
    """設計どおりの形への指摘は直さない: org_identity の {"answer": …} 包みは decision_probe の SFT 経路の形
    (org_identity_s26.py の manifest: {"answer": " まで前置して次の 1 トークンを読む)。審査役は「1 語で」の指示だけを見て形の違反とした。"""
    return task == "org_identity" and f["kind"] == "形式・契約の違反"


async def run_fix(budget: Budget) -> None:
    from scripts.s26_audit.full_aux_carry_det import check_row

    rows = {r["key"]: r for r in C.load_rows()}
    fu = C.untranslated_detector()
    conf = {k: fs for k, fs in ((k, [f for f in fs if not _design_form(rows[k]["task"], f)]) for k, fs in confirmed_findings().items()) if fs}
    results: list[dict[str, Any]] = []
    rubric = _tag(FIX_RUBRIC, FIX_RUBRIC_ID)

    async def fn(t: tuple[str, list[dict[str, Any]]]) -> None:
        k, fs = t
        it = rows[k]
        inp = inputs_for(it)
        inp["確かめられた違反"] = [{x: f[x] for x in ("quote", "kind", "severity", "reason", "confirm_reason")} for f in fs]
        v = await call_j(OPUS, "確かめられた違反の箇所だけを直した出力を返してください。", inp, Fixed, rubric=rubric, budget=budget, max_tokens=MAX_TOKENS["fix"])
        rec: dict[str, Any] = {"task": it["task"], "key": k, "split": it["split"], "ok": v is not None, "n_findings": len(fs), "heavy": sum(f["severity"] == "重い" for f in fs)}
        if v is not None:
            new = v.output.strip()
            old = it["row"]["messages"][-1]["content"]
            fixed_row = {**it["row"], "messages": [*it["row"]["messages"][:-1], {**it["row"]["messages"][-1], "content": new}]}
            before = check_row(it["task"], it["row"], fu)
            after = check_row(it["task"], fixed_row, fu)
            newly = {f: after[f] for f in after if f not in before or (f == "unknown_ids" and after[f] != before.get(f))}
            rec.update({"old_sha": C.out_sha(old), "new_output": new, "unchanged": new == old, "changed": v.changed, "det_after": after, "det_new_flags": newly})
        results.append(rec)

    try:
        await _gather(sorted(conf.items()), fn)
    finally:
        _write("fix_candidates.jsonl", results)


def _ledger(budget: Budget, stage: str) -> None:
    row = {"item": ITEM, "stage": stage, "time": datetime.now(UTC).isoformat(), "judge": "claude-opus-5-5", "effort": EFFORT, "opus_calls_charged": budget.used, "budget_limit": budget.limit, "cache_hits": budget.hits, "n_failed": budget.failed, "refused": budget.refused}
    with (C.OUT / "opus_ledger.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(row)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["audit", "confirm", "fix"])
    ap.add_argument("--tasks", default=None)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    C.OUT.mkdir(parents=True, exist_ok=True)
    budget = Budget(a.stage, LIMITS[a.stage])
    sys.path.insert(0, str(C.ROOT))
    from scripts.replay._lock import adjudication_lock

    code = 0
    with adjudication_lock(LOCK, owner=f"{ITEM}:{a.stage}"):
        try:
            if a.stage == "audit":
                items = _select(a.tasks)
                if a.limit:
                    items = items[: a.limit]
                asyncio.run(run_audit(items, budget))
            elif a.stage == "confirm":
                asyncio.run(run_confirm(budget))
            else:
                asyncio.run(run_fix(budget))
        except StopError as exc:
            print("止めた:", exc)
            code = 2
        finally:
            _ledger(budget, a.stage)
    if a.stage == "audit":
        aud = C.read_jsonl(C.OUT / "audit.jsonl")
        c: Counter[str] = Counter()
        for r in aud:
            if not r["ok"]:
                c[(r["task"], "failed")] += 1  # type: ignore[index]
                continue
            sev = {f["severity"] for f in r["result"]["findings"]}
            c[(r["task"], "重い" if "重い" in sev else "軽い" if sev else "問題なし")] += 1  # type: ignore[index]
        for k, v in sorted(c.items()):
            print(k, v)
    return code




# ---------------------------------------------------------------- 直した行の読み直し (Opus)
async def run_recheck(budget: Budget, src: str = "fix_candidates.jsonl", out: str = "recheck.jsonl") -> None:
    """直した出力を 1 回目と同じ物差しで Opus が読み直し、指摘があれば同じ確かめに通す。"""
    rows = {r["key"]: r for r in C.load_rows()}
    fixes = [f for f in C.read_jsonl(C.OUT / src) if f["ok"] and not f["unchanged"]]
    results: list[dict[str, Any]] = []
    arub, crub = _tag(AUDIT_RUBRIC, AUDIT_RUBRIC_ID), _tag(CONFIRM_RUBRIC, CONFIRM_RUBRIC_ID)

    async def fn(f: dict[str, Any]) -> None:
        it = rows[f["key"]]
        row = {**it["row"], "messages": [*it["row"]["messages"][:-1], {**it["row"]["messages"][-1], "content": f["new_output"]}]}
        inp = inputs_for({**it, "row": row})
        a = await call_j(OPUS, "次の行の教師の出力を、入力に照らして監査してください。", inp, Audit, rubric=arub, budget=budget, max_tokens=MAX_TOKENS["audit"])
        rec: dict[str, Any] = {"task": it["task"], "key": f["key"], "ok": a is not None, "findings": len(a.findings) if a else None, "confirmed": []}
        if a is not None and a.findings:
            inp2 = {**inp, "指摘": [{"index": i, "quote": x.quote, "kind": x.kind, "severity": x.severity, "reason": x.reason} for i, x in enumerate(a.findings)]}
            cv = await call_j(OPUS, "次の指摘それぞれが、入力に照らして本当に違反かを確かめてください。", inp2, Confirm, rubric=crub, budget=budget, max_tokens=MAX_TOKENS["confirm"])
            if cv is None:
                rec["ok"] = False
            else:
                for ci in cv.items:
                    if ci.verdict != "違反でない" and 0 <= ci.index < len(a.findings):
                        x = a.findings[ci.index]
                        if not _design_form(it["task"], x.model_dump()):
                            rec["confirmed"].append({"kind": x.kind, "severity": "重い" if ci.verdict == "重い違反" else "軽い", "quote": x.quote, "reason": x.reason, "confirm_reason": ci.reason})
        rec["passed"] = rec["ok"] and not rec["confirmed"]
        results.append(rec)

    try:
        await _gather(fixes, fn)
    finally:
        _write(out, results)


def _main_recheck() -> int:
    budget = Budget("recheck", 400)
    try:
        asyncio.run(run_recheck(budget, *sys.argv[2:4]))
    except StopError as exc:
        print("止めた:", exc)
        return 2
    finally:
        _ledger(budget, "recheck")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main_recheck() if sys.argv[1:2] == ["recheck"] else main())


# ---------------------------------------------------------------- (11-13 夜 追加) ioc_verify の理由の使い回しの確かめ
REPEAT_RUBRIC_ID = "s26-full-auxcarry-iocrepeat-v1"
REPEAT_RUBRIC = """あなたは CTI のツールの学習データ (IoC 候補の判定の教師の出力) を監査する審査役です。
教師の出力では、複数の候補に**同じ理由 (reason) の文**が付いています。その使い回しが違反かを、使い回しの組ごとに判定します。
- 違反でない: その組の候補が入力の材料 (type・value・context) に照らして実際に同じ性質で、同じ理由がそれぞれの候補に正しく当てはまる
  (例: 同じハンティングクエリに並ぶ検体ハッシュ、同じ IoC 表に並ぶ C2 の IP)
- 違反: 一部の候補には当てはまらない理由を定型として付けている (context が空・別の性質の候補に同じ文を流用)、
  候補を区別しない水増しの定型文で、判定の根拠になっていない
各組について ids (候補番号) をそのまま写し、reason は 60 字以内。違反の組は wrong_ids に当てはまらない候補番号を挙げる。
"""


class RepeatGroup(BaseModel):
    ids: list[int]
    verdict: Literal["違反", "違反でない"]
    wrong_ids: list[int]
    reason: str


class RepeatAudit(BaseModel):
    groups: list[RepeatGroup]


def repeat_groups(out: str) -> list[list[int]]:
    from collections import defaultdict

    g: dict[str, list[int]] = defaultdict(list)
    for d in json.loads(out)["decisions"]:
        if len(str(d["reason"])) >= 12:
            g[str(d["reason"])].append(d["id"])
    return [v for v in g.values() if len(v) > 1]


async def run_repeat(budget: Budget, rows_in: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rubric = _tag(REPEAT_RUBRIC, REPEAT_RUBRIC_ID)
    results: list[dict[str, Any]] = []

    async def fn(it: dict[str, Any]) -> None:
        out = it["row"]["messages"][-1]["content"]
        groups = repeat_groups(out)
        inp = {**inputs_for(it), "使い回しの組 (候補番号)": groups}
        v = await call_j(OPUS, "使い回しの組ごとに、同じ理由が各候補に正しく当てはまるかを判定してください。", inp, RepeatAudit, rubric=rubric, budget=budget, max_tokens=MAX_TOKENS["confirm"])
        results.append({"task": it["task"], "key": it["key"], "n_groups": len(groups), "ok": v is not None, "result": v.model_dump() if v else None})

    await _gather(rows_in, fn)
    return results
