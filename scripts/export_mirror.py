"""運用画面の写し (旧 Tier1、2026-10-04 に匿名公開へ移行) を静的ファイルへ書き出す。

目的は **Mac に到達できないときの継続**。ライブの代わりではなく、
「その時点の写し」を別経路で読めるようにする (2026-08-29 利用者提案)。

⭐ **2026-10-04 利用者決定: 写しは常時匿名公開**。Cloudflare Access の認証を外し、
誰でも読める面にする。これにより書き出せるものの線引きが変わった — 旧 Tier1
(限られた要員のみ認証済みで読む) では記事本文を含めていたが、匿名公開ではもう
その前提が成り立たない。以下は **無条件** に書き出さない:
    - 記事・事象ニュースの本文 (body / body_ja)。再配布の禁止は Tier0 (匿名公開サイト)
      だけの話ではなくなった。事象ニュース詳細は構成記事を入れ子で持つため、
      再帰的に剥がす (`_strip_forbidden`)
    - メモ・ブックマーク (`/api/v1/notes`) — 個人の作業メモ
    - 購読ソース一覧 (`/api/v1/subscriptions`) — フィード URL の列挙
    - Grok 関連 (`/api/v1/grok/tasks` `/api/v1/grok/session` `/api/v1/grok-mail/health`)
    - アクター別名などの承認待ち提案 (`/api/v1/actors/sync`) — レビューキュー
    - チャンネル設定 (`/api/v1/channels`) / `/api/v1/runtime-flags` — webhook の
      環境変数名・認証状態等の運用情報。画面の起動関門には要るので**同形の
      空スタブ**を書く (稼働中の値は取得しない)
    - ジョブ計画 / 実行履歴 (`dashboard/summary` の `recent_runs` / `next_run_at`
      のような「いま」を知る情報)・レビューキュー・モデルティア・鍵 — §12 の
      ままローカル専用
    - 設定 / プロンプト — DB が SSoT。古い写しは編集判断を誤らせる
    - 分析チャット / 翻訳 — LLM 依存 (外へ出せない)

⭐ **稼働中の API を HTTP で叩いて写す**。同じ関数を import する方式だと、
書き出し側の環境が違ったときに静かに別物を出す (2026-08-26 に公開サイトで、
DATABASE_URL の無いホストで実行して空の SQLite にフォールバックし、
0 件のサイトを「成功」として配信した)。HTTP なら **利用者と同じ経路**を通るので、
環境差がそもそも生まれない。アプリが落ちていれば失敗する = 静かに壊れない。

出力:
    meta.json            生成時刻・件数・with_bodies=false 固定 (画面が写しの注記を出すのに使う)
    articles.json        記事一覧 (直近 N 日、本文なし)
    shards/articles/<NNN>.json   記事の詳細 (本文なし) を id のハッシュで束ねたもの
    eventnews.json       事象ニュース一覧
    shards/eventnews/<NNN>.json  事象ニュースの詳細 (構成記事も本文なし) を束ねたもの
    api/<hash>.json      その他の画面 API (ダッシュボード・週次深掘り含む)
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import re
import sys
import urllib.parse
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.export.projection import (  # noqa: E402
    AllowNode,
    UnknownFamilyError,
    family_of,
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

#: 記事・事象の窓 (日)。詳細は束 (SHARD_COUNTS) なので窓を広げてもファイル数は
#: ほぼ増えない (2026-11-28 まで 1 件 1 ファイルで、Pages の 20,000 ファイルが窓を縛っていた)。
DEFAULT_DAYS = 30
#: 一覧 API の 1 ページ上限 (API 側の制約と同じ値)
_PAGE = 200
#: これを下回ったら書き出しを失敗させる。**空を配信しないための最後の関門**。
#: 環境を揃えるだけでは再発する (公開サイトで実証済み) ので件数でも守る。
#: 取りすぎの歯止め。Pages は 1 デプロイ 20,000 ファイルまで。
MAX_ARTICLES = 9000
#: 事象の取りすぎの歯止め (暴走の上限であって窓を切るための値ではない)。
#: 2026-11-28 まで 4,000 で、1 事象 1 ファイルの詳細がファイル数を食うため 30 日窓の
#: 約半分しか載らなかった。詳細を束ね (shards) にしてファイル数が件数に比例しなく
#: なったので、窓全体 (約 7,400 件) を写す。meta の `events_truncated` はこの歯止めに
#: 当たったときだけ true になる (帯の注記は互換のため残す)。
MAX_EVENTS = 40000
#: 詳細の束の数 (種類ごとに固定)。id の sha256 の先頭 8 桁 mod 束数 で束を決める
#: (frontend/src/api/mirrorShards.ts と同じ規則。束数は meta.json の `shards` で画面へ渡す)。
#: 1 束が gzip で 50〜150KB に収まる値を実測で選んだ (11-28: 記事 7,659 件 = 生 28MB /
#: gzip 7.8MB → 128 束で約 61KB、事象 約 7,400 件 = gzip 約 11MB → 160 束で約 70KB)。
#: データが倍になっても約 120〜140KB。⚠ 値を変えると古い meta を握った画面が 5 分ほど
#: 束を引き違える (見つからない扱い) ので、むやみに動かさない。
SHARD_COUNTS: dict[str, int] = {"articles": 128, "eventnews": 160, "eventnews-search": 64}
DEFAULT_MIN_ARTICLES = 100
DEFAULT_MIN_EVENTS = 50
#: 国別ニュース (脅威マップの国ドリルダウン) を書き出す上限国数 (日次窓あたり、件数降順)。
#: 観測国が万一極端に多くても書き出しを有界にする。
_COUNTRY_DRILLDOWN_CAP = 80

#: 画面が起動時・描画時に必ず引く小さな参照データ。
#:
#: ⭐ これを写さないと、写しは記事があっても**表示できない**。語彙 (value→日本語ラベル)
#: は起動関門になっていて、解決するまで本体を描かないため、取得が失敗し続けると
#: 読み込み中のまま固まる (2026-08-29 の実障害)。ラベルが無いと生の enum が出るので、
#: 「関門を外して先へ進む」は解にならない。
#:
#: いずれも数十 KB 以下で、絞り込み条件を持たない全体一覧。
#:
#: ⚠ **記事本文は常に書き出さない** (2026-10-04、写しの匿名公開化に合わせて確定)。
#: 旧 Tier1 (限られた要員のみ認証済みで読む) では「本文が無いと単独媒体の事象は
#: 要約しか読めない」を理由に本文を含めていたが、匿名公開では再配布の禁止が
#: 公開サイト (旧 Tier0) と同じ扱いになる。本文除去は `_strip_forbidden` が
#: 再帰的に行う (事象ニュース詳細の入れ子な構成記事も含む)。
#: 公開サイト側の禁止は export_public_site.py の _FORBIDDEN_KEYS が別に守っている
#: (こちらを緩めても向こうは緩まない — 関門は面ごとに独立している)。
#: 記事一覧の絞り込み。**列挙できる facet だけ** を、既定の組み合わせ 1 段で写す。
#:
#: ⭐ 絞り込みの意味をブラウザ側で書き直さない。サーバは本文まで含めて検索し、
#: entity (CVE/マルウェア/アクター) は別表を引く。写し側で真似ると **黙って
#: 少なく返す** 実装になり、利用者からは違いが見えない。写せる組み合わせだけを
#: そのまま持ち、外れたら 501 = 「写しに含まれていません」と出す。
#: ⚠ 語彙 (vocabularies) の値ではなく、**画面の選択肢** に合わせる。
#: 期間の選択肢 (frontend/src/state/filters.ts の FilterState と対)。per-id ループで使用。
_TIMES = ("7", "30", "90", "365")

#: ダッシュボードの国家情勢・脅威マップの per-id ループ用。
_DASHBOARD_TIMES = ("1", *_TIMES)

#: 画面と書き出しで共有する静的 URL 定義 (SF-13)。
_STATIC_ENDPOINTS_PATH = (
    Path(__file__).resolve().parents[1] / "frontend" / "src" / "api" / "staticEndpoints.json"
)


def _load_endpoints(
    path: Path = _STATIC_ENDPOINTS_PATH,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """``staticEndpoints.json`` の params 直積を展開し ``(screen, reference)`` を返す。"""
    spec = json.loads(path.read_text(encoding="utf-8"))
    screen: list[str] = []
    for entry in spec.get("endpoints", []):
        template = str(entry["template"])
        params: dict[str, list[str]] = entry.get("params") or {}
        if not params:
            screen.append(template)
            continue
        keys = list(params.keys())
        for combo in itertools.product(*(params[k] for k in keys)):
            screen.append(template.format(**dict(zip(keys, combo, strict=True))))
    reference = tuple(str(u) for u in spec.get("reference", []))
    return tuple(screen), reference


#: 画面ごとの取得・参照データ一覧。定義元は ``frontend/src/api/staticEndpoints.json`` (SF-13)。
#: ⚠ `/api/v1/runtime-flags` と `/api/v1/channels` は稼働中の値を写さず、
#: main() が同形の空スタブを別途書く。
SCREEN_ENDPOINTS, REFERENCE_ENDPOINTS = _load_endpoints()

#: 日次ブリーフの本体を何本たどるか。1 本 ~77KB。
BRIEF_DETAILS = 30

#: runtime-flags の空スタブ。静的版 (アドバンスド公開) は初回描画から static モードとして
#: 振る舞う (M7 / SF-10)。稼働中の値は取得しない。
_RUNTIME_FLAGS_STUB: dict[str, Any] = {
    "static": True,
    "read_only": True,
    "authenticated": False,
    "auth_available": False,
    "public_site_origin": "",
}

#: channels の空スタブ。webhook 設定・ルーティング既定は運用情報なので持たない。
#: 画面は label 解決に失敗すると id をそのまま出す (frontend/src/components/channel.tsx
#: の useChannelMeta フォールバック) ので、空でも描画は壊れない。
_CHANNELS_STUB: dict[str, Any] = {
    "channels": [],
    "builtin_ids": [],
    "rule_refs": {},
    "webhook_set": {},
    "webhook_masked": {},
}

#: チャンネルを匿名の写しに出すときに残す項目 (2026-10-04)。絞り込み (「日本関連」等) の
#: 選択肢と表示名にだけ使う。webhook の環境変数名・設定状態・ルーティングの参照は
#: 運用情報なので落とす
_CHANNEL_PUBLIC_KEYS = ("id", "label", "enabled", "routable", "order")


def _public_channels(payload: Any) -> dict[str, Any]:
    """`/api/v1/channels` の応答から、表示名と並びだけを残した新しい構造を返す。"""
    channels = payload.get("channels", []) if isinstance(payload, dict) else []
    return {
        **_CHANNELS_STUB,
        "channels": [
            {k: c[k] for k in _CHANNEL_PUBLIC_KEYS if k in c}
            for c in channels
            if isinstance(c, dict)
        ],
        "builtin_ids": list(payload.get("builtin_ids", [])) if isinstance(payload, dict) else [],
    }


#: 匿名公開では書き出さないエンドポイント (レビューキュー・個人メモ・購読ソース・
#: Grok 関連)。最終関門 (`_final_gate`) がファイルとして存在しないことを確認する。
_EXCLUDED_ENDPOINTS = (
    "/api/v1/notes",
    "/api/v1/subscriptions",
    "/api/v1/grok/tasks",
    "/api/v1/grok/session",
    "/api/v1/grok-mail/health",
    "/api/v1/actors/sync",
)

#: 値に関わらず弾く **項目名**。本文 (body/body_ja) は再配布禁止、notes は個人の
#: 作業メモ。credential 判定 (`_CREDENTIAL_KEY`) とは別の関門として持つ
#: (本文判定は値の形で判定できないため、項目名で守るしかない)。
#: input_text = 地政学の救済の影の記録 (geo_rescue_shadow) が持つ判定の入力
#: (この表は書き出さない。万一の経路に対する安全網)
#: discord_text = 日次ブリーフの Discord 文面。末尾に運用画面のリンクを持ち、画面は
#: 使っていない (2026-11-20、11-19 監査 P0-1)
#: discord_url = 記事を配信した Discord のメッセージの URL (サーバー・チャンネルの id を含む運用の
#: 内部情報)。匿名の公開面に 517 記事ぶん出ていた (2026-11-28 出力監査 P1-2)
_FORBIDDEN_BODY_KEYS = (
    "body",
    "body_ja",
    "notes",
    "input_text",
    "prompt_text",
    "input_json",
    "discord_text",
    "discord_url",
)


#: 資格情報らしい **フィールド名**。語を含むだけでは弾かない — アクター名に
#: "secret" を含むものがあり (global_secret_group)、部分一致では誤検知する。
#: フィールド名の**末尾**で判定する。
_CREDENTIAL_KEY = re.compile(
    r"(?i)(api_?key|_key|token|password|passwd|secret|webhook|authorization|credential)$"
)

#: 環境変数名 (鍵の置き場を指す値)。値そのものではないので通す。
_ENV_VAR_NAME = re.compile(r"[A-Z][A-Z0-9_]{2,}")

#: 鍵そのものの形。**キー名に関わらず** 弾く。フィールド名を頼りにすると、
#: 名前を変えた経路が素通りする。
_SECRET_VALUE = re.compile(
    # ⚠ 語の途中に当てない。記事 URL の "task-host-flaw" が "sk-host-flaw…" に
    # 見えて止まった (2026-08-29 実測)。前が英数・ハイフンなら鍵の始まりではない。
    r"(?i)(?<![A-Za-z0-9_-])("
    r"https://\S*(discord|slack)\.com/api/webhooks/\S+"
    # scheme 無し (requests の例外文は "url: /api/webhooks/<id>/<token>" と出す)
    r"|\S*/api/webhooks/\d+/\S+"
    r"|sk-(ant|proj|live)-[A-Za-z0-9_-]{12,}"
    r"|ghp_[A-Za-z0-9]{20,}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|bearer\s+[A-Za-z0-9._-]{20,}"
    r")"
)


def _assert_no_credentials(payload: Any, where: str) -> None:
    """資格情報らしい値が混じっていたら**書き出しを止める**。

    写しは限定公開とはいえエッジに置くので、鍵は載せない。公開サイト側の禁止
    (本文) とは対象が違う — 面ごとに守るものが違うため、関門も別に持つ
    (片方を緩めても他方は緩まない)。

    通すもの: 短い値 (件数・真偽・空) と、**鍵の置き場を指す値**
    (`webhook_env_key: "DISCORD_WEBHOOK_ALERT"` のような環境変数名)。
    弾きすぎると関門を外したくなり、結局守られなくなる。
    """
    if isinstance(payload, str):
        if _SECRET_VALUE.search(payload):
            raise SystemExit(f"鍵そのものを書き出そうとした: {where}")
        return
    if isinstance(payload, dict):
        for key, value in payload.items():
            if (
                _CREDENTIAL_KEY.search(str(key))
                and isinstance(value, str)
                and len(value) >= 12
                and not _ENV_VAR_NAME.fullmatch(value)
            ):
                raise SystemExit(f"資格情報らしい値を書き出そうとした: {where}.{key}")
            _assert_no_credentials(value, f"{where}.{key}")
    elif isinstance(payload, list):
        for i, value in enumerate(payload):
            _assert_no_credentials(value, f"{where}[{i}]")


def _strip_forbidden(payload: Any) -> Any:
    """`_FORBIDDEN_BODY_KEYS` を**再帰的に**取り除いた新しい構造を返す (immutable)。

    事象ニュースの詳細は構成記事を `members` に入れ子で持つため、トップレベルの
    記事 1 件分だけ処理しても足りない。どれだけ深く入れ子になっていても辿って落とす。
    """
    if isinstance(payload, dict):
        return {
            key: _strip_forbidden(value)
            for key, value in payload.items()
            if key not in _FORBIDDEN_BODY_KEYS
        }
    if isinstance(payload, list):
        return [_strip_forbidden(value) for value in payload]
    return payload


def _assert_no_forbidden_keys(payload: Any, where: str) -> None:
    """`_FORBIDDEN_BODY_KEYS` が残っていたら**書き出しを止める**。

    `_write` は先に `_strip_forbidden` で取り除いているので、ここで引っかかるのは
    本来起きない取り残し (呼び出し忘れ・新しい書き出し経路の追加漏れ) を捕まえる
    ための安全網。黙って通さない。
    """
    if isinstance(payload, dict):
        for key, value in payload.items():
            if key in _FORBIDDEN_BODY_KEYS:
                raise SystemExit(f"書き出してはならない項目が残っていた: {where}.{key}")
            _assert_no_forbidden_keys(value, f"{where}.{key}")
    elif isinstance(payload, list):
        for i, value in enumerate(payload):
            _assert_no_forbidden_keys(value, f"{where}[{i}]")


_OPS_HOSTS_CACHE: list[tuple[str, ...]] = []


def _ops_hosts() -> tuple[str, ...]:
    """運用画面のホスト (実行時に集める、1 回だけ)。読めなければ書き出しを止める。"""
    if not _OPS_HOSTS_CACHE:
        _OPS_HOSTS_CACHE.append(collect_runtime_ops_hosts())
    return _OPS_HOSTS_CACHE[0]


def _assert_no_ops_hosts(payload: Any, where: str) -> None:
    """運用画面のホスト名 (実ホストとの完全一致) が値に残っていたら止める (fail-closed)。"""
    hosts = _ops_hosts()
    if not hosts:
        return
    text = json.dumps(payload, ensure_ascii=False)
    if find_ops_host_refs(text, hosts):
        raise SystemExit(f"運用画面のホスト名を書き出そうとした: {where}")


def _get(
    client: httpx.Client,
    path: str,
    *,
    require_public_safe: bool = False,
    **params: Any,
) -> Any:
    req_params = dict(params)
    if require_public_safe:
        req_params["public_safe"] = "1"
    r = client.get(path, params=req_params or None)
    r.raise_for_status()
    if require_public_safe and r.headers.get("X-Public-Safe-Applied") != "1":
        raise RuntimeError(
            f"public_safe fail-closed: {path} omitted X-Public-Safe-Applied: 1 header"
        )
    return r.json()


#: 匿名の写しに出さない記事詳細の欄 (個人メモと投稿先の id)
_ARTICLE_PRIVATE_FIELDS = ("discord_message_id", "discord_channel_id")


def _public_article_detail(detail: dict[str, Any]) -> dict[str, Any]:
    article = {
        k: v for k, v in (detail.get("article") or {}).items() if k not in _ARTICLE_PRIVATE_FIELDS
    }
    return {**{k: v for k, v in detail.items() if k != "note"}, "article": article}


_ALLOW = load_allowlist("mirror")
_DROPS = load_drops("mirror")
_DROPPED: Counter[str] = Counter()
_DEFAULT_REPORT_PATH = Path(__file__).resolve().parents[1] / "data" / "export_report_mirror.json"


def _resolve_family(endpoint: str) -> str:
    """endpoint / ファイル名から許可木の family を引く。未登録なら書き出しを止める。"""
    try:
        fam = family_of(endpoint)
    except UnknownFamilyError as exc:
        raise SystemExit(str(exc)) from exc
    if fam not in _ALLOW:
        raise SystemExit(f"許可木に存在しない family: {fam}")
    return fam


def _item_tree_for(family: str) -> tuple[AllowNode, str]:
    """束の 1 件投影では items.item の部分木 (またはスカラ true) と prefix を使う。"""
    tree = _ALLOW[family]
    if family.startswith("shard:"):
        items = tree.get("items")
        if isinstance(items, dict) and "item" in items:
            return items["item"], "items.item"
    return tree, ""


def _gate(payload: Any, where: str, family: str) -> Any:
    """書き出す 1 件に許可木投影と全関門を当てた新しい構造を返す (通らなければ止める)。"""
    if family not in _ALLOW:
        raise SystemExit(f"許可木に存在しない family: {family}")
    tree, prefix = _item_tree_for(family)
    projected = project(payload, tree, family=family, prefix=prefix)
    _DROPPED.update(projected.dropped)
    payload = _strip_forbidden(projected.payload)
    # 運用者の立場の文を落とす (型はローカル層にだけある。出力監査 11-28 P11)
    payload, _ = strip_stance(payload)
    payload, _ = scrub_internal_links(payload)
    _assert_no_credentials(payload, where)
    _assert_no_forbidden_keys(payload, where)
    _assert_no_ops_hosts(payload, where)
    return payload


def _dump(path: Path, payload: Any) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    path.write_bytes(body)
    return len(body)


def _write(path: Path, payload: Any, family: str) -> int:
    return _dump(path, _gate(payload, path.name, family))


def in_event_window(event: dict[str, Any], cutoff: datetime) -> bool:
    """事象の最終報道が窓 (cutoff 以後) に入るか。時刻が無い・読めない事象は落とさない。"""
    raw = event.get("last_reported_at")
    if not raw:
        return True
    try:
        at = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return True
    if at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    return at >= cutoff


def shard_index(item_id: str, count: int) -> int:
    """id → 束の番号。`_safe_name` と同じ sha256 の先頭 8 桁を整数にして count で割った余り。"""
    return int(_safe_name(item_id)[:8], 16) % count


def shard_relpath(kind: str, index: int) -> str:
    """束の置き場 (書き出し先からの相対)。画面側 mirrorShards.ts の shardPath と対。"""
    return f"shards/{kind}/{index:03d}.json"


def build_shards(kind: str, items: dict[str, Any], count: int) -> list[dict[str, Any]]:
    """関門を通した詳細 (id → 中身) を count 個の束に分ける (空の束も作る)。

    束の中は `{"id", "item"}` の並び。id を dict の項目名にしないのは、URL の id が
    資格情報らしい項目名の関門 (末尾が token 等) に当たって誤って止まるのを避けるため。
    並びは id の順で決定的 (同じ入力なら同じバイト列 = 配信の差分が出ない)。
    """
    buckets: list[list[dict[str, Any]]] = [[] for _ in range(count)]
    for item_id in sorted(items):
        buckets[shard_index(item_id, count)].append({"id": item_id, "item": items[item_id]})
    return [
        {"kind": kind, "shard": i, "count": count, "items": bucket}
        for i, bucket in enumerate(buckets)
    ]


def _write_shards(out: Path, kind: str, items: dict[str, Any], count: int) -> int:
    """詳細を束にして書く。``items`` は `_gate` を 1 件ずつ通したもの。

    束ねた後にも資格情報・禁止項目・運用ホストを見直す (関門を通さず混ぜた経路の安全網。
    文の除去は 1 件ずつ済んでいるので繰り返さない)。最後に `_final_gate` も全ファイルを見る。
    """
    total = 0
    for bundle in build_shards(kind, items, count):
        rel = shard_relpath(kind, int(bundle["shard"]))
        _assert_no_credentials(bundle, rel)
        _assert_no_forbidden_keys(bundle, rel)
        _assert_no_ops_hosts(bundle, rel)
        total += _dump(out / rel, bundle)
    return total


def _final_gate(out: Path) -> None:
    """全ファイルを最後に見直す **fail-closed な関門**。

    `_write` 側の関門を個別に抜けてしまう経路 (将来の書き出し追加漏れ等) があっても、
    ここで必ず捕まえる。除外対象のエンドポイントがファイルとして存在しないことも
    ここで確認する — 居なくなったことを信じるのではなく、居ないことを確かめる。
    """
    for ep in _EXCLUDED_ENDPOINTS:
        excluded_path = out / "api" / f"{_safe_name(ep)}.json"
        if excluded_path.exists():
            raise SystemExit(f"除外対象のエンドポイントが書き出されている: {ep}")
    for path in sorted(out.rglob("*.json")):
        payload = json.loads(path.read_bytes())
        where = str(path.relative_to(out))
        _assert_no_credentials(payload, where)
        _assert_no_forbidden_keys(payload, where)
    hosts = _ops_hosts()
    for path in sorted(p for p in out.rglob("*") if p.is_file()):
        text = path.read_bytes().decode("utf-8", errors="ignore")
        if hosts and find_ops_host_refs(text, hosts):
            raise SystemExit(f"運用画面のホスト名が残っていた: {path.relative_to(out)}")


def events_coverage(events: list[dict[str, Any]], *, truncated: bool) -> dict[str, Any]:
    """meta に入れる事象の被覆。切れているとき利用者が「欠けている」と分かるための値。"""
    stamps = [str(e["last_reported_at"]) for e in events if e.get("last_reported_at")]
    return {
        "events_truncated": truncated,
        "events_oldest_reported_at": min(stamps) if stamps else None,
    }


def _filter_feed_options(
    payload: Any,
    articles: list[dict[str, Any]],
    enriched_events: list[dict[str, Any]],
) -> Any:
    """SF-07: 写しの記事または事象に 1 件以上存在する feed_title だけを残す。"""
    if not isinstance(payload, dict) or not isinstance(payload.get("feeds"), list):
        return payload
    present: set[str] = set()
    for a in articles:
        ft = a.get("feed_title")
        if isinstance(ft, str) and ft:
            present.add(ft)
    for e in enriched_events:
        for ft in e.get("feeds") or ():
            if isinstance(ft, str) and ft:
                present.add(ft)
    return {
        **payload,
        "feeds": [
            f
            for f in payload["feeds"]
            if isinstance(f, dict) and str(f.get("title") or "") in present
        ],
    }


def _filter_actor_options(
    payload: Any,
    enriched_events: list[dict[str, Any]],
    event_details: dict[str, Any] | None = None,
) -> Any:
    """SF-07: 写しの事象に 1 件以上存在する actor id だけを残す。"""
    if not isinstance(payload, dict) or not isinstance(payload.get("actors"), list):
        return payload
    present: set[str] = set()
    for e in enriched_events:
        ents = e.get("entities")
        if isinstance(ents, dict):
            for aid in ents.get("actor") or ():
                if isinstance(aid, str) and aid:
                    present.add(aid)
    if event_details:
        for det in event_details.values():
            if not isinstance(det, dict):
                continue
            meta = det.get("metadata")
            if isinstance(meta, dict):
                for sa in meta.get("subject_actors") or ():
                    if isinstance(sa, dict) and isinstance(sa.get("id"), str) and sa["id"]:
                        present.add(sa["id"])
    return {
        **payload,
        "actors": [
            a
            for a in payload["actors"]
            if isinstance(a, dict) and str(a.get("id") or "") in present
        ],
    }


def _safe_name(article_id: str) -> str:
    """id をファイル名にする。URL をそのまま id にしている経路があるため、
    ディレクトリ区切りや長さの問題を避けてハッシュに落とす。"""
    return hashlib.sha256(article_id.encode()).hexdigest()[:32]


#: 事象ニュース一覧の絞り込み語彙 (frontend/src/pages/EventNewsPage.tsx の
#: IMPORTANCE_OPTS / facets.tsx の選択肢) のうち、backend が値として保持する範囲を
#: 一覧アイテムへ持ち上げる。**これを足す理由**: 写しの一覧 (eventnews.json) は
#: 絞り込み前の全量を返すだけで、画面側 (mirrorStatic.ts) が先頭 N 件を切るだけだと
#: low importance の事象が high/medium の間に混ざって出る (2026-10-04 発見)。
#: 一覧 API 自体は category / channel / actor / cve 等の記事側条件を記事単位で
#: 評価してから事象へ持ち上げるため、一覧アイテムの時点ではこれらの値を持たない。
#: 詳細 (``/api/v1/eventnews/{id}``) は構成記事から集計した facet を既に持っている
#: ので、**詳細を書き出す際に同じ値を一覧アイテムへ複製**する (新しい API を
#: 増やさず、既存のレスポンスから拾う)。
def _eventnews_filter_tags(detail: dict[str, Any]) -> dict[str, Any]:
    """事象詳細から一覧の絞り込みに要る値を拾う (immutable: 新しい dict を返す)。

    ``entities`` は型 → 値一覧 (actor は canonical id、cve は大文字、pir は SIR id)。
    記事単位の AND 条件 (同じ記事が複数条件を同時に満たす) までは再現できない —
    事象単位の OR (いずれかの構成記事が持つ値) に近似する。単一条件での絞り込みは
    忠実、複数条件の組み合わせは近似であることをフロント側のコメントにも明記する。
    """
    metadata = detail.get("metadata") or {}
    judgement = metadata.get("judgement") or {}

    def _facet_values(key: str) -> list[str]:
        facet = judgement.get(key)
        if not facet:
            return []
        return [str(v.get("value")) for v in facet.get("values", []) if v.get("value")]

    entities: dict[str, list[str]] = {}
    vendors: set[str] = set()
    for group in metadata.get("entities") or []:
        etype = str(group.get("type") or "")
        values = [str(v.get("value")) for v in group.get("values", []) if v.get("value")]
        if etype and values:
            entities[etype] = values
        if etype == "cve":
            for info in (group.get("affected") or {}).values():
                vendors.update(str(v) for v in info.get("vendors", []))
                vendors.update(str(v) for v in info.get("products", []))

    feeds = sorted(
        {str(m.get("feed_title")) for m in detail.get("members", []) if m.get("feed_title")}
    )

    return {
        "categories": _facet_values("category"),
        "channels": _facet_values("channel"),
        "intents": _facet_values("intent"),
        "feeds": feeds,
        "entities": entities,
        "vendors": sorted(vendors),
    }


def _eventnews_search_text(event: dict[str, Any], detail: dict[str, Any]) -> str:
    """SF-30: 公開済みの欄だけから事象の検索用テキストを組み立てる (本文は含めない)。"""
    parts: list[str] = []

    def _add(val: Any) -> None:
        if isinstance(val, str):
            s = val.strip()
            if s:
                parts.append(s)

    _add(event.get("headline"))
    _add(event.get("preview"))
    news = detail.get("news")
    if isinstance(news, dict):
        _add(news.get("headline"))
        _add(news.get("bluf"))
        for kp in news.get("key_points") or ():
            _add(kp)
        for sec in ("facts", "discrepancies", "caveats"):
            for entry in news.get(sec) or ():
                if isinstance(entry, dict):
                    _add(entry.get("text"))
        for u in news.get("unknowns") or ():
            _add(u)
    for m in detail.get("members") or ():
        if isinstance(m, dict):
            _add(m.get("title"))
            _add(m.get("summary"))
    metadata = detail.get("metadata")
    if isinstance(metadata, dict):
        for group in metadata.get("entities") or ():
            if not isinstance(group, dict):
                continue
            for v in group.get("values") or ():
                if isinstance(v, dict):
                    _add(v.get("value"))
            for info in (group.get("affected") or {}).values():
                if isinstance(info, dict):
                    for vend in info.get("vendors") or ():
                        _add(vend)
                    for prod in info.get("products") or ():
                        _add(prod)
        for sa in metadata.get("subject_actors") or ():
            if isinstance(sa, dict):
                _add(sa.get("label"))
                _add(sa.get("id"))
        judgement = metadata.get("judgement")
        if isinstance(judgement, dict):
            for text_group in judgement.get("texts") or ():
                if isinstance(text_group, dict):
                    for item in text_group.get("items") or ():
                        if isinstance(item, dict):
                            _add(item.get("text"))
    return " ".join(parts)


def _annotate_event_member_details(
    detail: dict[str, Any], detail_ids: set[str] | frozenset[str]
) -> dict[str, Any]:
    """SF-34: 事象の構成記事に articles shards 内の有無 (has_detail) を付ける。"""
    members = detail.get("members")
    if not isinstance(members, list):
        return dict(detail)
    annotated = [
        {**m, "has_detail": str(m.get("article_id") or "") in detail_ids}
        if isinstance(m, dict)
        else m
        for m in members
    ]
    return {**detail, "members": annotated}


def _fetch_articles(client: httpx.Client, days: int, cap: int) -> list[dict[str, Any]]:
    """記事一覧を窓のぶん全件集める (offset で辿る)。

    ``cap`` は取りすぎの歯止め。Pages の 1 デプロイ 20,000 ファイル制限があるので、
    窓を広げすぎたときに黙って上限へ突っ込まないようにする。
    """
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    offset = 0
    while len(out) < cap:
        page = _get(
            client,
            "/api/v1/articles",
            require_public_safe=True,
            limit=_PAGE,
            offset=offset,
            since_hours=days * 24,
            include_summary=True,
        )
        batch = page.get("articles", [])
        raw_count = page.get("raw_count", len(batch))
        if raw_count == 0:
            break
        for a in batch:
            aid = str(a.get("article_id") or "")
            if a.get("analysis_only"):
                continue  # 配信していない分析専用の行は写さない (公開の方針)
            if aid and aid not in seen:
                seen.add(aid)
                out.append(a)
        offset += _PAGE
    return out[:cap]


def _fetch_events(
    client: httpx.Client, cutoff: datetime, cap: int
) -> tuple[list[dict[str, Any]], bool]:
    """窓 (最終報道が cutoff 以後) の事象を offset で辿って集める。戻り値は (事象, 上限で切れたか)。

    ⚠ 一覧 API は窓を持たない (全期間、11-28 時点で 24,000 件超)。以前は 4,000 件の上限が
    事実上の窓になっていた。一覧は last_reported_at の新しい順なので、窓より古い事象が
    出たページで止める。``cap`` は暴走の歯止め (切れたら meta の events_truncated)。
    """
    events: list[dict[str, Any]] = []
    seen: set[str] = set()
    offset = 0
    while len(events) < cap:
        batch = _get(
            client,
            "/api/v1/eventnews",
            require_public_safe=True,
            limit=_PAGE,
            offset=offset,
        ).get("items", [])
        if not batch:
            break
        for e in batch:
            eid = str(e.get("id") or "")
            if eid and eid not in seen and in_event_window(e, cutoff):
                seen.add(eid)
                events.append(e)
        offset += _PAGE
        if any(not in_event_window(e, cutoff) for e in batch):
            break  # 以降のページは窓より古い
    truncated = len(events) > cap
    if not truncated and len(events) >= cap:
        # ちょうど上限で止まった: 続きがあるかを 1 ページ先で確かめる
        more = _get(
            client,
            "/api/v1/eventnews",
            require_public_safe=True,
            limit=_PAGE,
            offset=offset,
        ).get("items", [])
        truncated = any(
            str(e.get("id") or "") not in seen and in_event_window(e, cutoff) for e in more
        )
    return events[:cap], truncated


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:8001")
    ap.add_argument("--out", required=True, help="書き出し先ディレクトリ")
    ap.add_argument("--days", type=int, default=DEFAULT_DAYS)
    ap.add_argument("--max-articles", type=int, default=MAX_ARTICLES)
    ap.add_argument("--max-events", type=int, default=MAX_EVENTS)
    ap.add_argument("--min-articles", type=int, default=DEFAULT_MIN_ARTICLES)
    ap.add_argument("--min-events", type=int, default=DEFAULT_MIN_EVENTS)
    ap.add_argument(
        "--report",
        default=str(_DEFAULT_REPORT_PATH),
        help="未知キーの報告 JSON 書き出し先 (配信外)",
    )
    args = ap.parse_args()

    _DROPPED.clear()
    out = Path(args.out)
    generated_at = datetime.now(UTC)
    total_bytes = 0

    with httpx.Client(base_url=args.base_url, timeout=120.0) as client:
        # --- 画面が引く参照データ ---
        # 記事より先に取る。ここが欠けると画面が描けないので、
        # 記事だけ揃った「読めない写し」を作らない。
        # feed-options / actor-options は写しに実在する値だけに絞るため、取得だけ先に済ませ
        # articles / enriched events の確定後に書き出す (SF-07)。
        deferred_refs: dict[str, Any] = {}
        for ep in REFERENCE_ENDPOINTS:
            payload = _get(client, ep)
            if ep in ("/api/v1/feed-options", "/api/v1/actor-options"):
                deferred_refs[ep] = payload
                continue
            total_bytes += _write(
                out / "api" / f"{_safe_name(ep)}.json", payload, _resolve_family(ep)
            )

        # runtime-flags は稼働中の値を取らず同形の空スタブを書く (認証状態は運用情報)。
        # channels は表示名と並びだけ残す (webhook の環境変数名・設定状態は落とす)。
        total_bytes += _write(
            out / "api" / f"{_safe_name('/api/v1/runtime-flags')}.json",
            _RUNTIME_FLAGS_STUB,
            _resolve_family("/api/v1/runtime-flags"),
        )
        total_bytes += _write(
            out / "api" / f"{_safe_name('/api/v1/channels')}.json",
            _public_channels(_get(client, "/api/v1/channels")),
            _resolve_family("/api/v1/channels"),
        )

        # --- 画面ごとの取得 ---
        # 1 本の失敗で写し全体を止めない。落ちた画面は 501 になり、
        # 「写しに含まれていません」と出る (黙って固まるよりよい)。
        missing: list[str] = []
        for ep in SCREEN_ENDPOINTS:
            try:
                payload = _get(client, ep)
            except httpx.HTTPError as exc:
                missing.append(f"{ep} ({type(exc).__name__})")
                continue
            if ep.startswith("/api/v1/dashboard/summary") and isinstance(payload, dict):
                # recent_runs / next_run_at はジョブ実行という「いま」の状態。
                # KPI 本体 (summary/db_stats) は構成要素として残す。
                payload = {
                    k: v for k, v in payload.items() if k not in ("recent_runs", "next_run_at")
                }
            total_bytes += _write(
                out / "api" / f"{_safe_name(ep)}.json", payload, _resolve_family(ep)
            )

        # --- 掘り下げ (アクター / 国) ---
        # 一覧から id を取り、個別ページの取得を写す。期間は既定 (30 日) のみ —
        # 4 通り持つとファイル数が 4 倍になり Pages の上限に近づく。
        try:
            actors = _get(client, "/api/v1/actors")
            ids = [
                str(a.get("id"))
                for a in (actors if isinstance(actors, list) else actors.get("actors", []))
                if a.get("id")
            ]
            for aid in ids:
                enc = urllib.parse.quote(aid, safe="")
                for ep in (
                    f"/api/v1/intel-graph/threats/actor/{enc}?time=30",
                    f"/api/v1/actors/{enc}/history",
                    f"/api/v1/actors/{enc}/situations",
                ):
                    try:
                        total_bytes += _write(
                            out / "api" / f"{_safe_name(ep)}.json",
                            _get(client, ep),
                            _resolve_family(ep),
                        )
                    except httpx.HTTPError:
                        continue
        except httpx.HTTPError as exc:
            missing.append(f"アクター個別 ({type(exc).__name__})")

        try:
            nations = _get(client, "/api/v1/intel-graph/situation/nations", time=30)
            codes = [
                # 国の鍵は iso (code / nation ではない)。
                str(n.get("iso") or "")
                for n in (nations if isinstance(nations, list) else nations.get("nations", []))
            ]
            for code in [c for c in codes if c]:
                for ep in (
                    f"/api/v1/intel-graph/snapshot?time=30&nation={code}",
                    f"/api/v1/intel-graph/situation?nation={code}&time=30",
                ):
                    try:
                        total_bytes += _write(
                            out / "api" / f"{_safe_name(ep)}.json",
                            _get(client, ep),
                            _resolve_family(ep),
                        )
                    except httpx.HTTPError:
                        continue
        except httpx.HTTPError as exc:
            missing.append(f"国別 ({type(exc).__name__})")

        # 脅威マップの国別ニュース (`/api/v1/geo/country/{iso}`)。MapPage の右パネルと
        # dashboard の mini_map/geo_ranking widget の両方が選択国のドリルダウンでこれを叩く。
        # 旧実装はこの個別エンドポイントをまったく書き出しておらず、国を選ぶと常に 501
        # (「写しに含まれていません」) になっていた (2026-10-04 発見)。
        # cyber-map が既に書き出し済みの国集合をそのまま使う (facet は既定の 1 組のみ、
        # 他 facet 組み合わせは爆発するので対象外 = ページ/widget 側の既定と同じ値)。
        # 地政学レイヤー (domain=geopolitical) の国ドリルダウンは dashboard widget が使わない
        # ため対象外 (MapPage 単体で地政学ダイヤを選んだときのみ、従来どおり 501 のまま残る)。
        try:
            for d in _DASHBOARD_TIMES:
                if d == "365":
                    # dashboard 共有窓 (1/7/30/90) にも MapPage の選択肢 (1/7/30/90/全期間=0) にも
                    # 無い値なので国別ニュースの対象外 (cyber-map 自体は他画面の都合で書き出す)。
                    continue
                map_ep = (
                    f"/api/v1/geo/cyber-map?days={d}&threat_class=all&source_status=all"
                    "&min_importance=medium_up&pmesii=all&time_basis=report"
                )
                try:
                    cyber_map = _get(client, map_ep)
                except httpx.HTTPError as exc:
                    missing.append(f"{map_ep} ({type(exc).__name__})")
                    continue
                nodes = sorted(
                    cyber_map.get("nodes", []), key=lambda n: n.get("count", 0), reverse=True
                )[:_COUNTRY_DRILLDOWN_CAP]
                for node in nodes:
                    iso = str(node.get("iso") or "")
                    if not iso:
                        continue
                    enc = urllib.parse.quote(iso, safe="")
                    ep = (
                        f"/api/v1/geo/country/{enc}?days={d}&threat_class=all&domain=cyber"
                        "&source_status=all&min_importance=medium_up&pmesii=all"
                    )
                    try:
                        total_bytes += _write(
                            out / "api" / f"{_safe_name(ep)}.json",
                            _get(client, ep),
                            _resolve_family(ep),
                        )
                    except httpx.HTTPError:
                        continue
        except httpx.HTTPError as exc:
            missing.append(f"脅威マップ国別ニュース ({type(exc).__name__})")

        # SIR (PIR) 個別 (詳細画面用)。一覧 (`/api/v1/pir`) は既に SCREEN_ENDPOINTS で
        # 書き出し済みだが、詳細画面 (PirDetailPage) は個別の get/kpi を別経路で叩くため
        # ここで ID ごとに辿る必要がある (旧実装は一覧のみでここが丸ごと欠けていた→
        # 詳細画面が常に「SIR が見つかりません」になっていた)。
        try:
            pir_list = _get(client, "/api/v1/pir")
            pir_items = pir_list.get("priorities", []) if isinstance(pir_list, dict) else []
            for item in pir_items:
                pid = str(item.get("id") or "")
                if not pid:
                    continue
                enc = urllib.parse.quote(pid, safe="")
                for ep in (f"/api/v1/pir/{enc}", f"/api/v1/pir/{enc}/kpi"):
                    try:
                        total_bytes += _write(
                            out / "api" / f"{_safe_name(ep)}.json",
                            _get(client, ep),
                            _resolve_family(ep),
                        )
                    except httpx.HTTPError:
                        continue
                # Spotlight はまだ生成されていない SIR もある (404 を通常として扱う)。
                # PirDetailPage は spotlightApi.get() の既定どおり period_type=rolling7 固定。
                if item.get("spotlight_enabled"):
                    ep = f"/api/v1/spotlight/{enc}?period_type=rolling7"
                    try:
                        total_bytes += _write(
                            out / "api" / f"{_safe_name(ep)}.json",
                            _get(client, ep),
                            _resolve_family(ep),
                        )
                    except httpx.HTTPError:
                        continue
        except httpx.HTTPError as exc:
            missing.append(f"SIR 個別 ({type(exc).__name__})")

        # 日次ブリーフの本体。一覧の新しい方から数本たどる。
        try:
            briefs = _get(
                client, "/api/v1/intel-graph/daily-briefs", limit=BRIEF_DETAILS, meta_only=1
            )
            for b in (briefs.get("briefs") or briefs.get("items") or [])[:BRIEF_DETAILS]:
                bid = b.get("id")
                if bid is None:
                    continue
                ep = f"/api/v1/intel-graph/daily-briefs/{bid}"
                try:
                    total_bytes += _write(
                        out / "api" / f"{_safe_name(ep)}.json",
                        _get(client, ep),
                        _resolve_family(ep),
                    )
                except httpx.HTTPError:
                    continue
        except httpx.HTTPError as exc:
            missing.append(f"daily-briefs ({type(exc).__name__})")

        if missing:
            # 黙って欠けさせない。何が写せなかったかを毎回出す。
            print(f"写せなかった画面 {len(missing)} 本:", file=sys.stderr)
            for m in missing:
                print(f"  - {m}", file=sys.stderr)

        # --- 記事 ---
        articles = _fetch_articles(client, args.days, args.max_articles)
        if len(articles) < args.min_articles:
            print(
                f"記事が {len(articles)} 件しかない (下限 {args.min_articles})。"
                " 空の写しを配らないため中止する。",
                file=sys.stderr,
            )
            return 1
        total_bytes += _write(
            out / "articles.json",
            {"articles": articles, "count": len(articles)},
            _resolve_family("articles.json"),
        )

        # 詳細は 1 件 1 ファイルではなく束 (shards) にする (2026-11-28)。Pages の
        # 1 デプロイ 20,000 ファイルの上限に件数が比例して近づかないように。
        # 関門は 1 件ずつ当ててから束ねる (本文 (body/body_ja) は _strip_forbidden が落とす)。
        article_details: dict[str, Any] = {}
        article_shard_family = _resolve_family("shard:article-detail")
        for a in articles:
            aid = str(a.get("article_id") or "")
            if not aid:
                continue
            enc = urllib.parse.quote(aid, safe="")
            try:
                detail = _get(client, f"/api/v1/articles/{enc}", require_public_safe=True)
            except httpx.HTTPStatusError:
                continue  # 1 件の欠落で写し全体を止めない
            article_details[aid] = _gate(
                _public_article_detail(detail), f"articles/{aid}", article_shard_family
            )
        total_bytes += _write_shards(out, "articles", article_details, SHARD_COUNTS["articles"])

        # --- 事象ニュース (窓 = 最終報道が --days 以内。_fetch_events) ---
        events, events_truncated = _fetch_events(
            client, generated_at - timedelta(days=args.days), args.max_events
        )
        if len(events) < args.min_events:
            print(
                f"事象ニュースが {len(events)} 件しかない (下限 {args.min_events})。中止する。",
                file=sys.stderr,
            )
            return 1

        # 詳細を先に辿って絞り込み用の値を一覧へ複製する (_eventnews_filter_tags)。
        # 一覧の書き出しは詳細取得の **後** に行う (immutable: 元の events は変えず
        # enriched という新しいリストを組み立てる)。
        enriched: list[dict[str, Any]] = []
        event_details: dict[str, Any] = {}
        event_search_texts: dict[str, Any] = {}
        event_shard_family = _resolve_family("shard:eventnews-detail")
        search_shard_family = _resolve_family("shard:eventnews-search")
        for e in events:
            eid = str(e.get("id") or "")
            if not eid:
                enriched.append(e)
                continue
            try:
                detail = _get(
                    client,
                    f"/api/v1/eventnews/{urllib.parse.quote(eid, safe='')}",
                    require_public_safe=True,
                )
            except httpx.HTTPStatusError:
                enriched.append(e)
                continue
            # 焦点 (2026-10-24 F0) は運用画面だけの内部表現。匿名公開の写しには出さない
            public_detail = {k: v for k, v in detail.items() if k != "focus"}
            public_detail = _annotate_event_member_details(public_detail, set(article_details))
            gated_detail = _gate(public_detail, f"eventnews/{eid}", event_shard_family)
            event_details[eid] = gated_detail
            search_text = _eventnews_search_text(e, gated_detail)
            event_search_texts[eid] = _gate(
                search_text, f"eventnews-search/{eid}", search_shard_family
            )
            enriched.append({**e, **_eventnews_filter_tags(detail)})

        total_bytes += _write_shards(out, "eventnews", event_details, SHARD_COUNTS["eventnews"])
        total_bytes += _write_shards(
            out,
            "eventnews-search",
            event_search_texts,
            SHARD_COUNTS["eventnews-search"],
        )
        total_bytes += _write(
            out / "eventnews.json", {"items": enriched}, _resolve_family("eventnews.json")
        )

        # SF-07: feed-options / actor-options を写しに実在する値だけに絞って書き出す
        if "/api/v1/feed-options" in deferred_refs:
            filtered_feeds = _filter_feed_options(
                deferred_refs["/api/v1/feed-options"], articles, enriched
            )
            total_bytes += _write(
                out / "api" / f"{_safe_name('/api/v1/feed-options')}.json",
                filtered_feeds,
                _resolve_family("/api/v1/feed-options"),
            )
        if "/api/v1/actor-options" in deferred_refs:
            filtered_actors = _filter_actor_options(
                deferred_refs["/api/v1/actor-options"], enriched, event_details
            )
            total_bytes += _write(
                out / "api" / f"{_safe_name('/api/v1/actor-options')}.json",
                filtered_actors,
                _resolve_family("/api/v1/actor-options"),
            )

    # --- 写しであることの宣言 ---
    # 画面はこれを読んで「○○時点の写し」を常時出す。無いとライブと見分けが付かない。
    # with_bodies は匿名公開のため常に false (frontend の MirrorBanner が本文なしの
    # 注記を出すのに読む。2026-10-04 以前は選べたが、いまは無条件)。
    meta = {
        "generated_at": generated_at.isoformat(),
        "kind": "ops-mirror",
        "window_days": args.days,
        "with_bodies": False,
        "counts": {"articles": len(articles), "eventnews": len(events)},
        **events_coverage(events, truncated=events_truncated),
        # 詳細の束の数。画面 (mirrorShards.ts) はこれで id → 束を引く
        "shards": dict(SHARD_COUNTS),
    }
    _write(out / "meta.json", meta, _resolve_family("meta.json"))

    # --- 最終関門 ---
    # ここまでの書き出しがすべて関門を抜けているはずだが、**信じずに確かめる**。
    _final_gate(out)

    unexpected = filter_intentional_drops(_DROPPED, _DROPS)
    for key, count in sorted(unexpected.items()):
        fam, _, rel_path = key.rpartition(":")
        for cand in _ALLOW:
            if key.startswith(f"{cand}:"):
                fam = cand
                rel_path = key[len(cand) + 1 :]
                break
        print(f"export_unknown_key family={fam} path={rel_path} count={count}", file=sys.stderr)
    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = report_path.with_suffix(report_path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(
                {"generated_at": generated_at.isoformat(), "dropped": unexpected},
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        tmp.replace(report_path)

    print(
        f"書き出し完了: 記事 {len(articles)} 件 / 事象 {len(events)} 件 "
        f"/ {total_bytes / 1024 / 1024:.1f} MB / 匿名公開 (本文なし)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
