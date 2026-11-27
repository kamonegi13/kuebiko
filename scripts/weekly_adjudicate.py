# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""週次の抜き出し (統合で止めた組・近さの統合) の Opus 裁定 (2026-11-27)。ホストで実行。

  uv run python scripts/weekly_adjudicate.py --week 2026-W47 [--dry-run]

- ``data/eval/veto_samples/<週>.jsonl`` (止めた事象の組) → ``labels/<週>.jsonl`` (label = same|lineage|different|unclear)。
  止めたのが正しい = same 以外。``scripts/sample_focus_vetoes.py --summarize`` がこの形を読む
- ``data/eval/merge_recent_samples/<週>.jsonl`` (近さの統合で結んだ記事の組) → ``labels/<週>.jsonl``。結んだのが正しい = same
- 指示は「同じ事象」の定義 (docs/event_identity_definition.md §1、逐語) + 読み方の補足 v2 (群化の正解 S1・V1 と同じ)。
  2 回独立に判定し、割れたら unclear。キャッシュ (adjudication_cache) に当たる組は Opus を呼ばない
- 線: 止めた組の「本当に別」の Wilson 下限 80% (焦点の関門、CLAUDE.md §7 10-24)、近さの統合の適合 0.9 (11-21)。
  **全週の累積で判定する** (1 週 10 組では 10/10 でも Wilson 下限 0.72 で線に届かない)。今週の数は参考
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

R = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(R))
from scripts.s26_imp.opus import (  # noqa: E402
    OpusBudget,
    OpusStopError,
    append_ledger,
    make_opus_judge,
)

EFFORT = "high"  # 群化の正解の系列 (S1・V1・近さの統合の 1〜4 回目) と同じ物差し
_READING_V2 = (
    "\n## 定義の読み方 (補足。上の表のとおり)\n"
    "- contains (包含) は、片方が**別々の複数の事案**を並べた記事 (週報・日報・複数の被害者の一覧・"
    "複数の製品やベンダーの勧告の束・作戦全体の多数の被害をまとめた報告) で、もう片方がその中の 1 件のときだけ。"
    "1 つの事案を広く・詳しく扱う記事 (背景・経緯・手口・影響の詳報) は束ではない。\n"
    "- 同じ事案の続報は same: 被害の確認・影響範囲・調査結果・手口の解明・当事者の発表・当局による帰属の発表や警告。"
    "記事ごとに分かっている事実の量が違っても、同じ事案なら same。\n"
    "- 元の事案について**別の主体**が後から動いたもの (当事者でない国や組織の否定・声明、制裁、行政処分) は lineage。\n"
    "- 道具やアクターの一般的な解説・研究と、その道具やアクターによる特定の被害の報道は different "
    "(解説が多数の事案を並べた報告なら contains)。\n"
)
Verdict = Literal["same", "lineage", "contains", "different", "boundary"]


class Out(BaseModel):
    verdict: Verdict
    reason: str


def instruction(unit: str) -> str:
    d = (R / "docs/event_identity_definition.md").read_text("utf-8")
    sec = d.split("## 1. 定義", 1)[1].split("## 2.", 1)[0]
    what = "2 つの記事" if unit == "article" else "2 つの事象 (それぞれ構成記事の見出しの一覧と焦点の名前)"
    return (f"あなたは CTI アナリストで、{what}が事象ニュースの**同じ事象**かを裁定します。"
            "下の定義 (逐語) だけに照らして判定してください。\n\n## 1. 定義" + sec + _READING_V2
            + "\n## 出力\n- verdict: same / lineage / contains / different / boundary (定義の文からどちらとも言える)\n"
            "- reason: 150 字以内、入力の事実だけ\n")


def _rj(p: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in p.read_text("utf-8").splitlines() if x.strip()] if p.exists() else []


def _articles(ids: list[str]) -> dict[str, dict[str, str]]:
    lst = ",".join("'" + i.replace("'", "''") + "'" for i in ids)
    sql = (f"SELECT DISTINCT ON (article_id) article_id, coalesce(original_title, title), coalesce(feed_title, ''), "
           f"coalesce(published_at::text, ''), left(coalesce(body, summary, ''), 6000) FROM articles "
           f"WHERE article_id IN ({lst}) ORDER BY article_id, id")
    raw = subprocess.run(["docker", "exec", "postgres", "psql", "-U", "kuebiko", "-d", "kuebiko", "-Atc",
                          f"COPY ({sql}) TO STDOUT WITH (FORMAT csv)"], capture_output=True, text=True, check=True).stdout
    return {a: {"title": t, "feed": f, "published": p, "body": b} for a, t, f, p, b in csv.reader(io.StringIO(raw))}


def _event_input(side: dict[str, Any]) -> dict[str, Any]:
    return {"titles": side.get("titles"), "focus": side.get("focus"), "article_count": side.get("article_count")}


async def _judge_all(items: list[tuple[str, dict[str, Any]]], unit: str, budget: OpusBudget) -> dict[str, str]:
    judge = make_opus_judge(Out, instruction(unit), effort=EFFORT, budget=budget)
    q = "この 2 つは同じ事象か。上の定義だけに照らして判定してください。"
    sem = asyncio.Semaphore(4)
    out: dict[str, list[str]] = {}

    async def one(key: str, inputs: dict[str, Any], n: int) -> None:
        async with sem:
            v = await judge(q if n == 1 else f"{q} [判定 {n} 回目]", inputs, f"pass{n}")
        if v is not None:
            out.setdefault(key, []).append(v.verdict)

    await asyncio.gather(*[one(k, i, n) for k, i in items for n in (1, 2)])
    return {k: (v[0] if len(v) == 2 and v[0] == v[1] else "unclear") for k, v in out.items()}


def _wilson_low(x: int, n: int) -> float:
    if n == 0:
        return 0.0
    z, p = 1.96, x / n
    return (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)


def run(week: str, dry: bool) -> None:
    budget = OpusBudget(f"WEEKLY-{week}", 60)
    veto_p, rec_p = R / f"data/eval/veto_samples/{week}.jsonl", R / f"data/eval/merge_recent_samples/{week}.jsonl"
    vetoes, recent = _rj(veto_p), _rj(rec_p)
    v_items = [(f"{v['item_a']}|{v['item_b']}", {"事象A": _event_input(v["a"]), "事象B": _event_input(v["b"])}) for v in vetoes]
    db = _articles([x for r in recent for x in (r["a"], r["b"])]) if recent else {}
    r_items = [(f"{r['a']}|{r['b']}", {"記事A": db.get(r["a"], {}), "記事B": db.get(r["b"], {})}) for r in recent]
    print(f"{week}: 止めた組 {len(v_items)} / 近さの統合 {len(r_items)}")
    if dry:
        return
    try:
        v_lab = asyncio.run(_judge_all(v_items, "event", budget)) if v_items else {}
        r_lab = asyncio.run(_judge_all(r_items, "article", budget)) if r_items else {}
    except OpusStopError as exc:
        append_ledger(f"WEEKLY-{week}", "event_identity_definition", budget, stopped=str(exc))
        raise
    _write_vetoes(veto_p, vetoes, v_lab)
    _write_recent(rec_p, recent, r_lab)
    append_ledger(f"WEEKLY-{week}", "event_identity_definition", budget, vetoes=len(v_lab), recent=len(r_lab))


def _all_labels(labels_dir: Path) -> list[dict[str, Any]]:
    """全週の裁定 (線は 1 週 10 組では判定できないため累積で見る: 10/10 でも Wilson 下限 0.72)。"""
    return [r for f in sorted(labels_dir.glob("*.jsonl")) for r in _rj(f)]


def _veto_label(v: str) -> str:
    return {"same": "same", "lineage": "lineage", "different": "different", "contains": "different"}.get(v, "unclear")


def _write_vetoes(path: Path, vetoes: list[dict[str, Any]], lab: dict[str, str]) -> None:
    if not vetoes:
        return
    out = path.parent / "labels" / path.name
    out.parent.mkdir(exist_ok=True)
    rows = [{"item_a": v["item_a"], "item_b": v["item_b"], "label": _veto_label(lab.get(f"{v['item_a']}|{v['item_b']}", ""))} for v in vetoes]
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    decided = [r for r in rows if r["label"] != "unclear"]
    right = sum(r["label"] != "same" for r in decided)
    print(f"止めた組 (今週): 本当に別 {right}/{len(decided)} (unclear {len(rows) - len(decided)})")
    tot = [r for r in _all_labels(out.parent) if r.get("label") not in (None, "unclear")]
    ok = sum(r["label"] != "same" for r in tot)
    print(f"止めた組 (累積 {len(tot)} 組): 本当に別 {ok}/{len(tot)}、Wilson 下限 {_wilson_low(ok, len(tot)):.2f} (線 0.80)")


def _write_recent(path: Path, recent: list[dict[str, Any]], lab: dict[str, str]) -> None:
    if not recent:
        return
    out = path.parent / "labels" / path.name
    out.parent.mkdir(exist_ok=True)
    rows = [{"decision_id": r.get("decision_id"), "a": r["a"], "b": r["b"], "label": lab.get(f"{r['a']}|{r['b']}", "unclear")} for r in recent]
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    decided = [r for r in rows if r["label"] not in ("unclear", "boundary")]
    same = sum(r["label"] == "same" for r in decided)
    print(f"近さの統合 (今週): same {same}/{len(decided)} (unclear・境界 {len(rows) - len(decided)})")
    tot = [r for r in _all_labels(out.parent) if r.get("label") not in (None, "unclear", "boundary")]
    ok = sum(r["label"] == "same" for r in tot)
    print(f"近さの統合 (累積 {len(tot)} 組): 適合 {ok / max(1, len(tot)):.3f} (線 0.90)、Wilson 下限 {_wilson_low(ok, len(tot)):.2f}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--week", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    run(a.week, a.dry_run)


if __name__ == "__main__":
    main()
