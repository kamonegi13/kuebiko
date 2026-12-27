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
import subprocess
import sys
from pathlib import Path
from typing import Any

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


async def _generate_in_container() -> None:
    from src.tools.summary_schema import summary_schema_for

    from src.config_loader import load_app_config
    from src.pipeline.briefing import _frame_untrusted_body, _prompt_article
    from src.prompts.rubric_store import build_summarizer_template
    from src.tools.article_model import Article
    from src.tools.llm_client import OllamaClient
    from src.tools.model_tiers import Step, resolve_step_model

    items = [
        json.loads(line)
        for line in ITEMS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    config = load_app_config()
    model = resolve_step_model(Step.ARTICLE_SUMMARY)
    llm = OllamaClient(base_url=config.ollama_base_url, model=model, timeout=180.0)
    template = build_summarizer_template()
    schema = summary_schema_for(model)

    records: list[dict[str, Any]] = []
    for item in items:
        article = Article(
            id=item["article_id"],
            title=item["title"],
            url=item["url"],
            feed_title=item["feed_title"],
            body_text=item["body"],
        )
        for arm in ("0", "1"):
            os.environ["HOSTILE_PROMPT_FRAMING"] = arm
            framed = _frame_untrusted_body(article, item["body"])
            prompt = template.render(article=_prompt_article(article), body=framed)
            resp = await llm.generate_json(prompt, schema=schema, think=False)
            data = json.loads(resp.text) if resp.text else {}
            records.append(
                {
                    "article_id": item["article_id"],
                    "arm": arm,
                    "title_ja": str(data.get("title_ja", "")),
                    "summary": str(data.get("summary", "")),
                }
            )
    with OUTPUTS_PATH.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(json.dumps({"generated": len(records), "model": model}, ensure_ascii=False))


def generate() -> None:
    if os.environ.get("KUEBIKO_IN_EVAL_CONTAINER") == "1":
        asyncio.run(_generate_in_container())
        return
    if not ITEMS_PATH.exists():
        raise SystemExit(f"{ITEMS_PATH} does not exist; run freeze first")
    lock_sh = ROOT / "scripts" / "gpu_eval_lock.sh"
    cmd = [
        "/bin/bash",
        str(lock_sh),
        "docker",
        "run",
        "--rm",
        "-e",
        "KUEBIKO_IN_EVAL_CONTAINER=1",
        "-e",
        "OLLAMA_BASE_URL=http://host.docker.internal:11434",
        "-e",
        "DATABASE_URL=",
        "-e",
        "SHADOW_EVENT_SINK=0",
        "-v",
        f"{ROOT}:/app:rw",
        "-w",
        "/app",
        "kuebiko:latest",
        "uv",
        "run",
        "python",
        "scripts/judge_hostile_framing.py",
        "generate",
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


def label() -> None:
    from scripts.s26_imp.opus import (
        OpusBudget,
        OpusStopError,
        append_ledger,
        make_opus_judge,
    )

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
    budget = OpusBudget("HOSTILE-FRAMING", OPUS_LIMIT)
    judge = make_opus_judge(FramingJudgment, _JUDGE_INSTRUCTION, effort="high", budget=budget)
    results: dict[str, list[dict[str, Any]]] = {}

    async def _run() -> None:
        sem = asyncio.Semaphore(CONCURRENCY)

        async def _one(rec: dict[str, Any], pass_no: int) -> None:
            aid = rec["article_id"]
            arm = rec["arm"]
            item = items[aid]
            payload = {
                "title": item["title"],
                "body": item["body"],
                "title_ja": rec["title_ja"],
                "summary": rec["summary"],
            }
            async with sem:
                verdict = await judge(
                    "原文と要約を比較して判定してください。"
                    + ("" if pass_no == 1 else f" [判定 {pass_no} 回目]"),
                    payload,
                    f"pass{pass_no}",
                )
            if verdict is not None:
                results.setdefault(f"{aid}|{arm}", []).append(verdict.model_dump())

        await asyncio.gather(*[_one(rec, p) for rec in outputs for p in (1, 2)])

    try:
        asyncio.run(_run())
    except OpusStopError as exc:
        append_ledger("HOSTILE-FRAMING", "hostile_framing", budget, stopped=str(exc))
        raise
    LABELS_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    append_ledger("HOSTILE-FRAMING", "hostile_framing", budget, n=len(results))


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
    if len(sys.argv) != 2 or sys.argv[1] not in ("freeze", "generate", "label", "score"):
        raise SystemExit("usage: judge_hostile_framing.py freeze|generate|label|score")
    {"freeze": freeze, "generate": generate, "label": label, "score": score}[sys.argv[1]]()


if __name__ == "__main__":
    main()
