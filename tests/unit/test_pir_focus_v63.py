"""SIR 別の要点 v6.3 (短い答え、2026-12-11) の文面と切替の条件。

v6.3 は学習したモデルにだけ使う (文面だけを先に替えると崩れる = 12-10 の腕 C)。
教師 (data/mlx/teacher/pir_focus_v63.jsonl) の入力は、本番の v6.2 のプロンプトに
``trial_r2.to_v63`` の 3 つの置き換えを当てたもの。本番の v6.3 の描画がそれとバイト一致する
ことをここで固定する (学習と本番の入力の食い違いを防ぐ)。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.digest import focus_v6
from src.pir.evaluator import PirMatch
from src.pir.models import Pir, SpotlightConfig, StrongSignals
from src.tools import model_registry

# 置き換えの定義 (data/eval/focus_teacher_trial_1210/trial_r2.py の MISSION/RULES/PATTERN と同一)。
# data/ は公開リポに含めないため、ここに写して固定する。
MISSION_OLD = (
    "目的は SIR の問いに答えることで、match した article は 1 件ずつ、"
    "SIR に効くかどうかを判断します。"
)
MISSION_NEW = (
    "目的は SIR の問いに答えることです。match した article は照合済みなので、"
    "それらを根拠に、本日この SIR について何が言えるかを答えてください。"
)
RULES_NEW_LINES = (
    "- SIR の問いへの本日の答えを平叙文で書く。最初の文で、本日この SIR 領域で最も重要な動き"
    " (誰が・何を・何に対して) を述べる (単独で読める 1 文)",
    "- match した article は 1 件ずつ、SIR に効く核心の事実 (誰が・何を・何に対して・影響・留保) を"
    " 1 文で書く (細部・背景は書かない)。最初の文の根拠になった article は、"
    "最初の文で足りれば追加の文は不要",
    "- 1 文は 1 つの article だけを根拠にし、その article が書く行為者を主語にする"
    " (報じた媒体・調査した組織・被害組織・攻撃者を入れ替えない)",
    "- match した article が SIR に当たらないとは書かない。動きが無いとも書かない",
)
RULES_OLD_HEAD = "- 平叙文で書く (長さは事実の量で決まる)。"
RULES_OLD_TAIL = "は細部まで落とさない\n"
PATTERN_OLD = (
    "1 文に複数 article の事実を並べてよいが、どの article の事実かが主語"
    " (組織名・製品名・CVE 等) から特定できるように書く。"
    "複数 article に **同一のアクター名・同一の CVE** があるときは共通点として指摘してよい"
)
PATTERN_NEW = (
    "共通点の文は、複数 article に **同一のアクター名・同一の CVE** があり、"
    "その名前を明示するときだけ書く"
)
SIR_HEAD, RULES_HEAD = "## 対象 SIR", "## 出力ルール"


def _to_v63(prompt: str) -> str:
    """v6.2 の描画 → 教師の入力 (trial_r2.to_v63 と同じ置き換え)。"""
    assert prompt.count(MISSION_OLD) == 1
    assert prompt.count(PATTERN_OLD) == 1
    start = prompt.index(RULES_OLD_HEAD)
    end = prompt.index(RULES_OLD_TAIL, start) + len(RULES_OLD_TAIL)
    rules_new = "\n".join(RULES_NEW_LINES) + "\n"
    out = prompt[:start] + rules_new + prompt[end:]
    return out.replace(MISSION_OLD, MISSION_NEW).replace(PATTERN_OLD, PATTERN_NEW)


def _pir() -> Pir:
    return Pir(
        id="pir_x",
        title="テスト SIR",
        description="説明",
        enabled=True,
        strong_signals=StrongSignals(keywords=["k"]),
        spotlight=SpotlightConfig(enabled=False),
    )


def _match(i: int) -> PirMatch:
    return PirMatch(
        article_id=f"a{i}",
        title=f"Title {i}",
        url=f"https://example.com/{i}",
        feed_title="Feed",
        importance="high" if i == 1 else "medium",
        posted_channel="brief",
        created_at="2026-05-25T05:00:00+00:00",
        matched_via=("keywords",),
        summary=f"要約 {i} です。",
    )


@pytest.fixture
def v63_model(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.delenv(focus_v6.FLAG_ENV, raising=False)
    monkeypatch.setattr(focus_v6, "V63_MODEL_FAMILIES", ("kuebiko-sft:sv63test",))
    return "kuebiko-sft:sv63test"


class TestV63Wording:
    @pytest.mark.parametrize("n", [1, 2, 3])
    def test_v63_render_equals_teacher_conversion_of_v62(self, v63_model: str, n: int) -> None:
        # Arrange
        matches = [_match(i) for i in range(1, n + 1)]
        v62 = focus_v6.build_prompt(_pir(), matches, "kuebiko-sft:s26r")
        # Act
        v63 = focus_v6.build_prompt(_pir(), matches, v63_model)
        # Assert
        assert v62 is not None and v63 is not None
        assert v63 == _to_v63(v62)
        assert (
            v63[v63.index(SIR_HEAD) : v63.index(RULES_HEAD)]
            == (v62[v62.index(SIR_HEAD) : v62.index(RULES_HEAD)])
        )

    def test_v63_drops_not_applicable_instruction(self, v63_model: str) -> None:
        prompt = focus_v6.build_prompt(_pir(), [_match(1)], v63_model)
        assert prompt is not None
        assert "本 SIR には該当しない" not in prompt
        assert "1 件も落とさない" not in prompt
        assert "当たらないとは書かない" in prompt

    def test_v63_rubric_file_is_valid_for_composer(self) -> None:
        assert focus_v6.load_template(focus_v6.RUBRIC_PATH_V63) is not None


class TestV63Switch:
    def test_only_s27_family_uses_v63(self) -> None:
        # 2026-12-17: v6.3 を学習したのは s27 (教師 det17 の pir_focus 置換) だけ。
        # 本番の s26r は v6.2 のまま (s27 は割当が無いので本番は不変)
        assert model_registry.FOCUS_V63_PREFIXES == ("kuebiko-sft:s27",)
        assert not focus_v6.uses_v63("kuebiko-sft:s26r")

    def test_production_model_still_gets_v62(self) -> None:
        prompt = focus_v6.build_prompt(_pir(), [_match(1)], "kuebiko-sft:s26r")
        assert prompt is not None and "1 件も落とさない" in prompt

    def test_flag_forcing_v6_does_not_force_v63(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(focus_v6.FLAG_ENV, "1")
        prompt = focus_v6.build_prompt(_pir(), [_match(1)], "gemma4:26b")
        assert prompt is not None and "1 件も落とさない" in prompt

    def test_v63_family_matches_by_prefix(self, v63_model: str) -> None:
        assert focus_v6.uses_v63(v63_model + "i65")
        assert not focus_v6.uses_v63("kuebiko-sft:s26r")

    def test_rubric_paths_exist(self) -> None:
        assert Path(focus_v6.RUBRIC_PATH_V63).exists()
