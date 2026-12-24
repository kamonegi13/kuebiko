"""n21 vs n20rd 本番忠実 A/B 評価スクリプト (OllamaClient + TaskPrefixClient + JSON schema)。

docs/design/n21_quality_targets_1220.md §3 に沿い、本番と同じ /api/chat + format=<schema> +
think=False + [task: ...] 接頭辞で比較する。
- eventnews: 同一 30 事案で n20rd は v7、n21a11 は v8 を使用 (アップグレード全体の比較)。
  verbatim・dropped_lines・identifier_gate (resolved_ids / substituted_ids / unknown_refs) を計測。
- pir_spotlight: staged 3 段 (events -> notes -> outlook) を通して実行。
- synthesis_overall_assessment: WireOverall + gate_overall。
- synthesis_pattern_render: WirePatterns + pattern_ids 網羅。
- article_translate: 平文 + passthrough (⟦K1⟧ 保持検査)。
- deep_dive / deep_dive_select / actor_sync: valid_heldout として別集計。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.cti.actor_normalizer import load_actor_aliases  # noqa: E402
from src.cti.body_translator import (  # noqa: E402
    BODY_TRANSLATE_SYSTEM_PROMPT,
    broken_translation_reason,
)
from src.cti.mitre_sync import TRANSLATE_SYSTEM_PROMPT as ACTOR_SYNC_SYSTEM_PROMPT  # noqa: E402
from src.cti.translate_passthrough import (  # noqa: E402
    PASSTHROUGH_SYSTEM_SUFFIX,
    count_lost_in_output,
    protect_chunk,
    restore_chunk,
    verify_token_integrity,
)
from src.digest.deep_dive_selector import _WireRubricOutput  # noqa: E402
from src.digest.recap_points import RecapPointsOutput  # noqa: E402
from src.eventnews import fact_anchor, identifier_gate, v8_gate, v8_rows  # noqa: E402
from src.eventnews.entity_grounding import EntityGate  # noqa: E402
from src.eventnews.generator import EVENT_NEWS_MAX_TOKENS  # noqa: E402
from src.eventnews.models import MemberArticle  # noqa: E402
from src.eventnews.verbatim import needs_rewrite, transcribed_lines  # noqa: E402
from src.spotlight.staged import (  # noqa: E402
    _StageEvents,
    _StageNotes,
    _StageOutlook,
    build_stage_prompt,
)
from src.synthesis.grounded.overall_gates import gate_overall  # noqa: E402
from src.synthesis.grounded.overall_inputs import (  # noqa: E402
    EntityChange,
    OverallInputs,
    PatternLine,
    StandingMove,
    classify,
)
from src.synthesis.grounded.overall_render import WireOverall  # noqa: E402
from src.synthesis.grounded.pattern_render import WirePatterns  # noqa: E402
from src.tools.llm_client import OllamaClient  # noqa: E402
from src.tools.model_tiers import Step  # noqa: E402
from src.tools.task_prefix import TaskPrefixClient, prefix_for  # noqa: E402
from src.tools.text_sanitizer import cut_repetition_tail  # noqa: E402


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(ln) for ln in path.read_text("utf-8").splitlines() if ln.strip()]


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


def _rehydrate_members(raw_mems: list[dict[str, Any]]) -> list[MemberArticle]:
    out: list[MemberArticle] = []
    for m in raw_mems:
        out.append(
            MemberArticle(
                article_id=str(m["article_id"]),
                title=str(m["title"]),
                url=str(m["url"]),
                feed_title=str(m["feed_title"]),
                feed_url="",
                host=str(m.get("host") or ""),
                importance=str(m.get("importance") or "medium"),
                category=str(m.get("category") or ""),
                status="posted",
                anchor_ts=datetime.fromisoformat(str(m["anchor_ts"])),
                summary=str(m.get("summary") or ""),
                body=str(m.get("body") or ""),
                entities=frozenset(),
                account_class=str(m.get("account_class") or ""),
                kind=str(m.get("kind") or ""),
            )
        )
    return out


def _client_for(base_url: str, model: str, step: Step) -> TaskPrefixClient:
    raw = OllamaClient(model=model, base_url=base_url, timeout_seconds=300.0)
    return TaskPrefixClient(raw, step)


async def _call_struct(
    client: TaskPrefixClient,
    prompt: str,
    schema: type[BaseModel],
    *,
    max_tokens: int,
    temperature: float = 0.2,
) -> tuple[BaseModel | None, bool, float, str]:
    t0 = time.monotonic()
    try:
        obj = await client.generate_structured(
            prompt=prompt,
            schema=schema,
            temperature=temperature,
            max_tokens=max_tokens,
            think=False,
            max_attempts=1,
        )
        return obj, False, time.monotonic() - t0, ""
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        hit_cap = "length" in msg or "truncat" in msg.lower()
        return None, hit_cap, time.monotonic() - t0, type(exc).__name__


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


async def _eval_eventnews(
    base_url: str,
    model: str,
    rows: list[dict[str, Any]],
    outputs: list[dict[str, Any]],
    *,
    max_tokens: int = EVENT_NEWS_MAX_TOKENS,
    respect_quiet: bool = True,
) -> list[dict[str, Any]]:
    os.environ["EVENTNEWS_VERSION_EXTRACT_V2"] = "1"
    use_v8 = model.startswith("kuebiko-sft:n21")
    client = _client_for(base_url, model, Step.EVENT_NEWS)
    out: list[dict[str, Any]] = []
    for idx, r in enumerate(rows):
        await _wait_quiet_window(respect_quiet)
        prompt = str(r["prompt_v8"] if use_v8 else r["prompt_v7"])
        schema: type[BaseModel] = (
            v8_rows.EventNewsDraftV8 if use_v8 else fact_anchor.AnchoredEventNewsDraft
        )
        obj, hit_cap, elapsed, err = await _call_struct(
            client, prompt, schema, max_tokens=max_tokens
        )
        raw_json = obj.model_dump_json() if obj is not None else ""
        outputs.append(
            {
                "model": model,
                "split": r["split"],
                "task": "eventnews",
                "item_key": f"eventnews:{r.get('item_id', idx)}",
                "prompt": str(r["prompt_v7"]),
                "output_text": raw_json,
                "error": err,
            }
        )
        rec: dict[str, Any] = {
            "split": r["split"],
            "task": "eventnews",
            "schema": "v8" if use_v8 else "v7",
            "schema_ok": obj is not None,
            "hit_cap": hit_cap,
            "elapsed_s": round(elapsed, 2),
            "error": err,
        }
        if obj is not None:
            rec["rep_cut_chars"] = max(0, len(raw_json) - len(cut_repetition_tail(raw_json)))
            members = _rehydrate_members(r["members"])
            pm = v8_gate.prompt_members(prompt)
            if use_v8:
                assert isinstance(obj, v8_rows.EventNewsDraftV8)
                sg = EntityGate(actors=load_actor_aliases(), attribution=pm.attribution)
                gres = v8_gate.apply_v8_gate(obj, pm, sg, drop=True)
                plain = gres.draft
                rec["dropped_lines"] = gres.dropped
                rec["hard_issues"] = sum(1 for i in gres.issues if v8_gate.is_hard(i))
                rec["soft_issues"] = sum(1 for i in gres.issues if not v8_gate.is_hard(i))
            else:
                assert isinstance(obj, fact_anchor.AnchoredEventNewsDraft)
                ares = fact_anchor.apply_anchor_gate(obj, pm.texts, drop=True)
                plain = ares.draft
                rec["dropped_lines"] = ares.dropped
                rec["hard_issues"] = len(ares.issues)
                rec["soft_issues"] = 0
            rec["needs_verbatim_rewrite"] = needs_rewrite(plain.facts, pm.texts)
            rec["transcribed_lines"] = len(transcribed_lines(plain.facts, pm.texts))
            id_res = identifier_gate.verify_draft(plain, members)
            rec["resolved_ids"] = id_res.stats.resolved
            rec["literal_flagged"] = id_res.stats.literal_flagged
            rec["literal_substituted"] = id_res.stats.literal_substituted
            rec["unknown_refs"] = id_res.stats.unknown_refs
            rec["substituted_ids"] = id_res.substituted_ids
        out.append(rec)
    return out


async def _eval_spotlight(
    base_url: str,
    model: str,
    rows: list[dict[str, Any]],
    outputs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    client = _client_for(base_url, model, Step.PIR_SPOTLIGHT)
    out: list[dict[str, Any]] = []
    for idx, r in enumerate(rows):
        ctx = {
            "pir": r["pir"],
            "period_label": r["period_label"],
            "candidate_articles": r["candidate_articles"],
            "ledger_situations": r["ledger_situations"],
            "previous_spotlight": r.get("previous_spotlight"),
            "freshness": r.get("freshness"),
        }
        p_ev = build_stage_prompt("events", **ctx)
        ev, hc1, e1, err1 = await _call_struct(client, p_ev, _StageEvents, max_tokens=2048)
        chosen: list[dict[str, Any]] = []
        if isinstance(ev, _StageEvents):
            cands = r["candidate_articles"]
            for k in ev.key_events:
                if 1 <= k.index <= len(cands):
                    chosen.append(
                        {
                            "index": k.index,
                            "title": cands[k.index - 1].get("title", ""),
                            "rationale": k.rationale,
                        }
                    )
        p_nt = build_stage_prompt("notes", chosen=chosen, **ctx)
        nt, hc2, e2, err2 = await _call_struct(client, p_nt, _StageNotes, max_tokens=2048)
        p_ol = build_stage_prompt("outlook", chosen=chosen, **ctx)
        ol, hc3, e3, err3 = await _call_struct(client, p_ol, _StageOutlook, max_tokens=2048)
        rep = 0
        merged_txt: dict[str, Any] = {}
        for name, obj in (("events", ev), ("notes", nt), ("outlook", ol)):
            if obj is not None:
                txt = obj.model_dump_json()
                rep += max(0, len(txt) - len(cut_repetition_tail(txt)))
                merged_txt[name] = json.loads(txt)
        err_s = ",".join(x for x in (err1, err2, err3) if x)
        outputs.append(
            {
                "model": model,
                "split": r["split"],
                "task": "pir_spotlight_staged",
                "item_key": f"spotlight:{r.get('id', idx)}",
                "prompt": p_ev,
                "output_text": json.dumps(merged_txt, ensure_ascii=False) if merged_txt else "",
                "error": err_s,
            }
        )
        out.append(
            {
                "split": r["split"],
                "task": "pir_spotlight_staged",
                "schema_ok": (ev is not None and nt is not None and ol is not None),
                "stage_ok": f"{int(ev is not None)}{int(nt is not None)}{int(ol is not None)}",
                "hit_cap": hc1 or hc2 or hc3,
                "rep_cut_chars": rep,
                "elapsed_s": round(e1 + e2 + e3, 2),
                "error": err_s,
            }
        )
    return out


async def _eval_simple_struct(
    base_url: str,
    model: str,
    step: Step,
    task: str,
    rows: list[dict[str, Any]],
    schema: type[BaseModel],
    max_tokens: int,
    outputs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    client = _client_for(base_url, model, step)
    out: list[dict[str, Any]] = []
    for idx, r in enumerate(rows):
        obj, hit_cap, elapsed, err = await _call_struct(
            client, str(r["prompt"]), schema, max_tokens=max_tokens
        )
        txt = obj.model_dump_json() if obj is not None else ""
        outputs.append(
            {
                "model": model,
                "split": r["split"],
                "task": task,
                "item_key": f"{task}:{r.get('id', idx)}",
                "prompt": str(r["prompt"]),
                "output_text": txt,
                "error": err,
            }
        )
        rec: dict[str, Any] = {
            "split": r["split"],
            "task": task,
            "schema_ok": obj is not None,
            "hit_cap": hit_cap,
            "elapsed_s": round(elapsed, 2),
            "error": err,
        }
        if obj is not None:
            rec["rep_cut_chars"] = max(0, len(txt) - len(cut_repetition_tail(txt)))
            if task == "synthesis_overall_assessment" and isinstance(obj, WireOverall):
                inp = _parse_overall_inputs(r.get("input_json"))
                if inp is not None:
                    gres = gate_overall(obj.overall, obj.change, obj.japan, inp)
                    rec["gate_checked"] = True
                    rec["replaced_count"] = len(gres.replaced)
            elif task == "synthesis_pattern_render" and isinstance(obj, WirePatterns):
                ij = json.loads(r["input_json"]) if r.get("input_json") else {}
                want = set(ij.get("pattern_ids") or [])
                got = {p.pattern_id for p in obj.patterns if p.text.strip()}
                rec["patterns_covered"] = bool(want) and want.issubset(got)
                rec["nonempty_headline_watch"] = bool(obj.headline.strip() and obj.watch.strip())
        out.append(rec)
    return out


async def _eval_text_task(
    base_url: str,
    model: str,
    step: Step,
    task: str,
    rows: list[dict[str, Any]],
    max_tokens: int,
    outputs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    client = _client_for(base_url, model, step)
    out: list[dict[str, Any]] = []
    for idx, r in enumerate(rows):
        if task == "article_translate":
            add_pt = bool(r.get("passthrough")) and int(r.get("expected_tokens") or 0) > 0
            sys_p = BODY_TRANSLATE_SYSTEM_PROMPT + (
                "\n" + PASSTHROUGH_SYSTEM_SUFFIX if add_pt else ""
            )
            prompt = str(r["body"])
        else:
            sys_p = str(r.get("system") or ACTOR_SYNC_SYSTEM_PROMPT)
            prompt = str(r["prompt"])
        t0 = time.monotonic()
        try:
            resp = await client.generate(
                prompt=prompt,
                system=sys_p,
                temperature=0.2,
                max_tokens=max_tokens,
                think=False,
            )
            text = resp.text
            hit_cap = resp.output_tokens >= max_tokens
            err = ""
        except Exception as exc:  # noqa: BLE001
            text, hit_cap, err = "", False, type(exc).__name__
        elapsed = time.monotonic() - t0
        rep = max(0, len(text) - len(cut_repetition_tail(text)))
        outputs.append(
            {
                "model": model,
                "split": r["split"],
                "task": task,
                "item_key": f"{task}:{r.get('article_id', idx)}",
                "prompt": prompt,
                "output_text": text,
                "error": err,
            }
        )
        rec: dict[str, Any] = {
            "split": r["split"],
            "task": task,
            "hit_cap": hit_cap,
            "rep_cut_chars": rep,
            "elapsed_s": round(elapsed, 2),
            "error": err,
        }
        if task == "article_translate" and text:
            src = str(r["body"])
            br = broken_translation_reason(src, text)
            rec["broken"] = bool(br)
            rec["ratio_over_2_5"] = (len(text) / max(len(src), 1)) > 2.5
            rec["passthrough"] = bool(r.get("passthrough"))
            if r.get("passthrough"):
                pc = protect_chunk(str(r["raw_body"]))
                restored = restore_chunk(pc, text).text
                lost_k, lost_u = count_lost_in_output(pc, restored)
                rec["lost_tokens"] = lost_k + lost_u
                rec["token_integrity_issues"] = list(verify_token_integrity(pc, text))
            else:
                rec["lost_tokens"] = 0
                rec["token_integrity_issues"] = []
        out.append(rec)
    return out


def _summarize(recs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by_key: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in recs:
        by_key[(str(r["split"]), str(r["task"]))].append(r)
    out: dict[str, dict[str, Any]] = {}
    for (sp, t), rs in sorted(by_key.items()):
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
        if t == "eventnews":
            s["verbatim_rewrite_rows"] = sum(1 for r in rs if r.get("needs_verbatim_rewrite"))
            s["transcribed_line_rows"] = sum(1 for r in rs if r.get("transcribed_lines", 0) > 0)
            s["dropped_line_rows"] = sum(1 for r in rs if r.get("dropped_lines", 0) > 0)
            s["total_dropped_lines"] = sum(r.get("dropped_lines", 0) for r in rs)
            s["substituted_id_rows"] = sum(1 for r in rs if r.get("substituted_ids", 0) > 0)
            s["unknown_refs"] = sum(r.get("unknown_refs", 0) for r in rs)
            s["resolved_ids"] = sum(r.get("resolved_ids", 0) for r in rs)
        elif t == "synthesis_overall_assessment":
            chk = [r for r in rs if r.get("gate_checked")]
            s["gate_checked"] = len(chk)
            s["replaced_rows"] = sum(1 for r in chk if r.get("replaced_count", 0) > 0)
        elif t == "synthesis_pattern_render":
            s["patterns_covered"] = sum(1 for r in rs if r.get("patterns_covered"))
            s["nonempty_hw"] = sum(1 for r in rs if r.get("nonempty_headline_watch"))
        elif t == "article_translate":
            s["broken"] = sum(1 for r in rs if r.get("broken"))
            s["ratio_over_2_5"] = sum(1 for r in rs if r.get("ratio_over_2_5"))
            s["lost_token_rows"] = sum(1 for r in rs if r.get("lost_tokens", 0) > 0)
        out[f"{sp}:{t}"] = s
    return out


async def _run_model(
    base_url: str,
    eval_dir: Path,
    model: str,
    outputs: list[dict[str, Any]],
    *,
    max_spotlight: int = 0,
    max_dds: int = 0,
    use_pt_extra: bool = False,
    only_tasks: set[str] | None = None,
    only_event_ids: tuple[str, ...] = (),
    eventnews_max_tokens: int = EVENT_NEWS_MAX_TOKENS,
    respect_quiet: bool = True,
) -> dict[str, Any]:
    def _want(name: str) -> bool:
        return only_tasks is None or name in only_tasks

    ev = _read_jsonl(eval_dir / "eventnews.jsonl")
    if only_event_ids:
        ev = [
            r
            for r in ev
            if any(tok in str(r.get("item_id", "")) for tok in only_event_ids)
        ]
    oa = _read_jsonl(eval_dir / "synthesis_overall.jsonl")
    pt = _read_jsonl(eval_dir / "synthesis_pattern.jsonl")
    sp = _read_jsonl(eval_dir / "spotlight.jsonl")
    if max_spotlight > 0:
        sp = sp[:max_spotlight]
    dd = _read_jsonl(eval_dir / "deep_dive.jsonl")
    dds = _read_jsonl(eval_dir / "deep_dive_select.jsonl")
    if max_dds > 0:
        dds = dds[:max_dds]
    tr = _read_jsonl(eval_dir / "translate.jsonl")
    if use_pt_extra:
        extra_tr = _read_jsonl(eval_dir / "translate_pt_extra.jsonl")
        plain_tr = [r for r in tr if not r.get("passthrough")][:10]
        tr = plain_tr + extra_tr
    ac = _read_jsonl(eval_dir / "actor_sync.jsonl")
    print(f"\n=== evaluating {model} ===", flush=True)
    recs: list[dict[str, Any]] = []
    if _want("eventnews"):
        recs += await _eval_eventnews(
            base_url,
            model,
            ev,
            outputs,
            max_tokens=eventnews_max_tokens,
            respect_quiet=respect_quiet,
        )
        print(f"  [{model}] eventnews done ({len(ev)})", flush=True)
    if _want("synthesis_overall"):
        recs += await _eval_simple_struct(
            base_url,
            model,
            Step.SYNTHESIS_NARRATIVE,
            "synthesis_overall_assessment",
            oa,
            WireOverall,
            1200,
            outputs,
        )
    if _want("synthesis_pattern"):
        recs += await _eval_simple_struct(
            base_url,
            model,
            Step.SYNTHESIS_NARRATIVE,
            "synthesis_pattern_render",
            pt,
            WirePatterns,
            4096,
            outputs,
        )
    if _want("spotlight"):
        recs += await _eval_spotlight(base_url, model, sp, outputs)
        print(f"  [{model}] spotlight done ({len(sp)})", flush=True)
    if _want("deep_dive"):
        recs += await _eval_simple_struct(
            base_url,
            model,
            Step.DIGEST_DEEP_DIVE,
            "digest_deep_dive",
            dd,
            RecapPointsOutput,
            6144,
            outputs,
        )
    if _want("deep_dive_select"):
        recs += await _eval_simple_struct(
            base_url,
            model,
            Step.DIGEST_DEEP_DIVE_SELECT,
            "digest_deep_dive_select",
            dds,
            _WireRubricOutput,
            4096,
            outputs,
        )
    if _want("translate"):
        recs += await _eval_text_task(
            base_url, model, Step.ARTICLE_TRANSLATE, "article_translate", tr, 6144, outputs
        )
    if _want("actor_sync"):
        recs += await _eval_text_task(
            base_url, model, Step.ACTOR_SYNC, "actor_sync", ac, 2048, outputs
        )
    summary = _summarize(recs)
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    return {"summary": summary, "records": recs}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--eval-dir", type=Path, default=ROOT / "data/eval/n21_eval_1224_v2")
    ap.add_argument("--models", nargs="+", default=["kuebiko-sft:n20rd", "kuebiko-sft:n21a11"])
    ap.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    ap.add_argument("--out", type=Path, default=ROOT / "data/eval/n21_eval_1224_v2/ab_report.json")
    ap.add_argument(
        "--out-outputs", type=Path, default=ROOT / "data/eval/n21_eval_1224_v2/ab_outputs.jsonl"
    )
    ap.add_argument("--max-spotlight", type=int, default=0)
    ap.add_argument("--max-dds", type=int, default=0)
    ap.add_argument("--use-pt-extra", action="store_true")
    ap.add_argument("--only-tasks", default="", help="カンマ区切り (例: eventnews,translate)")
    ap.add_argument("--only-event-ids", default="", help="item_id の部分一致カンマ区切り")
    ap.add_argument("--eventnews-max-tokens", type=int, default=EVENT_NEWS_MAX_TOKENS)
    ap.add_argument("--no-quiet-wait", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    only_tasks = {t.strip() for t in args.only_tasks.split(",") if t.strip()} or None
    only_event_ids = tuple(x.strip() for x in args.only_event_ids.split(",") if x.strip())

    files = [
        "eventnews.jsonl",
        "synthesis_overall.jsonl",
        "synthesis_pattern.jsonl",
        "spotlight.jsonl",
        "deep_dive.jsonl",
        "deep_dive_select.jsonl",
        "translate.jsonl",
        "actor_sync.jsonl",
    ]
    counts = {fn.removesuffix(".jsonl"): len(_read_jsonl(args.eval_dir / fn)) for fn in files}
    print(f"loaded {args.eval_dir}: {counts} (EVENT_NEWS_MAX_TOKENS={EVENT_NEWS_MAX_TOKENS})")
    if args.dry_run:
        steps = [
            Step.EVENT_NEWS,
            Step.PIR_SPOTLIGHT,
            Step.SYNTHESIS_NARRATIVE,
            Step.DIGEST_DEEP_DIVE,
            Step.DIGEST_DEEP_DIVE_SELECT,
            Step.ARTICLE_TRANSLATE,
            Step.ACTOR_SYNC,
        ]
        for m in args.models:
            print(f"  prefixes[{m}]:", {s.value: prefix_for(s, m).strip() for s in steps})
        oa = _read_jsonl(args.eval_dir / "synthesis_overall.jsonl")
        oa_ok = sum(1 for r in oa if _parse_overall_inputs(r.get("input_json")) is not None)
        print(f"  overall_inputs_valid={oa_ok}/{len(oa)}")
        return 0

    report: dict[str, Any] = {"eval_dir": str(args.eval_dir), "models": {}}
    outputs: list[dict[str, Any]] = []
    for m in args.models:
        report["models"][m] = asyncio.run(
            _run_model(
                args.ollama_url,
                args.eval_dir,
                m,
                outputs,
                max_spotlight=args.max_spotlight,
                max_dds=args.max_dds,
                use_pt_extra=args.use_pt_extra,
                only_tasks=only_tasks,
                only_event_ids=only_event_ids,
                eventnews_max_tokens=args.eventnews_max_tokens,
                respect_quiet=not args.no_quiet_wait,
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
