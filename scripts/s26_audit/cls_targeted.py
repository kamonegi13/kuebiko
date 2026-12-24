# ruff: noqa: E501 — 審査役に渡す日本語の文 (文面を変えるとキャッシュのキーが変わる)
"""全件監査の後の「効くところだけ」の直し (11-13 夜): 繰り返し・定型・水増しの型だけ。

対象 = data/eval/s26_teacher_audit/cls_full/targeted_ids.json (監査・読み直しで繰り返しと指摘された行、
pir_focus で出典の定型句「同記事によれば」「X によると」を多くの文の頭に置く行、triage で確信度の定型注釈「迷う…」を持つ行)。
いまの出力 (overlay を当てた後) に対して、確かめ → 違反の箇所だけ直す → 決定論の検査 → Opus の読み直し。
結果は targeted.jsonl。本文はログに出さない。

    .venv/bin/python -m scripts.s26_audit.cls_targeted
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Literal

from pydantic import BaseModel

from scripts.s26_audit import cls_full as c

OVERLAY = c.ROOT / "data/mlx/teacher/s26_cls_fix_overlay_1113.jsonl"


class RepConfirm(BaseModel):
    verdict: Literal["違反", "違反でない"]
    spots: list[str]
    reason: str


REP_RUBRIC = """あなたは CTI の学習データ (教師の出力) を監査する審査役です。教師の出力に **繰り返し・定型・水増し** の型の違反があるかだけを判定します
(事実の正誤・網羅性は見ない)。この型の汚れは、学習したモデルが同じ文・同じ句を繰り返して暴走する原因になります。
- 違反: 同じ事実・同じ文の言い直し / 同じ article の連続する文で出典の句 (「同記事によれば」「X によると」等) を毎文の頭に繰り返す定型の多用
  (article が変わる所で出典を示す 1 回目は必要。同じ article の 2 文目以降で主語から article が特定できるなら繰り返しは不要) /
  判定の確信度などの定型の注釈 (「迷う余地はない」等) / 結論で前文と同じ内容をもう一度言う
- 違反でない: 別々の article を区別するための出典の明示、別々の事実、入力の指示が求める「本 SIR には該当しない」の明示
- spots: 違反の箇所を教師の出力から逐語で (各 40 字以内、最大 8 件)。違反でなければ空
- reason は 80 字以内
<!-- s26-cls-targeted-rep-confirm-v1 -->"""

REP_FIX_RUBRIC = """あなたは CTI の学習データ (教師の出力) を直す編集者です。教師の出力から **繰り返し・定型・水増しの箇所だけ** を取り除いた全文を返します。
- 同じ article の 2 文目以降の出典の句 (「同記事によれば、」等) は、主語から article が特定できるなら削る。article が変わる所の出典は残す
- 確信度の定型の注釈・同じ内容の言い直しの文は削る
- それ以外は一字も変えない。事実・数値・留保表現 (とされる・推定) を落とさない、足さない。文末の形は自然に保つ (削った後の文頭が不自然なら最小限整える)
- 出力の形は元のまま (triage / pir は JSON の文字列、pir_focus は平叙文の本文)
- fixed_output は全文。直す所が無ければ can_fix=false で fixed_output は空文字。change は 80 字以内
<!-- s26-cls-targeted-rep-fix-v1 -->"""


def current_outputs() -> dict[str, str]:
    ov = {(f["key"], f["old_assistant_sha256"]): f["assistant"] for f in c.read_jsonl(OVERLAY)}
    return {it["id"]: ov.get((it["input_sha"], it["output_sha256"]), it["output"]) for it in c.read_jsonl(c.OUT / "items.jsonl")}


async def one(it: dict[str, Any], cur: str, b: c.Budget, sem: asyncio.Semaphore) -> dict[str, Any]:
    base = {"課題": it["task"], "入力": it["input"], "教師の出力": cur}
    async with sem:
        conf = await c.call("この教師の出力に繰り返し・定型・水増しの型の違反があるかを判定してください。", base, RepConfirm, REP_RUBRIC, b, 2000)
    rec: dict[str, Any] = {"id": it["id"], "task": it["task"], "confirm": conf.model_dump() if conf else None, "fixed": None, "status": "確認できず"}
    if conf is None:
        return rec
    if conf.verdict == "違反でない":  # type: ignore[attr-defined]
        rec["status"] = "違反でない"
        return rec
    errs: list[str] = []
    note = ""
    for attempt in range(2):
        q = "繰り返し・定型・水増しの箇所だけを取り除いた教師の出力の全文を返してください。" + (f" 前の直しは検査で止まった: {note[:200]}" if attempt else "")
        async with sem:
            fx = await c.call(q, {**base, "違反の箇所": conf.spots}, c.Fix, REP_FIX_RUBRIC, b, 6000)  # type: ignore[attr-defined]
        if fx is None or not fx.can_fix:  # type: ignore[attr-defined]
            errs = ["直せない"]
            break
        new = fx.fixed_output  # type: ignore[attr-defined]
        errs = c.validate_fixed(it["task"], it["input"], cur, new, c._label_of(it["task"], cur))  # noqa: SLF001
        errs = [e for e in errs if not e.startswith("入力に無い識別子・数値")]  # 換算の偽陽性は下の読み直しで見る
        if not errs:
            async with sem:
                ra = await c.call(c.QUESTION, {"課題": it["task"], "入力": it["input"], "教師の出力": new}, c.Audit, c.rubric_for(it["task"]), b, 6000)
            bad = [] if ra is None else [f for f in ra.findings if f.severity == "重い" or f.kind == "繰り返し"]  # type: ignore[attr-defined]
            if ra is None:
                errs = ["読み直しできず"]
            elif bad:
                errs = [f"読み直し: {f.kind}/{f.severity}" for f in bad]
            rec["reaudit"] = ra.model_dump() if ra else None
        rec["fixed"] = {"output": new, "change": fx.change}  # type: ignore[attr-defined]
        if not errs:
            break
        note = "; ".join(errs)
    rec["errors"] = errs
    rec["status"] = "直した" if not errs else "外す候補"
    return rec


async def main_async() -> list[dict[str, Any]]:
    ids = json.loads((c.OUT / "targeted_ids.json").read_text("utf-8"))
    items = {x["id"]: x for x in c.read_jsonl(c.OUT / "items.jsonl")}
    cur = current_outputs()
    b = c.Budget(300)
    sem = asyncio.Semaphore(6)
    try:
        return list(await asyncio.gather(*[one(items[i], cur[i], b, sem) for i in ids]))
    finally:
        c._ledger("targeted", b)  # noqa: SLF001


def main() -> int:
    recs = asyncio.run(main_async())
    c.write_jsonl(c.OUT / "targeted.jsonl", sorted(recs, key=lambda r: r["id"]))
    from collections import Counter

    print(Counter((r["task"], r["status"]) for r in recs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
