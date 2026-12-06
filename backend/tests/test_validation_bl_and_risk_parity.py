"""
Independent Mathematical Validation Suite: Workstreams C & D
- Workstream C: Black-Litterman prior, Idzorek Omega, posterior, and limiting cases.
- Workstream D: Risk Parity / ERC Euler identity and asymmetric risk equalization.
"""

from __future__ import annotations

import numpy as np
import pytest

from app.quant.black_litterman import (
    BlackLittermanView,
    build_view_matrices,
    calculate_implied_equilibrium_returns,
    compute_black_litterman_posterior,
)
from app.quant.risk_parity import (
    calculate_risk_contributions,
    solve_equal_risk_contribution,
)


# =============================================================================
# Workstream C: Black-Litterman Model
# =============================================================================


def test_black_litterman_equilibrium_and_limiting_cases():
    """
    Validates:
    1. Implied equilibrium prior: Pi = Rf + gamma * Sigma * w_eq
    2. No views -> posterior == prior
    3. Very low confidence (c=0.01) -> posterior stays close to prior
    4. Very high confidence (c=0.9999) -> P * mu_BL converges to view target q
    """
    assets = ["EQ_US", "EQ_EU", "BOND"]
    sigma = np.array(
        [
            [0.040, 0.018, 0.002],
            [0.018, 0.050, 0.003],
            [0.002, 0.003, 0.010],
        ]
    )
    w_eq = np.array([0.5, 0.3, 0.2])
    gamma = 2.5
    rf = 0.02
    tau = 0.05

    pi = calculate_implied_equilibrium_returns(sigma, w_eq, risk_aversion=gamma, risk_free_rate=rf)
    expected_pi = rf + gamma * (sigma @ w_eq)
    assert np.allclose(pi, expected_pi, atol=1e-12)

    # 1. No views: posterior expected returns == prior
    p0, q0, om0 = build_view_matrices([], assets, tau=tau, covariance=sigma)
    mu_none, _ = compute_black_litterman_posterior(pi, sigma, p0, q0, om0, tau=tau)
    assert np.allclose(mu_none, pi, atol=1e-12)

    # 2. Low confidence (c=0.01) -> negligible tilt from Pi
    view_low = [BlackLittermanView(view_type="absolute", assets=("EQ_US",), weights=(1.0,), target_return=0.20, confidence=0.01)]
    p_low, q_low, om_low = build_view_matrices(view_low, assets, tau=tau, covariance=sigma)
    mu_low, _ = compute_black_litterman_posterior(pi, sigma, p_low, q_low, om_low, tau=tau)
    diff_low = float(np.linalg.norm(mu_low - pi))

    # 3. High confidence (c=0.9999) -> posterior on EQ_US converges toward q=0.20
    view_high = [BlackLittermanView(view_type="absolute", assets=("EQ_US",), weights=(1.0,), target_return=0.20, confidence=0.9999)]
    p_high, q_high, om_high = build_view_matrices(view_high, assets, tau=tau, covariance=sigma)
    mu_high, _ = compute_black_litterman_posterior(pi, sigma, p_high, q_high, om_high, tau=tau)
    diff_high = float(np.linalg.norm(mu_high - pi))

    assert diff_low < diff_high
    assert abs(float(mu_high[0]) - 0.20) < 2e-3

    # 4. Dimension mismatch fails clearly
    with pytest.raises(ValueError):
        calculate_implied_equilibrium_returns(sigma, np.array([0.5, 0.5]), risk_aversion=gamma)


# =============================================================================
# Workstream D: Risk Parity & Equal Risk Contribution
# =============================================================================


def test_erc_euler_identity_and_asymmetric_risk_equalization():
    """
    Validates Euler decomposition identity: sum_i RC_i == sigma_p
    and ERC equalization across assets with heterogeneous volatilities and correlations.
    """
    vols = np.array([0.10, 0.25, 0.40])
    corr = np.array(
        [
            [1.0, 0.30, -0.20],
            [0.30, 1.0, 0.50],
            [-0.20, 0.50, 1.0],
        ]
    )
    sigma = np.outer(vols, vols) * corr

    erc_res = solve_equal_risk_contribution(sigma, min_weight=0.0, max_weight=1.0)
    assert erc_res["is_feasible"] is True
    assert erc_res["solver_status"] == "optimal"
    w = np.asarray(erc_res["weights"], dtype=float)
    assert np.isclose(np.sum(w), 1.0, atol=1e-6)

    mrc, trc, prc, port_vol = calculate_risk_contributions(w, sigma)

    # Independent check of sigma_p = sqrt(w^T Sigma w) and Euler identity sum(RC_i) == sigma_p
    expected_vol = float(np.sqrt(w @ sigma @ w))
    assert np.isclose(port_vol, expected_vol, atol=1e-10)
    assert np.isclose(float(np.sum(trc)), port_vol, atol=1e-10)

    # Lowest-volatility asset must receive highest weight; risk contributions must be equalized (1/3 each)
    assert w[0] > w[1] > w[2]
    assert np.allclose(prc, np.full(3, 1.0 / 3.0), atol=1e-4)
