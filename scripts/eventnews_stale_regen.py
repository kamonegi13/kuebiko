# ruff: noqa: E501  (日本語の文は幅 2 で数えられ長く見える)
"""古くなった事象ニュースの版を一覧する / 作り直す。**既定は dry-run (一覧のみ)**。

規則は ``src/eventnews/stale_regen.py`` (毎時の段 ``EVENTNEWS_STALE_REGEN`` と同じ)。
``--selection-before`` は 1 回限りの追加条件: その時刻より前に作られた版で、本文つきの構成記事が
提示の上限 (``generator.PROMPT_MEMBER_CAP``) を超える事象 — ``EVENTNEWS_SELECT_RECENT=1`` より前は
古い順に選んでいたので、最新の続報がプロンプトに渡っていない (11-28 監査 P5)。本番の旗の変更は
2026-11-27T15:35:43Z (runtime_change_events id 17)。

使い方 (本番コンテナの中で):
    python scripts/eventnews_stale_regen.py                         # 規則の候補を一覧
    python scripts/eventnews_stale_regen.py --selection-before 2026-11-27T15:35:43+00:00
    python scripts/eventnews_stale_regen.py --ids ev-xxx ev-yyy --apply   # 作り直す (版を 1 つ足す)

⚠ ``--apply`` は narrative ティアで生成し、版を足して current_version を進める (現在の版は履歴に残る)。
評価の後に、朝夕のブリーフと深夜帯を避けて流す (CLAUDE.md §7)。
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime, timedelta

sys.path.insert(0, "/app")

from src.config_loader import load_app_config
from src.eventnews import stale_regen
from src.eventnews.generator import PROMPT_MEMBER_CAP
from src.eventnews.runner import generate_pending
from src.storage.run_history import RunHistoryRepository
from src.tools.model_tiers import Step, build_llm_for
from src.ui.services.eventnews_stale_regen import _hydrate, stale_targets


def _selection_stale(
    repo: RunHistoryRepository, before: datetime, days: int
) -> list[tuple[str, int, str]]:
    rows = repo.stale_event_rows(active_since=datetime.now(UTC) - timedelta(days=days))
    return sorted(
        (
            (r.item_id, r.n_members, r.last_reported_at)
            for r in rows
            if r.n_members > PROMPT_MEMBER_CAP
            and datetime.fromisoformat(r.version_generated_at) < before
        ),
        key=lambda t: (-t[1], t[2]),
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selection-before", type=datetime.fromisoformat, default=None)
    ap.add_argument("--days", type=int, default=14, help="最終報道がこの日数以内の事象")
    ap.add_argument("--ids", nargs="*", default=[])
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    repo = RunHistoryRepository()
    targets = stale_targets(repo, datetime.now(UTC))
    print(
        f"規則の候補 (EVENTNEWS_STALE_REGEN、新着 {stale_regen.min_new_members()} 件以上 / alert):"
    )
    for row, why in targets:
        print(f"  {row.item_id} 新着 {row.n_after}/{row.n_members} {','.join(why)}")
    if args.selection_before is not None:
        sel = _selection_stale(repo, args.selection_before, args.days)
        print(
            f"\n選抜が古い順だった版 ({args.selection_before.isoformat()} より前、{len(sel)} 件):"
        )
        for item_id, n, last in sel:
            print(f"  {item_id} 構成 {n} 最終報道 {last[:16]}")
    if not args.apply:
        print("\n(dry-run: 作り直していない。--ids と --apply で実行)")
        return 0
    if not args.ids:
        print("--apply には --ids が要る (一覧を読んでから対象を決める)", file=sys.stderr)
        return 2
    config = load_app_config()
    stats = asyncio.run(
        generate_pending(
            repo,
            _hydrate(repo, list(args.ids)),
            lambda: build_llm_for(Step.EVENT_NEWS, config),
            on_progress=lambda i, n, item_id: print(f"  [{i}/{n}] {item_id}", flush=True),
        )
    )
    print(f"生成 {stats.generated} / 失敗 {stats.failed} / 対象外 {stats.skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
