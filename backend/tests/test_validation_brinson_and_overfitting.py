"""
Independent Mathematical Validation Suite: Workstreams H & I
- Workstream H: Brinson-Fachler / BHB attribution & Cariño multi-period linking.
- Workstream I: Constant-return precision handling in overfitting diagnostics & CSCV/PBO/DSR.
"""

from __future__ import annotations

import math
import warnings
import numpy as np

from app.analytics.overfitting import compute_overfitting_diagnostics
from app.quant.performance_attribution import (
    compute_carino_multi_period_linking,
    compute_single_period_brinson,
)


# =============================================================================
# Workstream H: Brinson Performance Attribution
# =============================================================================


def test_brinson_fachler_hand_calculated_reconciliation():
    """
    Hand-calculated 3-sector Brinson-Fachler verification:
      Tech:   wp=0.50, wb=0.30, rp=0.10, rb=0.06
      Health: wp=0.30, wb=0.40, rp=0.04, rb=0.05
      Energy: wp=0.20, wb=0.30, rp=-0.02, rb=-0.02
      R_p = 0.50*0.10 + 0.30*0.04 + 0.20*(-0.02) = 0.050 + 0.012 - 0.004 = 0.058
      R_b = 0.30*0.06 + 0.40*0.05 + 0.30*(-0.02) = 0.018 + 0.020 - 0.006 = 0.032
      Active Return = 0.058 - 0.032 = 0.026
    """
    wp = {"Tech": 0.50, "Health": 0.30, "Energy": 0.20}
    wb = {"Tech": 0.30, "Health": 0.40, "Energy": 0.30}
    rp = {"Tech": 0.10, "Health": 0.04, "Energy": -0.02}
    rb = {"Tech": 0.06, "Health": 0.05, "Energy": -0.02}

    res = compute_single_period_brinson(wp, wb, rp, rb, method="brinson_fachler")
    assert math.isclose(res["portfolio_return"], 0.058, abs_tol=1e-12)
    assert math.isclose(res["benchmark_return"], 0.032, abs_tol=1e-12)
    assert math.isclose(res["active_return"], 0.026, abs_tol=1e-12)

    # Tech A = (0.50 - 0.30)*(0.06 - 0.032) = 0.0056; Health A = (-0.10)*(0.05 - 0.032) = -0.0018;
    # Energy A = (-0.10)*(-0.02 - 0.032) = +0.0052 => Total Alloc = 0.0090
    assert math.isclose(res["total_allocation_effect"], 0.0090, abs_tol=1e-12)
    # Tech S = 0.30*(0.04) = 0.012; Health S = 0.40*(-0.01) = -0.004; Energy S = 0 => Total Sel = 0.0080
    assert math.isclose(res["total_selection_effect"], 0.0080, abs_tol=1e-12)
    # Tech I = 0.20*0.04 = 0.008; Health I = (-0.10)*(-0.01) = 0.001; Energy I = 0 => Total Int = 0.0090
    assert math.isclose(res["total_interaction_effect"], 0.0090, abs_tol=1e-12)
    assert res["reconciliation_error"] < 1e-12


def test_carino_multi_period_linking_exact_compounded_reconciliation():
    """Verifies Cariño logarithmic linking reconciles linked effects to compounded active return."""
    p1 = compute_single_period_brinson(
        {"Tech": 0.6, "Bond": 0.4}, {"Tech": 0.5, "Bond": 0.5},
        {"Tech": 0.04, "Bond": 0.01}, {"Tech": 0.02, "Bond": 0.01},
    )
    p2 = compute_single_period_brinson(
        {"Tech": 0.55, "Bond": 0.45}, {"Tech": 0.5, "Bond": 0.5},
        {"Tech": -0.02, "Bond": 0.015}, {"Tech": -0.01, "Bond": 0.01},
    )

    carino = compute_carino_multi_period_linking([p1, p2])
    cum_p = (1.0 + p1["portfolio_return"]) * (1.0 + p2["portfolio_return"]) - 1.0
    cum_b = (1.0 + p1["benchmark_return"]) * (1.0 + p2["benchmark_return"]) - 1.0
    expected_active = cum_p - cum_b
    assert math.isclose(carino["cumulative_active_return"], expected_active, abs_tol=1e-8)
    assert carino["reconciliation_error"] < 1e-10


# =============================================================================
# Workstream I: Constant-Return Precision & Overfitting Diagnostics
# =============================================================================


def test_constant_and_near_constant_returns_emit_no_runtime_warning_and_disclose_undefined_moments():
    """
    Verifies that constant/near-constant return series in compute_overfitting_diagnostics:
    1. Do NOT emit scipy RuntimeWarning (catastrophic cancellation).
    2. Safely default skew=0.0, kurt=3.0.
    3. Explicitly append a diagnostic warning explaining moments are undefined.
    """
    T, N = 64, 4
    # Near-constant returns differing only at 1e-15 noise
    rng = np.random.default_rng(1)
    base = np.full((T, N), 0.001, dtype=np.float64)
    base += rng.normal(0.0, 1e-15, size=(T, N))

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", RuntimeWarning)
        res = compute_overfitting_diagnostics(
            returns_matrix=base,
            experiment_id="exp-const",
            experiment_name="Constant Returns Test",
            strategy_type="target_weights",
            dataset_id="ds-const",
            n_slices=4,
        )

    moment_warnings = [w for w in caught if "catastrophic cancellation" in str(w.message)]
    assert moment_warnings == []
    assert res.skewness == 0.0
    assert res.kurtosis == 3.0
    assert any("near-zero variance" in w for w in res.warnings)
