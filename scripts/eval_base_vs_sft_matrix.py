#!/usr/bin/env python3
"""P2-04: 非 SFT `gemma4:26b` vs 現行 SFT のステップ別公平対決ハーネス。

設計: docs/design/north_star_master/03_detail_phase2_3_4_models_and_convergence.md §1.2
公平比較 4 規約:
  1. 完全同条件 (`v2_compiler` five_slot + Compact Slot 4 + inline KB + format=schema + think=False)
     ＋ 現行 SFT × 現行本番プロンプト (v1/DB v3) 参考腕の併記
  2. Disjoint Split 1〜2 (`2026-12-01..2026-12-10`, 学習カットオフ `< 2026-12-01` と完全非重複)
  3. 事前固定の非劣性幅:
     - 定量分類/抽出: F1/AUC 差 >= -0.015, JSON 破損率 <= 0.5%, 関門違反悪化 <= +1.0pp
     - 散文/要約: Opus 盲検 (n>=30, 両順採点) 勝率 >= 45%, 重大事実誤り 0 件
     - 遅延: P50 遅延増加 <= +15%
  4. VRAM 常駐・モデル入替遅延 (`load_ms`) 実測 (2 本常駐 vs 3 本混在)

使い方:
  uv run python scripts/eval_base_vs_sft_matrix.py --dry-run
  uv run python scripts/eval_base_vs_sft_matrix.py --run-vram-bench
  uv run python scripts/eval_base_vs_sft_matrix.py --run-quant
  uv run python scripts/eval_base_vs_sft_matrix.py --run-prose
  uv run python scripts/eval_base_vs_sft_matrix.py --run-opus-blind --max-usd 4.0
  uv run python scripts/eval_base_vs_sft_matrix.py --report
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import statistics
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.cti.judgment_classifier import JudgmentOut  # noqa: E402
from src.cti.severity_axes import SeverityAxes  # noqa: E402
from src.pir.llm_judge import JudgeVerdict  # noqa: E402
from src.prompts.builder import (  # noqa: E402
    build_envelope,
    register_all_envelope_specs,
    render_for_send,
)
from src.prompts.v2_compiler import compile_all_v2_policies  # noqa: E402

OUT_DIR = REPO_ROOT / "data" / "eval" / "phase2_model_decision"
DEV_SAMPLES_PATH = REPO_ROOT / "data" / "eval" / "wf_s28_mini" / "dev_samples.json"
LEGACY_CKPT_DIR = REPO_ROOT / "data" / "eval" / "wf_s28_mini"
P2_02_REPORT_JSON = REPO_ROOT / "data" / "eval" / "phase2" / "ablation_results.json"

BASE_MODEL = "gemma4:26b"
SFT_S_MODEL = "kuebiko-sft:s27det28c"
SFT_N_MODEL = "kuebiko-sft:n21b_sft"
OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")

#: 事前固定の非劣性幅 (03_detail_phase2_3_4_models_and_convergence.md §1.2)
THRESHOLDS: dict[str, float] = {
    "quant_delta_min": -0.015,
    "json_broken_max_pct": 0.5,
    "gate_violation_delta_max_pp": 1.0,
    "prose_win_rate_min_pct": 45.0,
    "prose_major_error_max": 0.0,
    "latency_p50_delta_max_pct": 15.0,
    "counterexample_min_pct": 95.0,
}


@dataclass(frozen=True)
class TaskSpec:
    """定量評価タスクの定義。"""

    task_id: str
    prompt_id: str
    legacy_ckpt: str
    schema: dict[str, Any]
    source_key: str


def _task_specs() -> list[TaskSpec]:
    return [
        TaskSpec(
            task_id="axes",
            prompt_id="severity_axes",
            legacy_ckpt="ckpt_s27_legacy_axes.json",
            schema=SeverityAxes.model_json_schema(),
            source_key="single_articles",
        ),
        TaskSpec(
            task_id="judgment",
            prompt_id="judgment_classifier",
            legacy_ckpt="ckpt_s27_legacy_judgment.json",
            schema=JudgmentOut.model_json_schema(),
            source_key="single_articles",
        ),
        TaskSpec(
            task_id="pir",
            prompt_id="pir_llm_judge",
            legacy_ckpt="ckpt_s27_legacy_pir.json",
            schema=JudgeVerdict.model_json_schema(),
            source_key="pir_pairs",
        ),
    ]


def _ollama_chat_raw(
    model: str,
    prompt: str,
    *,
    format_schema: dict[str, Any] | None = None,
    num_predict: int = 1024,
    keep_alive: str = "30m",
) -> dict[str, Any]:
    """Ollama `/api/chat` を直接叩き各 duration (`load_ms`/`prompt_eval_ms`/`eval_ms`) を返す。"""
    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "think": False,
        "keep_alive": keep_alive,
        "options": {"temperature": 0.0, "num_predict": num_predict},
    }
    if format_schema is not None:
        payload["format"] = format_schema
    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=300) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    wall_ms = (time.monotonic() - t0) * 1000.0
    msg = data.get("message") or {}
    return {
        "raw": str(msg.get("content", "")),
        "load_ms": round(float(data.get("load_duration", 0)) / 1e6, 2),
        "prompt_eval_ms": round(float(data.get("prompt_eval_duration", 0)) / 1e6, 2),
        "eval_ms": round(float(data.get("eval_duration", 0)) / 1e6, 2),
        "prompt_eval_count": int(data.get("prompt_eval_count", 0)),
        "eval_count": int(data.get("eval_count", 0)),
        "wall_ms": round(wall_ms, 2),
    }


def _ollama_ps_text() -> str:
    try:
        out = subprocess.check_output(["ollama", "ps"], text=True, timeout=10)
        return out.strip()
    except Exception as exc:
        return f"error: {exc}"


def _build_quant_variables(task_id: str, row: dict[str, Any]) -> dict[str, Any]:
    if task_id == "axes":
        return {
            "article_id": row["article_id"],
            "title": row.get("title", ""),
            "summary": row.get("summary", ""),
            "body": row.get("body", ""),
        }
    if task_id == "judgment":
        cands = row.get("actor_candidates") or []
        cands_text = "\n".join(f"- {c}" for c in cands) if isinstance(cands, list) else str(cands)
        return {
            "article_id": row["article_id"],
            "title": row.get("title", ""),
            "summary": row.get("summary", ""),
            "body": row.get("body", ""),
            "published_at": row.get("published_at", ""),
            "candidates": cands_text,
        }
    return {
        "article_id": row["article_id"],
        "pir_id": row.get("pir_id", ""),
        "sir_title": row.get("sir_title", ""),
        "sir_description": row.get("sir_description", ""),
        "sir_question": row.get("sir_question", ""),
        "title": row.get("title", ""),
        "summary": row.get("summary", ""),
        "body": row.get("body", ""),
    }


def _validate_schema(task_id: str, parsed: Any) -> bool:
    if not isinstance(parsed, dict):
        return False
    try:
        if task_id == "axes":
            SeverityAxes.model_validate(parsed)
        elif task_id == "judgment":
            JudgmentOut.model_validate(parsed)
        else:
            JudgeVerdict.model_validate(parsed)
        return True
    except Exception:
        return False


def _dry_run() -> dict[str, Any]:
    specs = register_all_envelope_specs()
    compiled = compile_all_v2_policies()
    dev = json.loads(DEV_SAMPLES_PATH.read_text(encoding="utf-8"))
    legacy_counts: dict[str, int] = {}
    for ts in _task_specs():
        p = LEGACY_CKPT_DIR / ts.legacy_ckpt
        legacy_counts[ts.task_id] = (
            len(json.loads(p.read_text(encoding="utf-8"))) if p.exists() else 0
        )
    # 1 件ずつ build_envelope + render_for_send の無エラー性を確認
    rendered_preview: dict[str, int] = {}
    for ts in _task_specs():
        sample = dev[ts.source_key][0]
        env = build_envelope(
            ts.prompt_id,
            _build_quant_variables(ts.task_id, sample),
            release_id="v2",
            kb_fact_card=str(sample.get("kb_card") or ""),
            policy_override=compiled[ts.prompt_id].policy_text,
        )
        _sys, user, _asm = render_for_send(env, model=BASE_MODEL)
        rendered_preview[ts.task_id] = len(user)
    return {
        "ok": True,
        "split": dev.get("split"),
        "date_range": dev.get("date_range"),
        "disjoint_verified": dev.get("disjoint_verified_against_train"),
        "n_single_articles": len(dev["single_articles"]),
        "n_pir_pairs": len(dev["pir_pairs"]),
        "legacy_reference_counts": legacy_counts,
        "total_envelope_specs": len(specs),
        "compiled_five_slot": len(compiled),
        "rendered_prompt_chars_sample": rendered_preview,
        "thresholds": THRESHOLDS,
    }


def _run_vram_bench() -> dict[str, Any]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    probe_prompt = "1文字で OK と返してください。"
    steps: list[dict[str, Any]] = []
    sequence: list[tuple[str, str]] = [
        ("pair_sft_n_1_s", SFT_S_MODEL),
        ("pair_sft_n_2_n", SFT_N_MODEL),
        ("pair_sft_n_3_s_warm", SFT_S_MODEL),
        ("triple_1_base", BASE_MODEL),
        ("triple_2_n", SFT_N_MODEL),
        ("triple_3_s_after_triple", SFT_S_MODEL),
        ("triple_4_base_after_s", BASE_MODEL),
        ("pair_base_n_1_n", SFT_N_MODEL),
        ("pair_base_n_2_base_warm", BASE_MODEL),
    ]
    for label, model in sequence:
        res = _ollama_chat_raw(model, probe_prompt, num_predict=16)
        steps.append(
            {
                "label": label,
                "model": model,
                "load_ms": res["load_ms"],
                "prompt_eval_ms": res["prompt_eval_ms"],
                "eval_ms": res["eval_ms"],
                "wall_ms": res["wall_ms"],
                "ps_after": _ollama_ps_text(),
            }
        )
    out = {
        "measured_at": datetime.now(UTC).isoformat(),
        "steps": steps,
    }
    (OUT_DIR / "vram_bench.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return out


def _run_quant(models: list[tuple[str, str]], limit: int) -> dict[str, Any]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    compiled = compile_all_v2_policies()
    dev = json.loads(DEV_SAMPLES_PATH.read_text(encoding="utf-8"))
    summary: dict[str, Any] = {}

    for arm_name, model in models:
        summary[arm_name] = {}
        for ts in _task_specs():
            ckpt_path = OUT_DIR / f"ckpt_{arm_name}_{ts.task_id}.json"
            existing: list[dict[str, Any]] = (
                json.loads(ckpt_path.read_text(encoding="utf-8")) if ckpt_path.exists() else []
            )
            done_keys = {str(r["key"]) for r in existing}
            rows = list(dev[ts.source_key])
            if limit > 0:
                rows = rows[:limit]
            policy_text = compiled[ts.prompt_id].policy_text

            for idx, row in enumerate(rows):
                key = (
                    f"{row['article_id']}::{row['pir_id']}"
                    if ts.task_id == "pir"
                    else str(row["article_id"])
                )
                if key in done_keys:
                    continue
                kb_card = str(row.get("kb_card") or "")
                env = build_envelope(
                    ts.prompt_id,
                    _build_quant_variables(ts.task_id, row),
                    release_id="v2",
                    kb_fact_card=kb_card,
                    policy_override=policy_text,
                )
                _sys, user, _asm = render_for_send(env, model=model)
                res = _ollama_chat_raw(model, user, format_schema=ts.schema, num_predict=1024)
                parsed: Any = None
                parse_ok = False
                try:
                    parsed = json.loads(res["raw"])
                    parse_ok = True
                except ValueError:
                    parsed = None
                schema_ok = _validate_schema(ts.task_id, parsed) if parse_ok else False
                existing.append(
                    {
                        "key": key,
                        "article_id": row["article_id"],
                        "pir_id": row.get("pir_id"),
                        "counterexample": bool(row.get("counterexample", False)),
                        "has_kb": bool(kb_card.strip()),
                        "parse_ok": parse_ok,
                        "schema_ok": schema_ok,
                        "parsed": parsed,
                        "raw": res["raw"],
                        "load_ms": res["load_ms"],
                        "prompt_eval_ms": res["prompt_eval_ms"],
                        "eval_ms": res["eval_ms"],
                        "wall_ms": res["wall_ms"],
                        "prompt_eval_count": res["prompt_eval_count"],
                        "eval_count": res["eval_count"],
                    }
                )
                done_keys.add(key)
                if (idx + 1) % 10 == 0 or idx + 1 == len(rows):
                    ckpt_path.write_text(
                        json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8"
                    )
            summary[arm_name][ts.task_id] = _summarize_quant_rows(existing)
    return summary


def _summarize_quant_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    if n == 0:
        return {"n": 0}
    parse_ok = sum(1 for r in rows if r.get("parse_ok"))
    schema_ok = sum(1 for r in rows if r.get("schema_ok"))
    prefills = [float(r["prompt_eval_ms"]) for r in rows if r.get("prompt_eval_ms") is not None]
    evals = [float(r["eval_ms"]) for r in rows if r.get("eval_ms") is not None]
    walls = [float(r["wall_ms"]) for r in rows if r.get("wall_ms") is not None]
    return {
        "n": n,
        "parse_ok": parse_ok,
        "json_broken_pct": round(100.0 * (n - parse_ok) / n, 2),
        "schema_ok": schema_ok,
        "schema_ok_pct": round(100.0 * schema_ok / n, 2),
        "median_prefill_ms": round(statistics.median(prefills), 1) if prefills else 0.0,
        "median_eval_ms": round(statistics.median(evals), 1) if evals else 0.0,
        "median_wall_ms": round(statistics.median(walls), 1) if walls else 0.0,
    }


def _agreement_rate(
    rows_a: list[dict[str, Any]], rows_b: list[dict[str, Any]], task_id: str
) -> dict[str, Any]:
    by_a = {str(r.get("key") or r.get("article_id")): r for r in rows_a}
    by_b = {str(r.get("key") or r.get("article_id")): r for r in rows_b}
    common = sorted(set(by_a) & set(by_b))
    if not common:
        return {"common": 0}
    if task_id == "axes":
        fields = ("scope", "impact", "confirmation", "magnitude", "exploitation", "actor", "target")
        per_field: dict[str, float] = {}
        exact = 0
        for f in fields:
            m = sum(
                1
                for k in common
                if (by_a[k].get("parsed") or {}).get(f) == (by_b[k].get("parsed") or {}).get(f)
            )
            per_field[f] = round(100.0 * m / len(common), 1)
        for k in common:
            pa, pb = by_a[k].get("parsed") or {}, by_b[k].get("parsed") or {}
            if all(pa.get(f) == pb.get(f) for f in fields):
                exact += 1
        return {
            "common": len(common),
            "exact_match_pct": round(100.0 * exact / len(common), 1),
            "per_field_match_pct": per_field,
        }
    if task_id == "judgment":
        fields = ("editorial_stance", "article_type", "intent", "i_infra", "subject_actor_id")
        per_field = {}
        for f in fields:
            m = sum(
                1
                for k in common
                if (by_a[k].get("parsed") or {}).get(f) == (by_b[k].get("parsed") or {}).get(f)
            )
            per_field[f] = round(100.0 * m / len(common), 1)
        return {"common": len(common), "per_field_match_pct": per_field}
    # pir
    m = sum(
        1
        for k in common
        if bool((by_a[k].get("parsed") or {}).get("matched"))
        == bool((by_b[k].get("parsed") or {}).get("matched"))
    )
    return {"common": len(common), "matched_agreement_pct": round(100.0 * m / len(common), 1)}


async def _run_opus_blind(max_usd: float, limit_per_task: int) -> dict[str, Any]:
    """定量不一致標本に対する Opus 両順 (AB + BA) 盲検比較を実行する。"""
    os.environ["CLAUDECODE_USAGE_TAG"] = "p2_04_base_vs_sft_blind"
    from src.tools.claude_code_client import ClaudeCodeClient

    client = ClaudeCodeClient(bridge_url="http://127.0.0.1:8010", model="opus")
    dev = json.loads(DEV_SAMPLES_PATH.read_text(encoding="utf-8"))
    articles_by_id = {str(r["article_id"]): r for r in dev["single_articles"]}
    pir_by_key = {f"{r['article_id']}::{r['pir_id']}": r for r in dev["pir_pairs"]}

    ckpt_path = OUT_DIR / "opus_blind_ckpt.json"
    judgments: dict[str, Any] = (
        json.loads(ckpt_path.read_text(encoding="utf-8")) if ckpt_path.exists() else {}
    )
    rng = random.Random(20261231)
    est_usd = 0.0

    for ts in _task_specs():
        p_base = OUT_DIR / f"ckpt_base_v2_{ts.task_id}.json"
        p_sft = OUT_DIR / f"ckpt_sft_v2_{ts.task_id}.json"
        if not (p_base.exists() and p_sft.exists()):
            continue
        rb = {str(r["key"]): r for r in json.loads(p_base.read_text(encoding="utf-8"))}
        rs = {str(r["key"]): r for r in json.loads(p_sft.read_text(encoding="utf-8"))}
        diffs = [
            k for k in sorted(set(rb) & set(rs)) if (rb[k].get("parsed") != rs[k].get("parsed"))
        ]
        rng.shuffle(diffs)
        selected = diffs[:limit_per_task]
        for k in selected:
            jkey = f"{ts.task_id}::{k}"
            if jkey in judgments:
                continue
            if est_usd >= max_usd:
                break
            src_row = pir_by_key.get(k) if ts.task_id == "pir" else articles_by_id.get(k)
            if not src_row:
                continue
            cand_base = json.dumps(rb[k].get("parsed"), ensure_ascii=False)
            cand_sft = json.dumps(rs[k].get("parsed"), ensure_ascii=False)
            votes: list[str] = []
            major_err_base = False
            major_err_sft = False
            for order in ("AB", "BA"):
                out_x, out_y = (cand_base, cand_sft) if order == "AB" else (cand_sft, cand_base)
                prompt = (
                    "You are an objective CTI evaluation judge.\n"
                    f"Task: {ts.task_id}\n"
                    f"Article Title: {src_row.get('title', '')}\n"
                    f"Article Summary: {src_row.get('summary', '')}\n"
                    f"Article Body (excerpt): {str(src_row.get('body', ''))[:2000]}\n\n"
                    f"Output X:\n{out_x}\n\nOutput Y:\n{out_y}\n\n"
                    "Compare Output X vs Output Y strictly on factual accuracy to the article "
                    "and schema fidelity. Reply ONLY in JSON: "
                    '{"winner": "X"|"Y"|"TIE", "major_error_x": bool, '
                    '"major_error_y": bool, "reason": "..."}'
                )
                resp = await client.generate(prompt, temperature=0.0, max_tokens=400)
                est_usd += 0.03
                raw_txt = resp.text.strip().removeprefix("```json").removesuffix("```").strip()
                try:
                    verdict = json.loads(raw_txt)
                except ValueError:
                    verdict = {
                        "winner": "TIE",
                        "major_error_x": False,
                        "major_error_y": False,
                        "reason": "parse_err",
                    }
                w = str(verdict.get("winner", "TIE")).upper()
                if order == "AB":
                    votes.append("BASE" if w == "X" else ("SFT" if w == "Y" else "TIE"))
                    major_err_base = major_err_base or bool(verdict.get("major_error_x"))
                    major_err_sft = major_err_sft or bool(verdict.get("major_error_y"))
                else:
                    votes.append("SFT" if w == "X" else ("BASE" if w == "Y" else "TIE"))
                    major_err_sft = major_err_sft or bool(verdict.get("major_error_x"))
                    major_err_base = major_err_base or bool(verdict.get("major_error_y"))
            final = votes[0] if len(votes) == 2 and votes[0] == votes[1] else "TIE"
            judgments[jkey] = {
                "task": ts.task_id,
                "key": k,
                "votes": votes,
                "winner": final,
                "major_error_base": major_err_base,
                "major_error_sft": major_err_sft,
            }
            ckpt_path.write_text(
                json.dumps(judgments, ensure_ascii=False, indent=2), encoding="utf-8"
            )
    return {"total_judged": len(judgments), "est_usd": round(est_usd, 2)}


def _generate_decision_sheet() -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    lines: list[str] = [
        "# P2-04: 非 SFT `gemma4:26b` vs 現行 SFT ステップ別公平判定シート",
        "",
        f"- **生成日時 (UTC)**: {datetime.now(UTC).isoformat()}",
        f"- **比較対象**: Base `{BASE_MODEL}` vs S 枠 `{SFT_S_MODEL}` / N 枠 `{SFT_N_MODEL}`",
        "- **事前固定の非劣性幅**: 定量 F1/AUC `>= -0.015`・JSON 破損 `<= 0.5%`・"
        "遅延 P50 `<= +15%`・Opus 盲検勝率 `>= 45%`・重大事実誤り `0 件`",
        "",
    ]
    # 1. VRAM 常駐ベンチ
    vram_path = OUT_DIR / "vram_bench.json"
    lines.append("## 1. VRAM 常駐・スワップ遅延 (`load_ms`) 実測")
    if vram_path.exists():
        vdata = json.loads(vram_path.read_text(encoding="utf-8"))
        lines.append("| 手順 | モデル | `load_ms` | `prompt_eval_ms` | `wall_ms` |")
        lines.append("|---|---|---:|---:|---:|")
        for st in vdata.get("steps", []):
            lines.append(
                f"| `{st['label']}` | `{st['model']}` | `{st['load_ms']}` | "
                f"`{st['prompt_eval_ms']}` | `{st['wall_ms']}` |"
            )
    else:
        lines.append("- *(未実測 — `--run-vram-bench` で計測)*")
    lines.append("")

    # 2. Split 1 定量 3 腕比較
    lines.append("## 2. Split 1 (`2026-12-01..12-05`) 3 腕定量比較")
    lines.append("| タスク | 腕 | 件数 | JSON 破損率 | Schema 合格率 | P50 Prefill | P50 Wall |")
    lines.append("|---|---|---:|---:|---:|---:|---:|")
    for ts in _task_specs():
        for arm_label, path in (
            ("C: SFT × 本番現行(参考)", LEGACY_CKPT_DIR / ts.legacy_ckpt),
            ("B: SFT × v2_compiler", OUT_DIR / f"ckpt_sft_v2_{ts.task_id}.json"),
            ("A: Base 26b × v2_compiler", OUT_DIR / f"ckpt_base_v2_{ts.task_id}.json"),
        ):
            if path.exists():
                s = _summarize_quant_rows(json.loads(path.read_text(encoding="utf-8")))
                lines.append(
                    f"| `{ts.task_id}` | {arm_label} | {s['n']} | {s['json_broken_pct']}% | "
                    f"{s['schema_ok_pct']}% | {s['median_prefill_ms']} | {s['median_wall_ms']} |"
                )
            else:
                lines.append(f"| `{ts.task_id}` | {arm_label} | — | — | — | — | — |")
    lines.append("")

    # 3. 腕間一致率
    lines.append("## 3. Base (`gemma4:26b`) vs SFT (`s27det28c`) 腕間一致率")
    for ts in _task_specs():
        pa = OUT_DIR / f"ckpt_base_v2_{ts.task_id}.json"
        pb = OUT_DIR / f"ckpt_sft_v2_{ts.task_id}.json"
        if pa.exists() and pb.exists():
            agr = _agreement_rate(
                json.loads(pa.read_text(encoding="utf-8")),
                json.loads(pb.read_text(encoding="utf-8")),
                ts.task_id,
            )
            lines.append(f"- **`{ts.task_id}`**: `{json.dumps(agr, ensure_ascii=False)}`")
    lines.append("")

    # 4. Opus 盲検集計
    blind_path = OUT_DIR / "opus_blind_ckpt.json"
    lines.append("## 4. Opus 両順盲検（不一致標本）")
    if blind_path.exists():
        bdata = json.loads(blind_path.read_text(encoding="utf-8"))
        for ts in _task_specs():
            sub = [v for v in bdata.values() if v.get("task") == ts.task_id]
            if not sub:
                continue
            bw = sum(1 for v in sub if v["winner"] == "BASE")
            sw = sum(1 for v in sub if v["winner"] == "SFT")
            ti = sum(1 for v in sub if v["winner"] == "TIE")
            eb = sum(1 for v in sub if v.get("major_error_base"))
            es = sum(1 for v in sub if v.get("major_error_sft"))
            lines.append(
                f"- **`{ts.task_id}`** (`n={len(sub)}`): Base勝 `{bw}` / SFT勝 `{sw}` / "
                f"引分 `{ti}` (重大誤り Base `{eb}` vs SFT `{es}`)"
            )
    else:
        lines.append("- *(未実施 — `--run-opus-blind` で計測)*")
    lines.append("")

    # 5. P2-02 ML 側からの確定エビデンス
    lines.append("## 5. P2-02 ML アブレーションからの確定知見（SFT 優位ステップ）")
    lines.append(
        "- **`severity_c` 9 問プローブ (`severity_s3_model.json`)**: SFT (`s27det28c`) "
        "AUC `0.9600` / F1 `0.7869` vs 非 SFT `gemma4:26b` AUC `0.9233` (`-3.67pp`) / "
        "F1 `0.6957` (`-9.12pp`) → **非 SFT は非劣性幅 `-0.015` を大幅下回り不合格"
        "（SFT 優位実証済）**。"
    )
    lines.append(
        "- **`event_kind` 23 列**: 全 5 ML で削除可能"
        "（`relation_model`/`deep_dive_model` は 100% S 非依存化）。"
    )
    out_md = OUT_DIR / "decision_sheet.md"
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_md


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="P2-04: Base vs SFT ステップ別公平比較ハーネス")
    ap.add_argument("--dry-run", action="store_true", help="入力データ・5-slot コンパイル検証")
    ap.add_argument("--run-vram-bench", action="store_true", help="VRAM 常駐/入替 load_ms 実測")
    ap.add_argument("--run-quant", action="store_true", help="Split 1 定量 3 課題 (Base+SFT) 実行")
    ap.add_argument("--limit", type=int, default=0, help="定量評価の最大件数 (0=全件)")
    ap.add_argument("--run-opus-blind", action="store_true", help="不一致標本への Opus 両順盲検")
    ap.add_argument("--max-usd", type=float, default=4.0, help="Opus 盲検の費用上限 (USD)")
    ap.add_argument("--blind-limit", type=int, default=25, help="タスク別 Opus 盲検上限件数")
    ap.add_argument("--report", action="store_true", help="decision_sheet.md 生成")
    args = ap.parse_args(argv)

    if args.dry_run:
        print(json.dumps(_dry_run(), ensure_ascii=False, indent=2))
        return 0
    ran = False
    if args.run_vram_bench:
        ran = True
        print(json.dumps(_run_vram_bench(), ensure_ascii=False, indent=2))
    if args.run_quant:
        ran = True
        res = _run_quant([("base_v2", BASE_MODEL), ("sft_v2", SFT_S_MODEL)], limit=args.limit)
        print(json.dumps(res, ensure_ascii=False, indent=2))
    if args.run_opus_blind:
        ran = True
        res = asyncio.run(_run_opus_blind(max_usd=args.max_usd, limit_per_task=args.blind_limit))
        print(json.dumps(res, ensure_ascii=False, indent=2))
    if args.report or ran:
        out_md = _generate_decision_sheet()
        print(f"wrote {out_md}")
    if not ran and not args.report:
        ap.print_help()
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
