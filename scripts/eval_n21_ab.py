"""n21 vs n20rd ローカル A/B 評価スクリプト (docs/design/n21_quality_targets_1220.md §3)。

本番未学習期間 (例: data/eval/n21_eval_1224/) のプロンプト・記事に対し、
2 モデルを同一条件で Ollama 実行し、以下の品質・効率指標を定量比較する:
  - eventnews: verbatim 候補率 / hard anchor 違反率 / hit_token_cap / 反復切断文字数 / JSON 妥当率
  - synthesis_overall_assessment: JSON 妥当率 / gate_overall 差し替え率 / hit_token_cap
  - synthesis_pattern_render: JSON 妥当率 / hit_token_cap / 反復切断文字数
  - pir_spotlight / digest_deep_dive: hit_token_cap / 反復切断文字数
  - article_translate: hit_token_cap / 反復切断文字数 / broken_translation_reason / 出力長比 > 2.5

使い方:
    uv run python scripts/eval_n21_ab.py --dry-run
    uv run python scripts/eval_n21_ab.py --models kuebiko-sft:n20rd kuebiko-sft:n21a11
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.cti.body_translator import (  # noqa: E402
    BODY_TRANSLATE_SYSTEM_PROMPT,
    broken_translation_reason,
)
from src.eventnews.fact_anchor import (  # noqa: E402
    AnchoredEventNewsDraft,
    apply_anchor_gate,
    to_plain_draft,
)
from src.eventnews.v8_gate import is_hard, prompt_members, v8_issues  # noqa: E402
from src.eventnews.v8_rows import (  # noqa: E402
    V8_PROMPT_MARKER,
    EventNewsDraftV8,
)
from src.eventnews.v8_rows import (  # noqa: E402
    to_plain_draft as v8_to_plain_draft,
)
from src.eventnews.verbatim import needs_rewrite, transcribed_lines  # noqa: E402
from src.synthesis.grounded.overall_gates import gate_overall  # noqa: E402
from src.synthesis.grounded.overall_inputs import (  # noqa: E402
    EntityChange,
    OverallInputs,
    PatternLine,
    StandingMove,
    classify,
)
from src.tools.text_sanitizer import cut_repetition_tail  # noqa: E402

MAX_TOKENS_BY_TASK: dict[str, int] = {
    "eventnews": 4096,
    "synthesis_overall_assessment": 2048,
    "synthesis_pattern_render": 4096,
    "pir_spotlight": 4096,
    "digest_deep_dive": 6144,
    "article_translate": 6144,
}


def _strip_fence(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        lines = t.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return t


def _ollama_generate(
    base_url: str,
    model: str,
    prompt: str,
    *,
    system: str = "",
    num_predict: int = 4096,
    timeout: int = 240,
) -> tuple[str, bool, float]:
    """Ollama /api/generate を同期呼出しし (text, hit_token_cap, elapsed_s) を返す。"""
    payload: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "think": False,
        "options": {"num_predict": num_predict, "temperature": 0.2, "top_p": 0.95},
    }
    if system:
        payload["system"] = system
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/generate",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        body = json.loads(resp.read().decode("utf-8"))
    elapsed = time.monotonic() - t0
    done_reason = str(body.get("done_reason") or "")
    eval_count = int(body.get("eval_count") or 0)
    hit_cap = done_reason == "length" or eval_count >= num_predict
    return str(body.get("response") or ""), hit_cap, elapsed


def _parse_overall_inputs(raw_json: str | None) -> OverallInputs | None:
    if not raw_json:
        return None
    try:
        ij = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
        ds = [classify(d["label"], d["current"], d["previous"]) for d in ij["deltas"]]
        total_d = next(d for d in ds if d.label == "動いた事案の総数")
        s3_d = next(d for d in ds if "S3" in d.label)
        jp_d = next(d for d in ds if d.label == "日本の事案")
        keys_d = tuple(d for d in ds if d not in (total_d, s3_d, jp_d))
        return OverallInputs(
            period_type=str(ij.get("period_type", "daily")),
            period_label=str(ij.get("period_label", "")),
            comparable=bool(ij["comparable"]),
            previous_note=str(ij["previous_note"]),
            history_windows=int(ij.get("history_windows", 7)),
            total=total_d,
            keys=keys_d,
            s3=s3_d,
            japan=jp_d,
            patterns=tuple(PatternLine(**p) for p in ij["patterns"]),
            s3_cases=tuple(ij["s3_cases"]),
            japan_cases=tuple(ij["japan_cases"]),
            japan_s3=int(ij["japan_s3"]),
            entities=tuple(EntityChange(**e) for e in ij["entities"]),
            standing=tuple(StandingMove(**s) for s in ij["standing"]),
            standing_total=int(ij["standing_total"]),
            confidence=str(ij["confidence"]),
            small_sample=bool(ij["small_sample"]),
        )
    except Exception:  # noqa: BLE001
        return None


def _score_row(
    task: str,
    row: dict[str, Any],
    text: str,
    hit_cap: bool,
    elapsed: float,
) -> dict[str, Any]:
    cut = cut_repetition_tail(text)
    rep_cut = max(0, len(text) - len(cut))
    rec: dict[str, Any] = {
        "task": task,
        "hit_cap": hit_cap,
        "rep_cut_chars": rep_cut,
        "elapsed_s": round(elapsed, 2),
        "out_chars": len(text),
    }
    if task == "article_translate":
        src = str(row.get("body") or "")
        br = broken_translation_reason(src, text)
        rec["broken"] = bool(br)
        rec["broken_reason"] = br or ""
        rec["ratio"] = round(len(text) / max(len(src), 1), 3)
        rec["ratio_over_2_5"] = rec["ratio"] > 2.5
        return rec

    cleaned = _strip_fence(text)
    try:
        parsed = json.loads(cleaned)
        rec["json_ok"] = isinstance(parsed, dict)
    except ValueError:
        parsed = None
        rec["json_ok"] = False

    if task == "eventnews" and isinstance(parsed, dict):
        prompt = str(row.get("prompt") or "")
        members = prompt_members(prompt)
        is_v8 = V8_PROMPT_MARKER in prompt
        rec["eventnews_schema"] = "v8" if is_v8 else "v7"
        try:
            if is_v8:
                draft_v8 = EventNewsDraftV8.model_validate(parsed)
                issues = v8_issues(draft_v8, members, None)
                plain = v8_to_plain_draft(draft_v8)
            else:
                draft_v7 = AnchoredEventNewsDraft.model_validate(parsed)
                gate_res = apply_anchor_gate(draft_v7, members.texts, drop=False)
                issues = gate_res.issues
                plain = to_plain_draft(draft_v7)
            rec["schema_ok"] = True
            rec["hard_issues"] = sum(1 for iss in issues if is_hard(iss))
            rec["soft_issues"] = sum(1 for iss in issues if not is_hard(iss))
            rec["needs_verbatim_rewrite"] = needs_rewrite(plain.facts, members.texts)
            rec["transcribed_lines"] = len(transcribed_lines(plain.facts, members.texts))
        except Exception as exc:  # noqa: BLE001
            rec["schema_ok"] = False
            rec["schema_error"] = type(exc).__name__
    elif task == "synthesis_overall_assessment" and isinstance(parsed, dict):
        inp = _parse_overall_inputs(row.get("input_json"))
        if inp is not None:
            res = gate_overall(
                str(parsed.get("overall") or ""),
                str(parsed.get("change") or ""),
                str(parsed.get("japan") or ""),
                inp,
            )
            rec["gate_checked"] = True
            rec["replaced_count"] = len(res.replaced)
            rec["replaced_fields"] = list(res.replaced.keys())
        else:
            rec["gate_checked"] = False
    return rec


def _summarize(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_t: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        by_t[str(r["task"])].append(r)
    out: dict[str, dict[str, Any]] = {}
    for t, rs in sorted(by_t.items()):
        n = len(rs)
        s: dict[str, Any] = {
            "n": n,
            "hit_cap": sum(1 for r in rs if r["hit_cap"]),
            "rep_cut_rows": sum(1 for r in rs if r["rep_cut_chars"] > 0),
            "avg_elapsed_s": round(sum(r["elapsed_s"] for r in rs) / max(n, 1), 2),
        }
        if t == "article_translate":
            s["broken"] = sum(1 for r in rs if r.get("broken"))
            s["ratio_over_2_5"] = sum(1 for r in rs if r.get("ratio_over_2_5"))
        else:
            s["json_ok"] = sum(1 for r in rs if r.get("json_ok"))
        if t == "eventnews":
            s["schema_ok"] = sum(1 for r in rs if r.get("schema_ok"))
            s["hard_issue_rows"] = sum(1 for r in rs if r.get("hard_issues", 0) > 0)
            s["soft_issue_rows"] = sum(1 for r in rs if r.get("soft_issues", 0) > 0)
            s["verbatim_rewrite_rows"] = sum(1 for r in rs if r.get("needs_verbatim_rewrite"))
            s["transcribed_line_rows"] = sum(1 for r in rs if r.get("transcribed_lines", 0) > 0)
        if t == "synthesis_overall_assessment":
            chk = [r for r in rs if r.get("gate_checked")]
            s["gate_checked"] = len(chk)
            s["replaced_rows"] = sum(1 for r in chk if r.get("replaced_count", 0) > 0)
        out[t] = s
    return out


def _load_dataset(eval_dir: Path) -> list[tuple[str, dict[str, Any], str, str]]:
    items: list[tuple[str, dict[str, Any], str, str]] = []
    prompts_p = eval_dir / "prompts.jsonl"
    if prompts_p.exists():
        for line in prompts_p.read_text("utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            items.append((str(r["task"]), r, str(r["prompt"]), ""))
    trans_p = eval_dir / "translate.jsonl"
    if trans_p.exists():
        for line in trans_p.read_text("utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            items.append(("article_translate", r, str(r["body"]), BODY_TRANSLATE_SYSTEM_PROMPT))
    return items


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--eval-dir", type=Path, default=ROOT / "data/eval/n21_eval_1224")
    ap.add_argument("--models", nargs="+", default=["kuebiko-sft:n20rd", "kuebiko-sft:n21a11"])
    ap.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    ap.add_argument("--out", type=Path, default=ROOT / "data/eval/n21_eval_1224/ab_report.json")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    items = _load_dataset(args.eval_dir)
    cnt = Counter(t for t, _, _, _ in items)
    print(f"loaded {len(items)} items from {args.eval_dir}: {dict(sorted(cnt.items()))}")
    if args.dry_run:
        oa_ok = sum(
            1
            for t, r, _, _ in items
            if t == "synthesis_overall_assessment"
            and _parse_overall_inputs(r.get("input_json")) is not None
        )
        ev_v8 = sum(1 for t, _, pr, _ in items if t == "eventnews" and V8_PROMPT_MARKER in pr)
        ev_n = cnt.get("eventnews", 0)
        print(
            f"dry-run: overall_inputs_valid={oa_ok}/{cnt.get('synthesis_overall_assessment', 0)}, "
            f"eventnews_v8={ev_v8}/{ev_n} (v7={ev_n - ev_v8})"
        )
        return 0

    report: dict[str, Any] = {"eval_dir": str(args.eval_dir), "models": {}}
    for model in args.models:
        print(f"\n=== evaluating {model} ({len(items)} items) ===", flush=True)
        recs: list[dict[str, Any]] = []
        for idx, (task, row, prompt, system) in enumerate(items, 1):
            text, hit_cap, elapsed = _ollama_generate(
                args.ollama_url,
                model,
                prompt,
                system=system,
                num_predict=MAX_TOKENS_BY_TASK.get(task, 4096),
            )
            recs.append(_score_row(task, row, text, hit_cap, elapsed))
            if idx % 10 == 0 or idx == len(items):
                print(f"  [{model}] {idx}/{len(items)}", flush=True)
        summary = _summarize(recs)
        report["models"][model] = {"summary": summary, "records": recs}
        print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(f"\nwrote report -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
