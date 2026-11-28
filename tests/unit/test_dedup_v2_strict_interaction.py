"""重複判定の 2 つの再設計 (dedup_v2 と dedup_strict) の組み合わせ (2026-11-28)。

- 旗をすべて 0 (と v2 / CVE 群の shadow) にした判定は main 3611bcda と完全に同じ
  (``BASELINE`` は統合前のコードで ``dedup_interaction_fixtures.run_sequence`` を回した値)。
- 各旗の単独と組み合わせで、変わる記事と変わり方を固定する。
- 影の当て直し (``record_dedup_strict_shadow``) は判定・同じ run の記憶を変えず、層のログを
  二重に出さない。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from src.cti.dedup_strict import DedupStrictOptions
from src.cti.identity_dedup import check_pre_post_dedup
from src.pipeline.dedup_strict_shadow import record_dedup_strict_shadow
from tests.unit.dedup_interaction_fixtures import SEQUENCE, run_sequence, seed

#: main 3611bcda で生成 (旗 DEDUP_VICTIM_ORG_V2 / DEDUP_CVE_SET の組 → 判定の並び)
BASELINE: dict[str, list[list[str | None]]] = {
    "0/0": [
        ["m1", None, None],
        ["m2", "victim_org dedup: prior post 24h (org=委託先システムズ, article=p1)", "p1"],
        ["m3", "cross-ch dedup: prior post 48h (None)", "p2"],
        ["m4", "victim_org dedup: prior post 24h (org=Beta工業, article=p2)", "p2"],
        ["m5", "victim_org dedup: prior post 24h (org=Gamma銀行, article=p3)", "p3"],
        ["m6", "victim_org dedup: prior post 24h (org=Delta病院, article=p4)", "p4"],
        ["m7", "victim_org dedup: prior post 24h (org=Epsilon電機, article=p5)", "p5"],
        ["m8", None, None],
        ["m9", None, None],
        ["m10", None, None],
        ["m11", None, None],
        ["m12", None, None],
        ["m13", "victim_org dedup: prior post 24h (org=委託先システムズ, article=p1)", "p1"],
        ["m14", "cross-ch dedup: same key in this run (k4)", "m13"],
        ["m15", None, None],
        ["m16", "victim_org dedup: prior post 24h (org=委託先システムズ, article=p1)", "p1"],
        ["m17", None, None],
    ],
    "0/1": [
        ["m1", None, None],
        ["m2", "victim_org dedup: prior post 24h (org=委託先システムズ, article=p1)", "p1"],
        ["m3", "cross-ch dedup: prior post 48h (None)", "p2"],
        ["m4", "victim_org dedup: prior post 24h (org=Beta工業, article=p2)", "p2"],
        ["m5", "victim_org dedup: prior post 24h (org=Gamma銀行, article=p3)", "p3"],
        ["m6", "victim_org dedup: prior post 24h (org=Delta病院, article=p4)", "p4"],
        ["m7", "victim_org dedup: prior post 24h (org=Epsilon電機, article=p5)", "p5"],
        ["m8", "cve_set dedup: prior post 48h (vuln, article=p6)", "p6"],
        ["m9", "cve_set dedup: prior post 48h (None, article=p7)", "p7"],
        ["m10", None, None],
        ["m11", None, None],
        ["m12", None, None],
        ["m13", "victim_org dedup: prior post 24h (org=委託先システムズ, article=p1)", "p1"],
        ["m14", "cross-ch dedup: same key in this run (k4)", "m13"],
        ["m15", "cve_set dedup: prior post 48h (vuln, article=p6)", "p6"],
        ["m16", "victim_org dedup: prior post 24h (org=委託先システムズ, article=p1)", "p1"],
        ["m17", "cve_set dedup: same CVE set in this run", "m16"],
    ],
    "1/0": [
        ["m1", "victim_org dedup: prior post 24h (org=example商事, article=p1)", "p1"],
        ["m2", "victim_org dedup: prior post 24h (org=委託先システムズ, article=p1)", "p1"],
        ["m3", "cross-ch dedup: prior post 48h (None)", "p2"],
        ["m4", "victim_org dedup: prior post 24h (org=beta工業, article=p2)", "p2"],
        ["m5", None, None],
        ["m6", "victim_org dedup: prior post 24h (org=delta病院, article=p4)", "p4"],
        ["m7", "victim_org dedup: prior post 24h (org=epsilon電機, article=p5)", "p5"],
        ["m8", None, None],
        ["m9", None, None],
        ["m10", None, None],
        ["m11", "victim_org dedup: same org in this run (org=theta)", "m10"],
        ["m12", "victim_org dedup: same org in this run (org=iota)", "m10"],
        ["m13", "victim_org dedup: prior post 24h (org=委託先システムズ, article=p1)", "p1"],
        ["m14", "cross-ch dedup: same key in this run (k4)", "m13"],
        ["m15", None, None],
        ["m16", "victim_org dedup: prior post 24h (org=委託先システムズ, article=p1)", "p1"],
        ["m17", None, None],
    ],
    "1/1": [
        ["m1", "victim_org dedup: prior post 24h (org=example商事, article=p1)", "p1"],
        ["m2", "victim_org dedup: prior post 24h (org=委託先システムズ, article=p1)", "p1"],
        ["m3", "cross-ch dedup: prior post 48h (None)", "p2"],
        ["m4", "victim_org dedup: prior post 24h (org=beta工業, article=p2)", "p2"],
        ["m5", None, None],
        ["m6", "victim_org dedup: prior post 24h (org=delta病院, article=p4)", "p4"],
        ["m7", "victim_org dedup: prior post 24h (org=epsilon電機, article=p5)", "p5"],
        ["m8", "cve_set dedup: prior post 48h (vuln, article=p6)", "p6"],
        ["m9", "cve_set dedup: prior post 48h (None, article=p7)", "p7"],
        ["m10", None, None],
        ["m11", "victim_org dedup: same org in this run (org=theta)", "m10"],
        ["m12", "victim_org dedup: same org in this run (org=iota)", "m10"],
        ["m13", "victim_org dedup: prior post 24h (org=委託先システムズ, article=p1)", "p1"],
        ["m14", "cross-ch dedup: same key in this run (k4)", "m13"],
        ["m15", "cve_set dedup: prior post 48h (vuln, article=p6)", "p6"],
        ["m16", "victim_org dedup: prior post 24h (org=委託先システムズ, article=p1)", "p1"],
        ["m17", "cve_set dedup: same CVE set in this run", "m16"],
    ],
}

OFF = DedupStrictOptions()
ROOT = DedupStrictOptions(root_delivered=True)
PRIMARY = DedupStrictOptions(victim_primary=True)
BOTH = DedupStrictOptions(root_delivered=True, victim_primary=True)


def _set_modes(monkeypatch: pytest.MonkeyPatch, v2: str, cve_set: str) -> None:
    monkeypatch.setenv("DEDUP_VICTIM_ORG_V2", v2)
    monkeypatch.setenv("DEDUP_CVE_SET", cve_set)


def _run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, v2: str, cve_set: str, options: Any
) -> list[list[Any]]:
    _set_modes(monkeypatch, v2, cve_set)
    tmp_path.mkdir(parents=True, exist_ok=True)
    return run_sequence(seed(tmp_path / "d.db"), options)


def _diff(base: list[list[Any]], got: list[list[Any]]) -> dict[str, list[Any]]:
    """基準から変わった記事 → [理由, 根]。"""
    return {g[0]: g[1:] for b, g in zip(base, got, strict=True) if b != g}


class TestFlagsOffAreBaseline:
    @pytest.mark.parametrize("v2", ["0", "shadow", "1"])
    @pytest.mark.parametrize("cve_set", ["0", "shadow", "1"])
    @pytest.mark.parametrize("options", [None, OFF], ids=["no-arg", "default-options"])
    def test_decisions_identical_to_main(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        v2: str,
        cve_set: str,
        options: DedupStrictOptions | None,
    ) -> None:
        # shadow は 0 と同じ判定 (記録だけ)
        key = f"{'1' if v2 == '1' else '0'}/{'1' if cve_set == '1' else '0'}"
        assert _run(tmp_path, monkeypatch, v2, cve_set, options) == BASELINE[key]


class TestEachStrictFlagAlone:
    def test_root_delivered_only_changes_undelivered_roots(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        got = _run(tmp_path, monkeypatch, "0", "0", ROOT)
        assert _diff(BASELINE["0/0"], got) == {
            "m3": [None, None],  # dedup_key の根 p2 は配信されていない
            "m4": [None, None],  # victim_org の根 p2 は配信されていない
            "m14": [None, None],  # 同じ run の根 m13 は抑止された
        }

    def test_victim_primary_only_changes_victim_layer(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        got = _run(tmp_path, monkeypatch, "0", "0", PRIMARY)
        assert _diff(BASELINE["0/0"], got) == {
            "m2": [None, None],  # 委託先は p1 の主たる被害組織でない
            "m5": [None, None],  # 根がまとめ記事
            "m6": [None, None],  # 根が統計記事
            "m7": [None, None],  # Epsilon は 2 番目
            "m13": [None, None],  # 委託先 (m14 は m13 が通ったので従来どおり m13 で抑止)
            "m16": [None, None],
        }


class TestCombinations:
    def test_v2_on_with_primary_checks_normalized_primary(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        got = _run(tmp_path, monkeypatch, "1", "0", PRIMARY)
        assert _diff(BASELINE["1/0"], got) == {
            "m2": [None, None],
            "m6": [None, None],  # 統計の根は主たる被害組織の照合では根にしない
            "m7": [None, None],
            "m12": [None, None],  # 同じ run: Iota は m10 の主たる被害組織でない
            # 委託先を主たる被害組織とする記事どうし (m2 が通って同じ run の根になる)
            "m13": ["victim_org dedup: same org in this run (org=委託先システムズ)", "m2"],
            "m16": ["victim_org dedup: same org in this run (org=委託先システムズ)", "m2"],
        }
        by_id = {r[0]: r for r in got}
        # 法人格の揺れは主たる被害組織どうしでも一致 (正規化した鍵で比べる)
        assert by_id["m1"][2] == "p1"
        # 同じ run: Theta は m10 の主たる被害組織
        assert by_id["m11"][1:] == ["victim_org dedup: same org in this run (org=theta)", "m10"]

    def test_v2_on_with_root_delivered(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        got = _run(tmp_path, monkeypatch, "1", "0", ROOT)
        assert _diff(BASELINE["1/0"], got) == {
            "m3": [None, None],
            "m4": [None, None],  # 正規化の照合器も配信済みの根だけ
            "m14": [None, None],
        }

    def test_cve_set_on_with_root_delivered(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        got = _run(tmp_path, monkeypatch, "0", "1", ROOT)
        assert _diff(BASELINE["0/1"], got) == {
            "m3": [None, None],
            "m4": [None, None],
            "m9": [None, None],  # CVE 群の根 p7 は配信されていない
            "m14": [None, None],
            "m17": [None, None],  # 同じ run の CVE 群の根 m16 は抑止された
        }

    def test_all_on(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        got = _run(tmp_path, monkeypatch, "1", "1", BOTH)
        assert got == [
            ["m1", "victim_org dedup: prior post 24h (org=example商事, article=p1)", "p1"],
            ["m2", None, None],
            ["m3", None, None],
            ["m4", None, None],
            ["m5", None, None],
            ["m6", None, None],
            ["m7", None, None],
            ["m8", "cve_set dedup: prior post 48h (vuln, article=p6)", "p6"],
            ["m9", None, None],
            ["m10", None, None],
            ["m11", "victim_org dedup: same org in this run (org=theta)", "m10"],
            ["m12", None, None],
            ["m13", "victim_org dedup: same org in this run (org=委託先システムズ)", "m2"],
            # m13 は抑止されたので k4 の根にならない
            ["m14", None, None],
            ["m15", "cve_set dedup: prior post 48h (vuln, article=p6)", "p6"],
            ["m16", "victim_org dedup: same org in this run (org=委託先システムズ)", "m2"],
            # m16 は抑止されたので CVE 群の根にならない
            ["m17", None, None],
        ]


class TestStrictShadowOnTopOfV2:
    @pytest.mark.parametrize("v2,cve_set", [("shadow", "shadow"), ("1", "1")])
    def test_shadow_does_not_change_decisions_memory_or_double_log(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, v2: str, cve_set: str
    ) -> None:
        _set_modes(monkeypatch, v2, cve_set)
        repo = seed(tmp_path / "d.db")
        seen_keys: dict[str, str] = {}
        seen_cves: dict[str, str] = {}
        seen_orgs: dict[str, str] = {}
        seen_sets: list[tuple[str, frozenset[str]]] = []
        suppressed: set[str] = set()
        decisions: list[list[Any]] = []
        with capture_logs() as logs:
            for art_id, msg in SEQUENCE:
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
                )
                before = (dict(seen_keys), dict(seen_cves), dict(seen_orgs), list(seen_sets))
                record_dedup_strict_shadow(
                    options=BOTH,
                    production=result,
                    msg=msg,
                    art_id=art_id,
                    channel="watch",
                    dedup_repo=repo,
                    article=None,
                    seen_keys=seen_keys,
                    seen_cves=seen_cves,
                    suppressed_in_run=suppressed,
                    seen_victim_orgs=seen_orgs,
                    seen_cve_sets=seen_sets,
                )
                # 影の当て直しは本番の記憶を汚さない
                assert before == (seen_keys, seen_cves, seen_orgs, seen_sets)
                if result is not None:
                    suppressed.add(art_id)
                decisions.append(
                    [art_id, None, None]
                    if result is None
                    else [art_id, result.failure_reason, result.prior_article_id]
                )
        key = f"{'1' if v2 == '1' else '0'}/{'1' if cve_set == '1' else '0'}"
        assert decisions == BASELINE[key]
        events = [e["event"] for e in logs]
        # 層のログは本番の 1 回分だけ (影の当て直しでは出ない)
        skipped = [e for e in events if e.endswith("_dedup_skipped")]
        assert len(skipped) == sum(1 for d in decisions if d[1] is not None)
        if v2 == "shadow":
            v2_shadow = [e for e in logs if e["event"] == "victim_org_dedup_v2_shadow"]
            assert {e["article_id"] for e in v2_shadow} == {"m1", "m11", "m12"}
        # 影の記録: 本番と厳格な組の判定が違った記事
        strict = {e["article_id"] for e in logs if e["event"] == "dedup_strict_shadow"}
        all_on = {r[0] for r in _run(tmp_path / "x", monkeypatch, v2, cve_set, BOTH) if r[1]}
        prod = {d[0] for d in decisions if d[1]}
        assert strict >= prod ^ all_on
