"""閲覧面に定義の変更を残さない (CLAUDE.md §11、2026-09-16 改訂)。

配置基準:「**専用ページは閲覧のみ、定義の変更はすべて設定カテゴリ**」。
移設した画面に変更系が**取り残される**と、二重の入口ができて「片方だけ直す」事故の
温床になる (2026-09-16 だけで 3 回踏んだ型)。

⚠ **実行・再生成と承認キューは対象外** — 定義の変更ではない (計画 §2 の B/C 群)。
⚠ **直接操作も対象外** — 編集対象がレンダリングされた画面そのもの (C-2 群、widget 配置)。
"""

from __future__ import annotations

import re
from pathlib import Path

_FRONTEND = Path("frontend/src")

#: 閲覧面に残してはいけない「定義の変更」API 呼び出し → 移設先。
_DEFINITION_WRITES = {
    "pirApi.save": "設定 > SIR",
    "pirApi.toggle": "設定 > SIR",
    "pirApi.approve": "設定 > SIR",
    "pirApi.delete": "設定 > SIR",
    "jpciOperatorsApi.save": "設定 > 指定事業者名簿",
    "pagesApi.updateActor": "設定 > アクター辞書",
}

#: 変更を持ってよい面 (設定カテゴリ配下 + 編集画面そのもの)。
_ALLOWED_PREFIXES = (
    "frontend/src/pages/config/",
    "frontend/src/pages/PirEditPage.tsx",  # 設定配下の編集画面 (/app/config/sir/edit)
    # 辞書の編集フォーム本体。**設定タブからのみ mount** される
    # (ActorDetail は表示専用になった) — 下の test がそれを固定する。
    "frontend/src/pages/actors/ActorDetail.tsx",
)


def _offenders() -> list[str]:
    out: list[str] = []
    for f in (*_FRONTEND.rglob("*.ts"), *_FRONTEND.rglob("*.tsx")):
        path = str(f)
        if "__fixtures__" in path or path.startswith(_ALLOWED_PREFIXES):
            continue
        body = f.read_text(encoding="utf-8")
        for call, dest in _DEFINITION_WRITES.items():
            if call in body:
                out.append(f"{path}: {call} は {dest} にあるべき")
    return out


def test_viewing_pages_do_not_change_definitions() -> None:
    assert _offenders() == [], "閲覧面に定義の変更が残っている:\n" + "\n".join(_offenders())


def test_edit_routes_live_under_config() -> None:
    """定義の編集画面は設定配下の URL で到達する (旧 URL は転送のみ)。"""
    routes_body = (_FRONTEND / "routes.ts").read_text(encoding="utf-8")
    app_body = (_FRONTEND / "App.tsx").read_text(encoding="utf-8")

    assert '"/app/config/sir/edit"' in routes_body
    # 旧 URL は **転送のみ** — ルートとして生かさない (SF-08 で純関数 routes.ts へ分離)
    assert re.search(r"redirectTo:\s*`?/app/config/sir/edit", routes_body)
    assert "window.location.replace(resolved.redirectTo)" in app_body


def test_old_entry_points_redirect_rather_than_duplicate() -> None:
    """旧入口を残さない。二重の入口は「片方だけ直す」事故の温床。"""
    routes_body = (_FRONTEND / "routes.ts").read_text(encoding="utf-8")

    # 指定事業者名簿の旧ルートは転送に置き換わっている
    assert 'redirectTo: "/app/config#operators"' in routes_body
    assert '{ kind: "jpci-operators" }' not in routes_body


def test_pir_list_route_is_bound_to_the_right_function() -> None:
    """⚠ デコレータと関数の間にヘルパを挿し込むとルートが別関数に付く。

    2026-09-16 に実際に起きた: `_sir_usage_safe` を
    `@pir_api.get("")` の**直後**に挿入したため、SIR 一覧 API がヘルパに束縛され
    GET が 422 (body 必須) を返していた。**unit テストは通った** — API の経路を
    検査していなかったため。実データで叩いて初めて出た。
    """
    from src.ui.api.pir import pir_api

    listing = [
        r
        for r in pir_api.routes
        if getattr(r, "path", "") == "/api/v1/pir" and "GET" in getattr(r, "methods", set())
    ]

    assert len(listing) == 1
    assert getattr(listing[0], "name", "") == "list_pirs"


def test_actor_detail_is_view_only() -> None:
    """⭐ 辞書カードはアクター辞書ページと**脅威アクター面の両方**に載っている。

    編集を部品から外すことで **2 面が同時に閲覧専用になる** — 入口が 2 つでも
    部品が 1 つなので「片方だけ直す」事故が起きない。
    """
    body = (_FRONTEND / "pages/actors/ActorDetail.tsx").read_text(encoding="utf-8")

    # 表示/編集を切り替える内部状態を持たない
    assert "setEditMode" not in body
    # 編集は設定への**リンク**であってボタンではない
    assert "/app/config#actors" in body


def test_actor_edit_form_is_mounted_only_from_settings() -> None:
    """編集フォームを閲覧面から直接 mount しない。"""
    offenders = []
    for f in (*_FRONTEND.rglob("*.tsx"),):
        path = str(f)
        if "__fixtures__" in path or path.startswith("frontend/src/pages/config/"):
            continue
        if path.endswith("pages/actors/ActorDetail.tsx"):
            continue  # 定義元
        if "<ActorEditForm" in f.read_text(encoding="utf-8"):
            offenders.append(path)

    assert offenders == [], f"閲覧面が編集フォームを mount している: {offenders}"
