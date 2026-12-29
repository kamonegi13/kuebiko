#!/usr/bin/env python3
"""ソース横断クラスタ統合 (`same_as` / `cluster_id`) CLI (KB-1-05 / C-A)。

使い方:
    uv run python scripts/kb/reconcile_clusters.py --propose
    uv run python scripts/kb/reconcile_clusters.py --apply --strict
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.kb.reconcile import reconcile_clusters_in_conn  # noqa: E402
from src.kb.store import DEFAULT_CURATED_LINKS_PATH  # noqa: E402
from src.storage.db_backend import connect  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="KB ソース横断クラスタ統合 CLI")
    p.add_argument("--links", type=Path, default=DEFAULT_CURATED_LINKS_PATH)
    p.add_argument("--propose", action="store_true", help="未レビュー衝突候補を JSON 出力")
    p.add_argument("--out", type=Path, help="--propose 結果の保存先")
    p.add_argument("--apply", action="store_true", help="same_as と cluster_id を DB へ反映")
    p.add_argument("--strict", action="store_true", help="未レビュー衝突 > 0 なら exit 1")
    args = p.parse_args(argv)

    con = connect()
    rep = reconcile_clusters_in_conn(con, curated_links_path=args.links, apply=args.apply)
    print(
        f"reconcile_clusters: corp_links={rep.corp_links} domain_links={rep.domain_links} "
        f"curated_links={rep.curated_links} updated={rep.updated_clusters} "
        f"unreconciled_collisions={len(rep.unreconciled_collisions)}"
    )
    if args.propose:
        payload = [c.__dict__ for c in rep.unreconciled_collisions]
        txt = json.dumps(payload, ensure_ascii=False, indent=2)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(txt, encoding="utf-8")
            print(f"Wrote {len(payload)} collision candidates -> {args.out}")
        else:
            print(txt)
    if args.strict and rep.unreconciled_collisions:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
