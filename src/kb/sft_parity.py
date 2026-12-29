"""Stage 2 次期 SFT 教師生成の KB 事実カード一致・スナップショット固定契約 (KB-4-03 / H14)。

設計契約 (05_detail_stage2_sft_and_eval.md §2.3):
- 凍結スナップショット (`snapshot_id` + `combined_sha256` + `archive_path`) を
  `sft_manifest.json` にピン留めする。
- 教師生成でも本番同一の `render_fact_card_for_mentions()` を呼び、
  `local:` 漏えいを 0 件に固定する (M-a)。
- 過依存・幻覚防止の必須比率:
  - 空カード例: >= 30%
  - 本文優先反例: 5〜10%
  - 無関係言及混入例: 5〜10%
- `article_kb_provenance` に記録された KB 補完列 (`reverted_at IS NULL`) を
  正解ラベル (gold) に使わない (H14)。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.kb.fact_card import (
    FACT_CARD_HEADER,
    MAX_FACT_CARD_CHARS,
    MAX_FACT_CARD_ENTITIES,
    render_fact_card_for_mentions,
)
from src.kb.models import ResolutionContext

if TYPE_CHECKING:
    from src.kb.resolver import KnowledgeResolver

SFT_MIN_EMPTY_CARD_RATIO = 0.30
SFT_MIN_COUNTEREXAMPLE_RATIO = 0.05
SFT_MAX_COUNTEREXAMPLE_RATIO = 0.10
SFT_MIN_UNRELATED_RATIO = 0.05
SFT_MAX_UNRELATED_RATIO = 0.10

#: Stage 2 第 1 波の対象 5 step (KB-4-02 パイロット結果で全 step を次期 SFT へ送付)。
KB_FACT_CARD_SFT_STEPS: tuple[str, ...] = (
    "severity_axes",
    "judgment",
    "event_news",
    "synthesis",
    "pir_llm_judge",
)

#: 事実カード開始の検出プレフィクス (ヘッダ文言のドリフト検知用)。
FACT_CARD_HEADER_PREFIX = "[参考: 確認済み基本情報"

#: M-a: local_override ID が教師テキストへ漏れていないか検査する正規表現。
LOCAL_ENTITY_LEAK_RE = re.compile(r"\blocal:[A-Za-z0-9_.:-]+\b")

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class KBFactCardParityReport:
    """次期 SFT 教師データに対する KB 事実カード契約の検査結果。"""

    inspected_rows: int
    card_rows: int
    empty_card_rows: int
    violations: tuple[str, ...]

    @property
    def empty_card_ratio(self) -> float:
        if self.inspected_rows <= 0:
            return 0.0
        return self.empty_card_rows / self.inspected_rows

    @property
    def ok(self) -> bool:
        return not self.violations


def inject_fact_card_for_teacher(
    user_prompt: str,
    resolver: KnowledgeResolver,
    *,
    orgs: Sequence[str] = (),
    products: Sequence[str] = (),
    context: ResolutionContext | None = None,
    drop_card: bool = False,
) -> str:
    """次期 SFT 教師生成用に本番同一 `render_fact_card_for_mentions()` でカードを前置する。

    `drop_card=True` (空カード 30% 以上枠) またはカードが空のときは `user_prompt` をそのまま返す。
    """
    if drop_card:
        return user_prompt
    card = render_fact_card_for_mentions(
        resolver,
        orgs=orgs,
        products=products,
        context=context,
    )
    if not card:
        return user_prompt
    return f"{card}\n\n{user_prompt}"


def filter_non_kb_provenance_gold_ids(
    con: Any,
    article_ids: Sequence[str],
    *,
    target_fields: Sequence[str] = ("victim_country_iso", "victim_sector_canonical"),
) -> set[str]:
    """`article_kb_provenance` で KB 補完された記事 ID 集合を返す (H14 循環汚染防止)。

    返された ID は、当該列を SFT 正解ラベル (gold) に使うデータセットから除外する必要がある。
    表が存在しないテスト環境では空集合を返す。
    """
    unique_ids = [aid for aid in dict.fromkeys(article_ids) if aid]
    fields = [f for f in dict.fromkeys(target_fields) if f]
    if not unique_ids or not fields:
        return set()
    ph_ids = ",".join("?" for _ in unique_ids)
    ph_fields = ",".join("?" for _ in fields)
    sql = (
        "SELECT DISTINCT article_id FROM article_kb_provenance "
        f"WHERE reverted_at IS NULL AND article_id IN ({ph_ids}) "
        f"AND field_name IN ({ph_fields})"
    )
    try:
        rows = con.execute(sql, [*unique_ids, *fields]).fetchall()
    except Exception:
        return set()
    return {str(row[0]) for row in rows if row and row[0]}


def build_kb_sft_manifest(
    *,
    snapshot_id: str,
    combined_sha256: str,
    archive_path: str,
    steps: Sequence[str],
    total_rows: int,
    empty_card_rows: int,
    counterexample_rows: int,
    unrelated_mention_rows: int,
    kb_provenance_gold_excluded: bool = True,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """`sft_manifest.json` へ書き出す KB スナップショット固定・比率記録を生成する。"""
    denom = max(total_rows, 1)
    payload: dict[str, Any] = {
        "schema_version": 1,
        "kb_snapshot_id": snapshot_id,
        "kb_snapshot_sha256": combined_sha256,
        "kb_archive_path": archive_path,
        "kb_fact_card_header": FACT_CARD_HEADER,
        "kb_fact_card_max_chars": MAX_FACT_CARD_CHARS,
        "kb_fact_card_max_entities": MAX_FACT_CARD_ENTITIES,
        "kb_fact_card_steps": list(steps),
        "kb_provenance_gold_excluded": kb_provenance_gold_excluded,
        "total_rows": total_rows,
        "empty_card_rows": empty_card_rows,
        "empty_card_ratio": round(empty_card_rows / denom, 4),
        "counterexample_rows": counterexample_rows,
        "counterexample_ratio": round(counterexample_rows / denom, 4),
        "unrelated_mention_rows": unrelated_mention_rows,
        "unrelated_mention_ratio": round(unrelated_mention_rows / denom, 4),
    }
    if extra:
        payload.update(extra)
    return payload


def validate_kb_sft_manifest(
    manifest: Mapping[str, Any],
    *,
    require_archive_exists: bool = False,
) -> list[str]:
    """`sft_manifest.json` の KB 契約項目 (H14) を検証し、違反一覧を返す。"""
    errors: list[str] = []
    snap_id = str(manifest.get("kb_snapshot_id") or "").strip()
    if not snap_id:
        errors.append("manifest missing non-empty kb_snapshot_id")

    sha = str(manifest.get("kb_snapshot_sha256") or "").strip().lower()
    if not _SHA256_RE.match(sha):
        errors.append("manifest kb_snapshot_sha256 must be 64-char hex sha256")

    archive_path = str(manifest.get("kb_archive_path") or "").strip()
    if not archive_path:
        errors.append("manifest missing non-empty kb_archive_path")
    elif require_archive_exists and not Path(archive_path).is_file():
        errors.append(f"manifest kb_archive_path not found: {archive_path}")

    header = manifest.get("kb_fact_card_header")
    if header != FACT_CARD_HEADER:
        errors.append("manifest kb_fact_card_header does not match production FACT_CARD_HEADER")

    steps = manifest.get("kb_fact_card_steps")
    if not isinstance(steps, list) or not steps:
        errors.append("manifest kb_fact_card_steps must be a non-empty list")
    else:
        unknown = [str(s) for s in steps if str(s) not in KB_FACT_CARD_SFT_STEPS]
        if unknown:
            errors.append(f"manifest kb_fact_card_steps contains unknown step(s): {unknown}")

    if manifest.get("kb_provenance_gold_excluded") is not True:
        errors.append("manifest must set kb_provenance_gold_excluded=true (H14)")

    empty_ratio = manifest.get("empty_card_ratio")
    if not isinstance(empty_ratio, (int, float)) or empty_ratio < SFT_MIN_EMPTY_CARD_RATIO:
        errors.append(
            f"manifest empty_card_ratio ({empty_ratio}) < required {SFT_MIN_EMPTY_CARD_RATIO:.2f}"
        )

    cx_ratio = manifest.get("counterexample_ratio")
    if not isinstance(cx_ratio, (int, float)) or not (
        SFT_MIN_COUNTEREXAMPLE_RATIO <= cx_ratio <= SFT_MAX_COUNTEREXAMPLE_RATIO
    ):
        errors.append(
            f"manifest counterexample_ratio ({cx_ratio}) outside "
            f"[{SFT_MIN_COUNTEREXAMPLE_RATIO:.2f}, {SFT_MAX_COUNTEREXAMPLE_RATIO:.2f}]"
        )

    unrel_ratio = manifest.get("unrelated_mention_ratio")
    if not isinstance(unrel_ratio, (int, float)) or not (
        SFT_MIN_UNRELATED_RATIO <= unrel_ratio <= SFT_MAX_UNRELATED_RATIO
    ):
        errors.append(
            f"manifest unrelated_mention_ratio ({unrel_ratio}) outside "
            f"[{SFT_MIN_UNRELATED_RATIO:.2f}, {SFT_MAX_UNRELATED_RATIO:.2f}]"
        )

    return errors


def _extract_fact_card_block(text: str) -> tuple[str, list[str]] | None:
    """テキスト内に含まれる事実カードのヘッダ行と箇条書き行を抽出する。"""
    lines = text.splitlines()
    for idx, line in enumerate(lines):
        if line.startswith(FACT_CARD_HEADER_PREFIX):
            items: list[str] = []
            for tail in lines[idx + 1 :]:
                if tail.startswith("- "):
                    items.append(tail)
                else:
                    break
            return line, items
    return None


def check_kb_fact_card_parity(
    messages: Sequence[tuple[str, str]],
    *,
    manifest: Mapping[str, Any] | None = None,
    step_prefixes: Sequence[str] = (),
    require_archive_exists: bool = False,
) -> KBFactCardParityReport:
    """教師行群 (system, user) と任意の `sft_manifest.json` の KB 事実カード契約を検査する。"""
    if step_prefixes:
        scoped = [
            (s, u) for s, u in messages if any(pref in u or pref in s for pref in step_prefixes)
        ]
    else:
        scoped = list(messages)

    violations: list[str] = []
    if manifest is not None:
        violations.extend(
            validate_kb_sft_manifest(manifest, require_archive_exists=require_archive_exists)
        )

    card_rows = 0
    empty_card_rows = 0
    for idx, (sys_txt, usr_txt) in enumerate(scoped):
        if LOCAL_ENTITY_LEAK_RE.search(sys_txt) or LOCAL_ENTITY_LEAK_RE.search(usr_txt):
            violations.append(f"row[{idx}]: forbidden local: entity ID leaked into teacher message")

        extracted = _extract_fact_card_block(usr_txt)
        if extracted is None:
            empty_card_rows += 1
            continue

        card_rows += 1
        header_line, item_lines = extracted
        if header_line != FACT_CARD_HEADER:
            violations.append(
                f"row[{idx}]: fact card header drift (expected exact production FACT_CARD_HEADER)"
            )
        if not item_lines:
            violations.append(f"row[{idx}]: fact card header emitted with 0 entity lines")
        if len(item_lines) > MAX_FACT_CARD_ENTITIES:
            violations.append(
                f"row[{idx}]: fact card has {len(item_lines)} lines > max {MAX_FACT_CARD_ENTITIES}"
            )
        block_text = header_line + ("\n" + "\n".join(item_lines) if item_lines else "")
        if len(block_text) > MAX_FACT_CARD_CHARS:
            violations.append(
                f"row[{idx}]: fact card length {len(block_text)} > max {MAX_FACT_CARD_CHARS}"
            )

    inspected = len(scoped)
    if inspected == 0 and manifest is not None:
        violations.append("no teacher rows matched for KB fact card parity check")
    elif card_rows > 0:
        ratio = empty_card_rows / inspected
        if ratio < SFT_MIN_EMPTY_CARD_RATIO:
            violations.append(
                f"empty_card_ratio {ratio:.3f} ({empty_card_rows}/{inspected}) "
                f"< required {SFT_MIN_EMPTY_CARD_RATIO:.2f}"
            )
    elif manifest is not None:
        violations.append("manifest specified KB fact cards but 0 rows contained FACT_CARD_HEADER")

    return KBFactCardParityReport(
        inspected_rows=inspected,
        card_rows=card_rows,
        empty_card_rows=empty_card_rows,
        violations=tuple(violations),
    )
