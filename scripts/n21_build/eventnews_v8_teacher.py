"""n21 の事象ニュース教師を eventnews-v8 (行ごとの ``subject``) の形に変換する。

使い方 (LLM・DB なし。data/ を読み、data/ に書く。本文は表示しない):

    uv run python scripts/n21_build/eventnews_v8_teacher.py \\
        [--b3 data/mlx/dataset_n20_b3] [--teacher data/mlx/n21_teacher/eventnews] \\
        [--out data/mlx/n21_teacher/eventnews/v8]

入力:

- ``--b3``: n20 の学習集合 (train/valid)。事象ニュースの行 (user が ``[task: event_news]`` で始まる)
  の user = refine_v7.j2 を描いたプロンプト。同じ入力が水増しで複数の位置に出る (``input_sha``)。
- ``--teacher``: 帰属の追加監査 (REPORT.md) の成果。``rows_final.jsonl`` (一意 756 行、修正適用後の
  completion と b3 の位置)、``fixed_rows.jsonl`` (直した 9 行。旧 completion の sha256 つき)、
  ``subjects.jsonl`` (row_id = sha の先頭 10 桁・section・pos = 修正適用後の位置・subject)。

処理:

1. v7 のプロンプトから描画の入力 (記事・省略件数・識別子カタログ・書き直しの理由) を読み戻し、
   **v7 で描き直して元と 1 バイトも違わないこと**を確かめてから refine_v8.j2 で描く (persona は元の
   プロンプトから取り、運用者ローカルの persona の有無に依らない)。一致しない行は変換しない。
2. completion (修正適用後) の各行に ``subject`` を付け、``SubjectEventNewsDraft`` の正規形
   (``fact_anchor.completion_json``) にする。subject の無い行が 1 つでもある教師行は変換せず
   ``unresolved.jsonl`` に挙げる (黙って落とさない)。
3. 直した 9 行は、同じ入力のすべての位置に当てる (b3 の位置の completion が旧の sha256 と
   一致することを確かめる)。
4. 本番の関門 (``fact_anchor.apply_anchor_gate`` + ``subject_gate``、辞書のアクターと媒体名つき)
   を全行に当て、違反の分類を ``gate_report.json`` に残す。**違反のある行も落とさない**
   (後で直すため)。

出力 (``--out``): ``train.jsonl`` / ``valid.jsonl`` (b3 の位置の順、事象ニュースの行だけ)、
``unresolved.jsonl``、``gate_report.json``、``summary.json``。本文・名前は stdout に出さない。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jinja2

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.cti.actor_normalizer import load_actor_aliases  # noqa: E402
from src.eventnews import fact_anchor  # noqa: E402
from src.eventnews.entity_grounding import EntityGate  # noqa: E402
from src.eventnews.generator import parse_prompt_member_texts  # noqa: E402

TASK_PREFIX = "[task: event_news]\n"
TEMPLATE_V7 = "eventnews/refine_v7.j2"
TEMPLATE_V8 = "eventnews/refine_v8.j2"
RUBRIC_V8 = "eventnews/refine_v8.j2 (eventnews-v8)"
PROMPTS_DIR = ROOT / "prompts"
_SENTINEL = "\x00PERSONA\x00"

_MEMBERS_HEADER = re.compile(r"## 対象記事 \((\d+) 件を提示(?:、他 (\d+) 件は省略)?\)\n\n")
_MEMBER_HEAD = re.compile(r"^\[(\d+)\] \*\*(.*)\*\* \((.*), ([^,()]*)\)$", re.M)
_CATALOG_HEAD = "## 識別子カタログ (本文では **番号で参照** すること)\n\n"
_CATALOG_END = "\n\n**識別子 (CVE"
_REWRITE_HEAD = "\n\n## ⚠ 書き直し (前回の出力に問題があった)\n\n"


@dataclass(frozen=True)
class PromptInputs:
    """v7 のプロンプトから読み戻した描画の入力。"""

    persona: str
    members: tuple[Mapping[str, Any], ...]
    omitted: int
    allowed_identifiers_text: str
    rewrite_hint: str

    @property
    def attribution(self) -> str:
        return "\n".join(str(m["feed_title"]) for m in self.members)


def _env(persona: str) -> jinja2.Environment:
    loader = jinja2.ChoiceLoader(
        [
            jinja2.DictLoader({"_persona_local.j2": persona}),
            jinja2.FileSystemLoader(str(PROMPTS_DIR)),
        ]
    )
    return jinja2.Environment(loader=loader, autoescape=False, keep_trailing_newline=True)


def render(template: str, inputs: PromptInputs) -> str:
    """本番の ``generator.build_prompt`` と同じ context で描く (persona は読み戻したもの)。"""
    return (
        _env(inputs.persona)
        .get_template(template)
        .render(
            members=list(inputs.members),
            omitted=inputs.omitted,
            solo=len(inputs.members) == 1,
            rewrite_hint=inputs.rewrite_hint,
            allowed_identifiers_text=inputs.allowed_identifiers_text,
        )
    )


def _members(prompt: str) -> tuple[list[dict[str, Any]], int]:
    header = _MEMBERS_HEADER.search(prompt)
    if header is None:
        raise ValueError("members_header")
    body = prompt[header.end() :].split("\n\n## 識別子カタログ", 1)[0]
    heads = list(_MEMBER_HEAD.finditer(body))
    out: list[dict[str, Any]] = []
    for k, h in enumerate(heads):
        end = heads[k + 1].start() if k + 1 < len(heads) else len(body)
        chunk = body[h.end() : end]
        if not (chunk.startswith("\n  ") and chunk.endswith("\n\n")):
            raise ValueError("member_chunk")
        out.append(
            {
                "index": int(h.group(1)),
                "title": h.group(2),
                "feed_title": h.group(3),
                "anchor": h.group(4),
                "summary": chunk[3:-2],
            }
        )
    if len(out) != int(header.group(1)):
        raise ValueError("member_count")
    return out, int(header.group(2) or 0)


def _persona(prompt: str, members: list[dict[str, Any]]) -> str:
    """元のプロンプトの persona 部分 (sentinel で描いた前後と照らして切り出す)。"""
    probe = PromptInputs(_SENTINEL, tuple(members), 0, "", "")
    pre, post = render(TEMPLATE_V7, probe).split(_SENTINEL, 1)
    tail = post[:40]
    if not prompt.startswith(pre) or tail not in prompt:
        raise ValueError("persona")
    return prompt[len(pre) : prompt.index(tail, len(pre))]


def parse_v7_prompt(user: str) -> PromptInputs:
    """v7 の user (task の接頭辞つき可) → 描画の入力。読み戻せなければ ValueError。"""
    prompt = user.removeprefix(TASK_PREFIX)
    members, omitted = _members(prompt)
    start = prompt.index(_CATALOG_HEAD) + len(_CATALOG_HEAD)
    catalog = prompt[start : prompt.index(_CATALOG_END, start)]
    rewrite = ""
    if _REWRITE_HEAD in prompt:
        rewrite = prompt.split(_REWRITE_HEAD, 1)[1]
        rewrite = rewrite[:-1] if rewrite.endswith("\n") else rewrite
    return PromptInputs(_persona(prompt, members), tuple(members), omitted, catalog, rewrite)


def v8_prompt(user: str) -> str:
    """v7 の user → v8 の user。v7 で描き直して元と一致しなければ ValueError (``roundtrip``)。"""
    inputs = parse_v7_prompt(user)
    prefix = TASK_PREFIX if user.startswith(TASK_PREFIX) else ""
    if prefix + render(TEMPLATE_V7, inputs) != user:
        raise ValueError("roundtrip")
    return prefix + render(TEMPLATE_V8, inputs)


SubjectKey = tuple[str, str, int]  # (row_id, section, pos)


def attach_subjects(
    completion: str, row_id: str, subjects: Mapping[SubjectKey, str]
) -> tuple[fact_anchor.SubjectEventNewsDraft | None, list[str]]:
    """completion の各行に subject を付ける。欠けた行があれば (None, 欠けた ``section[pos]``)。"""
    obj = json.loads(completion)
    missing: list[str] = []
    for section in fact_anchor.ANCHORED_SECTIONS:
        rows = obj.get(section) or []
        for pos, item in enumerate(rows):
            key = (row_id, section, pos)
            if key not in subjects:
                missing.append(f"{section}[{pos}]")
                continue
            item["subject"] = subjects[key]
    if missing:
        return None, missing
    return fact_anchor.SubjectEventNewsDraft.model_validate(obj), []


def gate_issues(
    draft: fact_anchor.SubjectEventNewsDraft, user_v8: str, attribution: str, gate: EntityGate
) -> tuple[fact_anchor.AnchorIssue, ...]:
    texts = parse_prompt_member_texts(user_v8)
    subject_gate = EntityGate(actors=gate.actors, attribution=attribution, window=gate.window)
    return fact_anchor.apply_anchor_gate(draft, texts, drop=False, subject_gate=subject_gate).issues


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def load_subjects(path: Path) -> dict[SubjectKey, str]:
    out: dict[SubjectKey, str] = {}
    for s in read_jsonl(path):
        key = (str(s["row_id"]), str(s["section"]), int(s["pos"]))
        if key in out and out[key] != s["subject"]:
            raise ValueError(f"conflicting subject for {key}")
        out[key] = str(s["subject"])
    return out


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@dataclass(frozen=True)
class Converted:
    sha: str
    user: str
    completion: str
    issues: tuple[fact_anchor.AnchorIssue, ...]


def convert_row(
    row: Mapping[str, Any],
    user_v7: str,
    subjects: Mapping[SubjectKey, str],
    gate: EntityGate,
) -> Converted | dict[str, Any]:
    """1 教師行の変換。変換できなければ理由の dict (本文なし)。"""
    sha = str(row["sha"])
    try:
        user = v8_prompt(user_v7)
    except ValueError as e:
        return {"sha": sha, "src_key": row.get("src_key"), "reason": f"prompt:{e}"}
    draft, missing = attach_subjects(str(row["completion"]), sha[:10], subjects)
    if draft is None:
        return {
            "sha": sha,
            "src_key": row.get("src_key"),
            "n_src": row.get("n_src"),
            "reason": "subject_missing",
            "missing_lines": len(missing),
            "lines": missing,
        }
    attribution = parse_v7_prompt(user_v7).attribution
    issues = gate_issues(draft, user, attribution, gate)
    return Converted(sha, user, fact_anchor.completion_json(draft), issues)


def _b3_rows(b3: Path) -> dict[str, list[dict[str, Any]]]:
    return {split: read_jsonl(b3 / f"{split}.jsonl") for split in ("train", "valid")}


def _check_positions(
    row: Mapping[str, Any], b3: Mapping[str, list[dict[str, Any]]], fixed: Mapping[str, str]
) -> str:
    """b3 の全位置が同じ user で、completion が旧 (直した行) / 現 (それ以外) と一致するか。"""
    users = {b3[f][i]["messages"][0]["content"] for f, i in row["b3_positions"]}
    if len(users) != 1:
        return "positions_user_differ"
    want = fixed.get(str(row["sha"])) or _sha(str(row["completion"]))
    got = {_sha(b3[f][i]["messages"][1]["content"]) for f, i in row["b3_positions"]}
    return "" if got == {want} else "positions_completion_differ"


def _issue_summary(
    issues: Iterable[fact_anchor.AnchorIssue],
) -> tuple[Counter[str], Counter[str]]:
    subject: Counter[str] = Counter()
    other: Counter[str] = Counter()
    for i in issues:
        if i.kind in fact_anchor.SUBJECT_ISSUE_KINDS:
            subject[f"{i.kind}:{i.detail}" if i.detail else i.kind] += 1
        else:
            other[i.kind] += 1
    return subject, other


def _meta(meta: Mapping[str, Any], fixed: bool) -> dict[str, Any]:
    out = dict(meta)
    out["rubric"] = RUBRIC_V8
    out["subject_source"] = "n21_teacher/eventnews/subjects.jsonl"
    out["attribution_fixed"] = fixed
    return out


def run(b3_dir: Path, teacher: Path, out_dir: Path) -> dict[str, Any]:
    b3 = _b3_rows(b3_dir)
    rows = read_jsonl(teacher / "rows_final.jsonl")
    fixed = {str(x["sha"]): str(x["old_hash"]) for x in read_jsonl(teacher / "fixed_rows.jsonl")}
    subjects = load_subjects(teacher / "subjects.jsonl")
    gate = EntityGate(actors=load_actor_aliases())
    unresolved: list[dict[str, Any]] = []
    converted: dict[str, Converted] = {}
    for row in rows:
        problem = _check_positions(row, b3, fixed)
        if problem:
            unresolved.append({"sha": row["sha"], "src_key": row.get("src_key"), "reason": problem})
            continue
        f, i = row["b3_positions"][0]
        result = convert_row(row, b3[f][i]["messages"][0]["content"], subjects, gate)
        if isinstance(result, Converted):
            converted[result.sha] = result
        else:
            unresolved.append(result)
    return _write(out_dir, b3, rows, fixed, converted, unresolved)


def _dataset_rows(
    b3: Mapping[str, list[dict[str, Any]]],
    rows: list[dict[str, Any]],
    fixed: Mapping[str, str],
    converted: Mapping[str, Converted],
) -> tuple[dict[str, list[tuple[int, dict[str, Any]]]], int]:
    by_split: dict[str, list[tuple[int, dict[str, Any]]]] = {"train": [], "valid": []}
    fixed_positions = 0
    for row in rows:
        conv = converted.get(str(row["sha"]))
        if conv is None:
            continue
        is_fixed = conv.sha in fixed
        for f, i in row["b3_positions"]:
            src = b3[f][i]
            messages = [
                {"role": "user", "content": conv.user},
                {"role": "assistant", "content": conv.completion},
            ]
            by_split[f].append((i, {"messages": messages, "meta": _meta(src["meta"], is_fixed)}))
            fixed_positions += int(is_fixed)
    return by_split, fixed_positions


def _write(
    out_dir: Path,
    b3: Mapping[str, list[dict[str, Any]]],
    rows: list[dict[str, Any]],
    fixed: Mapping[str, str],
    converted: Mapping[str, Converted],
    unresolved: list[dict[str, Any]],
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    by_split, fixed_positions = _dataset_rows(b3, rows, fixed, converted)
    for split, items in by_split.items():
        with (out_dir / f"{split}.jsonl").open("w", encoding="utf-8") as fh:
            for _, item in sorted(items, key=lambda x: x[0]):
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    with (out_dir / "unresolved.jsonl").open("w", encoding="utf-8") as fh:
        for u in unresolved:
            fh.write(json.dumps(u, ensure_ascii=False) + "\n")
    report = _gate_report(converted)
    (out_dir / "gate_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    summary = {
        "teacher_rows": len(rows),
        "converted_rows": len(converted),
        "unresolved_rows": len(unresolved),
        "unresolved_by_reason": dict(Counter(str(u["reason"]) for u in unresolved)),
        "positions_written": {s: len(v) for s, v in by_split.items()},
        "fixed_rows": len(fixed),
        "fixed_rows_converted": sum(1 for s in converted if s in fixed),
        "fixed_positions_written": fixed_positions,
        "gate": {k: v for k, v in report.items() if k != "failing_rows"},
    }
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return summary


def _gate_report(converted: Mapping[str, Converted]) -> dict[str, Any]:
    subject_all: Counter[str] = Counter()
    other_all: Counter[str] = Counter()
    failing: list[dict[str, Any]] = []
    lines = 0
    for conv in converted.values():
        draft = json.loads(conv.completion)
        lines += sum(len(draft.get(s) or []) for s in fact_anchor.ANCHORED_SECTIONS)
        subject, other = _issue_summary(conv.issues)
        subject_all.update(subject)
        other_all.update(other)
        if subject:
            failing.append(
                {
                    "sha": conv.sha,
                    "issues": [
                        [i.section, i.position, i.kind, i.detail]
                        for i in conv.issues
                        if i.kind in fact_anchor.SUBJECT_ISSUE_KINDS
                    ],
                }
            )
    subject_lines = {(f["sha"], s, p) for f in failing for s, p, _, _ in f["issues"]}
    return {
        "rows": len(converted),
        "lines": lines,
        "rows_pass_subject_gate": len(converted) - len(failing),
        "rows_fail_subject_gate": len(failing),
        "lines_fail_subject_gate": len(subject_lines),
        "subject_issues": dict(subject_all.most_common()),
        "other_anchor_issues": dict(other_all.most_common()),
        "failing_rows": failing,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--b3", type=Path, default=ROOT / "data/mlx/dataset_n20_b3")
    ap.add_argument("--teacher", type=Path, default=ROOT / "data/mlx/n21_teacher/eventnews")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv)
    out = args.out or args.teacher / "v8"
    summary = run(args.b3, args.teacher, out)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
