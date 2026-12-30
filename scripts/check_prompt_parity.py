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

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.kb.sft_parity import (  # noqa: E402
    FACT_CARD_HEADER_PREFIX,
    check_kb_fact_card_parity,
)
from src.tools.citation_contract import END_DATA_MARKER  # noqa: E402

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
#: V13 B4 不合格 (-6.5pt / -1.5pt, 盲検 A 15 vs B4 8) のため次回教師再構築まで版 3 維持。
ALLOWED_MISSING: dict[str, tuple[tuple[str, str], ...]] = {
    "judgment_rubric": (
        ("例外", "LM-10: EVENT_DATE_SOURCE_RULE_ONLY=1 のためコードが出所を決定"),
        (
            "article_type",
            "LM-10: V13 B4 不合格 (-6.5pt / 盲検 A 15 vs B4 8) のため版 3 維持・次期教師で統一",
        ),
    ),
}

MIN_STATIC_LINE_CHARS = 18


@dataclass(frozen=True)
class StepParitySpec:
    """IS-13: step ごとの本番固定部・禁止旧文言の検査仕様。"""

    step: str
    slot: str  # "S" or "N"
    task_prefix: str
    required_lines: tuple[str, ...]
    forbidden_lines: tuple[str, ...] = ()
    rubric_key: str | None = None
    template_path: str | None = None
    min_ratio: float = 0.90
    expected_system_text: str | None = None
    note: str = ""


#: IS-13: 教師の固定部が本番の今の prompt と違う 8 step の登録簿。
#: 次回教師再構築時の関門として、各 step で本番の必須固定行と旧版残留行を機械検査する。
IS13_STEP_SPECS: dict[str, StepParitySpec] = {
    "judgment": StepParitySpec(
        step="judgment",
        slot="S",
        task_prefix="[task: judgment]",
        required_lines=(
            "article_type",
            "event_date",
        ),
        rubric_key="judgment_rubric",
        note="DB 版 3 の article_type 定義と event_date 行と一致すること (LM-10 / V13)",
    ),
    "ioc_verify": StepParitySpec(
        step="ioc_verify",
        slot="S",
        task_prefix="[task: ioc_verify]",
        required_lines=("KEEP", "DROP"),
        rubric_key="ioc_llm_verifier_rubric",
        note="本番 rubric 版 1 と教師 (v2 混入) の版を揃えること",
    ),
    "ach": StepParitySpec(
        step="ach",
        slot="S",
        task_prefix="[task: ach]",
        required_lines=(
            "key_assumptions",
            "missing_evidence",
        ),
        rubric_key="ground_incremental_rubric",
        note="本番 rubric 版 7 の固定指示を含み、下書き文を含まないこと",
    ),
    "deep_dive_select": StepParitySpec(
        step="deep_dive_select",
        slot="N",
        task_prefix="[task: deep_dive_select]",
        required_lines=("deep_dive",),
        template_path="prompts/digest/deep_dive_rubric.j2",
        note="DB 版 5 の採点基準と一致し、旧 deep_dive_rubric.j2 固定行を残さないこと",
    ),
    "event_news": StepParitySpec(
        step="event_news",
        slot="N",
        task_prefix="[task: event_news]",
        required_lines=("識別子カタログ",),
        template_path="prompts/eventnews/refine_v9_slim.j2",
        note="本番 refine_v9_slim.j2 の短い識別子注意と一致し、v8 の長い箇条を残さないこと",
    ),
    "synthesis": StepParitySpec(
        step="synthesis",
        slot="N",
        task_prefix="[task: synthesis]",
        required_lines=(
            "pattern_note",
            "entity_note",
            "japan_note",
        ),
        template_path="prompts/synthesis/overall_assessment.j2",
        note="本番の 3 欄分割 (pattern_note/entity_note/japan_note) 形式であること",
    ),
    "translate": StepParitySpec(
        step="translate",
        slot="N",
        task_prefix="[task: translate]",
        required_lines=(),
        forbidden_lines=("識別子スロット",),
        expected_system_text=(
            "あなたは CTI (サイバー脅威インテリジェンス) アナリスト向けの翻訳者です。"
            "指示に従い自然な日本語の見出し 1 行のみを出力してください。"
        ),
        note="TRANSLATE_IDENTIFIER_SLOTS=0・IS-07 (見出し翻訳行の system 文一致) を検査する",
    ),
    "spotlight": StepParitySpec(
        step="spotlight",
        slot="N",
        task_prefix="[task: spotlight]",
        required_lines=("台帳と矛盾させない",),
        template_path="prompts/spotlight/pir_spotlight_staged_v7.j2",
        note="本番の「台帳と矛盾させない」の行を教師に含めること",
    ),
}


@dataclass(frozen=True)
class StepParityReport:
    """IS-13 の 1 step 分の検査結果。"""

    step: str
    slot: str
    task_prefix: str
    row_count: int
    missing_required: tuple[str, ...]
    unexpected_forbidden: tuple[str, ...]
    system_mismatches: int = 0

    @property
    def ok(self) -> bool:
        return (
            self.row_count > 0
            and not self.missing_required
            and not self.unexpected_forbidden
            and self.system_mismatches == 0
        )


def check_step_spec(
    spec: StepParitySpec,
    messages: Sequence[tuple[str, str]],
    *,
    min_ratio: float | None = None,
) -> StepParityReport:
    """1 つの IS-13 step 仕様について教師行を検査する。"""
    ratio = spec.min_ratio if min_ratio is None else min_ratio
    matched = [(s, u) for s, u in messages if spec.task_prefix in u or spec.task_prefix in s]
    n = len(matched)
    if n == 0:
        return StepParityReport(
            step=spec.step,
            slot=spec.slot,
            task_prefix=spec.task_prefix,
            row_count=0,
            missing_required=spec.required_lines,
            unexpected_forbidden=(),
        )
    missing: list[str] = []
    for req in spec.required_lines:
        hits = sum(1 for s, u in matched if req in u or req in s)
        if hits / n < ratio:
            missing.append(req)
    forbidden_hits: list[str] = []
    for forb in spec.forbidden_lines:
        hits = sum(1 for s, u in matched if forb in u or forb in s)
        if hits > 0:
            forbidden_hits.append(forb)
    sys_mismatches = 0
    if spec.expected_system_text is not None:
        # IS-07: 見出し翻訳行 (「自然な日本語 1 行に翻訳」を含む行) があれば system 一致を検査。
        scope = [(s, u) for s, u in matched if "自然な日本語 1 行に翻訳" in u]
        sys_mismatches = sum(1 for s, _ in scope if spec.expected_system_text not in s)
    return StepParityReport(
        step=spec.step,
        slot=spec.slot,
        task_prefix=spec.task_prefix,
        row_count=n,
        missing_required=tuple(missing),
        unexpected_forbidden=tuple(forbidden_hits),
        system_mismatches=sys_mismatches,
    )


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
    p.add_argument(
        "--steps",
        action="store_true",
        help="Also run IS-13 per-step fixed-frame checks (8 steps)",
    )
    p.add_argument(
        "--step-only",
        action="append",
        default=[],
        help="Restrict --steps check to specific step name(s)",
    )
    p.add_argument(
        "--kb-fact-card",
        action="store_true",
        help="Run KB-4-03 Stage 2 fact card teacher parity checks",
    )
    p.add_argument(
        "--kb-manifest",
        default=None,
        help="Path to sft_manifest.json pinning kb_snapshot_id and KB-4-03 ratios",
    )
    p.add_argument(
        "--check-layout",
        action="store_true",
        help="Check WF-1-04 5-Slot STATIC_FIRST layout invariants (no KB prefix before policy)",
    )
    return p


def check_static_first_layout(messages: Sequence[tuple[str | None, str]]) -> list[str]:
    """WF-1-04: 5-Slot STATIC_FIRST 教師データの配置不変条件を検査する。

    - KB 事実カードが user 先頭 (または [task: ...] 直後) に前置されていないこと (H-7)。
    - END_DATA_MARKER を含む行では、マーカーの前に空でない静的 Policy が存在すること。
    """
    violations: list[str] = []
    for idx, (_sys, user) in enumerate(messages):
        body = user.lstrip()
        if body.startswith("[task:"):
            nl = body.find("\n")
            body = body[nl + 1 :].lstrip() if nl >= 0 else ""
        if body.startswith(FACT_CARD_HEADER_PREFIX):
            violations.append(f"row[{idx}]: KB fact card must not be placed as prefix (H-7)")
        if END_DATA_MARKER in body:
            before_marker = body.split(END_DATA_MARKER, 1)[0].strip()
            if not before_marker:
                violations.append(f"row[{idx}]: empty content before END_DATA_MARKER")
    return violations


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    train_paths = [Path(p) for p in args.train]
    messages = load_train_messages(train_paths)
    rubric_overrides = _parse_kv(args.rubric_json)
    task_ratios = dict(DEFAULT_TASK_RATIOS)
    for k, v in _parse_kv(args.task_ratio).items():
        task_ratios[k] = float(v)

    exit_code = 0
    if args.check_layout:
        layout_violations = check_static_first_layout(messages)
        print(
            f"layout_static_first (rows={len(messages)}): "
            + ("OK" if not layout_violations else f"FAIL ({len(layout_violations)} violations)")
        )
        for v in layout_violations[:20]:
            print(f"  LAYOUT_VIOLATION: {v}")
        if layout_violations:
            exit_code = 1
        if (
            not args.kb_fact_card
            and not args.kb_manifest
            and not args.steps
            and not args.step_only
            and not args.only
            and not args.rubric_json
        ):
            return exit_code

    has_fact_card_rows = any(FACT_CARD_HEADER_PREFIX in u for _, u in messages)
    if args.kb_fact_card or args.kb_manifest or has_fact_card_rows:
        manifest_obj: dict[str, Any] | None = None
        if args.kb_manifest:
            manifest_obj = json.loads(Path(args.kb_manifest).read_text(encoding="utf-8"))
        kb_rep = check_kb_fact_card_parity(messages, manifest=manifest_obj)
        print(
            f"kb_fact_card (rows={kb_rep.inspected_rows}, cards={kb_rep.card_rows}, "
            f"empty={kb_rep.empty_card_rows} [{kb_rep.empty_card_ratio:.1%}]): "
            + ("OK" if kb_rep.ok else "FAIL")
        )
        for v in kb_rep.violations:
            print(f"  KB_VIOLATION: {v}")
        if not kb_rep.ok:
            exit_code = 1
        if (
            (args.kb_fact_card or args.kb_manifest)
            and not args.steps
            and not args.step_only
            and not args.only
            and not args.rubric_json
        ):
            return exit_code

    if args.steps or args.step_only:
        step_names = list(args.step_only) if args.step_only else list(IS13_STEP_SPECS)
        for name in step_names:
            if name not in IS13_STEP_SPECS:
                print(f"ERROR unknown step: {name}", file=sys.stderr)
                return 2
            spec = IS13_STEP_SPECS[name]
            srep = check_step_spec(spec, messages)
            print(
                f"step:{srep.step} [{srep.slot}] ({srep.task_prefix}, rows={srep.row_count}): "
                + ("OK" if srep.ok else "FAIL")
            )
            for req in srep.missing_required:
                print(f"  MISSING_REQUIRED: {req}")
            for forb in srep.unexpected_forbidden:
                print(f"  UNEXPECTED_FORBIDDEN: {forb}")
            if not srep.ok:
                exit_code = 1
        if not args.only and not args.rubric_json:
            return exit_code

    selected_keys = list(args.only) if args.only else list(RUBRIC_TARGETS)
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
