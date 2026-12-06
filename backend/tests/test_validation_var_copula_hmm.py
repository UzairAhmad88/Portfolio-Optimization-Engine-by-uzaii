"""
Independent Mathematical Validation Suite: Workstreams E, F, & G
- Workstream E: Parametric & Empirical VaR / CVaR vs analytical Gaussian formulas & edge cases.
- Workstream F: Copula tail dependence (Clayton/Gumbel/Gaussian) & Euler CVaR decomposition.
- Workstream G: GaussianHMM convergence, stochastic transition rows, and strict causal invariance.
"""

from __future__ import annotations

import math
import numpy as np
import pytest
from scipy.stats import norm

from app.quant.copula_tail_risk import (
    compute_portfolio_tail_risk,
    compute_pseudo_observations,
    fit_clayton_copula,
    fit_gaussian_copula,
    fit_gumbel_copula,
)
from app.quant.regime_switching import GaussianHMM
from app.quant.var_cvar import (
    calculate_empirical_var_cvar,
    empirical_cvar,
    empirical_var,
    parametric_var_cvar,
)


# =============================================================================
# Workstream E: VaR & CVaR
# =============================================================================


def test_parametric_var_cvar_matches_analytical_gaussian_formulas():
    """
    Analytical Identity for Normal(mu_h, sigma_h):
      VaR_% = -mu_h + z_q * sigma_h
      CVaR_% = -mu_h + (phi(z_q) / (1 - q)) * sigma_h
    """
    v0 = 100_000.0
    mu_d = 0.0005
    vol_d = 0.012
    h = 10
    q = 0.99

    res = parametric_var_cvar(
        initial_capital=v0,
        periodic_mean_return=mu_d,
        periodic_volatility=vol_d,
        horizon_periods=h,
        confidence_level=q,
    )

    mu_h = mu_d * h
    sigma_h = vol_d * math.sqrt(h)
    z_q = float(norm.ppf(q))
    expected_var_pct = -mu_h + z_q * sigma_h
    expected_cvar_pct = -mu_h + (float(norm.pdf(z_q)) / (1.0 - q)) * sigma_h

    assert math.isclose(res.var_percentage, expected_var_pct, rel_tol=1e-12)
    assert math.isclose(res.cvar_percentage, expected_cvar_pct, rel_tol=1e-12)
    assert math.isclose(res.var_absolute, expected_var_pct * v0, rel_tol=1e-12)
    assert res.cvar_percentage >= res.var_percentage


def test_empirical_var_cvar_discrete_constant_and_invalid_inputs():
    """Tests empirical quantile/tail-mean, constant returns, and invalid confidence rejection."""
    losses = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0])
    v90 = empirical_var(losses, confidence_level=0.90)
    c90 = empirical_cvar(losses, confidence_level=0.90, var_threshold=v90)
    assert math.isclose(v90, 9.1, rel_tol=1e-9)
    assert math.isclose(c90, 10.0, rel_tol=1e-9)

    # Constant returns (zero volatility): VaR == CVaR == -constant_return
    const_losses = np.full(50, -0.002 * 10_000.0)
    const_res = calculate_empirical_var_cvar(
        terminal_losses=const_losses,
        initial_capital=10_000.0,
        confidence_level=0.95,
    )
    assert math.isclose(const_res.var_percentage, -0.002, rel_tol=1e-12)
    assert math.isclose(const_res.cvar_percentage, -0.002, rel_tol=1e-12)

    with pytest.raises(ValueError):
        empirical_var(losses, confidence_level=1.0)
    with pytest.raises(ValueError):
        empirical_var(losses, confidence_level=0.0)


# =============================================================================
# Workstream F: Copula & Tail Dependence
# =============================================================================


def test_copula_tail_dependence_and_euler_cvar_identity():
    """
    Validates:
    1. Pseudo-observations strictly in (0, 1).
    2. Clayton captures lower-tail dependence (lambda_L > 0, lambda_U == 0) on lower-tail correlated data.
    3. Gumbel has lambda_L == 0; Gaussian has lambda_L == lambda_U == 0.
    4. Euler Tail Risk Contribution identity: sum_i TRC_i == CVaR_alpha.
    """
    rng = np.random.default_rng(42)
    T = 400
    # Construct asymmetric lower-tail crash dependence
    z = rng.normal(0.0, 1.0, size=(T, 2))
    crash_mask = rng.random(T) < 0.12
    z[crash_mask, 0] = -3.5 + rng.normal(0.0, 0.2, size=np.sum(crash_mask))
    z[crash_mask, 1] = -3.5 + rng.normal(0.0, 0.2, size=np.sum(crash_mask))
    rets = z * 0.015

    U, _ = compute_pseudo_observations(rets, method="empirical")
    assert np.all((U > 0.0) & (U < 1.0))

    clay = fit_clayton_copula(U[:, 0], U[:, 1])
    gumb = fit_gumbel_copula(U[:, 0], U[:, 1])
    gaus = fit_gaussian_copula(U[:, 0], U[:, 1])

    assert clay["lower_tail_dependence"] > 0.1 and clay["upper_tail_dependence"] == 0.0
    assert gumb["lower_tail_dependence"] == 0.0
    assert gaus["lower_tail_dependence"] == 0.0 and gaus["upper_tail_dependence"] == 0.0

    # Euler decomposition identity on simulated or empirical returns
    w = np.array([0.4, 0.6])
    tr_res = compute_portfolio_tail_risk(weights=w, simulated_returns=rets, confidence_level=0.95)
    assert math.isclose(float(np.sum(tr_res["tail_risk_contributions"])), tr_res["portfolio_cvar"], rel_tol=1e-9)


# =============================================================================
# Workstream G: HMM & Causal Invariance
# =============================================================================


def test_hmm_stochastic_properties_and_strict_causal_invariance():
    """
    Critical Causal Invariance Test:
    Altering future observations after cutoff t0 must NOT change filtered
    causal probabilities P(S_t | x_{1:t}) for any t <= t0 (bit-for-bit invariant),
    whereas smoothed probabilities P(S_t | x_{1:T}) DO reflect future information.
    """
    rng = np.random.default_rng(101)
    # 2-regime synthetic series: 60 low-vol days then 60 high-vol days
    low_vol = rng.normal(0.0005, 0.005, size=60)
    high_vol = rng.normal(-0.001, 0.030, size=60)
    series_clean = np.concatenate([low_vol, high_vol])

    hmm = GaussianHMM(num_states=2, max_iter=50, tol=1e-4, random_state=42)
    hmm.fit(series_clean)
    assert hmm.is_fitted_
    assert hmm.A_ is not None
    assert np.allclose(np.sum(hmm.A_, axis=1), 1.0, atol=1e-10)
    # Volatility ordering: state 0 trace < state 1 trace
    assert float(np.trace(hmm.covs_[0])) <= float(np.trace(hmm.covs_[1]))

    cutoff = 59
    alpha_clean = hmm.predict_proba(series_clean, causal=True)
    gamma_clean = hmm.predict_proba(series_clean, causal=False)

    # Mutate ONLY observations strictly after cutoff
    series_future_shocked = series_clean.copy()
    series_future_shocked[cutoff + 1 :] = -0.25

    alpha_shocked = hmm.predict_proba(series_future_shocked, causal=True)
    gamma_shocked = hmm.predict_proba(series_future_shocked, causal=False)

    # Filtered causal probabilities up to cutoff must be bit-for-bit identical
    assert np.array_equal(alpha_clean[: cutoff + 1], alpha_shocked[: cutoff + 1])
    # Smoothed probabilities at or just before cutoff are affected by future shock
    assert not np.allclose(gamma_clean[cutoff], gamma_shocked[cutoff], atol=1e-9)
