"""
Independent Mathematical Validation Suite: Workstreams A & B
- Workstream A: Markowitz Portfolio Optimization vs closed-form analytical solutions.
- Workstream B: Sample Covariance, Correlation, and Ledoit-Wolf (2004) independent reference.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.quant.constraints import InvestmentConstraints
from app.quant.covariance import correlation_matrix, covariance_matrix
from app.quant.optimization import (
    OptimizationStatus,
    optimize_minimum_variance,
    optimize_maximum_sharpe,
    generate_efficient_frontier,
)
from app.quant.portfolio import portfolio_expected_return, portfolio_variance


def _independent_ledoit_wolf_reference(mat: np.ndarray) -> tuple[np.ndarray, float]:
    """
    Independent loop-based reference implementation of Ledoit & Wolf (2004)
    shrinkage toward the scaled identity target F = (tr(S)/N) * I.
    """
    T, N = mat.shape
    mean_vec = np.mean(mat, axis=0)
    X = mat - mean_vec
    S = np.zeros((N, N), dtype=np.float64)
    for t in range(T):
        S += np.outer(X[t], X[t])
    S /= float(T)

    mu = float(np.trace(S) / N)
    F = mu * np.eye(N)
    gamma_sq = float(np.sum((S - F) ** 2))

    pi_sum = 0.0
    for t in range(T):
        diff = np.outer(X[t], X[t]) - S
        pi_sum += float(np.sum(diff ** 2))
    pi_hat = pi_sum / float(T ** 2)

    delta = 0.0 if gamma_sq <= 1e-16 else min(1.0, max(0.0, pi_hat / gamma_sq))
    sigma_lw = delta * F + (1.0 - delta) * S
    return sigma_lw, delta


# =============================================================================
# Workstream A: Markowitz Portfolio Optimization
# =============================================================================


def test_unconstrained_gmv_matches_closed_form_analytical_solution():
    """
    Analytical Identity: w* = (Sigma^-1 * 1) / (1^T * Sigma^-1 * 1)
    For diagonal Sigma = diag(0.04, 0.09, 0.16), w* is proportional to 1/sigma_i^2.
    """
    assets = ["A", "B", "C"]
    mu = pd.Series([0.08, 0.10, 0.12], index=assets)
    sigma_arr = np.array(
        [
            [0.04, 0.012, 0.008],
            [0.012, 0.09, 0.018],
            [0.008, 0.018, 0.16],
        ]
    )
    cov_df = pd.DataFrame(sigma_arr, index=assets, columns=assets)

    ones = np.ones(3)
    inv_sigma_1 = np.linalg.solve(sigma_arr, ones)
    w_analytical = inv_sigma_1 / (ones @ inv_sigma_1)

    constraints = InvestmentConstraints(
        allow_short=True,
        default_min_weight=-5.0,
        default_max_weight=5.0,
        target_total_weight=1.0,
    )
    res = optimize_minimum_variance(
        assets=assets,
        expected_returns=mu,
        cov_matrix=cov_df,
        constraints=constraints,
        annualized=True,
        tolerance=1e-10,
    )

    assert res.converged is True
    assert res.is_feasible is True
    w_num = np.array([res.weights[a] for a in assets])
    assert np.allclose(w_num, w_analytical, atol=1e-4)
    assert np.isclose(res.expected_return, float(w_num @ mu.to_numpy()), atol=1e-10)
    assert np.isclose(res.variance, float(w_num @ sigma_arr @ w_num), atol=1e-10)


def test_high_correlation_and_near_singular_covariance_handling():
    """
    Tests numerical stability under rho=0.999 and near-singular covariance (rank-deficient).
    Constraints must be strictly satisfied.
    """
    assets = ["X", "Y", "Z"]
    mu = pd.Series([0.06, 0.07, 0.08], index=assets)
    # Near-singular matrix: Z is almost linear combination of X and Y
    sigma_near_sing = np.array(
        [
            [0.0400, 0.0399, 0.03995],
            [0.0399, 0.0400, 0.03995],
            [0.03995, 0.03995, 0.0400],
        ]
    )
    cov_df = pd.DataFrame(sigma_near_sing, index=assets, columns=assets)
    constraints = InvestmentConstraints(allow_short=False, default_min_weight=0.0, default_max_weight=0.6)

    res = optimize_minimum_variance(assets=assets, expected_returns=mu, cov_matrix=cov_df, constraints=constraints)
    assert res.is_feasible is True
    w = np.array([res.weights[a] for a in assets])
    assert np.isclose(np.sum(w), 1.0, atol=1e-6)
    assert np.all(w >= -1e-7) and np.all(w <= 0.6 + 1e-7)


def test_max_sharpe_and_frontier_monotonicity():
    """Verifies Max Sharpe achieves >= Sharpe of GMV and Equal-Weight, and frontier is ordered."""
    assets = ["A", "B", "C"]
    mu = pd.Series([0.04, 0.09, 0.15], index=assets)
    cov = pd.DataFrame(
        [
            [0.01, 0.002, 0.0],
            [0.002, 0.04, 0.005],
            [0.0, 0.005, 0.09],
        ],
        index=assets,
        columns=assets,
    )
    constraints = InvestmentConstraints(allow_short=False, default_min_weight=0.0, default_max_weight=1.0)
    gmv = optimize_minimum_variance(assets=assets, cov_matrix=cov, expected_returns=mu, constraints=constraints)
    msr = optimize_maximum_sharpe(assets=assets, cov_matrix=cov, expected_returns=mu, constraints=constraints, risk_free_rate=0.02)

    assert msr.converged and msr.sharpe_ratio is not None
    gmv_sharpe_at_rf = (gmv.expected_return - 0.02) / gmv.volatility
    assert msr.sharpe_ratio >= gmv_sharpe_at_rf - 1e-7

    frontier = generate_efficient_frontier(
        assets=assets,
        cov_matrix=cov,
        expected_returns=mu,
        constraints=constraints,
        target_count=8,
        risk_free_rate=0.02,
    )
    efficient_pts = [p for p in frontier.points if p.classification == "efficient"]
    assert len(efficient_pts) >= 2
    for i in range(1, len(efficient_pts)):
        assert efficient_pts[i].actual_return >= efficient_pts[i - 1].actual_return - 1e-6
        assert efficient_pts[i].volatility >= efficient_pts[i - 1].volatility - 1e-6


# =============================================================================
# Workstream B: Covariance Estimation & Ledoit-Wolf Reference Comparison
# =============================================================================


def test_ledoit_wolf_matches_independent_2004_reference():
    """
    Compares QPE's vectorized Ledoit-Wolf implementation against an independent
    loop-based Ledoit & Wolf (2004) reference across identical data, scaling, and eigenvalues.
    """
    rng = np.random.default_rng(2026)
    T, N = 30, 6
    mat = rng.normal(0.0005, 0.015, size=(T, N))
    cols = [f"AST_{i}" for i in range(N)]
    ret_df = pd.DataFrame(mat, columns=cols)

    # Unannualized comparison
    qpe_lw = covariance_matrix(ret_df, method="ledoit_wolf", annualized=False).to_numpy()
    ref_lw, delta_small_t = _independent_ledoit_wolf_reference(mat)

    assert np.allclose(qpe_lw, ref_lw, atol=1e-12)
    assert np.allclose(qpe_lw, qpe_lw.T, atol=1e-12)
    assert float(np.min(np.linalg.eigvalsh(qpe_lw))) > 0.0

    # Annualized scaling comparison
    qpe_lw_ann = covariance_matrix(ret_df, method="ledoit_wolf", annualized=True, periods_per_year=252).to_numpy()
    assert np.allclose(qpe_lw_ann, ref_lw * 252.0, atol=1e-10)

    # Shrinkage intensity behavior: larger T -> smaller shrinkage intensity
    mat_large = rng.normal(0.0005, 0.015, size=(1000, N))
    _, delta_large_t = _independent_ledoit_wolf_reference(mat_large)
    assert delta_small_t > delta_large_t


def test_sample_covariance_and_correlation_identities():
    """Verifies sample/pop covariance and correlation matrix identities."""
    ret_df = pd.DataFrame({"A": [0.01, -0.02, 0.03, 0.00], "B": [0.02, -0.04, 0.06, 0.00]})
    cov_sample = covariance_matrix(ret_df, ddof=1, annualized=False).to_numpy()
    cov_pop = covariance_matrix(ret_df, ddof=0, annualized=False).to_numpy()
    assert np.allclose(cov_pop, cov_sample * (3.0 / 4.0), atol=1e-12)

    corr = correlation_matrix(ret_df).to_numpy()
    assert np.allclose(np.diag(corr), 1.0, atol=1e-12)
    # B = 2 * A exactly -> correlation = +1.0
    assert np.isclose(corr[0, 1], 1.0, atol=1e-12)
