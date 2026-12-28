"""s27 vs s26r 本番忠実 A/B 評価スクリプト (OllamaClient + TaskPrefixClient + JSON schema)。

data/eval/s27_eval_1224/ を使い、本番と同じ /api/chat + format=<schema> + think=False +
[task: ...] 接頭辞で比較する:
  - article_summary (fresh Dec 20-24, 中国語記事含む): s26r=v8r4, s27=v8r8 rev3。
    中国語 title_ja のかな出現率・hit_cap・rep_cut・elapsed_s >= 40s を計測。
  - pir_daily_focus (fresh Dec 20-23): s26r=v6.2, s27=v6.3。hit_cap・rep_cut・出力長。
  - triage (fresh Dec 20-24): flat triage schema_ok・elapsed_s。
  - heldout_tasks (valid_heldout として別集計): ach / ach_aux / judgment / axes /
    victim_record / ioc_verify / org_identity / article_scope / claim_support。
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.pipeline.summary import summary_schema_for  # noqa: E402
from src.pipeline.title_translation import ensure_japanese_title  # noqa: E402
from src.tools.article_triage import TriageDecision  # noqa: E402
from src.tools.chinese_text import _KANA_RE, looks_chinese  # noqa: E402
from src.tools.llm_client import DEFAULT_MAX_TOKENS, OllamaClient  # noqa: E402
from src.tools.model_tiers import Step  # noqa: E402
from src.tools.task_prefix import TaskPrefixClient, prefix_for  # noqa: E402
from src.tools.text_sanitizer import cut_repetition_tail  # noqa: E402

_HELDOUT_STEP: dict[str, Step] = {
    "ach": Step.SYNTHESIS_ANALYSIS,
    "ach_aux": Step.LEDGER_ACH_AUX,
    "judgment": Step.JUDGMENT_CLASSIFY,
    "axes": Step.SEVERITY_AXES,
    "victim_record": Step.VICTIM_RECORD,
    "ioc_verify": Step.IOC_LLM_VERIFY,
    "org_identity": Step.ORG_IDENTITY_JUDGE,
    "article_scope": Step.ARTICLE_SCOPE_JUDGE,
    "claim_support": Step.PIR_FOCUS_CLAIM_JUDGE,
    "pir": Step.PIR_LLM_JUDGE,
    "detect_claim": Step.DETECT_CLAIM_WRITE,
    "kind": Step.EVENT_KIND,
    "pair": Step.PAIR_JUDGE,
    "dedup_judge": Step.DEDUP_CLUSTER_JUDGE,
}


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(ln) for ln in path.read_text("utf-8").splitlines() if ln.strip()]


def _client_for(base_url: str, model: str, step: Step, timeout: float = 180.0) -> TaskPrefixClient:
    return TaskPrefixClient(
        OllamaClient(model=model, base_url=base_url, timeout_seconds=timeout), step
    )


async def _wait_quiet_window(enabled: bool) -> None:
    """毎時 :00-:19 と朝夕ブリーフ帯 (06:25-06:45 / 19:25-19:45 JST) は GPU を避ける。"""
    if not enabled:
        return
    while True:
        now = datetime.now()
        hm = now.hour * 60 + now.minute
        in_hourly = now.minute < 20
        in_brief = (6 * 60 + 25 <= hm < 6 * 60 + 45) or (19 * 60 + 25 <= hm < 19 * 60 + 45)
        if not in_hourly and not in_brief:
            return
        await asyncio.sleep(30)


async def _eval_summary(
    base_url: str,
    model: str,
    rows: list[dict[str, Any]],
    outputs: list[dict[str, Any]],
    *,
    respect_quiet: bool = True,
    check_zh_retry: bool = False,
) -> list[dict[str, Any]]:
    import os

    use_v8r8 = model.startswith("kuebiko-sft:s27")
    schema = summary_schema_for(model)
    client = _client_for(base_url, model, Step.ARTICLE_SUMMARY)
    out: list[dict[str, Any]] = []
    for idx, r in enumerate(rows):
        await _wait_quiet_window(respect_quiet)
        prompt = str(r["prompt_v8r8"] if use_v8r8 else r["prompt_v8r4"])
        t0 = time.monotonic()
        try:
            obj = await client.generate_structured(
                prompt=prompt,
                schema=schema,
                temperature=0.2,
                max_tokens=DEFAULT_MAX_TOKENS,
                think=False,
                max_attempts=1,
            )
            elapsed = time.monotonic() - t0
            title_ja = str(getattr(obj, "title_ja", "") or "")
            raw_zh_tr = bool(r.get("is_zh")) and bool(_KANA_RE.search(title_ja))
            zh_retry_applied = False
            zh_retry_title = ""
            if check_zh_retry and looks_chinese(title_ja):
                prev = os.environ.get("TITLE_ZH_RETRY")
                os.environ["TITLE_ZH_RETRY"] = "1"
                try:
                    fixed = await ensure_japanese_title(
                        obj,  # type: ignore[arg-type]
                        client,
                        article_id=str(r.get("article_id", idx)),
                    )
                    zh_retry_title = str(getattr(fixed, "title_ja", "") or "")
                    zh_retry_applied = zh_retry_title != title_ja
                finally:
                    if prev is None:
                        os.environ.pop("TITLE_ZH_RETRY", None)
                    else:
                        os.environ["TITLE_ZH_RETRY"] = prev
            txt = obj.model_dump_json()
            outputs.append(
                {
                    "model": model,
                    "split": r["split"],
                    "task": "article_summary",
                    "item_key": f"summary:{r.get('article_id', idx)}",
                    "prompt": prompt,
                    "output_text": txt,
                    "error": "",
                }
            )
            out.append(
                {
                    "split": r["split"],
                    "task": "article_summary",
                    "schema_ok": True,
                    "hit_cap": False,
                    "rep_cut_chars": max(0, len(txt) - len(cut_repetition_tail(txt))),
                    "elapsed_s": round(elapsed, 2),
                    "over_40s": elapsed >= 40.0,
                    "is_zh": bool(r.get("is_zh")),
                    "zh_translated": raw_zh_tr,
                    "zh_retry_applied": zh_retry_applied,
                    "zh_retry_title": zh_retry_title,
                    "error": "",
                }
            )
        except Exception as exc:  # noqa: BLE001
            elapsed = time.monotonic() - t0
            msg = str(exc)
            outputs.append(
                {
                    "model": model,
                    "split": r["split"],
                    "task": "article_summary",
                    "item_key": f"summary:{r.get('article_id', idx)}",
                    "prompt": prompt,
                    "output_text": "",
                    "error": type(exc).__name__,
                }
            )
            out.append(
                {
                    "split": r["split"],
                    "task": "article_summary",
                    "schema_ok": False,
                    "hit_cap": "length" in msg or "truncat" in msg.lower(),
                    "rep_cut_chars": 0,
                    "elapsed_s": round(elapsed, 2),
                    "over_40s": elapsed >= 40.0,
                    "is_zh": bool(r.get("is_zh")),
                    "zh_translated": False,
                    "error": type(exc).__name__,
                }
            )
    return out


async def _eval_pir_focus(
    base_url: str, model: str, rows: list[dict[str, Any]], outputs: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    use_v63 = model.startswith("kuebiko-sft:s27")
    client = _client_for(base_url, model, Step.PIR_DAILY_FOCUS, timeout=120.0)
    out: list[dict[str, Any]] = []
    for idx, r in enumerate(rows):
        prompt = str(r["prompt_v63"] if use_v63 else r["prompt_v62"])
        t0 = time.monotonic()
        try:
            resp = await client.generate(
                prompt=prompt, temperature=0.2, max_tokens=1024, think=False
            )
            elapsed = time.monotonic() - t0
            txt = resp.text
            outputs.append(
                {
                    "model": model,
                    "split": r["split"],
                    "task": "pir_daily_focus",
                    "item_key": f"pir_focus:{r.get('id', idx)}",
                    "prompt": prompt,
                    "output_text": txt,
                    "error": "",
                }
            )
            out.append(
                {
                    "split": r["split"],
                    "task": "pir_daily_focus",
                    "hit_cap": resp.output_tokens >= 1024,
                    "rep_cut_chars": max(0, len(txt) - len(cut_repetition_tail(txt))),
                    "out_chars": len(txt),
                    "elapsed_s": round(elapsed, 2),
                    "error": "",
                }
            )
        except Exception as exc:  # noqa: BLE001
            outputs.append(
                {
                    "model": model,
                    "split": r["split"],
                    "task": "pir_daily_focus",
                    "item_key": f"pir_focus:{r.get('id', idx)}",
                    "prompt": prompt,
                    "output_text": "",
                    "error": type(exc).__name__,
                }
            )
            out.append(
                {
                    "split": r["split"],
                    "task": "pir_daily_focus",
                    "hit_cap": False,
                    "rep_cut_chars": 0,
                    "out_chars": 0,
                    "elapsed_s": round(time.monotonic() - t0, 2),
                    "error": type(exc).__name__,
                }
            )
    return out


async def _eval_triage(
    base_url: str, model: str, rows: list[dict[str, Any]], outputs: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    client = _client_for(base_url, model, Step.TRIAGE, timeout=60.0)
    out: list[dict[str, Any]] = []
    for idx, r in enumerate(rows):
        t0 = time.monotonic()
        try:
            obj = await client.generate_structured(
                prompt=str(r["prompt"]),
                schema=TriageDecision,
                temperature=0.0,
                max_tokens=256,
                think=False,
                max_attempts=1,
            )
            outputs.append(
                {
                    "model": model,
                    "split": r["split"],
                    "task": "triage",
                    "item_key": f"triage:{r.get('article_id', idx)}",
                    "prompt": str(r["prompt"]),
                    "output_text": obj.model_dump_json(),
                    "error": "",
                }
            )
            out.append(
                {
                    "split": r["split"],
                    "task": "triage",
                    "schema_ok": True,
                    "hit_cap": False,
                    "rep_cut_chars": 0,
                    "elapsed_s": round(time.monotonic() - t0, 2),
                    "error": "",
                }
            )
        except Exception as exc:  # noqa: BLE001
            outputs.append(
                {
                    "model": model,
                    "split": r["split"],
                    "task": "triage",
                    "item_key": f"triage:{r.get('article_id', idx)}",
                    "prompt": str(r["prompt"]),
                    "output_text": "",
                    "error": type(exc).__name__,
                }
            )
            out.append(
                {
                    "split": r["split"],
                    "task": "triage",
                    "schema_ok": False,
                    "hit_cap": False,
                    "rep_cut_chars": 0,
                    "elapsed_s": round(time.monotonic() - t0, 2),
                    "error": type(exc).__name__,
                }
            )
    return out


async def _eval_heldout(
    base_url: str, model: str, rows: list[dict[str, Any]], outputs: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for idx, r in enumerate(rows):
        task = str(r["task"])
        step = _HELDOUT_STEP.get(task)
        if step is None:
            continue
        sys_p = str(r.get("system") or "")
        client = _client_for(base_url, model, step, timeout=180.0)
        t0 = time.monotonic()
        try:
            resp = await client.generate(
                prompt=str(r["prompt"]),
                system=sys_p or None,
                temperature=0.1,
                max_tokens=DEFAULT_MAX_TOKENS,
                think=False,
            )
            txt = resp.text
            json_ok = False
            with contextlib.suppress(ValueError):
                json_ok = isinstance(json.loads(txt), dict)
            outputs.append(
                {
                    "model": model,
                    "split": r["split"],
                    "task": task,
                    "item_key": f"{task}:{idx}",
                    "system": sys_p,
                    "prompt": str(r["prompt"]),
                    "output_text": txt,
                    "error": "",
                }
            )
            out.append(
                {
                    "split": r["split"],
                    "task": task,
                    "json_ok": json_ok,
                    "hit_cap": resp.output_tokens >= 2048,
                    "rep_cut_chars": max(0, len(txt) - len(cut_repetition_tail(txt))),
                    "elapsed_s": round(time.monotonic() - t0, 2),
                    "error": "",
                }
            )
        except Exception as exc:  # noqa: BLE001
            outputs.append(
                {
                    "model": model,
                    "split": r["split"],
                    "task": task,
                    "item_key": f"{task}:{idx}",
                    "prompt": str(r["prompt"]),
                    "output_text": "",
                    "error": type(exc).__name__,
                }
            )
            out.append(
                {
                    "split": r["split"],
                    "task": task,
                    "json_ok": False,
                    "hit_cap": False,
                    "rep_cut_chars": 0,
                    "elapsed_s": round(time.monotonic() - t0, 2),
                    "error": type(exc).__name__,
                }
            )
    return out


def _summarize(recs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_k: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in recs:
        by_k[(str(r["split"]), str(r["task"]))].append(r)
    out: dict[str, dict[str, Any]] = {}
    for (sp, t), rs in sorted(by_k.items()):
        n = len(rs)
        s: dict[str, Any] = {
            "n": n,
            "hit_cap": sum(1 for r in rs if r.get("hit_cap")),
            "rep_cut_rows": sum(1 for r in rs if r.get("rep_cut_chars", 0) > 0),
            "avg_elapsed_s": round(sum(r["elapsed_s"] for r in rs) / max(n, 1), 2),
            "errors": sum(1 for r in rs if r.get("error")),
        }
        if "schema_ok" in rs[0]:
            s["schema_ok"] = sum(1 for r in rs if r.get("schema_ok"))
        if "json_ok" in rs[0]:
            s["json_ok"] = sum(1 for r in rs if r.get("json_ok"))
        if t == "article_summary":
            zh = [r for r in rs if r.get("is_zh")]
            s["zh_n"] = len(zh)
            s["zh_translated"] = sum(1 for r in zh if r.get("zh_translated"))
            s["zh_retry_applied"] = sum(1 for r in zh if r.get("zh_retry_applied"))
            s["over_40s"] = sum(1 for r in rs if r.get("over_40s"))
        if t == "pir_daily_focus":
            s["avg_chars"] = round(sum(r.get("out_chars", 0) for r in rs) / max(n, 1), 1)
        out[f"{sp}:{t}"] = s
    return out


async def _run_model(
    base_url: str,
    eval_dir: Path,
    model: str,
    *,
    include_heldout: bool,
    outputs: list[dict[str, Any]],
    only_tasks: set[str] | None = None,
    respect_quiet: bool = True,
    check_zh_retry: bool = False,
) -> dict[str, Any]:
    def _want(name: str) -> bool:
        return only_tasks is None or name in only_tasks

    s_sum = _read_jsonl(eval_dir / "summary.jsonl")
    s_pf = _read_jsonl(eval_dir / "pir_focus.jsonl")
    s_tri = _read_jsonl(eval_dir / "triage.jsonl")
    s_ho = _read_jsonl(eval_dir / "heldout_tasks.jsonl") if include_heldout else []
    print(f"\n=== evaluating {model} ===", flush=True)
    recs: list[dict[str, Any]] = []
    if _want("summary"):
        recs += await _eval_summary(
            base_url,
            model,
            s_sum,
            outputs,
            respect_quiet=respect_quiet,
            check_zh_retry=check_zh_retry,
        )
        print(f"  [{model}] summary done ({len(s_sum)})", flush=True)
    if _want("pir_focus"):
        await _wait_quiet_window(respect_quiet)
        recs += await _eval_pir_focus(base_url, model, s_pf, outputs)
    if _want("triage"):
        await _wait_quiet_window(respect_quiet)
        recs += await _eval_triage(base_url, model, s_tri, outputs)
    if s_ho and _want("heldout"):
        await _wait_quiet_window(respect_quiet)
        recs += await _eval_heldout(base_url, model, s_ho, outputs)
    summary = _summarize(recs)
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    return {"summary": summary, "records": recs}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--eval-dir", type=Path, default=ROOT / "data/eval/s27_eval_1224")
    ap.add_argument("--models", nargs="+", default=["kuebiko-sft:s26r", "kuebiko-sft:s27det28c"])
    ap.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    ap.add_argument("--out", type=Path, default=ROOT / "data/eval/s27_eval_1224/ab_report.json")
    ap.add_argument(
        "--out-outputs", type=Path, default=ROOT / "data/eval/s27_eval_1224/ab_outputs.jsonl"
    )
    ap.add_argument("--skip-heldout", action="store_true")
    ap.add_argument(
        "--only-tasks", default="", help="カンマ区切り (summary,pir_focus,triage,heldout)"
    )
    ap.add_argument("--check-zh-retry", action="store_true")
    ap.add_argument("--no-quiet-wait", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    only_tasks = {t.strip() for t in args.only_tasks.split(",") if t.strip()} or None

    counts = {
        fn.removesuffix(".jsonl"): len(_read_jsonl(args.eval_dir / fn))
        for fn in ("summary.jsonl", "pir_focus.jsonl", "triage.jsonl", "heldout_tasks.jsonl")
    }
    print(f"loaded {args.eval_dir}: {counts}")
    if args.dry_run:
        for m in args.models:
            print(
                f"  prefixes[{m}]:",
                {k: prefix_for(st, m).strip() for k, st in sorted(_HELDOUT_STEP.items())},
            )
            print(f"  summary_schema[{m}]:", summary_schema_for(m).__name__)
        return 0

    report: dict[str, Any] = {"eval_dir": str(args.eval_dir), "models": {}}
    outputs: list[dict[str, Any]] = []
    for m in args.models:
        report["models"][m] = asyncio.run(
            _run_model(
                args.ollama_url,
                args.eval_dir,
                m,
                include_heldout=not args.skip_heldout,
                outputs=outputs,
                only_tasks=only_tasks,
                respect_quiet=not args.no_quiet_wait,
                check_zh_retry=args.check_zh_retry,
            )
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", "utf-8")
    args.out_outputs.parent.mkdir(parents=True, exist_ok=True)
    with args.out_outputs.open("w", encoding="utf-8") as f:
        for row in outputs:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"wrote report -> {args.out}")
    print(f"wrote outputs -> {args.out_outputs} ({len(outputs)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
