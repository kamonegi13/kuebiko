"""投稿直前の重複判定の 2 つの再設計 (dedup_v2 / dedup_strict) の組み合わせの固定材料。

``tests/unit/test_dedup_v2_strict_interaction.py`` が使う。1 本の run を模して、DB に先行の
配信 (配信済み・抑止済み・まとめ・統計) を置き、同じ run の中で記事を順に
``check_pre_post_dedup`` に通す。抑止したら orchestrator と同じく
``DEDUP_ROOT_DELIVERED`` のときだけ同じ run の記憶から外す。

⚠ 旗を全部 0 にした判定 (``BASELINE``) は main 3611bcda (統合前) のコードで生成した値。
``options`` を渡さなければ統合前の署名のまま呼ぶので、このモジュールは統合前のコードでも動く。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.cti.identity_dedup import check_pre_post_dedup
from src.storage.run_history import ArticleRecord, RunHistoryRepository, RunRecord
from src.tools.discord_publisher import BriefingMessage

# 4 件の CVE 群 (Jaccard 0.6 以上で一致する組を作る)
_CVES_A = ["CVE-2026-1001", "CVE-2026-1002", "CVE-2026-1003", "CVE-2026-1004"]
_CVES_A2 = ["CVE-2026-1001", "CVE-2026-1002", "CVE-2026-1003", "CVE-2026-1004", "CVE-2026-1005"]
_CVES_B = ["CVE-2026-2001", "CVE-2026-2002", "CVE-2026-2003"]
_CVES_C = ["CVE-2026-3001", "CVE-2026-3002", "CVE-2026-3003"]


def _seed_one(
    repo: RunHistoryRepository,
    article_id: str,
    *,
    channel: str | None,
    orgs: tuple[str, ...] = (),
    cves: tuple[str, ...] = (),
    dedup_key: str | None = None,
    kind: str | None = None,
    hours_ago: float,
) -> None:
    run_id = repo.start_run(RunRecord(started_at=datetime.now(UTC), pipeline="x", dry_run=False))
    repo.add_article(
        ArticleRecord(
            run_id=run_id,
            article_id=article_id,
            title=f"seeded zq{article_id} alpha",
            url=f"https://example.com/seed/{article_id}",
            status="posted",
            category="breach",
            posted_channel=channel,
            dedup_key=dedup_key,
            created_at=datetime.now(UTC) - timedelta(hours=hours_ago),
        )
    )
    if orgs:
        repo.add_article_entities(article_id, [("victim_org", o) for o in orgs])
    if cves:
        repo.add_article_entities(article_id, [("cve", c) for c in cves])
    if kind:
        repo.set_article_kind(article_id, kind, "test")


def seed(db_path: Path) -> RunHistoryRepository:
    """先行の配信を置いた DB を作る。"""
    repo = RunHistoryRepository(db_path=db_path)
    # 配信済み: 主たる被害組織は法人格つき、2 番目は委託先
    _seed_one(
        repo,
        "p1",
        channel="japan_watch",
        orgs=("Example商事株式会社", "委託先システムズ"),
        dedup_key="k1",
        hours_ago=2,
    )
    # 抑止済み (配信されていない) の根
    _seed_one(repo, "p2", channel=None, orgs=("Beta工業",), dedup_key="k2", hours_ago=3)
    # まとめ記事・統計記事の根
    _seed_one(repo, "p3", channel="watch", orgs=("Gamma銀行",), kind="roundup", hours_ago=4)
    _seed_one(repo, "p4", channel="watch", orgs=("Delta病院",), kind="stats", hours_ago=4)
    # 配信済み: 主たる被害組織は Epsilon
    _seed_one(repo, "p5", channel="alert", orgs=("Epsilon電機",), hours_ago=5)
    # CVE 群: 配信済み / 抑止済み
    _seed_one(repo, "p6", channel="vuln", cves=tuple(_CVES_A), kind="advisory", hours_ago=6)
    _seed_one(repo, "p7", channel=None, cves=tuple(_CVES_B), kind="advisory", hours_ago=6)
    return repo


def _msg(
    word: str,
    *,
    orgs: list[str] | None = None,
    dedup_key: str | None = None,
    iocs: list[str] | None = None,
    category: str = "breach",
) -> BriefingMessage:
    meta: dict[str, Any] = {}
    if orgs is not None:
        meta["victim_orgs"] = orgs
    if dedup_key:
        meta["dedup_key"] = dedup_key
    return BriefingMessage(
        title=f"{word} unique headline {word}",
        importance="medium",
        category=category,
        summary=f"{word} body",
        iocs=iocs or [],
        metadata=meta,
    )


#: (記事 id, メッセージ) の並び。同じ run の中で順に通す。
SEQUENCE: list[tuple[str, BriefingMessage]] = [
    # 法人格の揺れ (v2 で一致、主たる被害組織どうしも一致)
    ("m1", _msg("aardvark", orgs=["Example商事"])),
    # 委託先の名前 (v1 は一致・主たる被害組織では不一致)
    ("m2", _msg("buffalo", orgs=["委託先システムズ"])),
    # 抑止済みの根の dedup_key
    ("m3", _msg("cheetah", dedup_key="k2")),
    # 抑止済みの根の被害組織
    ("m4", _msg("dolphin", orgs=["Beta工業"])),
    # まとめ記事 / 統計記事の根の被害組織
    ("m5", _msg("eagle", orgs=["Gamma銀行"])),
    ("m6", _msg("falcon", orgs=["Delta病院"])),
    # 主たる被害組織が別 (Epsilon は 2 番目)
    ("m7", _msg("gecko", orgs=["Zeta製作所", "Epsilon電機"])),
    # CVE 群: 配信済みの根 / 抑止済みの根
    ("m8", _msg("heron", iocs=_CVES_A2, category="vulnerability")),
    ("m9", _msg("iguana", iocs=_CVES_B, category="vulnerability")),
    # 同じ run の記憶: m10 が通り、m11 (法人格の揺れ・主たる一致)、m12 (2 番目の組織) が続く
    ("m10", _msg("jackal", orgs=["Theta株式会社", "Iota"])),
    ("m11", _msg("koala", orgs=["Theta"])),
    ("m12", _msg("lemur", orgs=["Iota"])),
    # 鍵を登録した後に後段の層で抑止される記事 → 同じ鍵の後続
    ("m13", _msg("mongoose", orgs=["委託先システムズ"], dedup_key="k4")),
    ("m14", _msg("narwhal", dedup_key="k4")),
    # 同じ run の CVE 群: 抑止された記事 (m8 の群) の後続
    ("m15", _msg("ocelot", iocs=_CVES_A, category="vulnerability")),
    # CVE 群を登録した後に victim_org 層で抑止される記事 → 同じ CVE 群の後続
    ("m16", _msg("penguin", orgs=["委託先システムズ"], iocs=_CVES_C)),
    ("m17", _msg("quokka", iocs=_CVES_C, category="vulnerability")),
]


def run_sequence(repo: RunHistoryRepository, options: Any = None) -> list[list[Any]]:
    """``SEQUENCE`` を順に通した判定 [[記事 id, 理由 or None, 根 or None], ...]。"""
    seen_keys: dict[str, str] = {}
    seen_cves: dict[str, str] = {}
    seen_orgs: dict[str, str] = {}
    seen_sets: list[tuple[str, frozenset[str]]] = []
    out: list[list[Any]] = []
    for art_id, msg in SEQUENCE:
        extra: dict[str, Any] = {} if options is None else {"options": options}
        result = check_pre_post_dedup(
            msg=msg,
            art_id=art_id,
            channel="watch",
            dedup_repo=repo,
            article=None,
            cross_channel_seen_keys=seen_keys,
            cross_channel_seen_cves=seen_cves,
            seen_victim_orgs=seen_orgs,
            seen_cve_sets=seen_sets,
            **extra,
        )
        if result is not None and getattr(options, "root_delivered", False):
            from src.cti import dedup_strict

            dedup_strict.forget_roots(seen_keys, art_id)
            dedup_strict.forget_roots(seen_cves, art_id)
            dedup_strict.forget_roots(seen_orgs, art_id)
            dedup_strict.forget_set_roots(seen_sets, art_id)
        out.append(
            [art_id, None, None]
            if result is None
            else [art_id, result.failure_reason, result.prior_article_id]
        )
    return out
