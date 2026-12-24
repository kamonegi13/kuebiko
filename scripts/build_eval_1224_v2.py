"""2026-12-20〜24 の完全未学習データから n21 / s27 用の本番忠実な評価セットを作る。

既存 data/eval/n21_eval_1224/ は上書きせず、新規に以下を作成する:
  - data/eval/n21_eval_1224_v2/
  - data/eval/s27_eval_1224/

PostgreSQL (コンテナ postgres) への読み取り専用 SELECT のみ実行する。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.cti.body_translator import is_probably_japanese  # noqa: E402
from src.cti.translate_passthrough import protect_chunk  # noqa: E402
from src.digest import focus_v6  # noqa: E402
from src.eventnews.generator import (  # noqa: E402
    _PROMPT_TEMPLATE_V8,
    select_members,
)
from src.eventnews.generator import (  # noqa: E402
    build_prompt as build_eventnews_prompt,
)
from src.eventnews.identifier_gate import render_allowed_identifiers  # noqa: E402
from src.eventnews.models import MemberArticle  # noqa: E402
from src.pipeline.briefing import _prompt_article  # noqa: E402
from src.pir.loader import load_pir_config  # noqa: E402
from src.prompts.rubric_store import load_seed_rubric  # noqa: E402
from src.prompts.summarizer_composer import build_template  # noqa: E402
from src.tools.article_model import Article  # noqa: E402
from src.tools.chinese_text import _KANA_RE, looks_chinese  # noqa: E402
from src.tools.triage_flat_rubric import build_flat_triage_prompt  # noqa: E402

N21_OUT = ROOT / "data/eval/n21_eval_1224_v2"
S27_OUT = ROOT / "data/eval/s27_eval_1224"
N21_VALID = ROOT / "data/mlx/dataset_n21_a11d_mix/valid.jsonl"
S27_VALID = ROOT / "data/mlx/dataset_s27_rb8_det28c/valid.jsonl"


def _psql_jsonl(sql: str) -> list[dict[str, Any]]:
    wrapped = f"SELECT row_to_json(t) FROM ({sql}) t;"
    cmd = [
        "docker",
        "exec",
        "postgres",
        "psql",
        "-U",
        "kuebiko",
        "-d",
        "kuebiko",
        "-t",
        "-A",
        "-c",
        wrapped,
    ]
    out = subprocess.check_output(cmd, text=True)
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _strip_task_prefix(text: str) -> str:
    if text.startswith("[task:"):
        parts = text.split("\n", 1)
        return parts[1] if len(parts) == 2 else text
    return text


def _parse_dt(raw: str | None) -> datetime:
    if not raw:
        return datetime(2026, 12, 22, tzinfo=UTC)
    s = raw.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return datetime(2026, 12, 22, tzinfo=UTC)


def _fetch_bodies(article_ids: list[str]) -> dict[str, dict[str, Any]]:
    if not article_ids:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for i in range(0, len(article_ids), 80):
        chunk = article_ids[i : i + 80]
        escaped = ", ".join("'" + aid.replace("'", "''") + "'" for aid in chunk)
        rows = _psql_jsonl(
            f"SELECT article_id, title, url, COALESCE(feed_title, '') AS feed_title, "
            f"COALESCE(summary, '') AS summary, COALESCE(body, '') AS body, "
            f"COALESCE(importance, 'low') AS importance, COALESCE(category, '') AS category, "
            f"COALESCE(body_fetched_at::text, '') AS fetched_at "
            f"FROM articles WHERE article_id IN ({escaped})"
        )
        for r in rows:
            out[str(r["article_id"])] = r
    return out


def _build_n21_eventnews() -> list[dict[str, Any]]:
    os.environ["EVENTNEWS_VERSION_EXTRACT_V2"] = "1"
    os.environ["EVENTNEWS_SELECT_RECENT"] = "1"
    os.environ["FACT_ANCHOR"] = "1"
    rows = _psql_jsonl(
        "SELECT id, recorded_at, product_id, prompt_text, input_json "
        "FROM generation_inputs "
        "WHERE step = 'eventnews' AND recorded_at >= '2026-12-20' "
        "ORDER BY id DESC LIMIT 120"
    )
    # 同一 item_id の重複を除き、本文ありのメンバーが揃う最新 30 事案を採る
    seen_items: set[str] = set()
    candidates: list[dict[str, Any]] = []
    all_aids: set[str] = set()
    for r in rows:
        item_id = str(r["product_id"])
        if item_id in seen_items or not r.get("input_json"):
            continue
        ij = json.loads(r["input_json"])
        mems = ij.get("members") or []
        if not mems:
            continue
        seen_items.add(item_id)
        candidates.append({"row": r, "ij": ij, "mems": mems})
        for m in mems:
            all_aids.add(str(m["article_id"]))
        if len(candidates) >= 45:
            break
    bodies = _fetch_bodies(sorted(all_aids))
    out: list[dict[str, Any]] = []
    for c in candidates:
        members: list[MemberArticle] = []
        serialized_mems: list[dict[str, Any]] = []
        missing_body = False
        for m in c["mems"]:
            aid = str(m["article_id"])
            db_art = bodies.get(aid)
            body = str(db_art["body"]) if db_art else ""
            if not body:
                missing_body = True
                continue
            url = str(m.get("url") or (db_art["url"] if db_art else ""))
            host = urlparse(url).netloc if url else ""
            ma = MemberArticle(
                article_id=aid,
                title=str(m.get("title") or (db_art["title"] if db_art else "")),
                url=url,
                feed_title=str(m.get("feed_title") or (db_art["feed_title"] if db_art else "")),
                feed_url="",
                host=host,
                importance=str(m.get("importance") or "medium"),
                category=str(m.get("category") or ""),
                status="posted",
                anchor_ts=_parse_dt(m.get("anchor_ts")),
                summary=str(m.get("summary") or (db_art["summary"] if db_art else "")),
                body=body,
                entities=frozenset(),
                account_class=str(m.get("account_class") or ""),
                kind=str(m.get("kind") or ""),
            )
            members.append(ma)
            serialized_mems.append(
                {
                    "article_id": ma.article_id,
                    "title": ma.title,
                    "url": ma.url,
                    "feed_title": ma.feed_title,
                    "host": ma.host,
                    "importance": ma.importance,
                    "category": ma.category,
                    "anchor_ts": ma.anchor_ts.isoformat(),
                    "summary": ma.summary,
                    "body": ma.body,
                    "account_class": ma.account_class,
                    "kind": ma.kind,
                }
            )
        if not members or (missing_body and len(members) < len(c["mems"])):
            continue
        selected, _ = select_members(members)
        allowed = render_allowed_identifiers(selected)
        prompt_v8 = build_eventnews_prompt(members, allowed, template=_PROMPT_TEMPLATE_V8)
        out.append(
            {
                "split": "fresh_1220_24",
                "task": "eventnews",
                "item_id": str(c["row"]["product_id"]),
                "recorded_at": str(c["row"]["recorded_at"]),
                "prompt_v7": str(c["row"]["prompt_text"]),
                "prompt_v8": prompt_v8,
                "members": serialized_mems,
            }
        )
        if len(out) >= 30:
            break
    return out


def _build_n21_synthesis() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    oa_rows = _psql_jsonl(
        "SELECT id, recorded_at, product_id, prompt_text, input_json "
        "FROM generation_inputs "
        "WHERE product_kind = 'synthesis_overall_assessment' AND recorded_at >= '2026-12-20' "
        "ORDER BY id"
    )
    pt_rows = _psql_jsonl(
        "SELECT id, recorded_at, product_id, prompt_text, input_json "
        "FROM generation_inputs "
        "WHERE product_kind = 'synthesis_pattern_render' AND recorded_at >= '2026-12-20' "
        "ORDER BY id"
    )
    overall = [
        {
            "split": "fresh_1220_24",
            "task": "synthesis_overall_assessment",
            "id": r["id"],
            "recorded_at": r["recorded_at"],
            "product_id": r["product_id"],
            "prompt": r["prompt_text"],
            "input_json": r["input_json"],
        }
        for r in oa_rows
    ]
    pattern = [
        {
            "split": "fresh_1220_24",
            "task": "synthesis_pattern_render",
            "id": r["id"],
            "recorded_at": r["recorded_at"],
            "product_id": r["product_id"],
            "prompt": r["prompt_text"],
            "input_json": r["input_json"],
        }
        for r in pt_rows
    ]
    return overall, pattern


def _build_n21_spotlight() -> list[dict[str, Any]]:
    pir_cfg = load_pir_config()
    pir_map = {p.id: p.model_dump(mode="json") for p in pir_cfg.priorities}
    rows = _psql_jsonl(
        "SELECT id, recorded_at, product_id, input_json "
        "FROM generation_inputs "
        "WHERE step = 'pir_spotlight' AND recorded_at >= '2026-12-20' AND input_json IS NOT NULL "
        "ORDER BY id DESC LIMIT 40"
    )
    out: list[dict[str, Any]] = []
    seen_pir: set[str] = set()
    for r in rows:
        ij = json.loads(r["input_json"])
        pir_id = str(ij.get("pir_id") or "")
        if not pir_id or pir_id in seen_pir or pir_id not in pir_map:
            continue
        cands = ij.get("candidates") or []
        if not cands:
            continue
        seen_pir.add(pir_id)
        out.append(
            {
                "split": "fresh_1220_24",
                "task": "pir_spotlight",
                "id": r["id"],
                "recorded_at": r["recorded_at"],
                "pir": pir_map[pir_id],
                "period_label": str(ij.get("period_label") or ""),
                "candidate_articles": cands,
                "ledger_situations": ij.get("ledger_situations") or [],
                "previous_spotlight": ij.get("previous_spotlight"),
                "freshness": ij.get("freshness"),
            }
        )
        if len(out) >= 15:
            break
    return out


def _build_n21_translate() -> list[dict[str, Any]]:
    rows = _psql_jsonl(
        "SELECT article_id, title, body, COALESCE(body_fetched_at::text, '') AS fetched_at "
        "FROM articles "
        "WHERE body_fetched_at >= '2026-12-20' "
        "AND body IS NOT NULL AND char_length(body) BETWEEN 600 AND 4000 "
        "ORDER BY body_fetched_at DESC LIMIT 120"
    )
    en_rows: list[dict[str, Any]] = []
    for r in rows:
        body = str(r["body"] or "")
        if is_probably_japanese(body):
            continue
        ascii_ratio = sum(1 for ch in body if ord(ch) < 128) / max(len(body), 1)
        if ascii_ratio < 0.75:
            continue
        en_rows.append(r)
        if len(en_rows) >= 20:
            break
    out: list[dict[str, Any]] = []
    for i, r in enumerate(en_rows):
        body = str(r["body"])
        use_pt = i >= 10
        if use_pt:
            pc = protect_chunk(body)
            out.append(
                {
                    "split": "fresh_1220_24",
                    "task": "article_translate",
                    "article_id": r["article_id"],
                    "title": r["title"],
                    "passthrough": True,
                    "raw_body": body,
                    "body": pc.text,
                    "expected_tokens": len(pc.inline_urls) + pc.kept_lines,
                }
            )
        else:
            out.append(
                {
                    "split": "fresh_1220_24",
                    "task": "article_translate",
                    "article_id": r["article_id"],
                    "title": r["title"],
                    "passthrough": False,
                    "raw_body": body,
                    "body": body,
                    "expected_tokens": 0,
                }
            )
    return out


def _build_n21_heldout() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    dd, dds, actor = [], [], []
    # 1 fresh non-retry deep_dive (もし candidates が足りれば追加)
    fresh_dd = _psql_jsonl(
        "SELECT id, recorded_at, input_json FROM generation_inputs "
        "WHERE step = 'digest_deep_dive' AND recorded_at >= '2026-12-20' "
        "AND prompt_text NOT LIKE '%前回の主題構成を保ったまま%' ORDER BY id DESC LIMIT 3"
    )
    for r in fresh_dd:
        if r.get("input_json"):
            ij = json.loads(r["input_json"])
            cands = ij.get("candidates") or []
            if cands:
                # そのままでは retry でない通常プロンプトは render 複雑なため、
                # ここでは valid_heldout と別枠で meta 記録のみ残さずスキップ判定
                pass
    for line in N21_VALID.read_text("utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        msgs = r["messages"]
        sys_m = next((m["content"] for m in msgs if m["role"] == "system"), "")
        usr_m = next((m["content"] for m in msgs if m["role"] == "user"), "")
        if sys_m.startswith("[task: actor_sync]"):
            actor.append(
                {
                    "split": "valid_heldout",
                    "task": "actor_sync",
                    "system": _strip_task_prefix(sys_m),
                    "prompt": usr_m,
                }
            )
        elif usr_m.startswith("[task: deep_dive_select]"):
            dds.append(
                {
                    "split": "valid_heldout",
                    "task": "digest_deep_dive_select",
                    "prompt": _strip_task_prefix(usr_m),
                }
            )
        elif usr_m.startswith("[task: deep_dive]\n"):
            dd.append(
                {
                    "split": "valid_heldout",
                    "task": "digest_deep_dive",
                    "prompt": _strip_task_prefix(usr_m),
                }
            )
    return dd, dds, actor


def _render_summary_prompt(tpl: Any, art: dict[str, Any]) -> str:
    obj = Article(
        id=str(art["article_id"]),
        title=str(art["title"]),
        url=str(art["url"]),
        feed_url="",
        feed_title=str(art["feed_title"]),
        summary_html="",
        published=_parse_dt(art.get("fetched_at")),
        body_text=str(art["body"]),
    )
    return str(tpl.render(article=_prompt_article(obj), body=str(art["body"])[:12000]))


def _build_s27_summary() -> list[dict[str, Any]]:
    base_path = ROOT / "prompts/briefing/summarizer.j2"
    r4 = load_seed_rubric(ROOT / "config/prompts/summarizer_rubric_v8r4.yaml")
    r8 = load_seed_rubric(ROOT / "config/prompts/summarizer_rubric_v8r8.yaml")
    assert r4 is not None and r8 is not None
    tpl4 = build_template(r4, path=base_path)
    tpl8 = build_template(r8, path=base_path)

    zh_rows = _psql_jsonl(
        "SELECT article_id, title, url, COALESCE(feed_title, '') AS feed_title, "
        "COALESCE(body, '') AS body, COALESCE(body_fetched_at::text, '') AS fetched_at "
        "FROM articles "
        "WHERE body_fetched_at >= '2026-12-20' "
        "AND title ~ '[\\u4e00-\\u9fff]' AND title !~ '[\\u3040-\\u309f\\u30a0-\\u30ff]' "
        "AND char_length(title) >= 6 AND body IS NOT NULL AND char_length(body) >= 200 "
        "ORDER BY body_fetched_at DESC LIMIT 20"
    )
    mixed_rows = _psql_jsonl(
        "SELECT article_id, title, url, COALESCE(feed_title, '') AS feed_title, "
        "COALESCE(body, '') AS body, COALESCE(body_fetched_at::text, '') AS fetched_at "
        "FROM articles "
        "WHERE body_fetched_at >= '2026-12-20' "
        "AND body IS NOT NULL AND char_length(body) BETWEEN 400 AND 8000 "
        "ORDER BY body_fetched_at DESC LIMIT 60"
    )
    seen: set[str] = set()
    picked: list[tuple[dict[str, Any], bool]] = []
    for r in zh_rows:
        aid = str(r["article_id"])
        is_zh = looks_chinese(str(r["title"])) and not _KANA_RE.search(str(r["title"]))
        if is_zh and aid not in seen:
            seen.add(aid)
            picked.append((r, True))
    for r in mixed_rows:
        aid = str(r["article_id"])
        if aid in seen:
            continue
        seen.add(aid)
        picked.append((r, looks_chinese(str(r["title"])) and not _KANA_RE.search(str(r["title"]))))
        if len(picked) >= 30:
            break
    return [
        {
            "split": "fresh_1220_24",
            "task": "article_summary",
            "article_id": r["article_id"],
            "title": r["title"],
            "is_zh": is_zh,
            "body_chars": len(str(r["body"])),
            "prompt_v8r4": _render_summary_prompt(tpl4, r),
            "prompt_v8r8": _render_summary_prompt(tpl8, r),
        }
        for r, is_zh in picked
    ]


def _build_s27_pir_focus() -> list[dict[str, Any]]:
    pir_cfg = load_pir_config()
    pir_map = {p.id: p for p in pir_cfg.priorities}
    rows = _psql_jsonl(
        "SELECT id, recorded_at, product_id, input_json FROM generation_inputs "
        "WHERE step = 'pir_daily_focus' AND recorded_at >= '2026-12-20' AND input_json IS NOT NULL "
        "ORDER BY id DESC LIMIT 40"
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        ij = json.loads(r["input_json"])
        pir = pir_map.get(str(ij.get("pir_id") or ""))
        matches = ij.get("matches") or []
        if pir is None or not matches:
            continue
        p62 = focus_v6.build_prompt(pir, matches, model="kuebiko-sft:s26r")
        p63 = focus_v6.build_prompt(pir, matches, model="kuebiko-sft:s27det28c")
        if not p62 or not p63:
            continue
        out.append(
            {
                "split": "fresh_1220_24",
                "task": "pir_daily_focus",
                "id": r["id"],
                "recorded_at": r["recorded_at"],
                "pir_id": pir.id,
                "prompt_v62": p62,
                "prompt_v63": p63,
            }
        )
        if len(out) >= 20:
            break
    return out


def _build_s27_triage() -> list[dict[str, Any]]:
    rows = _psql_jsonl(
        "SELECT article_id, title, url, COALESCE(feed_title, '') AS feed_title, "
        "COALESCE(body, '') AS body "
        "FROM articles "
        "WHERE body_fetched_at >= '2026-12-20' "
        "AND body IS NOT NULL AND char_length(body) BETWEEN 400 AND 6000 "
        "ORDER BY body_fetched_at DESC LIMIT 20"
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "split": "fresh_1220_24",
                "task": "triage",
                "article_id": str(r["article_id"]),
                "prompt": build_flat_triage_prompt(
                    feed=str(r["feed_title"]).strip(),
                    title=str(r["title"]).strip(),
                    body_preview=str(r["body"])[:1200],
                ),
            }
        )
    return out


def _build_s27_heldout() -> list[dict[str, Any]]:
    keep = {
        "[task: ach]",
        "[task: ach_aux]",
        "[task: judgment]",
        "[task: axes]",
        "[task: victim_record]",
        "[task: ioc_verify]",
        "[task: org_identity]",
        "[task: article_scope]",
        "[task: claim_support]",
    }
    caps: dict[str, int] = {}
    out: list[dict[str, Any]] = []
    for line in S27_VALID.read_text("utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        u = next((m["content"] for m in r["messages"] if m["role"] == "user"), "")
        if not u.startswith("[task:"):
            continue
        tag = u.split("\n", 1)[0]
        if tag not in keep:
            continue
        if caps.get(tag, 0) >= 12:
            continue
        caps[tag] = caps.get(tag, 0) + 1
        tname = re.sub(r"^\[task:\s*|\s*\]$", "", tag)
        out.append(
            {
                "split": "valid_heldout",
                "task": tname,
                "prompt": _strip_task_prefix(u),
            }
        )
    return out


def main() -> int:
    ev = _build_n21_eventnews()
    oa, pt = _build_n21_synthesis()
    sp = _build_n21_spotlight()
    tr = _build_n21_translate()
    dd, dds, actor = _build_n21_heldout()
    _write_jsonl(N21_OUT / "eventnews.jsonl", ev)
    _write_jsonl(N21_OUT / "synthesis_overall.jsonl", oa)
    _write_jsonl(N21_OUT / "synthesis_pattern.jsonl", pt)
    _write_jsonl(N21_OUT / "spotlight.jsonl", sp)
    _write_jsonl(N21_OUT / "deep_dive.jsonl", dd)
    _write_jsonl(N21_OUT / "deep_dive_select.jsonl", dds)
    _write_jsonl(N21_OUT / "translate.jsonl", tr)
    _write_jsonl(N21_OUT / "actor_sync.jsonl", actor)
    print(
        "n21_eval_1224_v2:",
        {
            "eventnews_fresh": len(ev),
            "synthesis_overall_fresh": len(oa),
            "synthesis_pattern_fresh": len(pt),
            "spotlight_fresh": len(sp),
            "translate_fresh": len(tr),
            "translate_passthrough": sum(1 for r in tr if r["passthrough"]),
            "deep_dive_heldout": len(dd),
            "deep_dive_select_heldout": len(dds),
            "actor_sync_heldout": len(actor),
        },
    )

    s_sum = _build_s27_summary()
    s_pf = _build_s27_pir_focus()
    s_tri = _build_s27_triage()
    s_ho = _build_s27_heldout()
    _write_jsonl(S27_OUT / "summary.jsonl", s_sum)
    _write_jsonl(S27_OUT / "pir_focus.jsonl", s_pf)
    _write_jsonl(S27_OUT / "triage.jsonl", s_tri)
    _write_jsonl(S27_OUT / "heldout_tasks.jsonl", s_ho)
    ho_cnt: dict[str, int] = {}
    for r in s_ho:
        ho_cnt[r["task"]] = ho_cnt.get(r["task"], 0) + 1
    print(
        "s27_eval_1224:",
        {
            "summary_fresh": len(s_sum),
            "summary_zh": sum(1 for r in s_sum if r["is_zh"]),
            "pir_focus_fresh": len(s_pf),
            "triage_fresh": len(s_tri),
            "heldout_tasks": dict(sorted(ho_cnt.items())),
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
