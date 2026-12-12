#!/usr/bin/env python3
# ruff: noqa: E501
"""被害組織ごとの記録 (VICTIM_RECORD) の SFT 教師の行を第 5 版 (access_confirmed つき) で組み立てる。

docs/replay_prereg/per_org_record_v5_teacher.md。第 4 版 ``build_sft_teacher_victim_record.py`` の写しで、差分は
(1) 各行に ``access_confirmed`` (多数決の対象にも入れる)、(2) 指示は ``instruction_v5.txt`` (sha 固定)、
(3) 入力・結果・出力の既定。``src/`` は変更せず、``Victim`` の拡張はこのファイル内のサブクラスで行う。

(第 4 版の docstring) 被害組織ごとの記録 (VICTIM_RECORD) の SFT 教師の行を組み立てる (docs/design/per_org_record.md §6.2 b1)。

入力: 判定の結果ディレクトリ (Opus 3 回独立の判定 pass1〜3.jsonl) と標本 (sample_T.jsonl)。
Opus は呼ばない (読み取りと整形だけ)。DB にも触れない。

    uv run python scripts/build_sft_teacher_victim_record.py \\
        --gold-dir data/eval/per_org_gold_1212 --out data/mlx/teacher/victim_record.jsonl

1 記事 1 記録の決め方は ``data/eval/per_org_gold_1212/aggregate.py`` の ``resolve`` と同じ規則
(主題の集合が 2 回以上一致 → その集合、主題の行の値は多数決、割れたら除外)。

採用: 主題が決まり、主題の行に未決が無く、主題の行の名前が題・本文に出る記事。
(主題が空の記録は採用する = 「被害組織なし・主題なし」の例)。除外は型別に数えて出す。
行の形: ``{"key", "prompt", "completion", "meta"}`` (他の ``build_sft_teacher_*`` と同じ key/prompt/completion)。
prompt = 課題の印 + 指示 + 入力 (本番の ``build_victim_record_prompt`` と同じ関数)、
completion = 記録の JSON (キー順固定・ensure_ascii=False)。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))

from pydantic import Field  # noqa: E402

from src.cti.victim_record import (  # noqa: E402
    MAX_VICTIM_ROWS,
    SUBJECT_ROLE,
    Victim,
    VictimRecord,
    check_record,
    render_victim_record_input,
    same_name,
)
from src.tools.model_tiers import Step  # noqa: E402
from src.tools.task_prefix import TASK_MARKERS  # noqa: E402

GOLD_DIR = _ROOT / "data" / "eval" / "per_org_gold_1212"
DEFAULT_OUT = _ROOT / "data" / "mlx" / "teacher" / "victim_record_v5.jsonl"
INSTRUCTION_V5 = GOLD_DIR / "instruction_v5.txt"
INSTRUCTION_V5_SHA256 = "6c50d8f3e69541275c726ece6a382aeb32a2cb2233106ed866798ad15c95e08d"
PASSES = (1, 2, 3)
#: 主題の行の多数決の対象 (aggregate.py の FIELDS)
VOTE_FIELDS = ("impact", "confirmation", "count_scope", "access_confirmed")
KEY_PREFIX = "victim_record:"


class Victim5(Victim, frozen=True):
    """第 5 版の行: 第 4 版の行 + その組織自身への侵入・不正アクセス・侵害が本文で確認されているか。"""

    access_confirmed: bool


class VictimRecord5(VictimRecord, frozen=True):
    victims: list[Victim5] = Field(max_length=MAX_VICTIM_ROWS)


def instruction_v5() -> str:
    raw = INSTRUCTION_V5.read_bytes()
    if hashlib.sha256(raw).hexdigest() != INSTRUCTION_V5_SHA256:
        raise RuntimeError("instruction_v5.txt が凍結した版と違う")
    return raw.decode("utf-8")


def build_prompt_v5(title: str, feed_title: str, date: str, body: str) -> str:
    return f"{instruction_v5()}\n\n{render_victim_record_input(title, feed_title, date, body)}"


def _norm_rows(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def _subjects(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [v for v in out["victims"] if v["role"] == SUBJECT_ROLE]


def _set_equal(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> bool:
    if len(a) != len(b):
        return False
    used: set[int] = set()
    for x in a:
        j = next(
            (k for k, y in enumerate(b) if k not in used and same_name(x["name"], y["name"])),
            None,
        )
        if j is None:
            return False
        used.add(j)
    return True


def _find(rows: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
    return next((r for r in rows if same_name(r["name"], name)), None)


def resolve(outs: list[dict[str, Any]]) -> tuple[str, dict[str, Any] | None]:
    """aggregate.resolve と同じ規則。(status, 代表の記録) — status は ok / unresolved / unclear。"""
    for i in range(len(outs)):
        agree = [j for j in range(len(outs)) if _set_equal(_subjects(outs[i]), _subjects(outs[j]))]
        if len(agree) < 2:
            continue
        rep = json.loads(json.dumps(outs[agree[0]]))
        status = "ok"
        for row in _subjects(rep):
            for f in VOTE_FIELDS:
                vals = [(_find(_subjects(outs[j]), row["name"]) or {}).get(f) for j in agree]
                top, cnt = Counter(vals).most_common(1)[0]
                if cnt * 2 > len(vals):
                    row[f] = top
                else:
                    row[f] = None
                    status = "unresolved"
        return status, rep
    return "unclear", None


@dataclass(frozen=True)
class Built:
    """1 記事の結果: 採用なら row、除外なら reason。"""

    article_id: str
    row: dict[str, Any] | None
    excluded: str | None
    notes: tuple[str, ...] = ()


def build_row(article: dict[str, Any], outs: list[dict[str, Any]]) -> Built:
    aid = str(article["article_id"])
    status, rep = resolve(outs)
    if rep is None or status != "ok":
        return Built(aid, None, status)
    title, body = article["title"], article.get("body") or ""
    notes: list[str] = []
    record = VictimRecord5.model_validate(rep)
    violations = check_record(record, title, body)
    if any(v.kind == "name_missing" and _is_subject(record, v.name) for v in violations):
        return Built(aid, None, "name_check_failed")
    # 主題でない行の名前が本文に無ければ行を捨てる (§4.2)。逐語でない件数は null に (aggregate と同じ)
    victims: list[Victim5] = []
    for v in record.victims:
        if any(x.kind == "name_missing" and x.name == v.name for x in violations):
            notes.append("dropped_row_name_missing")
            continue
        if any(x.kind == "count_missing" and x.name == v.name for x in violations):
            notes.append("count_expr_nulled")
            v = v.model_copy(update={"count_expr": None})
        victims.append(v)
    final = record.model_copy(update={"victims": victims})
    notes.extend(f"violation:{v.kind}" for v in check_record(final, title, body))
    prompt = build_prompt_v5(
        title, article["feed_title"], str(article["created_at"]), body
    )
    row = {
        "key": f"{KEY_PREFIX}{aid}",
        "prompt": TASK_MARKERS[Step.VICTIM_RECORD] + prompt,
        "completion": render_completion(final),
        "meta": {"article_id": aid, "layer": article.get("set_layer"), "notes": sorted(set(notes))},
    }
    return Built(aid, row, None, tuple(notes))


def _is_subject(record: VictimRecord5, name: str) -> bool:
    return any(v.role == SUBJECT_ROLE and v.name == name for v in record.victims)


def render_completion(record: VictimRecord5) -> str:
    """教師の出力 (キー順固定・ensure_ascii=False)。"""
    return json.dumps(record.model_dump(), ensure_ascii=False)


# --- 評価の標本との重なり ---


def _ids_in_json(obj: Any) -> set[str]:
    if isinstance(obj, dict):
        found = {obj["article_id"]} if isinstance(obj.get("article_id"), str) else set()
        for v in obj.values():
            found |= _ids_in_json(v)
        return found
    if isinstance(obj, list):
        return set().union(*(_ids_in_json(x) for x in obj)) if obj else set()
    return set()


def _file_ids(path: Path) -> set[str]:
    text = path.read_text("utf-8")
    if path.suffix == ".jsonl":
        return {
            str(json.loads(x)["article_id"])
            for x in text.split("\n")
            if x.strip() and "article_id" in x
        }
    return _ids_in_json(json.loads(text))


def eval_sample_files(data_eval: Path) -> list[Path]:
    """教師に入れてはいけない評価・確認の標本 (E・H・R、D1、Q1、定義の確認)。"""
    files = [data_eval / "alert_d1_gold" / "sample.jsonl"]
    files += sorted((data_eval / "per_org_gold_1212").glob("sample_[EHR].jsonl"))
    files += sorted((data_eval / "q1_count").glob("*_sample.jsonl"))
    files += sorted((data_eval / "subject_def_1211").glob("sample*.jsonl"))
    return [p for p in files if p.exists()]


def check_eval_disjoint(teacher_ids: Iterable[str], data_eval: Path) -> dict[str, list[str]]:
    """ファイルごとの重なり (空の dict なら重ならない)。"""
    ids = set(teacher_ids)
    overlaps: dict[str, list[str]] = {}
    for p in eval_sample_files(data_eval):
        hit = sorted(ids & _file_ids(p))
        if hit:
            overlaps[p.name] = hit
    return overlaps


# --- 読み込みと実行 ---


def _read_jsonl(p: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in p.read_text("utf-8").split("\n") if x.strip()]


def load_passes(results_dir: Path) -> list[dict[str, dict[str, Any]]]:
    return [
        {r["article_id"]: r["out"] for r in _read_jsonl(results_dir / f"pass{n}.jsonl")}
        for n in PASSES
    ]


def build_all(
    articles: list[dict[str, Any]], passes: list[dict[str, dict[str, Any]]]
) -> tuple[list[Built], int]:
    """3 回そろった記事だけ組み立てる。(結果, 未完で飛ばした数)。"""
    built: list[Built] = []
    skipped = 0
    for a in articles:
        aid = a["article_id"]
        if not all(aid in p for p in passes):
            skipped += 1
            continue
        built.append(build_row(a, [p[aid] for p in passes]))
    return built, skipped


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gold-dir", type=Path, default=GOLD_DIR)
    ap.add_argument("--sample", type=Path, default=None, help="既定 <gold-dir>/sample_T.jsonl")
    ap.add_argument("--results", type=Path, default=None, help="既定 <gold-dir>/results_T_v5")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    sample = args.sample or args.gold_dir / "sample_T.jsonl"
    results = args.results or args.gold_dir / "results_T_v5"

    articles = _read_jsonl(sample)
    built, skipped = build_all(articles, load_passes(results))
    rows = [b.row for b in built if b.row]
    overlaps = check_eval_disjoint((r["meta"]["article_id"] for r in rows), args.gold_dir.parent)
    if overlaps:
        print(
            f"評価の標本と重なる記事があるため書かない: { {k: len(v) for k, v in overlaps.items()} }"
        )
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    excluded = Counter(b.excluded for b in built if b.excluded)
    notes = Counter(n for b in built if b.row for n in b.notes)
    print(
        json.dumps(
            {
                "sample": len(articles),
                "incomplete_skipped": skipped,
                "adopted": len(rows),
                "adopted_empty_subject": sum(
                    1 for r in rows if '"role": "subject"' not in r["completion"]
                ),
                "excluded": dict(excluded),
                "notes": dict(notes),
                "out": str(args.out),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
