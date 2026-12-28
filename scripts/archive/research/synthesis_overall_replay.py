#!/usr/bin/env python3
"""状況総括の冒頭の総括 (docs/synthesis_overall_assessment.md) を保存済みの窓で描き直す。

本番と同じ部品 (``overall_history.load_history`` / ``load_standing`` / ``compute_inputs`` /
``generate_overall`` / ``apply_to_record``) を、保存済みの estimate (``status_synthesis``) に
当てる。DB は SELECT のみ (``generation_inputs`` / ``llm_usage`` / 影の記録の写しは止める)。
出力はファイルだけ。

使い方 (本番コンテナの中では回さない。使い捨てコンテナで、GPU は scripts/gpu_eval_lock.sh の下で):
    python scripts/synthesis_overall_replay.py --daily 2 --weekly 1 --out-dir /out
    python scripts/synthesis_overall_replay.py --ids 605 601 --out-dir /out --no-llm
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

for _k in ("GENERATION_INPUT_RECORD", "LLM_USAGE_LOCAL", "SHADOW_EVENT_SINK"):
    os.environ[_k] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.storage.records import StatusSynthesisRecord  # noqa: E402
from src.storage.run_history import RunHistoryRepository  # noqa: E402
from src.synthesis.grounded.estimate import Estimate, estimate_from_dict  # noqa: E402
from src.synthesis.grounded.overall_gates import fallback_texts  # noqa: E402
from src.synthesis.grounded.overall_history import load_history, load_standing  # noqa: E402
from src.synthesis.grounded.overall_render import (  # noqa: E402
    OverallResult,
    apply_to_record,
    build_prompt,
    compute_inputs,
    generate_overall,
    inputs_summary,
)
from src.synthesis.grounded.pattern_render import make_plan  # noqa: E402

DEFAULT_MODEL = "kuebiko-sft:n20rd"
JST = ZoneInfo("Asia/Tokyo")


def estimate_of(rec: StatusSynthesisRecord) -> Estimate | None:
    try:
        raw = json.loads(rec.tradecraft or "{}").get("grounded_estimate")
        return estimate_from_dict(raw) if isinstance(raw, dict) else None
    except (KeyError, TypeError, ValueError):
        return None


def period_label(est: Estimate) -> str:
    """本番の ``_resolve_period`` と同じ形の表記 (日次 = 時刻つき、週次 = 日付と (前週))。"""
    s, e = est.period_start.astimezone(JST), est.period_end.astimezone(JST)
    if est.period_type == "weekly":
        return f"{s:%Y-%m-%d} 〜 {e:%Y-%m-%d} JST (前週)"
    return f"{s:%Y-%m-%d %H:%M} 〜 {e:%Y-%m-%d %H:%M} JST"


def select(repo: RunHistoryRepository, args: argparse.Namespace) -> list[StatusSynthesisRecord]:
    daily = repo.list_synthesis(period_type="daily", limit=60)
    weekly = repo.list_synthesis(period_type="weekly", limit=12)
    if args.ids:
        wanted = set(args.ids)
        return [r for r in (*daily, *weekly) if r.id in wanted]
    return [*daily[: args.daily], *weekly[: args.weekly]]


def _build_llm(model: str) -> Any:
    from src.config_loader import load_app_config
    from src.tools.model_tiers import Step, build_llm_for_ref

    return build_llm_for_ref(model, Step.SYNTHESIS_NARRATIVE, load_app_config())


async def render_one(
    repo: RunHistoryRepository, rec: StatusSynthesisRecord, llm: Any
) -> dict[str, Any] | None:
    est = estimate_of(rec)
    if est is None:
        return None
    label = period_label(est)
    attrs = repo.get_judgment_attrs(
        [j.id for j in est.judgments], since=est.period_start, until=est.period_end
    )
    plan = make_plan(est, attrs)
    history = load_history(repo, period_type=est.period_type, before=est.period_start)
    standing, total = load_standing(
        period_start=est.period_start, period_end=est.period_end, period_type=est.period_type
    )
    inp = compute_inputs(
        est=est,
        attrs=attrs,
        plan=plan,
        history=history,
        standing=standing,
        standing_total=total,
        period_label=label,
    )
    if llm is None:
        result = OverallResult(fallback_texts(inp, "no_llm"), llm_called=False)
    else:
        result = await generate_overall(llm=llm, inp=inp, product_id="replay")
    on = apply_to_record(rec, result.texts, plan)
    return {
        "id": rec.id,
        "period_type": est.period_type,
        "period_label": label,
        "model": getattr(llm, "model", "") if llm else "",
        "llm_called": result.llm_called,
        "llm_failed": result.llm_failed,
        "replaced": result.texts.replaced,
        "assessment": {**asdict(result.texts), "text": result.texts.text},
        "deterministic_fallback": asdict(fallback_texts(inp)),
        "inputs": inputs_summary(inp),
        "history_windows": [h.period_start.isoformat() for h in history],
        "prompt": build_prompt(inp),
        "stored": {"headline": rec.headline, "weight_section": rec.weight_section},
        "on": {"headline": on.headline, "weight_section": on.weight_section},
    }


def to_markdown(row: dict[str, Any]) -> str:
    inp = row["inputs"]
    deltas = "\n".join(
        f"- {d['label']}: 今期 {d['current']} / 前期間 {d['previous']} → {d['word']}"
        for d in inp["deltas"]
    )
    ents = "\n".join(f"- [{e['category']}・{e['status']}] {e['label']}" for e in inp["entities"])
    stand = "\n".join(
        f"- {m['question']}: {m['move']} ({m['confidence']}) {m['answer']}" for m in inp["standing"]
    )
    return "\n".join(
        [
            f"# {row['period_type']} {row['period_label']} (id={row['id']})",
            "",
            f"model={row['model']} llm_called={row['llm_called']} llm_failed={row['llm_failed']}"
            f" 置換した欄={row['replaced'] or 'なし'}",
            "",
            "## 総括 (旗 1 の見出し)",
            row["on"]["headline"],
            "",
            "## 旗 1 の比重の節 (先頭)",
            row["on"]["weight_section"][:1500],
            "",
            "## 現行 (保存済み) の見出し",
            row["stored"]["headline"],
            "",
            "## 入力",
            f"比較: {inp['previous_note']} / 全体の確度 {inp['confidence']}"
            f" / 件数が少ない={inp['small_sample']}",
            deltas,
            "",
            "新規・再出現:",
            ents or "- なし",
            "",
            f"常設の問い (動いた {len(inp['standing'])} / {inp['standing_total']} 問):",
            stand or "- なし",
            "",
            "## 決定論の文 (関門で落ちたときの受け皿)",
            "".join(row["deterministic_fallback"][k] for k in ("overall", "change", "japan")),
            "",
        ]
    )


async def run(args: argparse.Namespace) -> int:
    repo = RunHistoryRepository()
    llm = None if args.no_llm else _build_llm(args.model)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for rec in select(repo, args):
        row = await render_one(repo, rec, llm)
        if row is None:
            print(f"skip id={rec.id}: no grounded_estimate", file=sys.stderr)
            continue
        rows.append(row)
        print(json.dumps({"id": row["id"], "replaced": row["replaced"]}, ensure_ascii=False))
    (out / "overall_samples.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    (out / "overall_samples.md").write_text(
        "\n\n---\n\n".join(to_markdown(r) for r in rows), encoding="utf-8"
    )
    return 0 if rows else 1


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--ids", type=int, nargs="*", help="status_synthesis.id")
    ap.add_argument("--daily", type=int, default=2, help="直近の日次 N 本")
    ap.add_argument("--weekly", type=int, default=1, help="直近の週次 N 本")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="narrative の model ref")
    ap.add_argument("--no-llm", action="store_true", help="LLM を呼ばず決定論の文だけ")
    ap.add_argument("--out-dir", required=True)
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    return asyncio.run(run(parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
