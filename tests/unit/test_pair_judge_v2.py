"""群化の対の判定 v2 (定義 v2 の問いの確率 + 特徴量の RF、2026-11-27)。"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

import numpy as np
import pytest

from src.eventnews import judge_v2, pair_probe
from src.eventnews.judge_v2 import FEATURE_NAMES_V2, ArticleSide, PairProbe
from src.eventnews.models import MemberArticle
from src.eventnews.pair_features import FEATURE_NAMES
from src.storage.repo_pair_judge_v2 import PairJudgeV2ShadowRow, PairProbeRow, pair_key
from src.storage.run_history import RunHistoryRepository


def _member(aid: str, ts: datetime, title: str = "t") -> MemberArticle:
    return MemberArticle(
        article_id=aid,
        title=title,
        url=f"https://n.example/{aid}",
        feed_title="F",
        feed_url="https://n.example/feed",
        host="n.example",
        importance="medium",
        category="breach",
        status="posted",
        anchor_ts=ts,
        summary="s",
        body="b" * 300,
        entities=frozenset(),
    )


def _side(aid: str, vec: tuple[float, float], ts: datetime, **kw: object) -> ArticleSide:
    v = np.array(vec, dtype=np.float32)
    defaults: dict[str, object] = {
        "summary_vector": None,
        "kind": "breach",
        "capped": frozenset(),
        "uncapped": frozenset(),
        "gate_title": "t",
        "is_digest": False,
    }
    defaults.update(kw)
    return ArticleSide(member=_member(aid, ts), vector=v / np.linalg.norm(v), **defaults)  # type: ignore[arg-type]


T0 = datetime(2026, 11, 27, tzinfo=UTC)


def test_feature_names_are_base_then_extra_then_probe() -> None:
    assert FEATURE_NAMES_V2[: len(FEATURE_NAMES)] == tuple(FEATURE_NAMES)
    assert FEATURE_NAMES_V2[-5:] == ("p_def_同一", "p_def_系統", "p_def_包含", "p_def_別", "p_cur")


def test_feature_vector_extras_and_neutral_probe() -> None:
    lb = ("actor", "lockbit")
    a = _side("a", (1, 0), T0, uncapped=frozenset({lb}))
    b = _side("b", (1, 1), T0 + timedelta(hours=6), uncapped=frozenset({lb}), is_digest=True)

    f = judge_v2.feature_vector(a, b, None)

    named = dict(zip(FEATURE_NAMES_V2, f, strict=True))
    assert len(f) == len(FEATURE_NAMES_V2)
    assert named["gap_h"] == pytest.approx(6.0)
    assert (
        named["n_freq_only"] == 1.0
        and named["n_shared_capped"] == 0.0
        and named["no_shared"] == 0.0
    )
    assert named["digest_any"] == 1.0
    assert named["p_def_同一"] == 0.5 and named["p_cur"] == 0.5


def test_feature_vector_uses_probe_probabilities() -> None:
    a, b = _side("a", (1, 0), T0), _side("b", (0, 1), T0)
    pr = PairProbe(p_def={"同一": 0.7, "系統": 0.1, "包含": 0.1, "別": 0.1}, p_cur=0.9)

    named = dict(zip(FEATURE_NAMES_V2, judge_v2.feature_vector(a, b, pr), strict=True))

    assert named["p_def_同一"] == 0.7 and named["p_cur"] == 0.9 and named["no_shared"] == 1.0


def test_load_model_rejects_feature_mismatch(tmp_path: Path) -> None:
    bad = tmp_path / "m.json"
    bad.write_text(json.dumps({"feature_names": ["x"], "threshold": 0.5, "trees": []}))
    judge_v2.load_model.cache_clear()
    assert judge_v2.load_model(str(bad)) is None
    assert judge_v2.load_model(str(tmp_path / "missing.json")) is None


def test_load_model_and_threshold(tmp_path: Path) -> None:
    leaf = {"left": [-1], "right": [-1], "feature": [0], "threshold": [0.0], "proba": [0.9]}
    p = tmp_path / "m.json"
    p.write_text(
        json.dumps(
            {
                "feature_names": list(FEATURE_NAMES_V2),
                "threshold": 0.8,
                "trees": [leaf],
                "question_version": "v",
                "probe_model": "m",
            }
        )
    )
    judge_v2.load_model.cache_clear()
    m = judge_v2.load_model(str(p))
    assert m is not None
    assert m.approves([0.0] * len(FEATURE_NAMES_V2))


def test_mode_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(judge_v2.MODE_ENV, raising=False)
    assert judge_v2.mode() == "0"
    monkeypatch.setenv(judge_v2.MODE_ENV, "shadow")
    assert judge_v2.mode() == "shadow"
    monkeypatch.setenv(judge_v2.MODE_ENV, "1")
    assert judge_v2.mode() == "0"  # 適用はまだ無い


def test_definition_question_contains_both_articles_and_choices() -> None:
    q = pair_probe.definition_question(("題A", "要約A"), ("題B", "要約B"))
    assert q.startswith(pair_probe.DEFINITION)
    assert "記事A: 見出し: 題A\n要約: 要約A" in q and "記事B: 見出し: 題B" in q
    assert q.endswith("別=別の事象")


@pytest.mark.asyncio
async def test_probe_pair_keeps_none_on_failure() -> None:
    fake = AsyncMock(side_effect=[{"同一": 0.6, "系統": 0.2, "包含": 0.1, "別": 0.1}, None])
    with patch.object(pair_probe, "probe_choice", fake):
        pr = await pair_probe.probe_pair(
            ("a", "s", "f"),
            ("b", "s", "f"),
            config=object(),  # type: ignore[arg-type]  # probe_choice を差し替えるので中身は使わない
            model="m",
        )
    assert pr.p_def is not None and pr.p_def["同一"] == 0.6
    assert pr.p_cur is None


def test_repo_probe_cache_and_shadow(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "t.db")
    repo.put_pair_probes([PairProbeRow(pair_key("b", "a"), "v1", "m", {"同一": 0.9}, 0.8)])
    repo.put_pair_probes(
        [PairProbeRow(pair_key("a", "b"), "v1", "m", {"同一": 0.1}, 0.1)]
    )  # 既にあれば書かない

    got = repo.get_pair_probes(["a|b", "x|y"], question_version="v1", model="m")

    assert list(got) == ["a|b"] and got["a|b"].p_def == {"同一": 0.9}
    assert repo.get_pair_probes(["a|b"], question_version="v2", model="m") == {}
    n = repo.record_pair_judge_v2_shadow(
        [PairJudgeV2ShadowRow("a", "b", "i1", "i2", "knn", 0.3, False, 0.9, True)]
    )
    assert n == 1
    assert repo.purge_pair_judge_v2(days=0) >= 0


def test_recent_duplicate_pairs_reads_layer(tmp_path: Path) -> None:
    repo = RunHistoryRepository(db_path=tmp_path / "t.db")
    with repo._connect() as conn:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            "INSERT INTO articles (run_id, article_id, url, title, status, created_at,"
            " duplicate_of, failure_reason)"
            " VALUES (1, 'n1', 'https://n.example/1', 't', 'posted', ?, 'r1',"
            " 'victim_org dedup: x')",
            (datetime.now(UTC).isoformat(),),
        )

    assert repo.recent_duplicate_pairs(24) == [("n1", "r1", "victim_org dedup")]


def test_old_judge_marks_dedup_pairs_as_approved() -> None:
    from src.ui.services import pair_judge_v2_shadow as sh

    a, b = _side("a", (1, 0), T0), _side("b", (0, 1), T0)
    model = type(
        "M", (), {"probability": lambda self, f: 0.2, "joins": lambda self, f, **k: False}
    )()

    p, ok = sh._old(None, {"a": a, "b": b}, ("a", "b"), "dedup:cve dedup", model)

    assert ok is True and p == 0.2


def test_priority_puts_dedup_first_then_entity_then_knn_by_cos() -> None:
    from src.ui.services import pair_judge_v2_shadow as sh

    sides = {
        "a": _side("a", (1, 0), T0),
        "b": _side("b", (1, 1), T0),
        "c": _side("c", (1, 0.1), T0),
    }
    cands = {
        ("a", "b"): "knn",
        ("a", "c"): "knn",
        ("b", "c"): "entity",
        ("a", "x"): "dedup:cve dedup",
    }
    sides["x"] = _side("x", (0, 1), T0)

    order = sorted(cands, key=lambda p: sh._priority(sides, p, cands[p]))

    assert order == [("a", "x"), ("b", "c"), ("a", "c"), ("a", "b")]
