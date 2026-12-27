"""公開サイトを静的ファイルへ書き出す (Cloudflare Pages 配信用)。

読者を運用者の PC に依存させないための書き出し。**公開 API と同じ関数を呼ぶ** —
静的側に別実装を作ると、片方だけ直したときに公開面の契約 (出典必須・原文を
返さない・high のみ) が静かに破れる。

出力:
    index.json        一覧 (全件。検索・絞り込み・ページングはブラウザ側で行う)
    news/<id>.json    記事ごとの詳細
    map.json          被害国の分布
    vocabularies.json 表示ラベル (公開面が使う語彙のみ)
    meta.json         生成時刻・件数・内容ハッシュ (変化が無ければ配信しない判断に使う)

⚠ **原文と日本語訳は書き出さない**。公開 API がそもそも返さない (public_news.py の
契約) が、静的化で経路が増えるため、書き出し後に検査もする。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import HTTPException  # noqa: E402
from fastapi.encoders import jsonable_encoder  # noqa: E402

from src.export.projection import (  # noqa: E402
    filter_intentional_drops,
    load_allowlist,
    load_drops,
    project,
)
from src.tools.ops_host_guard import (  # noqa: E402
    collect_runtime_ops_hosts,
    find_ops_host_refs,
)
from src.tools.public_stance_guard import scrub_internal_links  # noqa: E402
from src.tools.public_stance_guard import strip_payload as strip_stance  # noqa: E402
from src.ui.api.public_news import (  # noqa: E402
    FEATURED_COUNT,
    PUBLIC_CATEGORIES,
    get_public_map,
    get_public_news,
    list_public_news,
)
from src.ui.api.vocabularies import get_vocabularies  # noqa: E402

#: 一覧 API の 1 ページ上限 (公開 API と同じ値を使い、全件をページングで集める)
_PAGE = 60
#: 一覧に載せる要約の長さ。表示は line-clamp で 2-3 行までなので、全文は要らない
#: (全文を載せると index.json が 1.3 MB になり初回読み込みが重い)。
_TEASER_CHARS = 160
#: 一覧が実際に使うフィールド。citations (360 KB) は詳細側にあれば足りる。
#: ⚠ **allowlist なので、一覧で使う項目を足したらここにも足す** — 足し忘れると
#: 静的配信でだけ静かに欠ける (2026-08-27 に続報バッジで実際に起きた)。
_INDEX_FIELDS = (
    "id",
    "headline",
    "category",
    "published_at",
    "first_reported_at",
    "update_kind",
    "updated_at",
    "follow_up_sources",
)
#: 書き出しに入ってはいけないキー (原文・翻訳・地政学の救済の影の記録が持つ判定の入力)。
#: 万一の経路増加に対する検査。
_FORBIDDEN_KEYS = ("body", "body_ja", "input_text", "prompt_text", "input_json")


def _ids(page: dict[str, Any]) -> set[str]:
    """1 ページ分の id 集合。**全件必要な絞り込みはページングして集める**。"""
    found = {str(item["id"]) for item in page["items"]}
    return found


def _all_ids(**query: Any) -> set[str]:
    found: set[str] = set()
    offset = 0
    while True:
        page = list_public_news(limit=_PAGE, offset=offset, **query)
        batch = _ids(page)
        if not batch:
            return found
        found |= batch
        offset += _PAGE


def _assert_index_fields_present(items: list[dict[str, Any]]) -> None:
    """一覧 API が返すのに ``_INDEX_FIELDS`` が拾っていないキーが無いか検査する。

    allowlist は足し忘れると **静的配信でだけ静かに欠ける** (API では出るので
    気付けない)。ここで落として、書き出す前に気付けるようにする。
    """
    if not items:
        return
    served = set(items[0])
    # 詳細側にあれば足りるもの (意図的に一覧へ載せない) は検査から外す
    detail_only = {"summary", "citations", "generated", "sources", "independent_sources"}
    missing = served - set(_INDEX_FIELDS) - detail_only
    if missing:
        raise SystemExit(
            f"一覧 API の項目が index.json に載っていない: {sorted(missing)}\n"
            "  → _INDEX_FIELDS に足すか、detail_only に明示してください"
        )


def _fetch_all_items() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    offset = 0
    while True:
        page = list_public_news(limit=_PAGE, offset=offset)
        batch = page["items"]
        if not batch:
            return items
        items.extend(batch)
        offset += _PAGE


def _assert_no_publisher_body(payload: Any, where: str) -> None:
    """出版社の本文が混ざっていないこと (§9 の再配布境界)。"""
    if isinstance(payload, dict):
        for key, value in payload.items():
            if key in _FORBIDDEN_KEYS:
                raise SystemExit(f"書き出しに原文が含まれています: {where}.{key}")
            _assert_no_publisher_body(value, f"{where}.{key}")
    elif isinstance(payload, list):
        for i, value in enumerate(payload):
            _assert_no_publisher_body(value, f"{where}[{i}]")


_OPS_HOSTS_CACHE: list[tuple[str, ...]] = []


def _assert_no_ops_host(text: str, where: str) -> None:
    """運用画面のホスト名を載せない (§12、2026-11-20)。実ホストとの完全一致だけで止める。"""
    if not _OPS_HOSTS_CACHE:
        _OPS_HOSTS_CACHE.append(collect_runtime_ops_hosts())
    hosts = _OPS_HOSTS_CACHE[0]
    if hosts and find_ops_host_refs(text, hosts):
        raise SystemExit(f"運用画面のホスト名を書き出そうとした: {where}")


_ALLOW = load_allowlist("public")
_DROPS = load_drops("public")
_DROPPED: Counter[str] = Counter()
_DEFAULT_REPORT_PATH = Path(__file__).resolve().parents[1] / "data" / "export_report_public.json"


def _write_report(report_path: Path, generated_at: str, dropped: dict[str, int]) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = report_path.with_suffix(report_path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(
            {"generated_at": generated_at, "dropped": dropped},
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    tmp.replace(report_path)


def _write(path: Path, payload: Any, family: str) -> int:
    """FastAPI と同じエンコーダを通し、許可木で投影してから書き出す (M6)。"""
    if family not in _ALLOW:
        raise SystemExit(f"許可木に存在しない family: {family}")
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = jsonable_encoder(payload)
    projected = project(encoded, _ALLOW[family], family=family)
    _DROPPED.update(projected.dropped)
    # 運用者の立場の文を落とす (型はローカル層にだけある。出力監査 11-28 P11)
    cleaned, _ = strip_stance(projected.payload)
    cleaned, _ = scrub_internal_links(cleaned)
    text = json.dumps(cleaned, ensure_ascii=False, separators=(",", ":"))
    _assert_no_ops_host(text, path.name)
    path.write_text(text, encoding="utf-8")
    return len(text.encode())


def _fetch_details(items: list[dict[str, Any]]) -> tuple[dict[str, Any], list[str]]:
    """詳細を先に全件引く。詳細が 404 の事象は (一覧と詳細の判定の食い違い) 一覧からも外す。

    1 件の 404 で書き出し全体が落ち、公開面が 45 時間止まった (11-28)。外した id は返して記録する。
    """
    details: dict[str, Any] = {}
    missing: list[str] = []
    for item in items:
        try:
            details[item["id"]] = get_public_news(item["id"])
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            missing.append(item["id"])
    return details, missing


def export(out_dir: Path, *, report_path: Path | None = None) -> dict[str, Any]:
    _DROPPED.clear()
    items = _fetch_all_items()
    _assert_no_publisher_body(items, "index")
    prefetched, missing = _fetch_details(items)
    if missing:
        print(
            f"warning: 詳細が 404 の事象を一覧から外した: {len(missing)} 件 {missing[:5]}",
            file=sys.stderr,
        )
        gone = set(missing)
        items = [i for i in items if i["id"] not in gone]

    if out_dir.exists():
        shutil.rmtree(out_dir)
    # ⚠ **絞り込みの所属は API に決めさせる**。カテゴリ絞り込みは構成記事の分類で
    # 判定される一方、一覧に出る `category` は代表値 (多数決) なので、静的側で
    # `item.category == key` と実装すると結果がずれる。国も同様。
    gone_ids = set(missing)
    by_category = {key: _all_ids(category=key) - gone_ids for key in PUBLIC_CATEGORIES}
    countries = sorted(
        {node["iso"] for node in get_public_map().get("nodes", []) if node.get("iso")}
    )
    by_country = {iso: _all_ids(country=iso) - gone_ids for iso in countries}
    featured = sorted(_ids(list_public_news(limit=FEATURED_COUNT, featured=True)) - gone_ids)

    _assert_index_fields_present(items)
    lean = [
        {
            **{k: item.get(k) for k in _INDEX_FIELDS},
            "summary": (item.get("summary") or "")[:_TEASER_CHARS],
            "cats": [key for key, ids in by_category.items() if item["id"] in ids],
            "countries": [iso for iso, ids in by_country.items() if item["id"] in ids],
        }
        for item in items
    ]
    # 表示名は backend が SSoT (CLAUDE.md §7)。静的配信では語彙 API を読めないので
    # **書き出しに同梱する** — 入れ忘れるとカテゴリのタブが内部 key のまま出る
    # (2026-08-26 実測: vuln / incident_breach が英語で表示された)。
    vocab = get_vocabularies()
    labels: dict[str, str] = {}
    for name in ("category", "category_group"):
        for entry in vocab.get(name, []):
            value, label = entry.get("value"), entry.get("label")
            if isinstance(value, str) and isinstance(label, str):
                labels.setdefault(value, label)
    total = _write(
        out_dir / "index.json",
        {
            "items": lean,
            "categories": list(PUBLIC_CATEGORIES),
            "featured": featured,
            "category_labels": {k: labels[k] for k in PUBLIC_CATEGORIES if k in labels},
        },
        "public:index.json",
    )

    # 検索は生成本文の全体が対象 (repo.search_event_versions と同じ範囲)。一覧に
    # 全文を載せると重いので別ファイルにし、**最初に検索したときだけ**読ませる。
    searchable: dict[str, str] = {}
    details = 0
    for item in items:
        detail = prefetched[item["id"]]
        _assert_no_publisher_body(detail, f"news/{item['id']}")
        total += _write(out_dir / "news" / f"{item['id']}.json", detail, "public:news/{id}")
        details += 1
        parts = [
            detail.get("headline", ""),
            detail.get("bluf", ""),
            *detail.get("key_points", []),
            *[f.get("text", "") for f in detail.get("facts", [])],
            *[f.get("text", "") for f in detail.get("discrepancies", [])],
            *detail.get("unknowns", []),
        ]
        searchable[item["id"]] = " ".join(p for p in parts if p).lower()
    total += _write(out_dir / "search.json", searchable, "public:search.json")

    total += _write(out_dir / "map.json", get_public_map(), "public:map.json")

    # 内容ハッシュ: 変化が無ければ配信しない判断に使う (無駄なデプロイを打たない)
    digest = hashlib.sha256()
    for path in sorted(out_dir.rglob("*.json")):
        if path.name == "meta.json":
            continue
        digest.update(path.read_bytes())
    meta = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "items": len(items),
        "details": details,
        "bytes": total,
        "sha256": digest.hexdigest(),
    }
    _write(out_dir / "meta.json", meta, "public:meta.json")
    unexpected = filter_intentional_drops(_DROPPED, _DROPS)
    for key, count in sorted(unexpected.items()):
        fam, _, rel_path = key.rpartition(":")
        for cand in _ALLOW:
            if key.startswith(f"{cand}:"):
                fam = cand
                rel_path = key[len(cand) + 1 :]
                break
        print(f"export_unknown_key family={fam} path={rel_path} count={count}", file=sys.stderr)
    if report_path is not None:
        _write_report(report_path, str(meta["generated_at"]), unexpected)
    return meta


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="data/public_site", help="書き出し先")
    parser.add_argument(
        "--min-items",
        type=int,
        default=1,
        help="これ未満なら失敗させる (0 件を成功として配信しないため)",
    )
    parser.add_argument(
        "--report",
        default=str(_DEFAULT_REPORT_PATH),
        help="未知キーの報告 JSON 書き出し先 (配信外)",
    )
    args = parser.parse_args()
    meta = export(
        Path(args.out),
        report_path=Path(args.report) if args.report else None,
    )
    # ⚠ **0 件を成功にしない**。DB に繋がらない環境で実行すると SQLite の空 DB に
    # フォールバックし、書き出しは「成功」して**空のサイトが配信される**
    # (2026-08-26 に実際に配信した)。件数で落とすのが唯一の防波堤。
    if meta["items"] < args.min_items:
        raise SystemExit(
            f"書き出しが {meta['items']} 件しかありません (下限 {args.min_items})。"
            " DB に繋がっているか確認してください"
        )
    print(
        f"書き出し: 記事 {meta['items']} 件 / 詳細 {meta['details']} 件 / "
        f"{meta['bytes'] / 1024:.0f} KB / sha256 {meta['sha256'][:12]}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
