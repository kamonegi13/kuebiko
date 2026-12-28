"""actor entity 残骸掃除の運用バッチ (幽霊アクター監査 2026-08-06 / CT-05)。

ロジック本体は src/ui/services/entity_retro_cleanup.py (辞書編集フックと共有)。
本スクリプトは全 actor 一括または ``--actor-id`` 指定の CLI ラッパで、既定は dry-run。

実行 (コンテナ内で):
    docker exec kuebiko python scripts/cleanup_stale_actor_entities.py --actor-id sandworm
    docker exec kuebiko python scripts/cleanup_stale_actor_entities.py --actor-id sandworm --apply
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from src.storage.run_history import RunHistoryRepository
from src.ui.services.entity_retro_cleanup import RetroCleanupStats, cleanup_stale_actor_entities


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="現行辞書で照合できない actor entity 行を掃除する")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="実際に削除を実行する (未指定時は dry-run)",
    )
    parser.add_argument(
        "--actor-id",
        action="append",
        dest="actor_ids",
        default=[],
        help="対象の actor id (複数指定可。未指定時は全 actor)",
    )
    return parser


def run_cli(
    argv: Sequence[str] | None = None,
    *,
    repo: RunHistoryRepository | None = None,
) -> RetroCleanupStats:
    args = _build_parser().parse_args(argv)
    target_repo = (
        repo if repo is not None else RunHistoryRepository(db_path=Path("/app/data/run_history.db"))
    )
    actor_ids = [a.strip() for a in args.actor_ids if a.strip()] or None
    stats = cleanup_stale_actor_entities(
        target_repo,
        actor_ids=actor_ids,
        apply=args.apply,
    )

    print(f"対象 (article, actor) 対: {stats.checked}")
    print(f"  照合成立 (維持): {stats.kept_matched}")
    print(f"  構造化ソース由来 (維持): {stats.kept_structured}")
    print(f"  本文なし・検証不能 (維持): {stats.kept_unverifiable}")
    print(f"  削除候補: {len(stats.delete_candidates)}")
    print("\n削除候補の actor 別内訳:")
    for actor, n in sorted(stats.deleted_by_actor.items(), key=lambda x: -x[1])[:30]:
        print(f"  {actor:24s} {n}")
    sample_limit = len(stats.delete_candidates) if actor_ids else 15
    print(f"\n削除候補サンプル (先頭 {sample_limit}):")
    for aid, val, reason in stats.delete_candidates[:sample_limit]:
        print(f"  [{val}] {reason} {aid}")

    if args.apply:
        print(f"\n削除完了: {stats.deleted} 行")
    else:
        print("\n(dry-run: 削除していません。--apply で実行)")
    return stats


def main() -> None:
    run_cli()


if __name__ == "__main__":
    main()
