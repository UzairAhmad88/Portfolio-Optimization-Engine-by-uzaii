"""
Unit tests for robust portfolio optimization and estimation uncertainty.

Verifies:
1. Covariance shrinkage targets (diagonal, scaled identity, constant correlation).
2. Shrinkage properties: lambda=0 reproduces sample, lambda=1 matches target, symmetry and PSD.
3. Expected-return uncertainty radii computation (SE-scaled and absolute).
4. Zero uncertainty (kappa=0) reproduces baseline optimization exactly (D1 = 0).
5. Hand-calculated Box-uncertainty problem matches analytical expectation.
6. Monotonicity of worst-case return with respect to uncertainty confidence level.
7. Mean-variance utility optimization with exact gradient.
8. Constraint feasibility enforcement and infeasibility diagnostic reporting.
9. 1D sensitivity parameter sweep over weight caps, uncertainty levels, and shrinkage.
"""

import math
import numpy as np
import pandas as pd
import pytest

from app.quant.constraints import AssetWeightBounds, InvestmentConstraints
from app.quant.optimization import OptimizationObjective
from app.quant.robust_optimization import (
    CovarianceShrinkageConfig,
    CovarianceShrinkageTarget,
    ExpectedReturnUncertaintyConfig,
    RobustObjective,
    UncertaintyModelType,
    compute_portfolio_diagnostics,
    compute_uncertainty_radii,
    optimize_robust_portfolio,
    run_constraint_sensitivity_sweep,
    shrink_covariance_matrix,
)


@pytest.fixture
def sample_market_data():
    """3-asset annual parameters for deterministic testing."""
    assets = ["AAPL", "MSFT", "GOOG"]
    expected_returns = pd.Series([0.15, 0.12, 0.10], index=assets)

    # 3x3 positive definite covariance matrix
    cov_arr = np.array(
        [
            [0.040, 0.015, 0.010],
            [0.015, 0.030, 0.012],
            [0.010, 0.012, 0.025],
        ]
    )
    cov_df = pd.DataFrame(cov_arr, index=assets, columns=assets)
    return assets, expected_returns, cov_df


def test_covariance_shrinkage_targets(sample_market_data):
    """Verifies diagonal, scaled identity, and constant correlation targets."""
    assets, _, cov_df = sample_market_data
    sample_arr = cov_df.to_numpy()

    # 1. Zero shrinkage reproduces sample covariance exactly
    shrunk_zero, _ = shrink_covariance_matrix(
        cov_df, target=CovarianceShrinkageTarget.DIAGONAL, intensity=0.0
    )
    np.testing.assert_allclose(shrunk_zero, sample_arr, atol=1e-12)

    # 2. 100% Diagonal shrinkage
    shrunk_diag, _ = shrink_covariance_matrix(
        cov_df, target=CovarianceShrinkageTarget.DIAGONAL, intensity=1.0
    )
    expected_diag = np.diag(np.diag(sample_arr))
    np.testing.assert_allclose(shrunk_diag, expected_diag, atol=1e-12)

    # 3. 100% Scaled Identity shrinkage
    shrunk_id, _ = shrink_covariance_matrix(
        cov_df, target=CovarianceShrinkageTarget.SCALED_IDENTITY, intensity=1.0
    )
    avg_var = np.trace(sample_arr) / 3.0
    expected_id = avg_var * np.eye(3)
    np.testing.assert_allclose(shrunk_id, expected_id, atol=1e-12)

    # 4. Intermediate shrinkage: 50%
    shrunk_half, _ = shrink_covariance_matrix(
        cov_df, target=CovarianceShrinkageTarget.DIAGONAL, intensity=0.5
    )
    expected_half = 0.5 * sample_arr + 0.5 * expected_diag
    np.testing.assert_allclose(shrunk_half, expected_half, atol=1e-12)

    # Invariants: symmetry and PSD
    assert np.allclose(shrunk_half, shrunk_half.T, atol=1e-12)
    assert np.all(np.linalg.eigvalsh(shrunk_half) >= 0.0)


def test_covariance_constant_correlation_target(sample_market_data):
    """Verifies constant correlation shrinkage target formulation."""
    assets, _, cov_df = sample_market_data
    sample_arr = cov_df.to_numpy()

    shrunk_const, _ = shrink_covariance_matrix(
        cov_df, target=CovarianceShrinkageTarget.CONSTANT_CORRELATION, intensity=1.0
    )

    # Verify diagonals match sample variances
    np.testing.assert_allclose(np.diag(shrunk_const), np.diag(sample_arr), atol=1e-12)

    # Verify all pairwise correlations in the target are equal
    stds = np.sqrt(np.diag(sample_arr))
    corr_target = shrunk_const / np.outer(stds, stds)
    off_diags = [corr_target[0, 1], corr_target[0, 2], corr_target[1, 2]]
    assert math.isclose(off_diags[0], off_diags[1], abs_tol=1e-6)
    assert math.isclose(off_diags[1], off_diags[2], abs_tol=1e-6)


def test_zero_uncertainty_reproduces_baseline(sample_market_data):
    """Verifies that zero uncertainty (kappa=0, lambda=0) reproduces baseline optimization exactly."""
    assets, expected_returns, cov_df = sample_market_data
    constraints = InvestmentConstraints(default_min_weight=0.0, default_max_weight=1.0)

    # Max Sharpe with zero uncertainty and zero shrinkage
    res = optimize_robust_portfolio(
        assets=assets,
        expected_returns=expected_returns,
        cov_matrix=cov_df,
        constraints=constraints,
        objective=RobustObjective.MAX_SHARPE,
        uncertainty_config=ExpectedReturnUncertaintyConfig(
            model=UncertaintyModelType.BOX, confidence_level=0.0
        ),
        shrinkage_config=CovarianceShrinkageConfig(
            target=CovarianceShrinkageTarget.DIAGONAL, intensity=0.0
        ),
    )

    assert res.is_feasible
    assert res.weight_distance_d1 == pytest.approx(0.0, abs=1e-6)
    assert res.max_weight_shift == pytest.approx(0.0, abs=1e-6)
    assert res.turnover_from_baseline == pytest.approx(0.0, abs=1e-6)

    # Check baseline weights equal robust weights
    for a in assets:
        assert math.isclose(res.baseline_result.weights[a], res.robust_result.weights[a], abs_tol=1e-5)


def test_box_uncertainty_hand_calculation():
    """
    Independent hand-calculated verification for 2-asset box uncertainty.
    
    Asset A: expected return 12%, variance 0.04 (std 0.20)
    Asset B: expected return 8%, variance 0.01 (std 0.10)
    Zero correlation. T = 100 observations.
    
    Standard errors:
    SE(A) = 0.20 / sqrt(100) = 0.02
    SE(B) = 0.10 / sqrt(100) = 0.01
    
    With kappa = 2.0:
    delta_A = 2.0 * 0.02 = 0.04 -> mu_worst(A) = 0.12 - 0.04 = 0.08
    delta_B = 2.0 * 0.01 = 0.02 -> mu_worst(B) = 0.08 - 0.02 = 0.06
    """
    assets = ["A", "B"]
    ret_series = pd.Series([0.12, 0.08], index=assets)
    cov_df = pd.DataFrame([[0.04, 0.0], [0.0, 0.01]], index=assets, columns=assets)

    unc_config = ExpectedReturnUncertaintyConfig(
        model=UncertaintyModelType.BOX,
        confidence_level=2.0,
    )

    radii = compute_uncertainty_radii(
        assets=assets,
        cov_matrix=cov_df.to_numpy(),
        uncertainty_config=unc_config,
        observation_count=100,
    )

    np.testing.assert_allclose(radii, [0.04, 0.02], atol=1e-10)

    res = optimize_robust_portfolio(
        assets=assets,
        expected_returns=ret_series,
        cov_matrix=cov_df,
        constraints=InvestmentConstraints(default_min_weight=0.0, default_max_weight=1.0),
        objective=RobustObjective.MAX_SHARPE,
        uncertainty_config=unc_config,
        observation_count=100,
    )

    assert res.worst_case_return_vector["A"] == pytest.approx(0.08, abs=1e-8)
    assert res.worst_case_return_vector["B"] == pytest.approx(0.06, abs=1e-8)


def test_worst_case_return_monotonicity(sample_market_data):
    """Verifies that increasing kappa monotonically decreases the worst-case portfolio return."""
    assets, expected_returns, cov_df = sample_market_data
    constraints = InvestmentConstraints(default_min_weight=0.0, default_max_weight=1.0)

    worst_returns = []
    kappas = [0.0, 0.5, 1.0, 1.5, 2.0]

    for k in kappas:
        res = optimize_robust_portfolio(
            assets=assets,
            expected_returns=expected_returns,
            cov_matrix=cov_df,
            constraints=constraints,
            objective=RobustObjective.MAX_SHARPE,
            uncertainty_config=ExpectedReturnUncertaintyConfig(
                model=UncertaintyModelType.BOX, confidence_level=k
            ),
            observation_count=252,
        )
        worst_returns.append(res.worst_case_expected_return_robust)

    # Must be monotonically non-increasing
    for i in range(len(worst_returns) - 1):
        assert worst_returns[i] >= worst_returns[i + 1] - 1e-8


def test_mean_variance_utility_solver(sample_market_data):
    """Verifies Mean-Variance Utility optimization objective and feasibility."""
    assets, expected_returns, cov_df = sample_market_data
    constraints = InvestmentConstraints(default_min_weight=0.0, default_max_weight=1.0)

    res = optimize_robust_portfolio(
        assets=assets,
        expected_returns=expected_returns,
        cov_matrix=cov_df,
        constraints=constraints,
        objective=RobustObjective.MEAN_VARIANCE_UTILITY,
        risk_aversion=3.0,
        uncertainty_config=ExpectedReturnUncertaintyConfig(
            model=UncertaintyModelType.BOX, confidence_level=1.0
        ),
        shrinkage_config=CovarianceShrinkageConfig(
            target=CovarianceShrinkageTarget.DIAGONAL, intensity=0.2
        ),
    )

    assert res.is_feasible
    assert res.robust_result.converged
    total_w = sum(res.robust_result.weights.values())
    assert math.isclose(total_w, 1.0, abs_tol=1e-5)


def test_constraint_infeasibility_reporting(sample_market_data):
    """Verifies that contradictory constraints are reported as infeasible without silent relaxation."""
    assets, expected_returns, cov_df = sample_market_data

    # Contradictory: 3 assets, each max 0.20 -> sum <= 0.60 < target 1.0
    contradictory_constraints = InvestmentConstraints(
        default_min_weight=0.0, default_max_weight=0.20, target_total_weight=1.0
    )

    res = optimize_robust_portfolio(
        assets=assets,
        expected_returns=expected_returns,
        cov_matrix=cov_df,
        constraints=contradictory_constraints,
        objective=RobustObjective.MAX_SHARPE,
    )

    assert not res.is_feasible
    assert not res.robust_result.is_feasible
    assert "infeasible" in res.robust_result.solver_status.value.lower()


def test_sensitivity_sweep_max_weight(sample_market_data):
    """Verifies 1D sensitivity parameter sweep over max weight caps."""
    assets, expected_returns, cov_df = sample_market_data
    constraints = InvestmentConstraints(default_min_weight=0.0, default_max_weight=0.80)

    sweep_res = run_constraint_sensitivity_sweep(
        assets=assets,
        expected_returns=expected_returns,
        cov_matrix=cov_df,
        constraints=constraints,
        parameter_to_sweep="max_weight",
        grid_min=0.25,
        grid_max=1.0,
        num_steps=5,
        objective=RobustObjective.MAX_SHARPE,
    )

    assert sweep_res.parameter_name == "max_weight"
    assert len(sweep_res.points) == 5
    # When max_weight is 0.25 (3 assets * 0.25 = 0.75 < 1.0), it must be infeasible!
    assert not sweep_res.points[0].is_feasible
    # When max_weight is 1.0, it should be feasible
    assert sweep_res.points[-1].is_feasible


def test_sensitivity_sweep_uncertainty_level(sample_market_data):
    """Verifies 1D sensitivity parameter sweep over uncertainty levels."""
    assets, expected_returns, cov_df = sample_market_data
    constraints = InvestmentConstraints(default_min_weight=0.0, default_max_weight=1.0)

    sweep_res = run_constraint_sensitivity_sweep(
        assets=assets,
        expected_returns=expected_returns,
        cov_matrix=cov_df,
        constraints=constraints,
        parameter_to_sweep="uncertainty_level",
        grid_min=0.0,
        grid_max=2.5,
        num_steps=6,
        objective=RobustObjective.MAX_SHARPE,
    )

    assert sweep_res.parameter_name == "uncertainty_level"
    assert len(sweep_res.points) == 6
    assert all(p.is_feasible for p in sweep_res.points)


def test_ellipsoidal_zero_uncertainty_reproduces_nominal(sample_market_data):
    """P0-E: Ellipsoidal model with kappa=0 and no shrinkage reproduces nominal baseline."""
    assets, expected_returns, cov_df = sample_market_data
    constraints = InvestmentConstraints(default_min_weight=0.0, default_max_weight=1.0)
    for obj in (RobustObjective.MEAN_VARIANCE_UTILITY, RobustObjective.MAX_SHARPE):
        res = optimize_robust_portfolio(
            assets=assets,
            expected_returns=expected_returns,
            cov_matrix=cov_df,
            constraints=constraints,
            objective=obj,
            uncertainty_config=ExpectedReturnUncertaintyConfig(
                model=UncertaintyModelType.ELLIPSOIDAL, confidence_level=0.0
            ),
            shrinkage_config=CovarianceShrinkageConfig(
                target=CovarianceShrinkageTarget.NONE, intensity=0.0
            ),
        )
        assert res.is_feasible
        for a in assets:
            assert res.robust_result.weights[a] == pytest.approx(res.baseline_result.weights[a], abs=1e-5)
        assert res.worst_case_expected_return_robust == pytest.approx(
            res.nominal_expected_return_robust, abs=1e-8
        )


def test_ellipsoidal_differs_from_box_and_matches_analytical_2asset():
    """
    P0-E: Analytical 2-asset verification of Ellipsoidal vs Box uncertainty.
    With uniform absolute_radius r=0.05 on long-only simplex (w1+w2=1):
    - BOX worst-case return is w^T mu - r*(w1+w2) = w^T mu - r (invariant to diversification).
    - ELLIPSOIDAL worst-case return is w^T mu - r*sqrt(w1^2+w2^2) (rewards diversification).
    """
    import math

    assets = ["A", "B"]
    mu = pd.Series([0.14, 0.10], index=assets)
    cov = pd.DataFrame([[0.04, 0.0], [0.0, 0.04]], index=assets, columns=assets)
    constraints = InvestmentConstraints(default_min_weight=0.0, default_max_weight=1.0)
    shrink_none = CovarianceShrinkageConfig(target=CovarianceShrinkageTarget.NONE, intensity=0.0)

    res_box = optimize_robust_portfolio(
        assets=assets,
        expected_returns=mu,
        cov_matrix=cov,
        constraints=constraints,
        objective=RobustObjective.MEAN_VARIANCE_UTILITY,
        risk_aversion=2.5,
        uncertainty_config=ExpectedReturnUncertaintyConfig(
            model=UncertaintyModelType.BOX, absolute_radius=0.05
        ),
        shrinkage_config=shrink_none,
    )
    res_ellip = optimize_robust_portfolio(
        assets=assets,
        expected_returns=mu,
        cov_matrix=cov,
        constraints=constraints,
        objective=RobustObjective.MEAN_VARIANCE_UTILITY,
        risk_aversion=2.5,
        uncertainty_config=ExpectedReturnUncertaintyConfig(
            model=UncertaintyModelType.ELLIPSOIDAL, absolute_radius=0.05
        ),
        shrinkage_config=shrink_none,
    )

    assert res_box.is_feasible and res_ellip.is_feasible
    w_box = np.array([res_box.robust_result.weights["A"], res_box.robust_result.weights["B"]])
    w_ellip = np.array([res_ellip.robust_result.weights["A"], res_ellip.robust_result.weights["B"]])

    # BOX with uniform radius on simplex equals baseline weights; ELLIPSOIDAL diversifies further toward 50/50
    assert not np.allclose(w_box, w_ellip, atol=1e-3)
    assert abs(w_ellip[0] - 0.5) < abs(w_box[0] - 0.5)

    # Verify exact analytical ellipsoidal worst-case return formula: w^T mu - 0.05 * ||w||_2
    expected_worst = float(w_ellip @ mu.to_numpy()) - 0.05 * math.sqrt(float(np.sum(w_ellip**2)))
    assert res_ellip.worst_case_expected_return_robust == pytest.approx(expected_worst, abs=1e-8)

    # Verify optimality against dense 1D grid over w_A in [0, 1]
    grid_w1 = np.linspace(0.0, 1.0, 2001)
    mu_arr = mu.to_numpy()
    cov_arr = cov.to_numpy()
    best_grid_obj = -1e9
    for w1 in grid_w1:
        w = np.array([w1, 1.0 - w1])
        obj = float(w @ mu_arr) - 0.05 * math.sqrt(float(np.sum(w**2))) - 0.5 * 2.5 * float(w @ cov_arr @ w)
        if obj > best_grid_obj:
            best_grid_obj = obj
    assert res_ellip.robust_result.objective_value == pytest.approx(best_grid_obj, abs=1e-5)


def test_ellipsoidal_worst_case_monotonicity_and_max_sharpe(sample_market_data):
    """P0-E: Increasing kappa never improves worst-case objective and satisfies ellipsoidal bound."""
    import math

    assets, expected_returns, cov_df = sample_market_data
    constraints = InvestmentConstraints(default_min_weight=0.0, default_max_weight=1.0)
    shrink = CovarianceShrinkageConfig(target=CovarianceShrinkageTarget.DIAGONAL, intensity=0.2)

    worst_sharpes = []
    worst_rets = []
    for k in (0.0, 0.5, 1.0, 2.0):
        res = optimize_robust_portfolio(
            assets=assets,
            expected_returns=expected_returns,
            cov_matrix=cov_df,
            constraints=constraints,
            objective=RobustObjective.MAX_SHARPE,
            uncertainty_config=ExpectedReturnUncertaintyConfig(
                model=UncertaintyModelType.ELLIPSOIDAL, confidence_level=k
            ),
            shrinkage_config=shrink,
            observation_count=252,
        )
        assert res.is_feasible
        w = np.array([res.robust_result.weights[a] for a in assets])
        cov_s = np.array(res.shrunk_covariance_matrix)
        m_mat = ((k**2) / 252.0) * cov_s
        expected_worst = float(w @ expected_returns.to_numpy()) - math.sqrt(max(float(w @ m_mat @ w), 0.0))
        assert res.worst_case_expected_return_robust == pytest.approx(expected_worst, abs=1e-8)
        worst_rets.append(res.worst_case_expected_return_robust)
        worst_sharpes.append(res.robust_result.sharpe_ratio)

    assert all(worst_sharpes[i] >= worst_sharpes[i + 1] - 1e-6 for i in range(len(worst_sharpes) - 1))


def test_gross_exposure_enforced_in_box_and_ellipsoidal_with_shorting():
    """Phase 8.1.2 (1): Enforce max_gross_exposure <= 1.5 during optimization in BOX and ELLIPSOIDAL."""
    rng = np.random.default_rng(7)
    a_mat = rng.normal(size=(4, 4))
    cov = (a_mat @ a_mat.T) / 4.0 * 0.04
    mu = np.array([0.14, 0.11, 0.09, 0.07])
    assets = ["A", "B", "C", "D"]
    shrink = CovarianceShrinkageConfig(target=CovarianceShrinkageTarget.NONE, intensity=0.0)
    c_short = InvestmentConstraints(
        default_min_weight=-0.5,
        default_max_weight=1.0,
        target_total_weight=1.0,
        allow_short=True,
        max_gross_exposure=1.5,
    )

    for model in (UncertaintyModelType.BOX, UncertaintyModelType.ELLIPSOIDAL):
        for obj in (RobustObjective.MEAN_VARIANCE_UTILITY, RobustObjective.MAX_SHARPE):
            res = optimize_robust_portfolio(
                assets=assets,
                expected_returns=mu,
                cov_matrix=cov,
                constraints=c_short,
                objective=obj,
                uncertainty_config=ExpectedReturnUncertaintyConfig(model=model, confidence_level=1.0),
                shrinkage_config=shrink,
                observation_count=100,
            )
            assert res.is_feasible, f"{model.value} {obj.value} failed: {res.robust_result.constraint_violations}"
            w = np.array([res.robust_result.weights[a] for a in assets])
            assert float(np.sum(np.abs(w))) <= 1.5 + 1e-6
            assert float(np.sum(w)) == pytest.approx(1.0, abs=1e-6)
            wc_vec = np.array([res.worst_case_return_vector[a] for a in assets])
            assert float(w @ wc_vec) == pytest.approx(res.worst_case_expected_return_robust, abs=1e-8)

    # Infeasible gross exposure < target_total_weight raises ConstraintInfeasibleError
    from app.quant.constraints import ConstraintInfeasibleError
    with pytest.raises(ConstraintInfeasibleError):
        InvestmentConstraints(
            default_min_weight=-0.5,
            default_max_weight=1.0,
            target_total_weight=1.0,
            allow_short=True,
            max_gross_exposure=0.5,
        )

    # Contradictory asset bounds (4 * 0.35 = 1.4 > 1.0) report INFEASIBLE
    c_infeas = InvestmentConstraints(
        default_min_weight=0.35,
        default_max_weight=1.0,
        target_total_weight=1.0,
    )
    res_infeas = optimize_robust_portfolio(
        assets=assets,
        expected_returns=mu,
        cov_matrix=cov,
        constraints=c_infeas,
        objective=RobustObjective.MEAN_VARIANCE_UTILITY,
        uncertainty_config=ExpectedReturnUncertaintyConfig(model=UncertaintyModelType.ELLIPSOIDAL, confidence_level=1.0),
        shrinkage_config=shrink,
    )
    assert not res_infeas.is_feasible


def test_ellipsoidal_max_sharpe_non_positive_worst_case_excess_return():
    """Phase 8.1.2 (2): Non-positive worst-case excess return returns NON_POSITIVE_EXCESS_RETURNS."""
    import math
    from app.quant.optimization import OptimizationStatus

    assets = ["A", "B"]
    mu = pd.Series([0.10, 0.10], index=assets)
    cov = pd.DataFrame([[0.04, 0.0], [0.0, 0.04]], index=assets, columns=assets)
    constraints = InvestmentConstraints(default_min_weight=0.0, default_max_weight=1.0)
    shrink = CovarianceShrinkageConfig(target=CovarianceShrinkageTarget.NONE, intensity=0.0)
    unc = ExpectedReturnUncertaintyConfig(model=UncertaintyModelType.ELLIPSOIDAL, absolute_radius=0.05)

    # Max feasible worst-case return on [0,1] simplex with equal mu=0.10, r=0.05 is 0.10 - 0.05/sqrt(2)
    max_wc = 0.10 - 0.05 / math.sqrt(2.0)

    # 1. Above risk-free rate -> CONVERGED with positive Sharpe
    res_pos = optimize_robust_portfolio(
        assets=assets,
        expected_returns=mu,
        cov_matrix=cov,
        constraints=constraints,
        objective=RobustObjective.MAX_SHARPE,
        uncertainty_config=unc,
        shrinkage_config=shrink,
        risk_free_rate=max_wc - 0.02,
    )
    assert res_pos.is_feasible
    assert res_pos.robust_result.solver_status == OptimizationStatus.CONVERGED
    assert res_pos.robust_result.sharpe_ratio is not None and res_pos.robust_result.sharpe_ratio > 0.0

    # 2. Equal to risk-free rate -> NON_POSITIVE_EXCESS_RETURNS
    res_eq = optimize_robust_portfolio(
        assets=assets,
        expected_returns=mu,
        cov_matrix=cov,
        constraints=constraints,
        objective=RobustObjective.MAX_SHARPE,
        uncertainty_config=unc,
        shrinkage_config=shrink,
        risk_free_rate=max_wc,
    )
    assert not res_eq.is_feasible
    assert not res_eq.robust_result.converged
    assert res_eq.robust_result.solver_status == OptimizationStatus.NON_POSITIVE_EXCESS_RETURNS
    assert res_eq.robust_result.sharpe_ratio is None
    assert res_eq.robust_result.weights == {}

    # 3. Below risk-free rate -> NON_POSITIVE_EXCESS_RETURNS
    res_neg = optimize_robust_portfolio(
        assets=assets,
        expected_returns=mu,
        cov_matrix=cov,
        constraints=constraints,
        objective=RobustObjective.MAX_SHARPE,
        uncertainty_config=unc,
        shrinkage_config=shrink,
        risk_free_rate=max_wc + 0.05,
    )
    assert not res_neg.is_feasible
    assert not res_neg.robust_result.converged
    assert res_neg.robust_result.solver_status == OptimizationStatus.NON_POSITIVE_EXCESS_RETURNS
    assert res_neg.robust_result.sharpe_ratio is None


def test_worst_case_return_vector_consistency_and_edge_cases(sample_market_data):
    """Phase 8.1.2 (3): w^T @ worst_case_return_vector == worst_case_expected_return_robust across modes."""
    from app.quant.robust_optimization import (
        compute_ellipsoidal_uncertainty_matrix,
        compute_worst_case_return_vector,
    )

    assets, expected_returns, cov_df = sample_market_data
    constraints = InvestmentConstraints(default_min_weight=0.0, default_max_weight=1.0)
    shrink = CovarianceShrinkageConfig(target=CovarianceShrinkageTarget.DIAGONAL, intensity=0.2)

    # 1. BOX & ELLIPSOIDAL consistency (non-diagonal cov_df)
    for model in (UncertaintyModelType.BOX, UncertaintyModelType.ELLIPSOIDAL):
        res = optimize_robust_portfolio(
            assets=assets,
            expected_returns=expected_returns,
            cov_matrix=cov_df,
            constraints=constraints,
            objective=RobustObjective.MEAN_VARIANCE_UTILITY,
            uncertainty_config=ExpectedReturnUncertaintyConfig(model=model, confidence_level=1.5),
            shrinkage_config=shrink,
            observation_count=120,
        )
        assert res.is_feasible
        w = np.array([res.robust_result.weights[a] for a in assets])
        wc_vec = np.array([res.worst_case_return_vector[a] for a in assets])
        assert float(w @ wc_vec) == pytest.approx(res.worst_case_expected_return_robust, abs=1e-10)

        if model == UncertaintyModelType.ELLIPSOIDAL:
            cov_s = np.array(res.shrunk_covariance_matrix)
            m_mat = compute_ellipsoidal_uncertainty_matrix(
                assets, cov_s, ExpectedReturnUncertaintyConfig(model=model, confidence_level=1.5), 120
            )
            diff = wc_vec - expected_returns.to_numpy()
            assert float(diff.T @ np.linalg.solve(m_mat, diff)) == pytest.approx(1.0, abs=1e-8)

    # 2. Zero uncertainty -> wc_vec == nominal mu
    res_zero = optimize_robust_portfolio(
        assets=assets,
        expected_returns=expected_returns,
        cov_matrix=cov_df,
        constraints=constraints,
        objective=RobustObjective.MEAN_VARIANCE_UTILITY,
        uncertainty_config=ExpectedReturnUncertaintyConfig(
            model=UncertaintyModelType.ELLIPSOIDAL, confidence_level=0.0
        ),
        shrinkage_config=shrink,
    )
    for a in assets:
        assert res_zero.worst_case_return_vector[a] == pytest.approx(float(expected_returns[a]), abs=1e-10)

    # 3. Zero portfolio exposure edge case -> no division by zero
    m_mat = compute_ellipsoidal_uncertainty_matrix(
        assets,
        cov_df.to_numpy(),
        ExpectedReturnUncertaintyConfig(model=UncertaintyModelType.ELLIPSOIDAL, confidence_level=1.0),
        120,
    )
    wc_zero_w = compute_worst_case_return_vector(
        weights=np.zeros(len(assets)),
        ret_nom=expected_returns.to_numpy(),
        uncertainty_config=ExpectedReturnUncertaintyConfig(
            model=UncertaintyModelType.ELLIPSOIDAL, confidence_level=1.0
        ),
        delta_vec=np.zeros(len(assets)),
        ellip_matrix=m_mat,
    )
    assert np.allclose(wc_zero_w, expected_returns.to_numpy(), atol=1e-12)


def test_ellipsoidal_4asset_nondiagonal_and_near_singular_covariance():
    """Phase 8.1.2 (4): 4-asset non-diagonal numerical minimization & near-singular covariance stability."""
    from scipy.optimize import minimize as sp_minimize
    from app.quant.robust_optimization import compute_ellipsoidal_uncertainty_matrix

    rng = np.random.default_rng(7)
    a_mat = rng.normal(size=(4, 4))
    cov = (a_mat @ a_mat.T) / 4.0 * 0.04
    mu = np.array([0.14, 0.11, 0.09, 0.07])
    assets = ["A", "B", "C", "D"]
    c = InvestmentConstraints(default_min_weight=0.0, default_max_weight=1.0)
    sh = CovarianceShrinkageConfig(target=CovarianceShrinkageTarget.NONE, intensity=0.0)
    unc = ExpectedReturnUncertaintyConfig(model=UncertaintyModelType.ELLIPSOIDAL, confidence_level=1.5)

    res = optimize_robust_portfolio(assets, mu, cov, c, RobustObjective.MEAN_VARIANCE_UTILITY, unc, sh, observation_count=100)
    assert res.is_feasible
    w = np.array([res.robust_result.weights[a] for a in assets])
    m_mat = compute_ellipsoidal_uncertainty_matrix(assets, cov, unc, 100)
    m_inv = np.linalg.inv(m_mat)
    num_wc = sp_minimize(
        lambda m: float(w @ m),
        x0=mu,
        constraints=[{"type": "ineq", "fun": lambda m: 1.0 - float((m - mu).T @ m_inv @ (m - mu))}],
    )
    assert num_wc.success
    assert res.worst_case_expected_return_robust == pytest.approx(float(num_wc.fun), abs=1e-7)

    # Near-singular covariance (rho = 0.9999)
    cov_sing = np.array([[0.04, 0.039996, 0.01], [0.039996, 0.04, 0.01], [0.01, 0.01, 0.03]])
    res_sing = optimize_robust_portfolio(
        ["X", "Y", "Z"],
        [0.12, 0.11, 0.08],
        cov_sing,
        c,
        RobustObjective.MAX_SHARPE,
        ExpectedReturnUncertaintyConfig(model=UncertaintyModelType.ELLIPSOIDAL, confidence_level=1.0),
        sh,
        observation_count=252,
    )
    assert res_sing.is_feasible
    assert float(sum(res_sing.robust_result.weights.values())) == pytest.approx(1.0, abs=1e-6)
