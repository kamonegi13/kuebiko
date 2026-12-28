#!/usr/bin/env python3
"""本番の rubric / prompt と教師データ (train.jsonl) の入力一致を検査する (LM-10 / IS-07 / IS-09)。

使い方:
    uv run python scripts/check_prompt_parity.py --train data/mlx/dataset_s27_rb8_det28c/train.jsonl
    uv run python scripts/check_prompt_parity.py \
        --train train.jsonl --rubric-json judgment_rubric=rubric.json

検査項目:
1. 各 rubric の静的テキスト行 (strip 後 18 字以上、Jinja 括弧 `{` / `{#` / `{%` を含まない) が、
   対応する `[task: <name>]` を持つ教師行の user 文に ``--min-ratio`` (既定 0.90、triage は 0.05)
   以上の割合で含まれているか。
2. 課題の印 (`[task: ...]`) の位置 (system / user) と system 文の有無の一貫性 (IS-07 / IS-09)。
3. 許可リスト (``ALLOWED_MISSING``) に理由つきで登録された既知差分以外は欠けとして報告し、
   1 件でも欠け・対象行 0 件があれば終了コード 1 を返す。
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: rubric key -> (prompt_id, task_prefix)
RUBRIC_TARGETS: dict[str, tuple[str, str]] = {
    "summarizer_rubric": ("summarizer", "[task: summary]"),
    "judgment_rubric": ("judgment_classifier", "[task: judgment]"),
    "triage_rubric": ("article_triage", "[task: triage]"),
    "ground_ach_rubric": ("ground_ach", "[task: ach]"),
    "ground_incremental_rubric": ("ground_incremental", "[task: ach]"),
    "ioc_llm_verifier_rubric": ("ioc_llm_verifier", "[task: ioc_verify]"),
}

#: 既定の課題別最小一致率 (triage は条件つき節があるため 0.05)。
DEFAULT_TASK_RATIOS: dict[str, float] = {
    "triage": 0.05,
}

#: 既知の差分 (再学習まで許可する行の部分一致 -> 理由)。
#: LM-10: judgment_rubric v3 の 7 行 (article_type 定義と event_date 例外 3 種) は
#: V13 の腕 B4 判定または次回教師再構築まで許可する。
ALLOWED_MISSING: dict[str, tuple[tuple[str, str], ...]] = {
    "judgment_rubric": (
        ("例外", "LM-10: EVENT_DATE_SOURCE_RULE_ONLY=1 のためコードが出所を決定"),
        ("article_type", "LM-10: 版 4 の適用は V13 (束 4-12) の結果で判断"),
    ),
}

MIN_STATIC_LINE_CHARS = 18


@dataclass(frozen=True)
class ParityReport:
    """1 rubric / step の一致検査結果。"""

    key: str
    task_prefix: str
    row_count: int
    total_lines: int
    matched_lines: int
    missing_lines: tuple[str, ...]
    allowed_missing: tuple[str, ...]
    system_warnings: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return self.row_count > 0 and not self.missing_lines and not self.system_warnings


def extract_strings(obj: Any) -> list[str]:
    """rubric JSON (dict/list/str) から本文テキストを再帰的に取り出す。"""
    out: list[str] = []
    if isinstance(obj, str):
        out.append(obj)
    elif isinstance(obj, Mapping):
        for k, v in obj.items():
            if k in ("schema_version", "id", "key", "prompt_id", "kind", "version"):
                continue
            out.extend(extract_strings(v))
    elif isinstance(obj, Sequence) and not isinstance(obj, (bytes, bytearray)):
        for item in obj:
            out.extend(extract_strings(item))
    return out


def static_lines_from_text(texts: Iterable[str]) -> list[str]:
    """本文から静的な行 (18 字以上・`{` / `{#` / `{%` を含まない) を重複除去して返す。"""
    seen: set[str] = set()
    lines: list[str] = []
    for chunk in texts:
        for raw in chunk.splitlines():
            s = raw.strip()
            if len(s) < MIN_STATIC_LINE_CHARS:
                continue
            if "{" in s or "{#" in s or "{%" in s:
                continue
            if s not in seen:
                seen.add(s)
                lines.append(s)
    return lines


def load_train_messages(paths: Sequence[Path]) -> list[tuple[str, str]]:
    """train.jsonl 群から ``(system_text, user_text)`` の一覧を読む。"""
    rows: list[tuple[str, str]] = []
    for path in paths:
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                msgs = obj.get("messages")
                if not isinstance(msgs, list):
                    continue
                sys_parts = [str(m.get("content") or "") for m in msgs if m.get("role") == "system"]
                usr_parts = [str(m.get("content") or "") for m in msgs if m.get("role") == "user"]
                rows.append(("\n".join(sys_parts), "\n".join(usr_parts)))
    return rows


def check_task_parity(
    *,
    key: str,
    task_prefix: str,
    static_lines: Sequence[str],
    messages: Sequence[tuple[str, str]],
    min_ratio: float = 0.90,
    allowed_patterns: Sequence[tuple[str, str]] = (),
    expect_system: bool | None = None,
    expected_prefix_role: str = "user",
) -> ParityReport:
    """1 つの課題について静的ラインの一致率と system/印の位置を検査する。"""
    matched_msgs = [
        (sys_txt, usr_txt)
        for sys_txt, usr_txt in messages
        if task_prefix in usr_txt or task_prefix in sys_txt
    ]
    n = len(matched_msgs)
    if n == 0:
        return ParityReport(
            key=key,
            task_prefix=task_prefix,
            row_count=0,
            total_lines=len(static_lines),
            matched_lines=0,
            missing_lines=(),
            allowed_missing=(),
        )

    sys_warnings: list[str] = []
    if expected_prefix_role == "user":
        wrong_pos = sum(1 for s, u in matched_msgs if task_prefix in s and task_prefix not in u)
        if wrong_pos > 0:
            sys_warnings.append(
                f"task prefix {task_prefix} placed in system instead of user ({wrong_pos}/{n})"
            )
    if expect_system is True:
        no_sys = sum(1 for s, _ in matched_msgs if not s.strip())
        if no_sys > 0:
            sys_warnings.append(f"missing expected system prompt ({no_sys}/{n})")
    elif expect_system is False:
        has_sys = sum(1 for s, _ in matched_msgs if s.strip())
        if has_sys > 0:
            sys_warnings.append(f"unexpected system prompt present ({has_sys}/{n})")

    missing: list[str] = []
    allowed: list[str] = []
    matched_count = 0
    for line in static_lines:
        hits = sum(1 for _, usr in matched_msgs if line in usr)
        if hits / n >= min_ratio:
            matched_count += 1
        elif any(pat in line for pat, _ in allowed_patterns):
            allowed.append(line)
        else:
            missing.append(line)

    return ParityReport(
        key=key,
        task_prefix=task_prefix,
        row_count=n,
        total_lines=len(static_lines),
        matched_lines=matched_count,
        missing_lines=tuple(missing),
        allowed_missing=tuple(allowed),
        system_warnings=tuple(sys_warnings),
    )


def fetch_rubric_from_api(api_base: str, prompt_id: str) -> Any | None:
    url = f"{api_base.rstrip('/')}/api/v1/prompts/{prompt_id}/blocks"
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:  # noqa: S310
            if resp.status != 200:
                return None
            payload = json.loads(resp.read().decode("utf-8"))
            return payload.get("rubric") if isinstance(payload, dict) else payload
    except (urllib.error.URLError, OSError, ValueError):
        return None


def _parse_kv(items: Sequence[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise ValueError(f"expected key=value, got: {item}")
        k, v = item.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Check prompt/rubric parity against training JSONL.")
    p.add_argument(
        "--train", action="append", required=True, help="Path to train.jsonl (repeatable)"
    )
    p.add_argument(
        "--min-ratio", type=float, default=0.90, help="Minimum fraction of rows matching"
    )
    p.add_argument("--api", default="http://127.0.0.1:8001", help="Local kuebiko API base URL")
    p.add_argument(
        "--rubric-json",
        action="append",
        default=[],
        help="Override rubric source: <rubric_key>=<json_file>",
    )
    p.add_argument(
        "--task-ratio",
        action="append",
        default=[],
        help="Override min-ratio per task: <task_name>=<ratio> (default: triage=0.05)",
    )
    p.add_argument(
        "--only",
        action="append",
        default=[],
        help="Restrict check to specific rubric_key(s)",
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    train_paths = [Path(p) for p in args.train]
    messages = load_train_messages(train_paths)
    rubric_overrides = _parse_kv(args.rubric_json)
    task_ratios = dict(DEFAULT_TASK_RATIOS)
    for k, v in _parse_kv(args.task_ratio).items():
        task_ratios[k] = float(v)

    selected_keys = list(args.only) if args.only else list(RUBRIC_TARGETS)
    exit_code = 0
    for key in selected_keys:
        if key not in RUBRIC_TARGETS:
            print(f"ERROR unknown rubric key: {key}", file=sys.stderr)
            return 2
        prompt_id, prefix = RUBRIC_TARGETS[key]
        if key in rubric_overrides:
            rubric_obj = json.loads(Path(rubric_overrides[key]).read_text(encoding="utf-8"))
        else:
            rubric_obj = fetch_rubric_from_api(args.api, prompt_id)
            if rubric_obj is None:
                print(f"SKIP {key}: failed to fetch from {args.api} (use --rubric-json)")
                continue
        static_lines = static_lines_from_text(extract_strings(rubric_obj))
        task_name = prefix.removeprefix("[task:").removesuffix("]").strip()
        ratio = task_ratios.get(task_name, float(args.min_ratio))
        report = check_task_parity(
            key=key,
            task_prefix=prefix,
            static_lines=static_lines,
            messages=messages,
            min_ratio=ratio,
            allowed_patterns=ALLOWED_MISSING.get(key, ()),
        )
        print(
            f"{report.key} ({report.task_prefix}, rows={report.row_count}): "
            f"{report.matched_lines}/{report.total_lines} matched"
            + (f", {len(report.allowed_missing)} allowed" if report.allowed_missing else "")
            + (f", {len(report.missing_lines)} MISSING" if report.missing_lines else "")
        )
        for line in report.missing_lines:
            print(f"  MISSING: {line[:40]}")
        for warn in report.system_warnings:
            print(f"  WARN: {warn}")
        if not report.ok:
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
