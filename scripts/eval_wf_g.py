"""WF-G (G0〜G4) 非 SFT 設計検証ハーネス (WF-G-00)。

- G0 (GPU 0): 決定論的被覆計測（pir_spotlight / event_news / 長文優先段落抽出）
- G1 (gemma4:26b): 5-Slot 配置検証（severity_axes / judgment_classify 旧配置 vs 5-Slot）
- G2 (gemma4:26b): 5-Slot 上の KB 配置 3 腕（none / inline / suffix）＋反例
- G3 (gemma4:26b + Opus 天井): pir_spotlight 4 腕（現行 / 決定論+L1 / gemma 選抜+L1 / Opus 選抜+L1）
- G4 (gemma4:26b): 大型 event_news 安全カバレッジ選抜診断

運用規約 (AGENTS.md §7, §14):
- 本番 DB への書込禁止（事前抽出した JSON サンプルを入力に使用）
- Opus 呼出はホスト bridge (`http://127.0.0.1:8010`) のみ、`CLAUDECODE_USAGE_TAG`・費用上限・
  `--resume` チェックポイント必須
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from src.cti.judgment_classifier import JudgmentOut, build_judgment_prompt
from src.cti.severity_axes import SeverityAxes, build_body_prompt
from src.eventnews.coverage_select import SelectionContext, select_members_coverage
from src.eventnews.generator import select_members
from src.eventnews.models import MemberArticle
from src.pir.evaluator import PirMatch
from src.prompts.envelope import PromptEnvelope, assemble_prompt
from src.spotlight.selection import (
    build_candidates,
    collapse_by_event,
    format_bounded_l1_summaries,
    select_diverse_candidates,
)
from src.tools.citation_contract import DataBlock
from src.tools.llm_client import OllamaClient
from src.tools.text_budget import extract_priority_paragraphs

DEFAULT_MODEL = "gemma4:26b"
DEFAULT_OLLAMA_URL = "http://host.docker.internal:11434"
DEFAULT_BRIDGE_URL = "http://127.0.0.1:8010"
DEFAULT_USAGE_TAG = "wf_g_non_sft_diagnostic"
DEFAULT_OUT_DIR = Path("data/eval/wf_g")

KbMode = Literal["none", "inline", "suffix"]

_SEVERITY_POLICY_5SLOT = (
    "あなたは CTI アナリストです。記事本文から深刻さ 9 軸（impact_type, scope, "
    "victim_sector, victim_country, exploitable, active_exploit, ransomware, "
    "data_extortion, is_recovery_only）を正確に構造化抽出してください。\n"
    "記事本文に明記された事実を最優先とし、背景知識メモと本文が矛盾する場合は"
    "必ず記事本文の記述に従ってください。"
)
_JUDGMENT_POLICY_5SLOT = (
    "あなたは CTI アナリストです。記事本文から editorial_stance, article_type, "
    "confidence, subject_actor_id, named_primary_actor, subject_confidence, "
    "subject_rationale を正確に構造化分類してください。\n"
    "記事本文に明記された事実を最優先とし、背景知識メモと本文が矛盾する場合は"
    "必ず記事本文の記述に従ってください。"
)
_SPOTLIGHT_SELECT_POLICY = (
    "あなたは CTI アナリストです。提示された PIR 候補記事一覧から、今週の Spotlight "
    "で必ず取り上げるべき重要事象を最大 18 件、多様性（公式情報・日本/重要インフラ・"
    "CVE・主要アクター・最新動向）を保って選定し、1-based index の配列で返してください。"
)


class SpotlightSelectOutput(BaseModel):
    selected_indexes: list[int] = Field(default_factory=list, max_length=18)
    rationale: str = ""


@dataclass(frozen=True)
class HarnessConfig:
    stage: str
    samples_path: Path
    out_dir: Path
    model: str
    ollama_url: str
    bridge_url: str
    usage_tag: str
    max_cost_usd: float
    dry_run: bool
    resume: bool
    limit: int | None = None


def build_five_slot_prompt(
    *,
    step: Literal["severity_axes", "judgment_classify"],
    title: str,
    body: str,
    published: str = "不明",
    candidates: str = "(候補なし)",
    kb_card: str = "",
    kb_mode: KbMode = "none",
) -> str:
    """G1/G2 用: 5-Slot 配置（STATIC_FIRST）と KB 配置 3 腕を純関数で組み立てる。"""
    if step == "severity_axes":
        policy = _SEVERITY_POLICY_5SLOT
        meta = f"タイトル: {title}\n公開日: {published}"
        q_suffix = "上記記事の深刻さ 9 軸を JSON で返してください。"
    else:
        policy = _JUDGMENT_POLICY_5SLOT
        meta = f"タイトル: {title}\n公開日: {published}\n候補アクター: {candidates}"
        q_suffix = "上記記事の判断軸を JSON で返してください。"

    kb_val = kb_card.strip() if kb_mode != "none" and kb_card.strip() else ""
    placement: Literal["inline", "suffix"] = "inline" if kb_mode == "inline" else "suffix"
    env = PromptEnvelope(
        prompt_id=f"wf_g_{step}",
        step=step,
        layout="five_slot",
        policy_text=policy,
        policy_ref=f"wf_g:v1|{step}",
        variable_blocks=(
            DataBlock(label="## 記事メタ", raw_text=meta, is_untrusted=True),
            DataBlock(label="## 記事本文", raw_text=body, is_untrusted=True),
        ),
        kb_fact_card=kb_val,
        kb_placement=placement,
        ephemeral_query=q_suffix,
    )
    return assemble_prompt(env).user


def _member_from_dict(d: dict[str, Any]) -> MemberArticle:
    return MemberArticle(
        article_id=str(d["article_id"]),
        title=str(d.get("title", "")),
        url=str(d.get("url", "")),
        feed_title=str(d.get("feed_title", "")),
        feed_url=str(d.get("feed_url", "")),
        host=str(d.get("host", "")),
        importance=str(d.get("importance", "medium")),
        category=str(d.get("category", "incident")),
        status=str(d.get("status", "posted")),
        anchor_ts=datetime.fromisoformat(str(d["anchor_ts"]).replace("Z", "+00:00")),
        summary=str(d.get("summary", "")),
        body=str(d.get("body", "")),
        entities=frozenset((str(t), str(v)) for t, v in d.get("entities", [])),
    )


def _match_from_dict(d: dict[str, Any]) -> PirMatch:
    return PirMatch(
        article_id=str(d["article_id"]),
        title=str(d.get("title", "")),
        url=str(d.get("url", "")),
        feed_title=str(d.get("feed_title", "")),
        importance=str(d.get("importance", "medium")),
        posted_channel=d.get("posted_channel"),
        created_at=str(d.get("created_at", "")),
        matched_via=tuple(d.get("matched_via", ())),
        feed_url=str(d.get("feed_url", "")),
        summary=str(d.get("summary", "")),
        reported_at=str(d.get("reported_at", d.get("created_at", ""))),
    )


def run_g0_deterministic(samples: dict[str, Any]) -> dict[str, Any]:
    """G0 (GPU 0): Spotlight / event_news / 単一記事長文抽出の決定論的被覆を計測する。"""
    # 1) Spotlight: legacy top-30 vs event-collapsed + diverse top-18
    spot_windows = samples.get("spotlight_windows", [])
    spot_stats: list[dict[str, Any]] = []
    for w in spot_windows:
        matches = [_match_from_dict(m) for m in w.get("matches", [])]
        if len(matches) < 5:
            continue
        ev_map = {str(k): str(v) for k, v in w.get("event_by_aid", {}).items()}
        act_map = {str(k): frozenset(v) for k, v in w.get("actors_by_aid", {}).items()}
        cve_map = {str(k): frozenset(v) for k, v in w.get("cves_by_aid", {}).items()}
        meta_map = {str(k): dict(v) for k, v in w.get("meta_by_aid", {}).items()}

        all_events = {ev_map.get(m.article_id, m.article_id) for m in matches}
        all_actors = set().union(*act_map.values()) if act_map else set()
        all_cves = set().union(*cve_map.values()) if cve_map else set()

        legacy_ids = [m.article_id for m in matches[:30]]
        legacy_ev = {ev_map.get(a, a) for a in legacy_ids}
        legacy_act = set().union(*(act_map.get(a, frozenset()) for a in legacy_ids))
        legacy_cve = set().union(*(cve_map.get(a, frozenset()) for a in legacy_ids))

        cands = build_candidates(
            matches,
            event_by_aid=ev_map,
            actors_by_aid=act_map,
            cves_by_aid=cve_map,
            meta_by_aid=meta_map,
        )
        collapsed = collapse_by_event(cands, min_count=5)
        diverse = select_diverse_candidates(collapsed, max_candidates=18)
        div_ids = [c.match.article_id for c in diverse]
        div_ev = {ev_map.get(a, a) for a in div_ids}
        div_act = set().union(*(act_map.get(a, frozenset()) for a in div_ids))
        div_cve = set().union(*(cve_map.get(a, frozenset()) for a in div_ids))
        bounded = format_bounded_l1_summaries([c.match for c in diverse])
        spot_stats.append(
            {
                "window_id": w.get("window_id", ""),
                "total_matches": len(matches),
                "total_events": len(all_events),
                "legacy_event_cov": round(len(legacy_ev) / max(1, len(all_events)), 4),
                "diverse_event_cov": round(len(div_ev) / max(1, len(all_events)), 4),
                "legacy_actor_cov": round(len(legacy_act) / max(1, len(all_actors)), 4)
                if all_actors
                else 1.0,
                "diverse_actor_cov": round(len(div_act) / max(1, len(all_actors)), 4)
                if all_actors
                else 1.0,
                "legacy_cve_cov": round(len(legacy_cve) / max(1, len(all_cves)), 4)
                if all_cves
                else 1.0,
                "diverse_cve_cov": round(len(div_cve) / max(1, len(all_cves)), 4)
                if all_cves
                else 1.0,
                "legacy_summary_chars": sum(min(300, len(m.summary or "")) for m in matches[:30]),
                "diverse_l1_chars": sum(len(v) for v in bounded.values()),
            }
        )

    # 2) event_news (>9 members): legacy select_members vs select_members_coverage
    en_events = samples.get("large_eventnews", [])
    en_stats: list[dict[str, Any]] = []
    for ev in en_events:
        members = [_member_from_dict(m) for m in ev.get("members", [])]
        if len(members) <= 9:
            continue
        all_ents = {
            f"{t}:{v.lower()}"
            for m in members
            for t, v in m.entities
            if t in {"cve", "actor", "victim_org"}
        }
        all_outlets = {m.feed_title for m in members if m.feed_title}
        os.environ["EVENTNEWS_COVERAGE_SELECT"] = "0"
        leg_sel, _ = select_members(members)
        ctx = SelectionContext(
            original_titles={str(k): str(v) for k, v in ev.get("original_titles", {}).items()}
        )
        cov_sel, _ = select_members_coverage(members, context=ctx)
        leg_ents = {
            f"{t}:{v.lower()}"
            for m in leg_sel
            for t, v in m.entities
            if t in {"cve", "actor", "victim_org"}
        }
        cov_ents = {
            f"{t}:{v.lower()}"
            for m in cov_sel
            for t, v in m.entities
            if t in {"cve", "actor", "victim_org"}
        }
        en_stats.append(
            {
                "item_id": ev.get("item_id", ""),
                "member_count": len(members),
                "legacy_entity_cov": round(len(leg_ents) / max(1, len(all_ents)), 4)
                if all_ents
                else 1.0,
                "coverage_entity_cov": round(len(cov_ents) / max(1, len(all_ents)), 4)
                if all_ents
                else 1.0,
                "legacy_outlet_cov": round(
                    len({m.feed_title for m in leg_sel}) / max(1, len(all_outlets)), 4
                ),
                "coverage_outlet_cov": round(
                    len({m.feed_title for m in cov_sel}) / max(1, len(all_outlets)), 4
                ),
            }
        )

    # 3) Long single-article extraction (>8k judgment / >12k severity_axes)
    long_arts = samples.get("long_articles", [])
    long_stats: list[dict[str, Any]] = []
    for art in long_arts:
        title = str(art.get("title", ""))
        body = str(art.get("body", ""))
        cves = [str(c) for c in art.get("cves", [])]
        if len(body) <= 8000 or not cves:
            continue
        head_8k = body[:8000]
        prio_8k, _t, used_marker = extract_priority_paragraphs(body, 8000, title=title)
        head_hits = sum(1 for c in cves if c.lower() in head_8k.lower())
        prio_hits = sum(1 for c in cves if c.lower() in prio_8k.lower())
        long_stats.append(
            {
                "article_id": art.get("article_id", ""),
                "body_chars": len(body),
                "total_cves": len(cves),
                "head_8k_cve_hits": head_hits,
                "priority_8k_cve_hits": prio_hits,
                "used_marker": used_marker,
            }
        )

    def _mean(rows: list[dict[str, Any]], key: str) -> float:
        vals = [float(r[key]) for r in rows]
        return round(statistics.mean(vals), 4) if vals else 0.0

    return {
        "spotlight": {
            "n_windows": len(spot_stats),
            "mean_legacy_event_cov": _mean(spot_stats, "legacy_event_cov"),
            "mean_diverse_event_cov": _mean(spot_stats, "diverse_event_cov"),
            "mean_legacy_actor_cov": _mean(spot_stats, "legacy_actor_cov"),
            "mean_diverse_actor_cov": _mean(spot_stats, "diverse_actor_cov"),
            "mean_legacy_cve_cov": _mean(spot_stats, "legacy_cve_cov"),
            "mean_diverse_cve_cov": _mean(spot_stats, "diverse_cve_cov"),
            "mean_legacy_summary_chars": _mean(spot_stats, "legacy_summary_chars"),
            "mean_diverse_l1_chars": _mean(spot_stats, "diverse_l1_chars"),
        },
        "event_news": {
            "n_events": len(en_stats),
            "mean_legacy_entity_cov": _mean(en_stats, "legacy_entity_cov"),
            "mean_coverage_entity_cov": _mean(en_stats, "coverage_entity_cov"),
            "mean_legacy_outlet_cov": _mean(en_stats, "legacy_outlet_cov"),
            "mean_coverage_outlet_cov": _mean(en_stats, "coverage_outlet_cov"),
        },
        "long_articles": {
            "n_articles": len(long_stats),
            "total_cves": sum(r["total_cves"] for r in long_stats),
            "head_8k_cve_hits": sum(r["head_8k_cve_hits"] for r in long_stats),
            "priority_8k_cve_hits": sum(r["priority_8k_cve_hits"] for r in long_stats),
            "used_marker_count": sum(1 for r in long_stats if r["used_marker"]),
        },
        "details": {
            "spotlight": spot_stats,
            "event_news": en_stats,
            "long_articles": long_stats,
        },
    }


async def run_g1_g2_async(cfg: HarnessConfig, samples: dict[str, Any]) -> dict[str, Any]:
    """G1 (旧配置 vs 5-Slot) & G2 (5-Slot 上 KB 3 腕 + 反例)。"""
    arts = samples.get("single_articles", [])
    if cfg.limit is not None:
        arts = arts[: cfg.limit]
    if cfg.dry_run:
        built = [
            {
                "article_id": a.get("article_id", ""),
                "legacy_len": len(
                    build_body_prompt(str(a.get("title", "")), str(a.get("body", "")))
                ),
                "five_slot_none_len": len(
                    build_five_slot_prompt(
                        step="severity_axes",
                        title=str(a.get("title", "")),
                        body=str(a.get("body", "")),
                        kb_mode="none",
                    )
                ),
                "five_slot_inline_len": len(
                    build_five_slot_prompt(
                        step="severity_axes",
                        title=str(a.get("title", "")),
                        body=str(a.get("body", "")),
                        kb_card=str(a.get("kb_card", "")),
                        kb_mode="inline",
                    )
                ),
                "five_slot_suffix_len": len(
                    build_five_slot_prompt(
                        step="severity_axes",
                        title=str(a.get("title", "")),
                        body=str(a.get("body", "")),
                        kb_card=str(a.get("kb_card", "")),
                        kb_mode="suffix",
                    )
                ),
            }
            for a in arts
        ]
        return {"dry_run": True, "n": len(built), "samples": built[:5]}

    llm = OllamaClient(base_url=cfg.ollama_url, model=cfg.model, timeout_seconds=120.0)
    ckpt_path = cfg.out_dir / "g1_g2_ckpt.json"
    done: dict[str, Any] = (
        json.loads(ckpt_path.read_text(encoding="utf-8"))
        if cfg.resume and ckpt_path.exists()
        else {}
    )
    for art in arts:
        aid = str(art["article_id"])
        if aid in done:
            continue
        title = str(art.get("title", ""))
        body = str(art.get("body", ""))
        kb_card = str(art.get("kb_card", ""))
        rec: dict[str, Any] = {
            "article_id": aid,
            "is_counterexample": bool(art.get("counterexample")),
        }
        for arm_name, prompt in (
            ("legacy_axes", build_body_prompt(title, body)),
            (
                "slot5_none",
                build_five_slot_prompt(
                    step="severity_axes", title=title, body=body, kb_mode="none"
                ),
            ),
            (
                "slot5_inline",
                build_five_slot_prompt(
                    step="severity_axes", title=title, body=body, kb_card=kb_card, kb_mode="inline"
                ),
            ),
            (
                "slot5_suffix",
                build_five_slot_prompt(
                    step="severity_axes", title=title, body=body, kb_card=kb_card, kb_mode="suffix"
                ),
            ),
        ):
            t0 = time.monotonic()
            try:
                out = await llm.generate_structured(
                    prompt=prompt, schema=SeverityAxes, temperature=0.0, max_tokens=512, think=False
                )
                rec[arm_name] = {
                    "ok": True,
                    "s": round(time.monotonic() - t0, 2),
                    "out": out.model_dump(),
                }
            except Exception as exc:  # noqa: BLE001
                rec[arm_name] = {
                    "ok": False,
                    "s": round(time.monotonic() - t0, 2),
                    "err": type(exc).__name__,
                }
        # Also verify judgment_classify 5-slot
        j_prompt = build_judgment_prompt(
            title=title,
            category=art.get("category"),
            body=body,
            published="2026-12-30",
            candidates=[],
        )
        j5_prompt = build_five_slot_prompt(
            step="judgment_classify", title=title, body=body, kb_card=kb_card, kb_mode="suffix"
        )
        for j_arm, jp in (("legacy_judgment", j_prompt), ("slot5_judgment", j5_prompt)):
            t0 = time.monotonic()
            try:
                jout = await llm.generate_structured(
                    prompt=jp, schema=JudgmentOut, temperature=0.0, max_tokens=512, think=False
                )
                rec[j_arm] = {
                    "ok": True,
                    "s": round(time.monotonic() - t0, 2),
                    "out": jout.model_dump(),
                }
            except Exception as exc:  # noqa: BLE001
                rec[j_arm] = {
                    "ok": False,
                    "s": round(time.monotonic() - t0, 2),
                    "err": type(exc).__name__,
                }
        done[aid] = rec
        ckpt_path.write_text(
            json.dumps(done, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return {"n": len(done), "records": list(done.values())}


async def run_g3_select_async(cfg: HarnessConfig, samples: dict[str, Any]) -> dict[str, Any]:
    """G3: Spotlight 選抜 4 腕（現行 / 決定論+L1 / gemma LLM 選抜 / Opus 選抜天井）。"""
    windows = samples.get("spotlight_windows", [])
    if cfg.limit is not None:
        windows = windows[: cfg.limit]
    if cfg.dry_run:
        return {
            "dry_run": True,
            "n_windows": len(windows),
            "usage_tag": cfg.usage_tag,
            "max_cost_usd": cfg.max_cost_usd,
            "bridge_url": cfg.bridge_url,
        }
    os.environ["CLAUDECODE_USAGE_TAG"] = cfg.usage_tag
    from src.tools.claude_code_client import ClaudeCodeClient

    gemma = OllamaClient(base_url=cfg.ollama_url, model=cfg.model, timeout_seconds=120.0)
    opus = ClaudeCodeClient(
        bridge_url=cfg.bridge_url,
        model="opus",
        timeout_seconds=180.0,
    )
    ckpt_path = cfg.out_dir / "g3_select_ckpt.json"
    done: dict[str, Any] = (
        json.loads(ckpt_path.read_text(encoding="utf-8"))
        if cfg.resume and ckpt_path.exists()
        else {}
    )
    est_cost_usd = 0.0
    for w in windows:
        wid = str(w.get("window_id", ""))
        if wid in done:
            continue
        if est_cost_usd >= cfg.max_cost_usd:
            break
        matches = [_match_from_dict(m) for m in w.get("matches", [])]
        l0_lines = "\n".join(
            f"[{i}] {m.title} ({m.feed_title}, imp={m.importance})"
            for i, m in enumerate(matches[:60], start=1)
        )
        sel_env = PromptEnvelope(
            prompt_id="wf_g3_spotlight_select",
            step="pir_spotlight",
            layout="five_slot",
            policy_text=_SPOTLIGHT_SELECT_POLICY,
            policy_ref="wf_g3:v1|spotlight_select",
            variable_blocks=(DataBlock(label="## 候補一覧", raw_text=l0_lines, is_untrusted=True),),
        )
        sel_prompt = assemble_prompt(sel_env).user
        gemma_out = await gemma.generate_structured(
            prompt=sel_prompt,
            schema=SpotlightSelectOutput,
            temperature=0.1,
            max_tokens=512,
            think=False,
        )
        opus_out = await opus.generate_structured(
            prompt=sel_prompt,
            schema=SpotlightSelectOutput,
            temperature=0.1,
            max_tokens=512,
            think=False,
        )
        est_cost_usd += 0.05  # conservative per-call ceiling tracker
        done[wid] = {
            "window_id": wid,
            "gemma_indexes": gemma_out.selected_indexes,
            "opus_indexes": opus_out.selected_indexes,
        }
        ckpt_path.write_text(
            json.dumps(done, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return {"n": len(done), "est_cost_usd": round(est_cost_usd, 3), "windows": done}


def _load_samples(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {
            "spotlight_windows": [],
            "large_eventnews": [],
            "long_articles": [],
            "single_articles": [],
        }
    return dict(json.loads(path.read_text(encoding="utf-8")))


async def run_harness(cfg: HarnessConfig) -> dict[str, Any]:
    cfg.out_dir.mkdir(parents=True, exist_ok=True)
    samples = _load_samples(cfg.samples_path)
    report: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(),
        "model": cfg.model,
        "dry_run": cfg.dry_run,
    }
    if cfg.stage in ("g0", "all"):
        report["g0"] = run_g0_deterministic(samples)
    if cfg.stage in ("g1", "g2", "all"):
        report["g1_g2"] = await run_g1_g2_async(cfg, samples)
    if cfg.stage in ("g3", "all"):
        report["g3_select"] = await run_g3_select_async(cfg, samples)
    out_file = cfg.out_dir / ("dry_run_report.json" if cfg.dry_run else "report.json")
    out_file.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="WF-G non-SFT diagnostic harness")
    parser.add_argument("--stage", choices=["g0", "g1", "g2", "g3", "all"], default="g0")
    parser.add_argument("--samples", type=Path, default=DEFAULT_OUT_DIR / "samples.json")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--ollama-url", default=os.environ.get("OLLAMA_URL", DEFAULT_OLLAMA_URL))
    parser.add_argument("--bridge-url", default=DEFAULT_BRIDGE_URL)
    parser.add_argument("--usage-tag", default=DEFAULT_USAGE_TAG)
    parser.add_argument("--max-cost-usd", type=float, default=3.0)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    cfg = HarnessConfig(
        stage=args.stage,
        samples_path=args.samples,
        out_dir=args.out_dir,
        model=args.model,
        ollama_url=args.ollama_url,
        bridge_url=args.bridge_url,
        usage_tag=args.usage_tag,
        max_cost_usd=args.max_cost_usd,
        dry_run=args.dry_run,
        resume=args.resume,
        limit=args.limit,
    )
    rep = asyncio.run(run_harness(cfg))
    print(json.dumps(rep, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
