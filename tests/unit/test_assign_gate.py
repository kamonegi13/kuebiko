"""台帳の割当に埋込の確認を課す関門 (2026-09-24)。

⚠ **発端**: 規則 (anchor/nation/token) による割当を Opus 盲検 362 組で測ると、「同じ情勢」は
anchor 31% / nation 10% / token 4% — 台帳の証拠の約 8 割が別事案か無関係だった。記事の要約と
情勢の題名の類似度 0.6 は、どの claim 種別でも「無関係」をほぼ全て落とし (2/132)、「同じ」の
88% を残す。
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import numpy as np
import pytest

from src.assessment.assign_gate import (
    ASSIGN_GATE_THRESHOLD,
    GateResult,
    evaluate_gate,
)


def _v(*xs: float) -> np.ndarray:
    a = np.asarray(xs, dtype=np.float32)
    return a / np.linalg.norm(a)


class TestEvaluateGate:
    def test_similar_pair_passes(self) -> None:
        r = evaluate_gate(article_vec=_v(1, 0.1), situation_vec=_v(1, 0))

        assert r.passed is True
        assert r.cos is not None and r.cos >= ASSIGN_GATE_THRESHOLD

    def test_dissimilar_pair_is_dropped(self) -> None:
        r = evaluate_gate(article_vec=_v(1, 0), situation_vec=_v(0, 1))

        assert r.passed is False

    def test_missing_vector_keeps_the_assignment(self) -> None:
        """⚠ 埋込が無ければ **割当を残す** (確認できないことを理由に挙動を変えない)。"""
        r = evaluate_gate(article_vec=None, situation_vec=_v(1, 0))

        assert r == GateResult(cos=None, passed=True)

    def test_threshold_is_inclusive(self) -> None:
        a = _v(1, 0)
        s = _v(ASSIGN_GATE_THRESHOLD, float(np.sqrt(1 - ASSIGN_GATE_THRESHOLD**2)))

        assert evaluate_gate(article_vec=a, situation_vec=s).passed is True


class TestApplyGateInLedger:
    """台帳の割当の直後に関門を通す (stateful._apply_assign_gate)。"""

    @staticmethod
    def _run(monkeypatch: pytest.MonkeyPatch, *, fail: bool = False):  # type: ignore[no-untyped-def]
        import asyncio
        from types import SimpleNamespace

        from src.assessment import assign_model, stateful

        monkeypatch.setattr(assign_model, "load_assign_model", lambda path=None: None)
        vecs = {"近い記事": _v(1, 0.1), "遠い記事": _v(0, 1), "情勢の題名": _v(1, 0)}

        async def fake_embed(texts):  # type: ignore[no-untyped-def]
            if fail:
                raise RuntimeError("埋込不可")
            return [vecs.get(t.split("\n")[0]) for t in texts]

        monkeypatch.setattr(stateful, "_embed_texts", fake_embed)
        texts = {"a1": "近い記事", "a2": "遠い記事"}
        saved: dict[str, object] = {}
        repo = SimpleNamespace(
            load_summary_embeddings=lambda ids: {},
            summary_embedding_inputs=lambda ids: {a: texts[a] for a in ids if a in texts},
            save_summary_embeddings=lambda vecs, model: saved.update(vecs) or len(vecs),
        )
        pool_by_id = {"a1": {"article_id": "a1"}, "a2": {"article_id": "a2"}}
        titles = {"s1": "情勢の題名"}
        return asyncio.run(
            stateful._apply_assign_gate(  # noqa: SLF001
                new_by_sid={"s1": ["a1", "a2"]},
                assigned_by_aid={"a1": "token", "a2": "token"},
                unassigned=[],
                pool_by_id=pool_by_id,
                situation_titles=titles,
                repo=repo,  # type: ignore[arg-type]
            )
        )

    def test_on_moves_dropped_articles_back_to_unassigned(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        new_by_sid, assigned_by, unassigned = self._run(monkeypatch)

        assert new_by_sid == {"s1": ["a1"]}
        assert "a2" not in assigned_by
        assert [a["article_id"] for a in unassigned] == ["a2"]

    def test_embedding_failure_keeps_assignments(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """関門の失敗で台帳の挙動を変えない。"""
        new_by_sid, _, unassigned = self._run(monkeypatch, fail=True)

        assert new_by_sid == {"s1": ["a1", "a2"]}
        assert unassigned == []


class TestMlPath:
    """モデルがあれば ML で判定し、無ければ埋込の関門に退避する (常時 ON)。"""

    @staticmethod
    def _run(monkeypatch: pytest.MonkeyPatch, *, model: object | None):  # type: ignore[no-untyped-def]
        import asyncio
        from types import SimpleNamespace

        from src.assessment import assign_model, stateful
        from tests.unit.test_assign_model import _keys

        monkeypatch.setattr(assign_model, "load_assign_model", lambda path=None: model)
        vecs = {"近い記事": _v(1, 0.1), "遠い記事": _v(0, 1), "情勢の題名": _v(1, 0)}

        async def fake_embed(texts):  # type: ignore[no-untyped-def]
            return [vecs.get(t) for t in texts]

        monkeypatch.setattr(stateful, "_embed_texts", fake_embed)
        texts = {"a1": "近い記事", "a2": "遠い記事"}
        repo = SimpleNamespace(
            load_summary_embeddings=lambda ids: {},
            summary_embedding_inputs=lambda ids: {a: texts[a] for a in ids if a in texts},
            save_summary_embeddings=lambda vecs, model: len(vecs),
            get_articles_by_ids=lambda ids: {
                a: SimpleNamespace(created_at="2026-09-03T00:00:00+00:00") for a in ids
            },
        )
        store = SimpleNamespace(evidence_ids_by_situation=lambda sids, assigned_by=None: {})
        art, sit = _keys()
        return asyncio.run(
            stateful._apply_assign_gate(  # noqa: SLF001
                new_by_sid={"s1": ["a1", "a2"]},
                assigned_by_aid={"a1": "token", "a2": "token"},
                unassigned=[],
                pool_by_id={"a1": {"article_id": "a1"}, "a2": {"article_id": "a2"}},
                situation_titles={"s1": "情勢の題名"},
                repo=repo,  # type: ignore[arg-type]
                art_keys={"a1": art, "a2": art},
                sit_keys={"s1": sit},
                store=store,  # type: ignore[arg-type]
            )
        )

    def test_ml_decides_when_model_is_present(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """ML が「遠い記事」を通せば、埋込の関門なら落ちる組でも残る。"""

        class _AlwaysYes:
            threshold = 0.5

            def probability(self, x: list[float]) -> float:
                return 0.9

        new_by_sid, _, unassigned = self._run(monkeypatch, model=_AlwaysYes())

        assert new_by_sid == {"s1": ["a1", "a2"]}
        assert unassigned == []

    def test_falls_back_to_embedding_gate_without_model(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        new_by_sid, _, unassigned = self._run(monkeypatch, model=None)

        assert new_by_sid == {"s1": ["a1"]}
        assert [a["article_id"] for a in unassigned] == ["a2"]


class TestProbeFeaturePath:
    """F2b 旗撤去後: ``_apply_assign_gate`` は probe を呼ばず base モデルを使う。"""

    def test_never_calls_probe_and_uses_base_model(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import asyncio
        from types import SimpleNamespace

        from src.assessment import assign_model, stateful
        from tests.unit.test_assign_model import _keys

        class _Base:
            threshold = 0.5

            def probability(self, x: list[float]) -> float:
                return 0.9

        monkeypatch.setattr(assign_model, "load_assign_model", lambda path=None: _Base())
        monkeypatch.setattr(assign_model, "load_assign_model_probe", lambda path=None: object())
        vecs = {"近い記事": _v(1, 0.1), "遠い記事": _v(0, 1), "情勢の題名": _v(1, 0)}

        async def fake_embed(texts):  # type: ignore[no-untyped-def]
            return [vecs.get(t) for t in texts]

        monkeypatch.setattr(stateful, "_embed_texts", fake_embed)
        probe_mock = AsyncMock(return_value=0.1)
        monkeypatch.setattr("src.assessment.assign_probe.probe_assign_p_yes", probe_mock)

        texts = {"a1": "近い記事", "a2": "遠い記事"}
        repo = SimpleNamespace(
            load_summary_embeddings=lambda ids: {},
            summary_embedding_inputs=lambda ids: {a: texts[a] for a in ids if a in texts},
            save_summary_embeddings=lambda vecs, model: len(vecs),
        )
        store = SimpleNamespace(evidence_ids_by_situation=lambda sids, assigned_by=None: {})
        art, sit = _keys()
        result = asyncio.run(
            stateful._apply_assign_gate(  # noqa: SLF001
                new_by_sid={"s1": ["a1", "a2"]},
                assigned_by_aid={"a1": "token", "a2": "token"},
                unassigned=[],
                pool_by_id={"a1": {"article_id": "a1"}, "a2": {"article_id": "a2"}},
                situation_titles={"s1": "情勢の題名"},
                repo=repo,  # type: ignore[arg-type]
                art_keys={"a1": art, "a2": art},
                sit_keys={"s1": sit},
                store=store,  # type: ignore[arg-type]
            )
        )

        assert result[0] == {"s1": ["a1", "a2"]}
        probe_mock.assert_not_called()
