"""ローカル KB 運用診断 CLI (読取専用: `python -m src.kb.cli resolve <name>` / KB-1-05)。"""

from __future__ import annotations

import argparse
import json
from typing import Any

from src.kb.collision import redact_entity_id
from src.kb.models import ResolutionContext
from src.kb.resolver import get_default_resolver


def _format_resolution(res: Any) -> dict[str, Any]:
    ent = res.entity
    return {
        "query": res.query,
        "norm_key": res.norm_key,
        "kind": res.kind,
        "confidence": res.confidence,
        "matched_via": res.matched_via,
        "corroboration": list(res.corroboration),
        "effective_country_iso": res.effective_country_iso,
        "is_local_subsidiary": res.is_local_subsidiary,
        "snapshot_id": res.snapshot_id,
        "entity": (
            {
                "cluster_id": redact_entity_id(ent.cluster_id),
                "entity_ids": [redact_entity_id(x) for x in ent.entity_ids],
                "entity_kind": ent.entity_kind,
                "canonical_name": ent.canonical_name,
                "country_iso": ent.country_iso,
                "sector_canonical": ent.sector_canonical,
                "nisc_sector": ent.nisc_sector,
                "is_critical_infra": ent.is_critical_infra,
                "field_sources": dict(ent.field_sources),
            }
            if ent is not None
            else None
        ),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="ローカル KB 診断 CLI (読取専用)")
    sub = p.add_subparsers(dest="cmd", required=True)
    r_cmd = sub.add_parser("resolve", help="組織名を解決して根拠・棄権理由を表示")
    r_cmd.add_argument("name", help="組織名")
    r_cmd.add_argument("--domain", action="append", default=[], help="記事中ドメインヒント")
    r_cmd.add_argument("--city", action="append", default=[], help="記事中都市/都道府県ヒント")
    r_cmd.add_argument(
        "--pref", action="append", default=[], help="記事中 JIS 都道府県コード (例 13)"
    )

    s_cmd = sub.add_parser("same", help="2 表記の same_entity / related_org 判定")
    s_cmd.add_argument("a")
    s_cmd.add_argument("b")

    args = p.parse_args(argv)
    resolver = get_default_resolver()
    if args.cmd == "resolve":
        ctx = ResolutionContext(
            domains_in_article=tuple(args.domain),
            cities_in_article=tuple(args.city),
            jp_pref_codes=frozenset(args.pref),
        )
        res = resolver.resolve_org(args.name, ctx=ctx)
        print(json.dumps(_format_resolution(res), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "same":
        same, s_reason = resolver.same_entity(args.a, args.b)
        rel, r_reason = resolver.related_org(args.a, args.b)
        print(
            json.dumps(
                {
                    "same_entity": same,
                    "same_reason": s_reason,
                    "related_org": rel,
                    "rel_reason": r_reason,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
