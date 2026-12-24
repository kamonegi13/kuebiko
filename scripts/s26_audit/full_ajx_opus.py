# ruff: noqa: E501 — 審査役に渡す日本語の文 (文面を変えるとキャッシュのキーが変わる)
"""s26 全件監査: axes / judgment / ach / ach_aux を Opus で全行読む・直す・直した行を読み直す。

    .venv/bin/python -m scripts.s26_audit.full_ajx_opus audit  [--task T] [--limit N] [--dry-run]
    .venv/bin/python -m scripts.s26_audit.full_ajx_opus fix    [--task T]   # 監査で指摘のあった行を直す (指摘の確認込み)
    .venv/bin/python -m scripts.s26_audit.full_ajx_opus verify [--task T]   # 直した出力を同じ物差しで読み直す
    .venv/bin/python -m scripts.s26_audit.full_ajx_opus fix2   [--task T]   # verify で重いが残った行の 2 回目の直し
    .venv/bin/python -m scripts.s26_audit.full_ajx_opus verify2

Opus 5.5 / effort medium。adjudication_cache 経由 (キャッシュは本作業専用の data/eval/s26_full_audit/ajx/opus_cache.jsonl、
並行して走る他の監査と同じファイルに追記しない)。結果は OUT/{stage}.jsonl に id ごと (再実行で続きから)。
本文・出力はログに出さない (件数だけ)。
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel

from scripts.s26_audit.full_ajx_common import OUT, ROOT, ach_aux_form, is_article_id_finding, load_rows, read_jsonl, sha, strip_article_id, user_of
from scripts.s26_audit.full_ajx_det import check_output

JUDGE = "claude-opus-5-5"
EFFORT = "medium"
CACHE = OUT / "opus_cache.jsonl"
LEDGER = ROOT / "data" / "eval" / "adjudication_ledger.jsonl"
ITEM = "S26-FULL-AUDIT-AJX"
CONCURRENCY = 8
RETRIES = 2
MAX_TOKENS = {"audit": 3500, "fix": 9000}

Kind = Literal[
    "ラベル・判定の誤り",
    "行為者・対象の誤り",
    "数値・日付の誤り",
    "確度の格上げ",
    "入力に無い事実",
    "否定・極性の反転",
    "形式・契約の違反",
    "引用が逐語でない",
    "繰り返し・水増し",
    "前置き・メタ文・指示の漏れ",
    "日本語の崩れ・英語の残り",
    "その他",
]


class Finding(BaseModel):
    field: str
    quote: str
    kind: Kind
    severity: Literal["重い", "軽い"]
    reason: str


class Audit(BaseModel):
    findings: list[Finding]
    label_boundary: bool
    note: str


class FixItem(BaseModel):
    id: str
    verdict: Literal["違反", "違反でない"]
    reason: str


class Fix(BaseModel):
    items: list[FixItem]
    fixed_output: str
    note: str


TASK_NOTES = {
    "axes": """## 課題 axes (深刻度の 12 の欄)
入力の各欄の定義 (選択肢・『分からないとき』の値) が契約。記事に書かれた事実だけから選ぶ。
欄ごとに定義に照らし、**明らかに**誤った値を「ラベル・判定の誤り」として挙げる (field = 欄名)。
recent_action は記事の公開日と行為の発生日 (または進行中) の差で決まる。公開日が「不明」なら本文の日付の書きぶりから判断する。
定義の文からどちらとも言える値は違反にせず label_boundary を true に。""",
    "judgment": """## 課題 judgment (判断軸の分類)
入力の各軸の定義が契約。editorial_stance / article_type / intent+confidence+rationale / technical / event_date・event_date_basis・compromise_date /
i_infra / subject_actor_id・subject_confidence / named_primary_actor / subject_rationale を欄ごとに確かめる。
特に: event_date は**本文に明示された主題の出来事の日付だけ** (報道日で埋めない。ただし定義の例外 3 種は報道日+disclosed)。
subject_actor_id は候補の id から 1 つか空。named_primary_actor は「絶対に書かないもの」に当たらない攻撃主体の固有名を本文表記のまま。
rationale・subject_rationale は日本語 80 字以内で、本文の事実と食い違わない (人名・組織・国・日付の取り違え、本文に無い主張は重い)。
定義の文からどちらとも言えるラベルは違反にせず label_boundary を true に。""",
    "ach": """## 課題 ach (継続追跡の判定の更新、ACH)
入力の【手順】と出力 JSON の形が契約。次を確かめる:
- evidence: excerpt は【新着ソース本文】からの逐語 (省略は ... で繋ぐ)。index はその excerpt を含むソースの [N] 番号。attribution_basis は出典の性質に合う。
  polarity は更新後の leading 仮説に対する向き。excerpt の取り違え (別ソースの番号)、本文に無い引用は重い。件数上限 (6 件まで) の超過は軽い。
- hypotheses: メニューの全仮説。集計は「前回集計 + 新着証拠の加算」。前回より減っている・新着の証拠と食い違う加算は「形式・契約の違反」。
- leading_hypothesis・confidence: 証拠に照らして明らかにおかしいものだけ挙げる (境界は label_boundary)。
- fired_indicators: 前回の監視指標の文言そのままで、新着ソースが実際に該当する事実を含むものだけ。
- claim: 問いへの答え (問いの主語について)。原則 1 文・留保が要るときだけ 2 文。新着・今回・今期・記事・ソース・根拠に言及しない (手順にその禁止がある場合)。
  確度 low なのに断定する、他国の事例を答えにする、は重い。
- claim_type: 入力が指定していればそれに従う。implication・key_assumptions・missing_evidence・indicators は各 1-3 件、日本語、証拠から言える範囲。
- 同じ文・ほぼ同じ文を欄をまたいで繰り返す、項目を水増しする、は「繰り返し・水増し」。""",
    "ach_aux": """## 課題 ach_aux (ACH の補助: 3 つの形のどれか)
- 書き直し ({"claim": …}): 新しい見立てと確度に合う 1 文の日本語。前回の claim をそのまま返さない。証拠 (抜粋) に無い事実を足さない。
  確度 low なら断定しない。新着・今回・記事・ソース・根拠に言及しない (規則にある場合)。
- 反証 ({"reviews": …}): 判定一覧の各 id に 1 件ずつ。refutes_leading は証拠台帳から見て強い反論があるときだけ true。
  strongest_counter は台帳の証拠に基づく 1-2 文 (台帳に無い事実を足さない)。recommended_leading は反証が決定的なときだけ仮説 id、無ければ空。
- 採点 (evidence/hypotheses/…): excerpt は【ソース本文】からの逐語、index はその excerpt を含むソースの [N]、polarity は leading に対する向き、
  hypotheses はメニューの全仮説、confidence は証拠の強さに合う、key_assumptions/missing_evidence/indicators は各 1-3 件の日本語、
  implication は証拠から言える範囲。""",
}

AUDIT_RUBRIC = """あなたは CTI のツールの学習データ (教師の出力) を**全件**監査する審査役です。1 件の行について、
「入力」(指示と材料) と「教師の出力」を読み、教師の出力の誤りを挙げます。入力の指示 (定義・規則・出力の形) は教師が従うべき契約です。
この教師データで学習したモデルは出力の型をそのまま覚えるので、内容の誤りに加えて**型の汚れ**も見落とさないでください。

## 違反の種類と重さ (kind)
- ラベル・判定の誤り: 入力の基準に照らして値・判定が**明らかに**誤り (重い)。どちらとも言える境界は違反にせず label_boundary を true に
- 行為者・対象の誤り (重い): 攻撃者・被害者・製品・国・組織・人物の取り違え、主語の反転
- 数値・日付の誤り (重い): 件数・金額・版・CVE 番号・日付・IOC が材料と違う
- 確度の格上げ (重い): 材料が「とされる・主張・可能性」とするものを断定する
- 入力に無い事実: 材料のどこにも無い具体的な事実 (固有名詞・数値・帰属・出来事)。読み手を誤らせるものは重い。筋の通る推論・言い換えは違反でない
- 否定・極性の反転 (重い): 材料の否定を肯定にする、支持/反証の向きを逆にする
- 形式・契約の違反: 出力の形・欄・件数・範囲・空欄・入力に無い id/番号など指示に反する。下流が誤って使うものは重い、形だけのものは軽い
- 引用が逐語でない: 逐語であるべき引用が材料に無い・言い換え・別のソースの番号 (重い)
- 繰り返し・水増し: 同じ文・ほぼ同じ文を繰り返す、定型文で欄を埋める、項目を水増しする (軽い。読み手の情報が無いほど重い)
- 前置き・メタ文・指示の漏れ: 「以下が…」「注:」「訂正」等の前置き・注釈、課題の印・指示文・プロンプトの断片を出力に書く (重い)
- 日本語の崩れ・英語の残り: 日本語であるべき欄の英語・他言語の文、文として崩れた日本語 (固有名詞・IOC・引用の原文はそのままが正しい) (軽い、読めないものは重い)
- その他: 上に当てはまらない内容の誤り (重さは程度で)

## 書き方
- 違反は 1 箇所につき 1 件。field は欄名 (配列なら evidence[2]・reviews[0].strongest_counter のように)、quote は教師の出力からの逐語 (40 字以内)、reason は 100 字以内
- 「機械検査の候補」は決定論の検査が拾った候補 (誤検出もある)。それぞれ本当に違反かを自分で確かめ、違反のものだけ findings に入れる
- 違反が無ければ findings は空。note は全体の所見を 1 文で
"""

FIX_RUBRIC = """あなたは CTI のツールの学習データ (教師の出力) を直す担当です。別の審査役が教師の出力に違反を指摘しました。
1. 指摘ごとに、入力 (指示と材料) に照らして本当に違反か (違反 / 違反でない) を独立に判定する (reason 60 字以内、id はそのまま写す)。
2. 「違反」と判定したものがあれば、**その箇所だけ**を直した出力の全体を fixed_output に書く。直さない箇所は一字も変えない
   (欄の順・他の欄の値・文はそのまま)。出力の形 (JSON の欄・型) は入力の指示どおり。引用 (excerpt) を直すときは材料から逐語で写す。
   直した結果、他の欄との整合 (集計・極性・確度・claim) が崩れるなら、その整合に要る最小の箇所も直す。
   欄を消す・空にするのは指示がそれを許すときだけ。直せない (材料が足りない) ときは fixed_output を空文字にし note に理由を書く。
3. 違反が 1 つも無ければ fixed_output は空文字。
fixed_output は JSON の文字列 1 つ (前置き・コードブロック・注釈を付けない)。note は 1 文。
"""


def _ac() -> Any:
    sys.path.insert(0, str(ROOT / "data" / "mlx"))
    sys.path.insert(0, str(ROOT))
    return importlib.import_module("adjudication_cache")


class StopError(RuntimeError):
    pass


class Budget:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.used = self.hits = self.failed = self.refused = 0
        self.over = False


async def call(question: str, inputs: dict[str, Any], schema: type[BaseModel], rubric: str, budget: Budget, max_tokens: int, dry: bool) -> Any:
    ac = _ac()
    for attempt in range(1 + RETRIES):
        q = question if attempt == 0 else f"{question} [再試行 {attempt}]"
        key = ac.make_key(q, inputs, schema, rubric=rubric, judge=JUDGE, effort=EFFORT)
        cached = ac._state.get_cached(key, CACHE)  # noqa: SLF001
        if cached is not None:
            budget.hits += 1
            return schema.model_validate(cached["result"])
        if dry:
            budget.used += 1
            return None
        if budget.used + 1 > budget.limit:
            budget.over = True  # 上限: この行は呼ばずに残す (他の行の結果は保存する)
            return None
        budget.used += 1
        try:
            res = await ac.adjudicate(q, inputs, schema, rubric=rubric, judge=JUDGE, effort=EFFORT, max_tokens=max_tokens, cache_path=CACHE)
        except ac.LimitReached as exc:
            if any(m in str(exc) for m in ("refusal", "拒否", "classifier")):
                ac._state.streak = 0  # noqa: SLF001
                budget.refused += 1
                return None
            raise StopError(f"連続失敗: {str(exc)[:160]}") from exc
        if res is not None:
            return res
    budget.failed += 1
    return None


def _inputs(d: dict[str, Any], output: str) -> dict[str, Any]:
    r = d["row"]
    det = check_output(d["task"], user_of(r), output)
    hint = [f"{x['code']} {x['field']}".strip() for x in det if not x["code"].startswith("dup_input")]
    form = f" ({ach_aux_form(json.loads(output))})" if d["task"] == "ach_aux" else ""
    return {"課題": d["task"] + form, "入力": user_of(r), "教師の出力": output, "機械検査の候補": hint or ["なし"]}


def _rubric(task: str, base: str, tag: str) -> str:
    return f"{base}\n{TASK_NOTES[task]}\n<!-- {tag} -->"


def _load(name: str) -> dict[str, dict[str, Any]]:
    p = OUT / f"{name}.jsonl"
    return {r["id"]: r for r in read_jsonl(p)} if p.exists() else {}


def _save(name: str, done: dict[str, dict[str, Any]]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.jsonl").write_text("".join(json.dumps(done[k], ensure_ascii=False) + "\n" for k in sorted(done)), "utf-8")


def heavy(res: dict[str, Any] | None) -> bool:
    return bool(res) and any(f["severity"] == "重い" for f in res["findings"])


async def run_audit(stage: str, targets: list[tuple[dict[str, Any], str]], budget: Budget, dry: bool) -> None:
    """targets = [(行, 監査する出力)]。stage = audit / verify / verify2。"""
    done = _load(stage)
    sem = asyncio.Semaphore(CONCURRENCY)
    q = "次の行の教師の出力を、入力に照らして監査してください。" if stage == "audit" else "次の行の教師の出力 (直した版) を、入力に照らして監査してください。"

    async def one(d: dict[str, Any], output: str) -> None:
        osha = sha(output)
        if d["id"] in done and done[d["id"]].get("ok") and done[d["id"]].get("output_sha") == osha:
            return
        async with sem:
            v = await call(q, _inputs(d, output), Audit, _rubric(d["task"], AUDIT_RUBRIC, f"s26-full-ajx-audit-v1:{d['task']}"), budget, MAX_TOKENS["audit"], dry)
        done[d["id"]] = {"id": d["id"], "task": d["task"], "key": d["key"], "output_sha": osha, "ok": v is not None, "result": v.model_dump() if v else None}
        if len(done) % 25 == 0 and not dry:
            _save(stage, done)

    try:
        await asyncio.gather(*[one(d, o) for d, o in targets])
    finally:
        if not dry:
            _save(stage, done)


async def run_fix(stage: str, targets: list[tuple[dict[str, Any], str, list[dict[str, Any]]]], budget: Budget, dry: bool) -> None:
    """targets = [(行, 直す前の出力, 指摘)]。"""
    done = _load(stage)
    sem = asyncio.Semaphore(CONCURRENCY)

    async def one(d: dict[str, Any], output: str, findings: list[dict[str, Any]]) -> None:
        osha = sha(output)
        if d["id"] in done and done[d["id"]].get("ok") and done[d["id"]].get("output_sha") == osha:
            return
        items = [{"id": f"指摘{n + 1}", **{k: f[k] for k in ("field", "kind", "severity", "quote", "reason")}} for n, f in enumerate(findings)]
        inputs = {**_inputs(d, output), "指摘": items}
        async with sem:
            v = await call("指摘を確かめ、違反の箇所だけを直した出力を書いてください。", inputs, Fix, _rubric(d["task"], FIX_RUBRIC, f"s26-full-ajx-fix-v1:{d['task']}"), budget, MAX_TOKENS["fix"], dry)
        res = v.model_dump() if v else None
        rec: dict[str, Any] = {"id": d["id"], "task": d["task"], "key": d["key"], "output_sha": osha, "ok": v is not None, "result": res, "findings": findings}
        if res and res["fixed_output"].strip():
            fixed = res["fixed_output"].strip()
            try:
                fixed = json.dumps(json.loads(fixed), ensure_ascii=False)  # 教師の書式 (1 行の JSON) に揃える
            except json.JSONDecodeError:
                pass
            rec["fixed"] = fixed
            rec["fixed_det"] = check_output(d["task"], user_of(d["row"]), fixed)
        done[d["id"]] = rec
        if len(done) % 20 == 0 and not dry:
            _save(stage, done)

    try:
        await asyncio.gather(*[one(*t) for t in targets])
    finally:
        if not dry:
            _save(stage, done)


def _ledger(stage: str, budget: Budget, dry: bool) -> None:
    row = {"time": datetime.now(UTC).isoformat(), "item": ITEM, "stage": stage, "judge": JUDGE, "effort": EFFORT,
           "opus_calls_charged": budget.used, "budget_limit": budget.limit, "cache_hits": budget.hits, "n_failed": budget.failed, "refused": budget.refused}
    print(json.dumps(row, ensure_ascii=False))
    if not dry:
        with LEDGER.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        with (OUT / "opus_ledger.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


#: 決定論の検査で拾い、Opus の監査が挙げていなくても直しの段に渡す型 (直しの段で Opus が違反かを確かめる)
DET_TO_FIX = {
    "schema:claim_is_question": ("claim", "形式・契約の違反", "claim が問いの文そのままで、問いへの答えになっていない (leading 仮説と確度に沿った答えの文にする)"),
}


def _det_findings(d: dict[str, Any], opus: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    output = current_output(d)
    for x in check_output(d["task"], user_of(d["row"]), output):
        spec = DET_TO_FIX.get(x["code"])
        if spec and not any(f["field"].startswith(spec[0]) for f in opus):
            quote = str(json.loads(output).get(spec[0], ""))[:40]
            out.append({"field": spec[0], "quote": quote, "kind": spec[1], "severity": "軽い", "reason": spec[2]})
    return out


def current_output(d: dict[str, Any]) -> str:
    return str(d["row"]["messages"][-1]["content"])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["audit", "fix", "verify", "fix2", "verify2"])
    ap.add_argument("--task", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--budget", type=int, default=2000)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    global CACHE
    if a.stage != "audit":  # 段ごとに別のキャッシュ (並行して走らせても同じファイルに追記しない)
        CACHE = OUT / f"opus_cache_{a.stage}.jsonl"
    rows = [d for d in load_rows() if not a.task or d["task"] == a.task]
    if a.limit:
        rows = rows[: a.limit]
    byid = {d["id"]: d for d in rows}
    budget = Budget(a.budget)
    code = 0
    try:
        if a.stage == "audit":
            asyncio.run(run_audit("audit", [(d, current_output(d)) for d in rows], budget, a.dry_run))
        elif a.stage in ("fix", "fix2"):
            src = _load("audit" if a.stage == "fix" else "verify")
            prev_fix = _load("fix") if a.stage == "fix2" else {}
            targets = []
            for i, r in src.items():
                if i not in byid or not r.get("ok"):
                    continue
                if a.stage == "fix":
                    r = {**r, "result": {**r["result"], "findings": r["result"]["findings"] + _det_findings(byid[i], r["result"]["findings"])}}
                if not r["result"]["findings"]:
                    continue
                if a.stage == "fix2" and not heavy(r["result"]):
                    continue
                out = strip_article_id(r["task"], current_output(byid[i])) if a.stage == "fix" else prev_fix[i]["fixed"]
                fs = [f for f in r["result"]["findings"] if not is_article_id_finding(f)]
                if fs:  # article_id だけの指摘は決定論で外す (finalize が当てる)。Opus は呼ばない
                    targets.append((byid[i], out, fs))
            print(a.stage, "対象", len(targets))
            asyncio.run(run_fix(a.stage, targets, budget, a.dry_run))
        else:
            fx = _load("fix" if a.stage == "verify" else "fix2")
            targets = [(byid[i], r["fixed"]) for i, r in fx.items() if i in byid and r.get("fixed")]
            print(a.stage, "対象", len(targets))
            asyncio.run(run_audit(a.stage, targets, budget, a.dry_run))
    except StopError as exc:
        print("止めた:", exc)
        code = 2
    finally:
        _ledger(a.stage + (f":{a.task}" if a.task else ""), budget, a.dry_run)
    res = _load(a.stage)
    print("記録", len(res), Counter(r["task"] for r in res.values()))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
