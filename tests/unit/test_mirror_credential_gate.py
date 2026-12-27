"""写しの資格情報の関門。

写しは限定公開とはいえエッジに置くので、鍵は載せない。
弾きすぎると関門を外したくなり結局守られなくなるので、**通すもの**も固定する。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from export_mirror import _assert_no_credentials  # noqa: E402


@pytest.mark.parametrize(
    ("name", "payload"),
    [
        # 鍵の置き場を指す値 (環境変数名)。鍵そのものではない。
        ("環境変数名", {"webhook_env_key": "DISCORD_WEBHOOK_ALERT"}),
        # アクター名に secret を含むものが実在する。キー名の部分一致では誤検知する。
        ("アクター名に secret", {"actor_lookup": {"global_secret_group": {"n": 1}}}),
        ("件数", {"cookie_count": 36}),
        ("記事本文", {"body": "The United States is considering " * 20}),
        ("空", {"api_key": ""}),
        # ⚠ 記事 URL の "task-host-flaw" が "sk-host-flaw…" に見えて止まった実例。
        # 語の途中に当てないことを固定する。
        (
            "記事 URL",
            {
                "article_id": "rss:https://www.bleepingcomputer.com/news/security/"
                "cisa-windows-task-host-flaw-now-exploited-by-ransomware"
            },
        ),
    ],
)
def test_allows(name: str, payload: dict[str, object]) -> None:
    _assert_no_credentials(payload, "t")


@pytest.mark.parametrize(
    ("name", "payload"),
    [
        # キー名に頼らない — 名前を変えた経路が素通りしないように値の形でも見る。
        ("Discord webhook", {"url": "https://discord.com/api/webhooks/123/AbCdEfGh_XyZ"}),
        (
            "Discord webhook (scheme 無しの例外文)",
            {"note": "Max retries exceeded with url: /api/webhooks/123/AbCdEfGh_XyZ (Caused by"},
        ),
        ("API キー (キー名なし)", {"note": "sk-ant-api03-AbCdEfGhIjKlMnOp"}),
        ("GitHub token (入れ子)", {"a": [{"b": "ghp_" + "A" * 24}]}),
        ("access_token", {"access_token": "eyJhbGciOiJIUzI1NiJ9abcdef"}),
        ("password", {"password": "correct-horse-battery"}),
    ],
)
def test_blocks(name: str, payload: dict[str, object]) -> None:
    with pytest.raises(SystemExit):
        _assert_no_credentials(payload, "t")


# ---- 運用画面のホスト名 (2026-11-20、11-19 監査 P0-1) ----

import export_mirror  # noqa: E402

_OPS = "ops.kuebiko.example"


def test_discord_text_is_stripped_from_mirror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export_mirror, "_ops_hosts", lambda: (_OPS,))
    out = tmp_path / "brief.json"
    export_mirror._write(
        out,
        {"brief": {"discord_text": f"… https://{_OPS}/app/daily-brief", "id": 1}},
        "/api/v1/intel-graph/daily-briefs/{id}",
    )
    assert "discord_text" not in out.read_text(encoding="utf-8")


def test_ops_host_in_other_field_stops_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export_mirror, "_ops_hosts", lambda: (_OPS,))
    with pytest.raises(SystemExit):
        export_mirror._write(
            tmp_path / "x.json",
            {"article": {"summary": f"see https://{_OPS}/app"}},
            "shard:article-detail",
        )


def test_public_domain_and_relative_links_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export_mirror, "_ops_hosts", lambda: (_OPS,))
    export_mirror._write(
        tmp_path / "ok.json",
        {"article": {"summary": "https://kuebiko.example/app/news と /app/daily-brief"}},
        "shard:article-detail",
    )


def test_final_gate_catches_ops_host_left_on_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(export_mirror, "_ops_hosts", lambda: (_OPS,))
    (tmp_path / "api").mkdir()
    (tmp_path / "api" / "left.json").write_text(f'{{"note": "https://{_OPS}/"}}', encoding="utf-8")
    with pytest.raises(SystemExit):
        export_mirror._final_gate(tmp_path)
