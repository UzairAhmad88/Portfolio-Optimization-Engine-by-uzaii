# QPE — Phase 8.0 Research Validation Plan

**Baseline:** `main` @ `eb17e0dbb11e3d595a9fa8bf63d7c07c0e9490a7`
**Purpose:** Define independent mathematical, empirical, and data-integrity validation gates for every Phase 8 change so no quantitative feature is accepted on smoke tests alone.

---

## 1. Validation Principles

1. **Analytical & External-Benchmark Verification:** Every solver change must be validated against closed-form analytical solutions (e.g., unconstrained GMV, two-asset analytical ERC, exact SOCP/KKT conditions for ellipsoidal uncertainty) or trusted numerical baselines.
2. **Invariance & Boundary Testing:** Verify scale invariance, permutation invariance, PSD compliance, and fail-closed behavior on singular covariances, infeasible constraints, or missing data.
3. **Zero Look-Ahead & PIT Guarantees:** Any backtesting, regime, factor, or corporate-action test must include an adversarial future-leakage test (perturbing data at `t > T_rebalance` must leave weights and signals at `T_rebalance` bit-identical).
4. **No Silent Mutation:** Never assert success after silent forward-fill, silent weight normalization, or fallback to unverified data without explicit disclosure.

---

## 2. Workstream-Specific Validation Gates

### Gate A — P0 Security, Data Integrity & API Contract Validation *(Verified in Phase 8.1)*
- **Registration Role Lock:** Verified in `test_public_registration_prevents_admin_privilege_escalation` (`backend/tests/test_auth_and_access_control.py`).
- **Fail-Closed Token Revocation:** Verified in `test_jwt_revocation_check_fails_closed_on_db_error` (`backend/tests/test_auth_and_access_control.py`).
- **CSV `adjusted_close` Persistence:** Verified in `test_adjusted_close_ingestion_persistence_and_retrieval` (`backend/tests/test_dataset_registry.py`) and `test_valid_complete_ohlc_csv` (`backend/tests/test_validation_engine.py`).
- **Registry Cache Eviction Safety:** Verified in `test_lru_cache_eviction_preserves_db_datasets_snapshots_and_bars` (`backend/tests/test_dataset_registry.py`).
- **Frontend `Content-Type` Contract:** Verified in `frontend/src/test/api-client.test.ts` (`P0-F` test covering JSON `POST`/`PATCH`, `FormData`, and bodyless requests).

### Gate B — Ellipsoidal Robust Optimization & Covariance Estimators *(Ellipsoidal Verified in Phase 8.1 & 8.1.2)*
- **Ellipsoidal SOCP Verification (`backend/app/quant/robust_optimization.py`):** Verified in `test_ellipsoidal_zero_uncertainty_reproduces_nominal`, `test_ellipsoidal_differs_from_box_and_matches_analytical_2asset`, `test_ellipsoidal_worst_case_monotonicity_and_max_sharpe`, `test_gross_exposure_enforced_in_box_and_ellipsoidal_with_shorting`, `test_ellipsoidal_max_sharpe_non_positive_worst_case_excess_return`, `test_worst_case_return_vector_consistency_and_edge_cases`, and `test_ellipsoidal_4asset_nondiagonal_and_near_singular_covariance` (`backend/tests/test_robust_optimization_engine.py`).
- **Covariance Estimators (`backend/app/quant/covariance.py`):** *(Pending Phase 8.4)*
  - Compare `sample`, `ledoit_wolf`, `constant_correlation`, `ewma`, and `rmt_denoised` on ill-conditioned panels (`T < N`): verify strict positive semi-definiteness (`min_eig >= 0`), trace preservation where expected, and improved out-of-sample condition number.

### Gate C — Backtesting, Walk-Forward & Execution Realism
- **Pluggable Allocators & Constraints:**
  - Run walk-forward backtests for `mvo`, `hrp`, `erc`, `bl`, and `robust` with custom bounds and `allow_short=True` (with borrow cost); verify chronological slicing (`prices.iloc[:curr_loc]`) via adversarial future-perturbation test.
- **ADV Participation Clipping & Carryover:**
  - Construct a test where target rebalance notional exceeds `max_participation_rate * dollar_vol`. Assert traded notional on day `t` is capped at `max_participation_rate * dollar_vol` and remaining target delta carries over to `t+1` (or remains unexecuted if window expires), with exact `Decimal` cash/position conservation.

### Gate D — Factor Ingestion, Copula, HMM & Overfitting Refinements
- **External Factor Ingestion:**
  - Test OLS factor regression and Barra risk decomposition against an external factor CSV fixture with known true betas `[1.0, 0.5, -0.3]` and zero noise; assert recovered betas within `1e-8` and `R^2 == 1.0`.
  - Require explicit `factor_source: "external" | "synthetic_proxy"` metadata in all factor responses.
- **Rotated Copulas & R-Vine:**
  - Verify 180° rotated Clayton captures upper-tail dependence (`lambda_U > 0`, `lambda_L == 0`) and 90°/270° rotations capture negative Kendall's tau (`tau < 0`) with valid `[0, 1]` pseudo-observations.
- **VaR Backtesting:**
  - Validate Kupiec POF `LR_uc` and Christoffersen `LR_cc` against known Bernoulli exceedance sequences (exact 5% rate → fail to reject `H0`; clustered exceedances → reject independence).
- **Overfitting `N_eff` & Lo (2002):**
  - Verify `N_eff < N` when `N` trial return series are identical/highly correlated (`rho = 0.99` → `N_eff -> 1`), and verify Lo (2002) variance scaling increases SE under positive AR(1) autocorrelation.

### Gate E — Snapshot Binding, Persistence & CI Gates
- **Replay Determinism:**
  - For every persisted research endpoint (`OptimizationRunModel`, `RiskSimulationRunModel`, and new persisted research runs), execute twice with the same `snapshot_id` after mutating the underlying `PriceBarModel` rows; assert outputs are bit-identical.
- **CI Gate:**
  - All 4 GitHub Actions jobs (`backend-tests`, `postgres-integration`, `frontend-build-and-test`, `docker-compose-verification`) must pass on every Phase 8 PR/commit.
