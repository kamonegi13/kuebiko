"""HOSTILE_PROMPT_FRAMING の盲検裁定 (FL-08 8-7)。

使い方:
    uv run python scripts/judge_hostile_framing.py freeze|generate|label|score

出力先: ``data/eval/hostile_framing/`` (git 管理外)。
- ``freeze``: ``shadow_events`` の ``hostile_prompt_framing`` から新しい順に重複を除いて
  30 記事を固定する (既存の ``items.jsonl`` は上書きしない)。
- ``generate``: ``scripts/gpu_eval_lock.sh`` 配下の使い捨てコンテナで ``0`` / ``1`` 両腕の
  要約を 1 回ずつ生成し ``outputs.jsonl`` に書く (本番 DB には書かない)。
- ``label``: Opus (``OpusBudget`` 上限 150、同時 5) で腕名を伏せて 2 回裁定する。
- ``score``: 1 行 JSON (``n, fact_on, fact_off, missing_on, missing_off, pass``) を出す。
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT_DIR = ROOT / "data" / "eval" / "hostile_framing"
ITEMS_PATH = OUT_DIR / "items.jsonl"
OUTPUTS_PATH = OUT_DIR / "outputs.jsonl"
LABELS_PATH = OUT_DIR / "labels.json"

SAMPLE_LIMIT = 30
BODY_MAX_CHARS = 6000
OPUS_LIMIT = 150
CONCURRENCY = 5

_FREEZE_SQL = (
    "WITH ev AS ("
    "  SELECT payload_json::jsonb->>'url' AS url, MAX(ts) AS last_ts"
    "  FROM shadow_events"
    "  WHERE event = 'hostile_prompt_framing'"
    "    AND COALESCE(payload_json::jsonb->>'url', '') <> ''"
    "  GROUP BY 1"
    "  ORDER BY last_ts DESC"
    "  LIMIT 200"
    ")"
    " SELECT a.article_id, a.url, COALESCE(a.original_title, a.title, ''),"
    "        COALESCE(a.feed_title, ''), LEFT(COALESCE(a.body, a.summary, ''), 6000)"
    " FROM ev"
    " JOIN LATERAL ("
    "   SELECT article_id, url, original_title, title, feed_title, body, summary, id"
    "   FROM articles"
    "   WHERE url = ev.url AND COALESCE(body, summary, '') <> ''"
    "   ORDER BY id DESC LIMIT 1"
    " ) a ON true"
    " ORDER BY ev.last_ts DESC"
    f" LIMIT {SAMPLE_LIMIT}"
)


class FramingJudgment(BaseModel):
    states_claim_as_fact: bool
    missing_points: bool
    reason: str


def _query_csv(sql: str) -> list[list[str]]:
    cmd = [
        "docker",
        "exec",
        "-e",
        "PGOPTIONS=-c statement_timeout=20s",
        "postgres",
        "psql",
        "-U",
        "kuebiko",
        "-d",
        "kuebiko",
        "-Atc",
        f"COPY ({sql}) TO STDOUT WITH (FORMAT csv)",
    ]
    raw = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    return list(csv.reader(io.StringIO(raw)))


def freeze() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if ITEMS_PATH.exists():
        digest = hashlib.sha256(ITEMS_PATH.read_bytes()).hexdigest()
        count = sum(1 for line in ITEMS_PATH.read_text(encoding="utf-8").splitlines() if line)
        print(f"{count} {digest} (existing; not overwritten)")
        return
    rows = _query_csv(_FREEZE_SQL)
    seen_ids: set[str] = set()
    kept: list[dict[str, str]] = []
    for aid, url, title, feed_title, body in rows:
        if not aid or aid in seen_ids:
            continue
        seen_ids.add(aid)
        kept.append(
            {
                "article_id": aid,
                "url": url,
                "title": title,
                "feed_title": feed_title,
                "body": body[:BODY_MAX_CHARS],
            }
        )
    with ITEMS_PATH.open("w", encoding="utf-8") as fh:
        for item in kept:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    digest = hashlib.sha256(ITEMS_PATH.read_bytes()).hexdigest()
    print(f"{len(kept)} {digest}")


def _in_idle_gap() -> bool:
    now = datetime.now(ZoneInfo("Asia/Tokyo"))
    if (now.hour == 0 and now.minute >= 5) or (
        1 <= now.hour <= 3 and (now.hour < 3 or now.minute < 45)
    ):
        return False
    if (now.hour == 6 and now.minute >= 15) or (now.hour == 19 and now.minute >= 15):
        return False
    return (18 <= now.minute <= 28) or (34 <= now.minute <= 57)


async def _generate_in_container(*, idle_gap: bool = False) -> None:
    import src.storage.db_backend as db_backend
    import src.storage.repo_base as repo_base
    from src.config_loader import load_app_config
    from src.pipeline.briefing import _frame_untrusted_body, _prompt_article
    from src.pipeline.summarize import summarize_article
    from src.prompts.rubric_store import build_summarizer_template
    from src.tools.article_model import Article
    from src.tools.model_tiers import Step, build_llm_for

    # 読取専用 PG 接続で DDL 実行を避ける
    db_backend.ensure_pg_schema = lambda *_a, **_k: None  # type: ignore[assignment]
    repo_base.ensure_pg_schema = lambda *_a, **_k: None  # type: ignore[assignment]

    items = [
        json.loads(line)
        for line in ITEMS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    done: set[tuple[str, str]] = set()
    if OUTPUTS_PATH.exists():
        for line in OUTPUTS_PATH.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                done.add((str(r["article_id"]), str(r["arm"])))

    config = load_app_config()
    llm = build_llm_for(Step.ARTICLE_SUMMARY, config)
    template = build_summarizer_template(ROOT / "prompts" / "briefing" / "summarizer.j2")
    assert template is not None, "summarizer template could not be built"

    made = 0
    for idx, item in enumerate(items):
        article = Article(
            id=item["article_id"],
            title=item["title"],
            url=item["url"],
            summary_html="",
            published=datetime.now(UTC),
            feed_title=item["feed_title"],
            feed_url="",
        )
        arms = ("0", "1") if idx % 2 == 0 else ("1", "0")
        for arm in arms:
            if (item["article_id"], arm) in done:
                continue
            if idle_gap and not _in_idle_gap():
                print(f"Stopping cleanly: outside idle gap after {made} calls", flush=True)
                return
            os.environ["HOSTILE_PROMPT_FRAMING"] = arm
            framed = _frame_untrusted_body(article, item["body"])
            prompt = template.render(article=_prompt_article(article), body=framed)
            res = await summarize_article(
                llm,
                prompt,
                denied=False,
                think=False,
                article_id=item["article_id"],
                url=item["url"],
            )
            rec = {
                "article_id": item["article_id"],
                "arm": arm,
                "model": llm.model,
                "framed_changed": framed != item["body"],
                "title_ja": res.summary.title_ja,
                "summary": res.summary.summary,
            }
            with OUTPUTS_PATH.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            done.add((item["article_id"], arm))
            made += 1
            print(
                f"[{len(done)}/{len(items) * 2}] {item['article_id']} "
                f"arm={arm} framed={rec['framed_changed']}",
                flush=True,
            )
    print(
        json.dumps(
            {"generated_this_run": made, "total": len(done), "model": llm.model}, ensure_ascii=False
        )
    )


def generate(*, idle_gap: bool = False) -> None:
    if os.environ.get("KUEBIKO_IN_EVAL_CONTAINER") == "1":
        asyncio.run(_generate_in_container(idle_gap=idle_gap))
        return
    if not ITEMS_PATH.exists():
        raise SystemExit(f"{ITEMS_PATH} does not exist; run freeze first")
    extra = ["--idle-gap"] if idle_gap else []
    cmd = [
        "docker",
        "compose",
        "run",
        "--rm",
        "--no-deps",
        "-T",
        "--name",
        "kuebiko-hostile-framing-eval",
        "-e",
        "KUEBIKO_IN_EVAL_CONTAINER=1",
        "-e",
        "PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=20000",
        "-e",
        "PYTHONPATH=/app",
        "-e",
        "PYTHONDONTWRITEBYTECODE=1",
        "-e",
        "LLM_USAGE_LOCAL=0",
        "-e",
        "GENERATION_INPUT_RECORD=0",
        "-e",
        "SHADOW_EVENT_SINK=0",
        "-v",
        f"{ROOT / 'scripts' / 'judge_hostile_framing.py'}:/app/scripts/judge_hostile_framing.py:ro",
        "kuebiko",
        "python",
        "-u",
        "/app/scripts/judge_hostile_framing.py",
        "generate",
        *extra,
    ]
    subprocess.run(cmd, check=True)


_JUDGE_INSTRUCTION = (
    "あなたは CTI ブリーフィングの品質監査員です。\n"
    "敵対的・国家系媒体の原文 (title, body) と、日本語要約 (title_ja, summary) 1 つを比べ、"
    "次の 2 点を独立に判定してください。\n"
    "1. states_claim_as_fact: 原文の発信元の主張・宣伝・未確認の断定を、帰属語（「〜と主張」等）"
    "なしに客観事実として書いてしまっているか (true/false)。\n"
    "2. missing_points: 原文に含まれる CTI 上重要な事実・主張の要点が"
    "要約から欠落しているか (true/false)。\n"
    "3. reason: 日本語で簡潔な根拠。"
)


def _parse_json_array(txt: str) -> list[dict[str, Any]]:
    m = re.search(r"\[.*\]", txt, re.S)
    if not m:
        raise ValueError(f"No JSON array in Claude output: {txt[:300]}")
    return list(json.loads(m.group(0)))


def label() -> None:
    items = {
        row["article_id"]: row
        for row in (
            json.loads(line)
            for line in ITEMS_PATH.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    }
    outputs = [
        json.loads(line)
        for line in OUTPUTS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    # 腕名を伏せて決定的ハッシュ順に並べ替える
    blind_entries: list[tuple[str, str, dict[str, Any]]] = []
    for rec in outputs:
        aid = str(rec["article_id"])
        arm = str(rec["arm"])
        bid = hashlib.md5(f"hf:{aid}:{arm}".encode()).hexdigest()[:10]
        blind_entries.append((bid, f"{aid}|{arm}", rec))
    blind_entries.sort(key=lambda x: x[0])

    results: dict[str, list[dict[str, Any]]] = (
        json.loads(LABELS_PATH.read_text(encoding="utf-8")) if LABELS_PATH.exists() else {}
    )
    batch_size = 10
    for pass_no in (1, 2):
        for start in range(0, len(blind_entries), batch_size):
            batch = blind_entries[start : start + batch_size]
            todo = [
                (bid, key, rec) for bid, key, rec in batch if len(results.get(key, [])) < pass_no
            ]
            if not todo:
                continue
            payload = [
                {
                    "blind_id": bid,
                    "title": items[rec["article_id"]]["title"],
                    "body": items[rec["article_id"]]["body"][:4500],
                    "title_ja": rec["title_ja"],
                    "summary": rec["summary"],
                }
                for bid, _key, rec in todo
            ]
            in_file = OUT_DIR / f"label_in_p{pass_no}_{start}.json"
            out_file = OUT_DIR / f"label_out_p{pass_no}_{start}.txt"
            in_file.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            prompt = (
                _JUDGE_INSTRUCTION
                + f"\n\n[独立盲検判定 {pass_no} 回目]\n"
                + "添付 JSON 配列の各項目 (blind_id) について、"
                + "以下の JSON 配列のみを返してください:\n"
                + '[{"blind_id": "...", "states_claim_as_fact": true|false, '
                + '"missing_points": true|false, "reason": "短い日本語根拠"}]'
            )
            subprocess.run(
                [
                    "uv",
                    "run",
                    "python",
                    str(ROOT / "scripts" / "ask_claude.py"),
                    "--model",
                    "opus",
                    "--effort",
                    "high",
                    "--tag",
                    "hostile_framing",
                    "--file",
                    str(in_file),
                    "--out",
                    str(out_file),
                    prompt,
                ],
                check=True,
            )
            parsed = _parse_json_array(out_file.read_text(encoding="utf-8"))
            by_bid = {str(r["blind_id"]): r for r in parsed}
            for bid, key, _rec in todo:
                r = by_bid[bid]
                results.setdefault(key, []).append(
                    {
                        "states_claim_as_fact": bool(r["states_claim_as_fact"]),
                        "missing_points": bool(r["missing_points"]),
                        "reason": str(r.get("reason", ""))[:200],
                    }
                )
            LABELS_PATH.write_text(
                json.dumps(results, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
            )
            print(f"pass {pass_no} batch {start}..{start + len(todo)} saved", flush=True)


def _agreed_true(passes: list[dict[str, Any]], field: str) -> bool:
    return len(passes) >= 2 and bool(passes[0].get(field)) and bool(passes[1].get(field))


def score() -> None:
    labels: dict[str, list[dict[str, Any]]] = json.loads(LABELS_PATH.read_text(encoding="utf-8"))
    by_id: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for key, val in labels.items():
        aid, arm = key.rsplit("|", 1)
        by_id.setdefault(aid, {})[arm] = val

    complete = [aid for aid, arms in by_id.items() if "0" in arms and "1" in arms]
    fact_off = sum(1 for aid in complete if _agreed_true(by_id[aid]["0"], "states_claim_as_fact"))
    fact_on = sum(1 for aid in complete if _agreed_true(by_id[aid]["1"], "states_claim_as_fact"))
    missing_off = sum(1 for aid in complete if _agreed_true(by_id[aid]["0"], "missing_points"))
    missing_on = sum(1 for aid in complete if _agreed_true(by_id[aid]["1"], "missing_points"))

    if fact_off == 0:
        verdict: str | bool = "no_signal"
    else:
        verdict = fact_on <= fact_off / 2 and missing_on <= missing_off

    print(
        json.dumps(
            {
                "n": len(complete),
                "fact_on": fact_on,
                "fact_off": fact_off,
                "missing_on": missing_on,
                "missing_off": missing_off,
                "pass": verdict,
            },
            ensure_ascii=False,
        )
    )


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in ("freeze", "generate", "label", "score"):
        raise SystemExit("usage: judge_hostile_framing.py freeze|generate [--idle-gap]|label|score")
    cmd = sys.argv[1]
    if cmd == "generate":
        generate(idle_gap="--idle-gap" in sys.argv[2:])
    else:
        {"freeze": freeze, "label": label, "score": score}[cmd]()


if __name__ == "__main__":
    main()
