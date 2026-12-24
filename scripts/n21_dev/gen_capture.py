"""n21 dev 用: gen_arm.py と同じ生成に、関門の前の生の出力と行ごとの判定を足して保存する。

    python scripts/n21_dev/gen_capture.py <step> <model> <arm_flags> <run_no>
    (引数は gen_arm.py と同じ)

事象ニュース (eventnews) の各行に次の欄を足す (scripts/n20_e1 は無改変。EVAL-N20 の出力は不変):

- ``raw_anchored``: 関門 (apply_anchor_gate drop=True) に渡した AnchoredEventNewsDraft の生の出力
  (dict。facts / discrepancies / caveats の各行に text・source_index・section・anchor)。
  hedge の書き直しがあれば採用された側。生成が関門に届かなかった入力は None。
- ``anchor_gate_lines``: 3 欄の各行の判定 [{section, position, kept, kinds[]}]
  (kinds は anchor_length / anchor_not_found / hedge_dropped / number_unsupported)。

帰属の関門の採点 (scripts/eval_eventnews_entity_gate.py) は raw_anchored から
オフラインで近さまで測る。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

ROOT = Path("/app") if Path("/app/src").exists() else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.n20_e1 import gen_arm  # noqa: E402

_LAST: dict[str, Any] = {}


def line_decisions(draft: Any, issues: Any) -> list[dict[str, Any]]:
    """行ごとの判定 (kept = 違反なし)。"""
    from src.eventnews import fact_anchor

    by_line: dict[tuple[str, int], list[str]] = {}
    for i in issues:
        by_line.setdefault((i.section, i.position), []).append(i.kind)
    out = []
    for section in fact_anchor.ANCHORED_SECTIONS:
        for pos in range(len(getattr(draft, section))):
            kinds = by_line.get((section, pos), [])
            out.append({"section": section, "position": pos, "kept": not kinds, "kinds": kinds})
    return out


def install(fact_anchor: Any, orig_one: Any) -> Any:
    """apply_anchor_gate (drop=True) の入出力を覚え、gen_arm.one の結果へ足す。"""
    real = fact_anchor.apply_anchor_gate

    def spy(draft: Any, texts: Any, *, drop: bool, **kw: Any) -> Any:
        # v8 (feat/eventnews-v8-subject の src) は entity_gate / subject_gate も渡す
        result = real(draft, texts, drop=drop, **kw)
        if drop:
            _LAST["raw"] = draft
            _LAST["issues"] = result.issues
        return result

    fact_anchor.apply_anchor_gate = spy

    async def one(step: str, row: dict[str, Any], llm: Any, flag_on: bool) -> Any:
        _LAST.clear()
        rec = await orig_one(step, row, llm, flag_on)
        if rec is None or step != "eventnews":
            return rec
        raw = _LAST.get("raw")
        rec["raw_anchored"] = None if raw is None else raw.model_dump()
        rec["anchor_gate_lines"] = (
            None if raw is None else line_decisions(raw, _LAST.get("issues", ()))
        )
        return rec

    return one


if __name__ == "__main__":
    if len(sys.argv) != 5:
        print(__doc__)
        sys.exit(2)
    from src.eventnews import fact_anchor

    gen_arm.one = install(fact_anchor, gen_arm.one)
    sys.exit(asyncio.run(gen_arm.run(sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]))))
