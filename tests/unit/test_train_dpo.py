"""Unit tests for scripts/cloud_train/train_dpo.py math and gradient parity."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("torch")
import torch  # noqa: E402
from torch.nn import functional  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/cloud_train"))
from train_dpo import dpo_sft_coeffs  # noqa: E402


@pytest.mark.parametrize(
    ("logp_c", "logp_r", "ref_c", "ref_r", "len_c", "beta", "sft_w"),
    [
        (-12.5, -14.2, -12.0, -13.0, 20, 0.1, 1.0),
        (-3.1, -2.5, -3.0, -3.0, 5, 0.2, 0.5),
        (-250.0, -245.0, -248.0, -248.0, 300, 0.1, 1.0),
        (-5.0, -5.0, -5.0, -5.0, 10, 0.1, 0.0),
    ],
)
def test_dpo_sft_coeffs_match_autograd(
    logp_c: float,
    logp_r: float,
    ref_c: float,
    ref_r: float,
    len_c: int,
    beta: float,
    sft_w: float,
) -> None:
    """Analytical decoupled-backward weights must match simultaneous autograd exactly."""
    w_c, w_r, dpo_l, sft_l, margin, acc = dpo_sft_coeffs(
        logp_c=logp_c,
        logp_r=logp_r,
        ref_c=ref_c,
        ref_r=ref_r,
        len_c=len_c,
        beta=beta,
        sft_weight=sft_w,
    )
    nll_c = torch.tensor(-logp_c, dtype=torch.float64, requires_grad=True)
    nll_r = torch.tensor(-logp_r, dtype=torch.float64, requires_grad=True)
    m = beta * (((-nll_c) - ref_c) - ((-nll_r) - ref_r))
    dpo = -functional.logsigmoid(m)
    sft = nll_c / len_c
    loss = dpo + sft_w * sft
    loss.backward()

    assert nll_c.grad is not None and nll_r.grad is not None
    assert w_c == pytest.approx(float(nll_c.grad.item()), rel=1e-9, abs=1e-12)
    assert w_r == pytest.approx(float(nll_r.grad.item()), rel=1e-9, abs=1e-12)
    assert dpo_l == pytest.approx(float(dpo.item()), rel=1e-9, abs=1e-12)
    assert sft_l == pytest.approx(float(sft.item()), rel=1e-9, abs=1e-12)
    assert margin == pytest.approx(float(m.item()), rel=1e-9, abs=1e-12)
    assert acc == (1.0 if float(m.item()) > 0.0 else 0.0)


def test_dpo_sft_push_directions() -> None:
    """Chosen NLL weight must be positive (minimize NLL); rejected NLL weight negative."""
    w_c, w_r, _, _, _, _ = dpo_sft_coeffs(
        logp_c=-10.0, logp_r=-10.0, ref_c=-10.0, ref_r=-10.0, len_c=10, beta=0.1, sft_weight=1.0
    )
    assert w_c > 0.0
    assert w_r < 0.0
