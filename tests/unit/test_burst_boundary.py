"""バースト顕在性は PIR 背骨の例外にしない (第 3 回独立レビュー #4、既定=認めない)。

日次バーストは「言及量の急増」= **収集網の観測**であり、重要性の定義ではない。
重要性の背骨は PIR → importance → channel (CLAUDE.md §13 設計原則 2)。バーストを
配信・重要度・記事選抜に効かせると、**収集量による優先度付け**が背骨を上書きする
(第 3 回独立レビューが U 型注入への批判として指摘した構造そのもの)。

指示では止まらないので、**import 境界の関門**で固定する: burst は朝ブリーフの
本文組み立てからのみ参照してよく、triage / routing / PIR 評価から参照してはならない。
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

_SRC = Path("src")
# バーストを参照してよいのは「表示のために本文へ差し込む」経路だけ
_ALLOWED = {
    Path("src/pipeline/runners.py"),  # 朝ブリーフ本文の組み立て
    Path("src/forecast/burst.py"),  # 実装本体
}
# 背骨側 (ここが burst を読んだら優先度付けが収集量に侵食される)
_BACKBONE_DIRS = ("src/pir", "src/tools", "src/cti", "src/taxonomy")
_BACKBONE_FILES = (
    "src/pipeline/filters.py",
    "src/pipeline/orchestrator.py",
    "src/pipeline/dispatch.py",
)


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
    return out


def _burst_importers() -> list[Path]:
    hits: list[Path] = []
    for py in _SRC.rglob("*.py"):
        if py in _ALLOWED:
            continue
        if any(m.startswith("src.forecast.burst") for m in _imports(py)):
            hits.append(py)
    return hits


# 件数・z を LLM へ渡していた narrative 系プロンプト (2026-08-22 に全面で撤去)。
# 1 サーフェスだけ直して別を取り残す事故を防ぐため、**全サーフェスを列挙して固定する**。
_NARRATIVE_PROMPTS = (
    "prompts/spotlight/pir_spotlight.j2",
    "prompts/spotlight/pir_spotlight_skeleton.j2",
    "prompts/synthesis/status_synthesis.j2",
    "prompts/synthesis/status_synthesis_skeleton.j2",
)

# 事象単位ニュース (docs/event_news_design.md §9) は narrative 系と同じ
# 「収集量を顕在性の代理にしない」規律には従うが、PIR spotlight/synthesis のような
# 鮮度 (freshness) 注意喚起の注入対象ではない (決定論の群化結果を精製する別の生成物)。
# 一律 assert のまま追加すると「freshness が無い」で誤って落ちるため、検査observationを
# 「顕在性を戻さない (negative)」と「鮮度注意喚起を残す (positive)」に分離してから加える。
_NO_SALIENCE_INJECTION_PROMPTS = (
    *_NARRATIVE_PROMPTS,
    "prompts/eventnews/refine_v7.j2",
    "prompts/eventnews/refine_v8.j2",
    "prompts/eventnews/refine_v9_slim.j2",
)


@pytest.mark.parametrize("path", _NO_SALIENCE_INJECTION_PROMPTS)
def test_prompts_carry_no_salience_injection(path: str) -> None:
    """narrative 系 + 事象ニュースに件数・z の顕在性ブロックを戻さない (#3/#4)。

    2026-08-22: forecast_indicators の z スパイクと nation_correlation の件数を撤去した
    (Spotlight の実測で 60 本中 34 本 = 57% が z を語っており、収集量が narrative の
    枠組みを駆動していた)。事象ニュース (2026-08-23 新設) も同じ規律の対象に含める —
    群サイズ・媒体数を importance に反映しない (docs/event_news_design.md §10) のと
    同型の禁止。
    """
    body = Path(path).read_text(encoding="utf-8")
    assert "forecast_indicators" not in body, path
    assert "nation_correlation" not in body, path


@pytest.mark.parametrize("path", _NARRATIVE_PROMPTS)
def test_narrative_prompts_carry_freshness_warning(path: str) -> None:
    """narrative 系 (spotlight/synthesis) は鮮度注意喚起 (freshness) を保持すること。

    **freshness は残す** — 「報道急増 ≠ 新規活動増、収集網が過去を掘り起こす」という
    注意喚起で、顕在性を持ち込むのとは向きが逆。事象ニュースはこの注意喚起の対象外
    (§9 は identifier gate / structured 出力の規律であり、鮮度文脈を注入しない) のため
    このテストの対象には含めない。
    """
    body = Path(path).read_text(encoding="utf-8")
    assert "freshness" in body, path


def test_burst_is_not_imported_outside_the_display_path() -> None:
    # Act
    importers = _burst_importers()

    # Assert — 増えたら「顕在性を背骨へ持ち込んだ」ということ
    assert importers == [], (
        "burst を表示経路の外から参照している: "
        f"{[str(p) for p in importers]} — 収集量による優先度付けは PIR 背骨と衝突する"
    )


@pytest.mark.parametrize("target", [*_BACKBONE_DIRS, *_BACKBONE_FILES])
def test_backbone_does_not_depend_on_burst(target: str) -> None:
    # Arrange
    root = Path(target)
    files = list(root.rglob("*.py")) if root.is_dir() else [root]

    # Act / Assert
    for py in files:
        assert not any(m.startswith("src.forecast.burst") for m in _imports(py)), (
            f"{py} が burst に依存している — 重要性の背骨は PIR → importance → channel"
        )
