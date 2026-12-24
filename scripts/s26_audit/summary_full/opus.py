# ruff: noqa: E501 — 審査役に渡す日本語の文 (文面を変えるとキャッシュのキーが変わる)
"""S26 要約 (summary) 教師の全件を Opus で読む・直す・直した行を読み直す (11-13 夜)。

    .venv/bin/python -m scripts.s26_audit.summary_full.opus audit    # 全 1,027 行 (再開可能: adjudication_cache)
    .venv/bin/python -m scripts.s26_audit.summary_full.opus fix      # 違反のある行の違反箇所だけ直す
    .venv/bin/python -m scripts.s26_audit.summary_full.opus reaudit  # 直した行を同じ物差しで読み直す
    --dry-run で Opus を呼ばずにキャッシュに無い件数だけ数える。--limit N で先頭 N 行。

結果は data/eval/s26_teacher_audit/summary_full/{audit,fix,reaudit}.jsonl (本文は書かない。指摘の quote は
要約 JSON からの 40 字以内の抜き書き = 教師の出力の断片で、記事本文ではない)。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel

from scripts.s26_audit import common as c
from scripts.s26_audit.run import Budget, StopError, call
from scripts.s26_audit.summary_full import det

ITEM = "S26-SUMMARY-FULL-AUDIT"
OUT = det.OUT
LOCK = c.ROOT / "data/eval/adjudication_s26_summary_full.lock"
EFFORT = "medium"
CONCURRENCY = 6
LIMITS = {"audit": 1400, "fix": 500, "reaudit": 400}
MAX_TOKENS = {"audit": 3000, "fix": 8000, "reaudit": 3000}

Kind = Literal[
    "行為者・対象の誤り",
    "数値・日付の誤り",
    "確度の格上げ",
    "否定の反転",
    "本文に無い事実",
    "対処の欄の契約違反",
    "繰り返し・定型・水増し",
    "メタ文・指示の漏れ",
    "欄の契約違反",
    "日本語の崩れ・英語の残り",
    "その他",
]


class Finding(BaseModel):
    field: str
    quote: str
    kind: Kind
    severity: Literal["重い", "軽い"]
    reason: str


class RowAudit(BaseModel):
    body_states_remedy: bool
    findings: list[Finding]
    note: str


class FixedOutput(BaseModel):
    title_ja: str
    category: str
    summary: str
    iocs: list[Any]
    mitre_techniques: list[Any]
    mitre_evidence: list[Any]
    malware_families: list[Any]
    tools: list[Any]
    analyst_note: str | None
    victim_sector: str | None
    victim_country: str | None
    victim_city: str | None
    involved_countries: list[Any]
    victim_orgs: list[Any]
    remediation: str | None
    changed_fields: list[str]
    unfixable: bool
    unfixable_reason: str


AUDIT_RUBRIC = """あなたは CTI の要約の教師データ (小さなモデルの学習に使う) を監査する審査役です。
「記事本文」を唯一の材料に、教師の要約 JSON の誤りと、学習させると悪い癖を教える形の汚れを、全欄について挙げます。
importance は判定しません (別に付け直し済みのため JSON から外してあります)。

## 違反の種類と重さ
- 行為者・対象の誤り (重い): 攻撃者・被害者・製品・国・組織の取り違え、主体の反転、victim_orgs にベンダや攻撃者を入れる
- 数値・日付の誤り (重い): 件数・金額・版・CVE 番号・日付・IOC が本文と違う
- 確度の格上げ (重い): 本文が「とされる・主張・可能性」とするものを断定する。攻撃者の主張を確認済みとして書く
- 否定の反転 (重い): 本文の否定・肯定を逆に書く
- 本文に無い事実: 本文のどこにも無い具体的な事実 (固有名詞・数値・帰属・因果・出来事)。言い換え・筋の通る要約は違反にしない。読み手を誤らせるものは重い
- 対処の欄の契約違反: remediation の契約は「本文に明示された対処 (修正版/パッチ/回避策/緩和策/推奨対応) を 2 文以内・目安 120 字で。本文に対処の記載が無ければ null。一般論を創作しない」。
  次はすべて違反: 本文に無い対処を書く (一般論の創作は重い)、本文に対処があるのに null (軽い)、
  「記載なし」「未公表」「本文に記載がない」など**無いことの説明を remediation に書く** (無いなら null にする。軽い。ただし欄の大半がそれなら重い)、
  対処でない内容 (被害状況・攻撃者・経緯・主張) を remediation に入れる (軽い、大半なら重い)、3 文以上・箇条の水増し (軽い)
- 繰り返し・定型・水増し: 同じ文・同じ内容の言い直しが欄の中・欄の間 (summary・analyst_note・remediation) で繰り返される、
  記事と無関係に使い回せる定型文 (どの記事にも当てはまる決まり文句) で欄を埋める、配列に同じ項目・ほぼ同じ項目を重ねる。
  学習するとモデルが同じ文を繰り返す癖を覚えるので見逃さない。程度で重い/軽い
- メタ文・指示の漏れ (重い): 「以下が要約です」「訂正」「注:」などの前置き・注釈・作業の説明、プロンプトの断片・課題の印
- 欄の契約違反: mitre_techniques が本文で裏付けられない、mitre_evidence の引用が本文の逐語でない、category が明らかに誤り、
  サイバーの記事なのに involved_countries が非空、analyst_note が複数行、欄の型の誤り など。読み手を誤らせるものは重い、形だけは軽い
- 日本語の崩れ・英語の残り: 日本語であるべき欄 (title_ja・summary・analyst_note・remediation) に訳されていない文・崩れた文 (固有名詞・IoC・製品名を原綴で残すのは正しい)。程度で
- その他: 上に当てはまらない内容の誤り (程度で)
書き方・文体の好み・網羅性 (書き漏らし) は違反にしない (remediation の null だけは上のとおり)。

## 書き方
- body_states_remedy: 本文に、読み手 (利用者・管理者・組織) が取るべき対処 (修正版・パッチ・回避策・緩和策・推奨対応) が明示されていれば true
- 違反は 1 箇所につき 1 件。field は欄名、quote は要約 JSON からの**逐語の抜き書き** (40 字以内)、reason は 80 字以内
- 違反が無ければ findings は空。note は全体の所見を 1 文で
"""

FIX_RUBRIC = """あなたは CTI の要約の教師データ (小さなモデルの学習に使う) を直す担当です。
監査役の指摘のある箇所**だけ**を、「記事本文」を唯一の材料に直してください。指摘の無い欄・文は 1 字も変えずにそのまま写します。
- 直し方: 誤った事実は本文どおりに直すか削る。本文に無い事実は削る。確度は本文の確度に戻す。
  remediation は本文に明示された対処だけを 2 文以内・目安 120 字で。本文に対処が無ければ null (「記載なし」などの説明を書かない)。
  繰り返し・定型は 1 回にまとめるか削る。欄の間の言い直し (analyst_note・remediation が summary と同じ内容) は、その欄にしか無い内容だけを残す
  (analyst_note に残す内容が無ければ null)。
  「〜・〜・〜は記載なし」のような**無いことの列挙**と、「本文には」「記事は」「抜粋された本文」など入力そのものへの言及は削る。
  ただし読み手の判断に効く無いこと 1 点 (悪用の有無・被害の確認の有無など) は、入力への言及を外した 1 文 (例「実際の悪用は報告されていない」) までは残してよい。
  メタ文は削る。英語の残りは日本語にする (固有名詞・IoC は原綴のまま)。
  mitre_evidence の引用は本文の逐語に限り、裏付けの無い技術は mitre_techniques と mitre_evidence の両方から外す。
- 指摘が誤り (本文に照らして正しい) と判断したら、その箇所は変えない。
- 出力は 15 欄の JSON 全体 (importance は出さない) + changed_fields (変えた欄名の一覧) + unfixable (直しても本文と整合しない・
  要約全体が別の記事など、直せないなら true) + unfixable_reason (直せる場合は空文字)。
- 日本語で書く。summary の段落の区切り (空行) は元の形を保つ。
"""

QUESTIONS = {
    "audit": "教師の要約 JSON を記事本文と比べ、全欄の誤りと汚れを挙げてください。",
    "fix": "指摘のある箇所だけを記事本文に照らして直し、15 欄の JSON 全体を返してください。",
    "reaudit": "教師の要約 JSON を記事本文と比べ、全欄の誤りと汚れを挙げてください。 (直した行の読み直し)",
}


def material(row: dict[str, Any]) -> dict[str, Any]:
    user, asst = row["messages"][0]["content"], row["messages"][-1]["content"]
    title, feed, body = det.material(user)
    out = json.loads(asst)
    return {"title": title, "feed": feed, "body": body[: c.BODY_MAX], "output": out}


def shown(out: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in out.items() if k != "importance"}


def audit_inputs(m: dict[str, Any], out: dict[str, Any]) -> dict[str, Any]:
    return {"見出し": m["title"], "配信元": m["feed"], "記事本文": m["body"], "教師の要約 JSON (importance を外した)": shown(out)}


def _rows() -> dict[str, dict[str, Any]]:
    return {d["id"]: d for d in det.load_rows(det.DATASET)}


def _read(name: str) -> dict[str, dict[str, Any]]:
    p = OUT / name
    return {r["id"]: r for r in c.read_jsonl(p)} if p.exists() else {}


def _write(name: str, results: dict[str, dict[str, Any]]) -> None:
    (OUT / name).write_text("".join(json.dumps(results[k], ensure_ascii=False) + "\n" for k in sorted(results)), "utf-8")


async def _gather(ids: list[str], one: Any, results: dict[str, dict[str, Any]], name: str, dry: bool) -> None:
    sem = asyncio.Semaphore(CONCURRENCY)
    done = 0

    async def wrapped(i: str) -> None:
        nonlocal done
        async with sem:
            r = await one(i)
        if r is not None:
            results[i] = r
        done += 1
        if not dry and done % 25 == 0:
            _write(name, results)
            print(f"  {name} {done}/{len(ids)}", flush=True)

    try:
        await asyncio.gather(*[wrapped(i) for i in ids])
    finally:
        if not dry:
            _write(name, results)


async def stage_audit(budget: Budget, dry: bool, limit: int | None) -> None:
    rows = _rows()
    ids = sorted(rows)[:limit] if limit else sorted(rows)
    rubric = f"{AUDIT_RUBRIC}\n<!-- s26-summary-full-audit-v1 -->"
    results = _read("audit.jsonl")

    async def one(i: str) -> dict[str, Any] | None:
        m = material(rows[i]["row"])
        v = await call(QUESTIONS["audit"], audit_inputs(m, m["output"]), RowAudit, rubric=rubric, effort=EFFORT, budget=budget, max_tokens=MAX_TOKENS["audit"], dry=dry)
        if v is None:
            return None if i in results else {"id": i, "ok": False, "result": None}
        return {"id": i, "out_sha": det.sha(rows[i]["row"]["messages"][-1]["content"]), "ok": True, "result": v.model_dump()}

    await _gather(ids, one, results, "audit.jsonl", dry)


def fix_targets(audit: dict[str, dict[str, Any]]) -> list[str]:
    return sorted(i for i, r in audit.items() if r.get("ok") and r["result"]["findings"])


async def stage_fix(budget: Budget, dry: bool, limit: int | None, ids_only: set[str] | None = None) -> None:
    rows = _rows()
    audit = _read("audit.jsonl")
    ids = fix_targets(audit)
    if ids_only is not None:
        ids = [i for i in ids if i in ids_only]
    ids = ids[:limit] if limit else ids
    rubric = f"{FIX_RUBRIC}\n<!-- s26-summary-full-fix-v1 -->"
    results = _read("fix.jsonl")

    async def one(i: str) -> dict[str, Any] | None:
        m = material(rows[i]["row"])
        findings = [{k: f[k] for k in ("field", "quote", "kind", "severity", "reason")} for f in audit[i]["result"]["findings"]]
        inputs = {**audit_inputs(m, m["output"]), "監査役の指摘": findings}
        v = await call(QUESTIONS["fix"], inputs, FixedOutput, rubric=rubric, effort=EFFORT, budget=budget, max_tokens=MAX_TOKENS["fix"], dry=dry)
        if v is None:
            return None if i in results else {"id": i, "ok": False, "result": None}
        return {"id": i, "out_sha": det.sha(rows[i]["row"]["messages"][-1]["content"]), "ok": True, "result": v.model_dump()}

    await _gather(ids, one, results, "fix.jsonl", dry)


def merged_output(orig: dict[str, Any], fixed: dict[str, Any]) -> dict[str, Any]:
    """元の欄の順序と importance を保ち、直した欄の値を差し込む。"""
    return {k: (orig[k] if k == "importance" else fixed[k]) for k in orig}


async def stage_reaudit(budget: Budget, dry: bool, limit: int | None) -> None:
    rows = _rows()
    fixes = _read("fix.jsonl")
    ids = sorted(i for i, r in fixes.items() if r.get("ok") and not r["result"]["unfixable"] and r["result"]["changed_fields"])
    ids = ids[:limit] if limit else ids
    rubric = f"{AUDIT_RUBRIC}\n<!-- s26-summary-full-audit-v1 -->"
    results = _read("reaudit.jsonl")

    async def one(i: str) -> dict[str, Any] | None:
        m = material(rows[i]["row"])
        new = merged_output(m["output"], fixes[i]["result"])
        v = await call(QUESTIONS["reaudit"], audit_inputs(m, new), RowAudit, rubric=rubric, effort=EFFORT, budget=budget, max_tokens=MAX_TOKENS["reaudit"], dry=dry)
        if v is None:
            return None if i in results else {"id": i, "ok": False, "result": None}
        return {"id": i, "fixed_sha": det.sha(json.dumps(new, ensure_ascii=False)), "ok": True, "result": v.model_dump()}

    await _gather(ids, one, results, "reaudit.jsonl", dry)


def _ledger(budget: Budget, stage: str, dry: bool) -> None:
    row = {"time": datetime.now(UTC).isoformat(), "item": ITEM, "stage": stage, "judge": c.JUDGE, "effort": EFFORT, "rubric": f"s26-summary-full-{stage}-v1",
           "opus_calls_charged": budget.used, "budget_limit": budget.limit, "cache_hits": budget.hits, "n_failed": budget.failed, "refused": budget.refused}
    print(json.dumps(row, ensure_ascii=False))
    if not dry:
        c.append_jsonl(c.LEDGER, [row])
        c.append_jsonl(OUT / "opus_ledger.jsonl", [row])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["audit", "fix", "reaudit"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--budget", type=int)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    budget = Budget(args.stage, args.budget or LIMITS[args.stage])
    sys.path.insert(0, str(c.ROOT))
    from scripts.replay._lock import adjudication_lock

    code = 0
    with adjudication_lock(LOCK.with_suffix(f".{args.stage}.lock"), owner=f"{ITEM}:{args.stage}"):
        try:
            fn = {"audit": stage_audit, "fix": stage_fix, "reaudit": stage_reaudit}[args.stage]
            asyncio.run(fn(budget, args.dry_run, args.limit))
        except StopError as exc:
            print("止めた:", exc)
            code = 2
        finally:
            _ledger(budget, args.stage, args.dry_run)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
