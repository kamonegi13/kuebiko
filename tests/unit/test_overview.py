"""概観集計の純ロジック (変化=delta + 内訳) の unit test。

DB 非依存の純関数 (_movers / _region_counts) を検証する。集計 SQL は live smoke で確認。
"""

from __future__ import annotations

from src.ui.services.overview import (
    _actionable_event_count,
    _build_attention,
    _is_roundup,
    _movers,
    _region_counts,
    _vuln_kpi,
)


def test_movers_computes_delta_and_sorts_by_current() -> None:
    cur = {"a": 10, "b": 5, "c": 3}
    prior = {"a": 6, "b": 8, "d": 2}
    out = _movers(cur, prior, top=4)
    by = {m["key"]: m for m in out}
    assert by["a"]["current"] == 10 and by["a"]["delta"] == 4  # 上昇
    assert by["b"]["delta"] == -3  # 下降
    assert by["c"]["prior"] == 0 and by["c"]["delta"] == 3  # 新規
    assert by["d"]["current"] == 0 and by["d"]["delta"] == -2  # 消滅 (前期のみ)
    # current 降順
    assert [m["key"] for m in out][:2] == ["a", "b"]


def test_movers_share_normalizes_volume_growth() -> None:
    # 発見1: 総量が倍増しても share が同じなら share_delta_pp は 0 (カバレッジ汚染除去)。
    cur = {"a": 20, "b": 20}  # total 40, a=50%
    prior = {"a": 10, "b": 10}  # total 20, a=50%
    out = _movers(cur, prior, top=2)
    by = {m["key"]: m for m in out}
    assert by["a"]["delta"] == 10  # 生 delta は +10 (誤誘導しうる)
    assert by["a"]["share_pct"] == 50.0
    assert by["a"]["share_delta_pp"] == 0.0  # 比重は不変 → 真のシフトなし


def test_movers_share_detects_real_shift() -> None:
    # 比重が実際に動いた場合は share_delta_pp が符号を持つ。
    cur = {"a": 30, "b": 10}  # a=75%
    prior = {"a": 10, "b": 10}  # a=50%
    out = _movers(cur, prior, top=2)
    by = {m["key"]: m for m in out}
    assert by["a"]["share_delta_pp"] == 25.0
    assert by["b"]["share_delta_pp"] == -25.0


def test_movers_share_zero_total_is_safe() -> None:
    out = _movers({}, {}, top=3)
    assert out == []
    out2 = _movers({"a": 0}, {}, top=1)
    assert out2[0]["share_pct"] == 0.0  # ゼロ除算しない


def test_is_roundup_detects_digest_titles() -> None:
    assert _is_roundup("今週の気になるセキュリティニュース - Issue #279")
    assert _is_roundup("Weekly Threat Roundup")
    assert _is_roundup("Security news digest")
    # 通常のアドバイザリ title は roundup でない
    assert not _is_roundup("Cisco Catalyst SD-WAN Manager のゼロデイ脆弱性")
    assert not _is_roundup("LockBit ransomware targets healthcare")


def test_build_attention_priority_and_cap() -> None:
    # 新規KEV > 新規アクター > 敵対spike > 日本増。 ≤5 件。
    notable = [
        {"tag": "new", "canonical": "NewActor", "nation": "中国"},
        {"tag": "spike", "canonical": "APT28", "nation": "ロシア"},
        {"tag": "spike", "canonical": "Unknown", "nation": ""},  # 国籍なしは spike 採用外
    ]
    kev_cards = [
        {"cves": ["CVE-2026-0001"], "tier": "T1", "reasons": ["KEV 12/9 追加", "悪用確認", "新規"]},
        {"cves": ["CVE-2026-0002"], "tier": "T0", "reasons": ["悪用確認", "日本で被害報告"]},
    ]
    out = _build_attention(kev_cards, notable, jp_delta=5)
    kinds = [i["kind"] for i in out]
    assert kinds[0] == "kev" and kinds[1] == "kev"  # KEV が先頭
    assert "new_actor" in kinds
    assert "spike" in kinds  # 国籍ありの spike のみ
    assert kinds.count("spike") == 1  # 国籍なしは除外
    assert "japan" in kinds
    assert len(out) <= 5


def test_build_attention_no_japan_when_flat() -> None:
    out = _build_attention([], [], jp_delta=0)
    assert out == []  # 何もなければ空 (空状態を優雅に)


def test_movers_top_limits() -> None:
    cur = {k: i for i, k in enumerate("abcdefgh")}
    out = _movers(cur, {}, top=3)
    assert len(out) == 3
    assert out[0]["current"] >= out[1]["current"] >= out[2]["current"]


def test_movers_label_of_applied() -> None:
    out = _movers({"x": 3}, {}, label_of=lambda k: f"L-{k}")
    assert out[0]["label"] == "L-x"
    # label_of なしは key そのまま
    assert _movers({"y": 1}, {})[0]["label"] == "y"


def test_region_counts_aggregates_countries() -> None:
    counts = {"JP": 5, "CN": 3, "GB": 2, "ZZ": 9}  # ZZ は未知 → 無視
    out = _region_counts(counts)
    assert out["east_asia"] == 8  # JP + CN
    assert out["europe"] == 2
    assert "ZZ" not in out
    assert set(out) == {"east_asia", "europe"}


def _card(tier: str, *reasons: str, cves: tuple[str, ...] = ("CVE-X",)) -> dict[str, object]:
    return {"tier": tier, "reasons": list(reasons), "cves": list(cves)}


def test_build_attention_kev_item_states_the_fact() -> None:
    cards = [_card("T1", "KEV 12/9 追加", "悪用確認", "新規", cves=("CVE-2026-1",))]
    out = _build_attention(cards, [], jp_delta=0)
    assert out[0]["label"] == "CVE-2026-1"
    assert "KEV 12/9 追加" in out[0]["detail"]


def test_vuln_kpi_counts_exploited_events_not_mentions() -> None:
    cur = [
        _card("T0", "悪用確認", cves=("CVE-A",)),
        _card("T1", "KEV 12/9 追加", "悪用確認", "新規", cves=("CVE-B", "CVE-C")),
        _card("T2", "悪用確認", cves=("CVE-D",)),
        _card("T3", "CVSS critical", cves=("CVE-E",)),  # 備える: 悪用中ではない
    ]
    prior = [_card("T2", "悪用確認", cves=("CVE-D",))]
    k = _vuln_kpi(cur, prior)
    assert k["current"] == 3 and k["prior"] == 1 and k["delta"] == 2
    assert k["new_count"] == 1 and k["new_cves"] == ["CVE-B", "CVE-C"]


def test_actionable_event_count_is_japan_exploited_or_newly_exploited() -> None:
    cards = [
        _card("T0", "悪用確認"),
        _card("T1", "悪用確認", "新規"),
        _card("T2", "悪用確認"),  # 継続中で日本関連でもない: 要対応には数えない
        _card("T3", "PoC 公開"),
    ]
    assert _actionable_event_count(cards) == 2


def test_one_big_event_counts_once_regardless_of_article_volume() -> None:
    # 記事が 100 本あっても 1 事象は 1 件 (収集量を重要性の代理にしない)
    assert _actionable_event_count([_card("T1", "悪用確認", "新規", cves=("CVE-A", "CVE-B"))]) == 1
