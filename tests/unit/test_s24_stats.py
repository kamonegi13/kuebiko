"""s24 評価の判定の規則 (data/mlx/s24_stats.py) の単体テスト。"""

import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "data" / "mlx"))
st = importlib.import_module("s24_stats")  # data/mlx は型検査の対象外 (動的に読む)


def test_wilson_brackets_point_estimate() -> None:
    lo, hi = st.wilson(11, 300)
    assert lo < 11 / 300 < hi


def test_wilson_empty_sample_is_uninformative() -> None:
    assert st.wilson(0, 0) == (0.0, 1.0)


def test_mcnemar_symmetric_and_degenerate() -> None:
    assert st.mcnemar_exact(0, 0) == 1.0
    assert st.mcnemar_exact(3, 9) == st.mcnemar_exact(9, 3)
    assert st.mcnemar_exact(0, 10) < 0.01


def test_classify_abs_straddling_target_is_indeterminate() -> None:
    assert st.classify_abs(96, 100, 0.95) == "indeterminate"


def test_classify_abs_clear_pass_and_fail() -> None:
    assert st.classify_abs(990, 1000, 0.95) == "pass"
    assert st.classify_abs(80, 100, 0.95) == "fail"
    assert st.classify_abs(2, 300, 0.037, higher_is_better=False) == "pass"


def test_noninferior_fails_only_when_significantly_worse() -> None:
    base = [1] * 40 + [0] * 10
    worse = [0] * 15 + [1] * 25 + [0] * 10  # 基線だけ正が 15・候補だけ正が 0
    verdict, stats = st.classify_binary_diff(base, worse, goal="noninferior")
    assert verdict == "fail" and stats["b_only_base"] == 15


def test_noninferior_with_few_discordant_pairs_is_indeterminate() -> None:
    base = [1, 1, 0, 1]
    cand = [1, 0, 0, 1]
    assert st.classify_binary_diff(base, cand, goal="noninferior")[0] == "indeterminate"


def test_improve_requires_significance() -> None:
    base = [0] * 20 + [1] * 10
    better = [1] * 20 + [1] * 10
    assert st.classify_binary_diff(base, better, goal="improve")[0] == "pass"
    assert st.classify_binary_diff([0, 1, 0, 1], [1, 1, 0, 1], goal="improve")[0] == "indeterminate"


def test_paired_counts_rejects_misaligned() -> None:
    try:
        st.paired_counts([1, 0], [1])
    except ValueError:
        return
    raise AssertionError("長さ違いを通した")


def test_bootstrap_reproducible_and_signed() -> None:
    base = [0.5] * 30
    cand = [0.6] * 30
    a = st.bootstrap_diff(base, cand, n_boot=500)
    assert a == st.bootstrap_diff(base, cand, n_boot=500)
    assert a[0] > 0 and a[1] > 0


def test_overall_rules() -> None:
    v: dict[str, str] = {"a": "pass", "b": "indeterminate", "c": "pass"}
    assert st.overall(v, ["a", "c"])[0] == "合格"
    assert st.overall(v, ["a", "b"])[0].startswith("保留")
    assert st.overall({**v, "c": "fail"}, ["a", "b", "c"]) == ("不合格", ["c"])
    assert st.overall(v, ["a", "z"])[0].startswith("未測定")
