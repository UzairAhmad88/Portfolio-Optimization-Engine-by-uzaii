# QPE Data & Quantitative Validation Plan

**Document ID:** QPE-VAL-005  
**Version:** 1.0.0  
**Audit Date:** 2026-12-05  

---

## 1. Market-Data Provenance & Quality Controls

### 1.1 Current State
- **Implemented:** `CSVUploadAdapter` (`adapters.py`), deterministic 7-rule `audit_market_data_quality()` (`quality.py`: `DQ_MISSING_SESSION`, `DQ_OHLC_INVERSION`, `DQ_NON_POSITIVE_PRICE`, `DQ_PRICE_DISCONTINUITY`, `DQ_STALE_SERIES`, `DQ_CURRENCY_MISMATCH`, `DQ_DUPLICATE_KEY`), `US` & `PSX` calendars (`calendars.py`), `corporate_actions` table, and SHA-256 `dataset_snapshots` (`snapshot_service.py`).
- **Missing:** External provider adapters, retrieval timestamp/vendor provenance columns for live feeds, automated FX rate conversion, delisting/survivorship metadata flags, and corporate-action adjustment integration inside the backtest simulation loop.

### 1.2 Target Provenance Contract
Every ingested dataset must record: `provider_id`, `asset_identifiers` (`TICKER:MARKET`), `price_field` (`close` vs `adj_close`), `adjustment_policy_version`, `currency`, `frequency` (`1d`), `start_date`, `end_date`, `retrieved_at` (UTC), `timezone`, `missing_data_policy` (strict `drop_any` listwise deletion — never silent forward-fill), and `snapshot_id` (`manifest_sha256`).

### 1.3 Provider Recommendation (Research & Staging)
- **Tier 1 (Free/Low-Cost Research):** Tiingo or EODHD for end-of-day adjusted US/global equities (`~$10–$30/mo` commercial/research tiers; verify redistribution license before multi-user hosting) + FRED API (free) for US Treasury risk-free rate series.
- **Compliance Rule:** Never redistribute raw vendor OHLCV bars to third parties if vendor licensing prohibits redistribution; store only derived/user-scoped research snapshots as permitted by license.

---

## 2. Quantitative Engine Audit & Reference Validation Plan

### 2.1 Audited Module Matrix & Critical Findings

| Module (`backend/app/quant/` & `backtesting/`) | Formulation / Solver | Identified Risks / Bugs | Reference Validation Required |
|---|---|---|---|
| `returns.py`, `covariance.py` | Simple/log returns; sample/pop covariance (`ddof=0/1`), `drop_any`/`pairwise` | `covariance_matrix()` lacks `method="ledoit_wolf"` parameter despite caller in `backtesting/engine.py:102`. Pairwise deletion can yield non-PSD matrices. | Compare against analytical 2-asset & 3-asset hand-computed covariance/correlation; assert PSD eigenvalue `>= -1e-12`. |
| `optimization.py` | SLSQP with analytical gradients (`min_variance`, `max_sharpe`, `target_return`, `equal_weight`) + `linprog` feasibility | Singular/ill-conditioned $\Sigma$ when $T < N$; non-positive excess returns in Max Sharpe. | Analytical closed-form 2-asset GMV & tangency portfolio comparison (`tol <= 1e-8`); KKT optimality residual check. |
| `risk_parity.py` | ERC convex log-barrier (Maillard-Roncalli-Teïletche 2010) + SLSQP for box constraints; HRP (López de Prado 2016) | Near-zero variance assets; box-constrained SLSQP local optima. | Verify exact equal risk contribution ($\text{TRC}_i / \sigma_p = 1/N \pm 10^{-6}$) for unconstrained ERC; verify $\sum \text{TRC}_i = \sigma_p$. |
| `black_litterman.py` | Reverse-opt prior $\Pi = R_f + \gamma \Sigma w_{eq}$; Idzorek $\Omega$; posterior $\mu_{BL}, \Sigma_{BL}$ | Near-singular $P \Sigma P^T$ or zero confidence ($c_k \to 0$). | Verify limiting cases: $c_k \to 0 \implies \mu_{BL} \to \Pi$; $c_k \to 1 \implies P \mu_{BL} \to q$. |
| `robust_optimization.py` | Box & Ellipsoidal uncertainty sets; Diagonal/Identity/Const-Corr shrinkage | Large $\kappa$ can collapse to min-variance or corner solutions. | Verify closed-form box robust adjustment $\hat{\mu}_i - \kappa \sigma_i$ and monotonicity of return vs $\kappa$. |
| `backtesting/engine.py` | Chronological simulation, drift, bps costs & slippage, walk-forward | **P0 BUG:** Line 102 calls `covariance_matrix(..., method="ledoit_wolf")` → `TypeError` silently caught on line 138 → always returns `equal_w` (`1/N`)! | **P0 Fix:** Implement Ledoit-Wolf shrinkage call cleanly, remove bare `except Exception: pass`, surface solver failures, and assert walk-forward weights $\neq 1/N$ on asymmetric test assets. |
| `var_cvar.py`, `risk_simulation/` | Empirical/Parametric VaR & CVaR; Normal & Student-$t$ Monte Carlo | Small sample quantile bias; Student-$t$ $\nu \le 2$ infinite variance. | Compare Parametric Normal VaR/CVaR against exact analytical $\mu + \sigma \Phi^{-1}(\alpha)$ and $\sigma \phi(\Phi^{-1}(\alpha))/(1-\alpha)$. |
| `copula_tail_risk.py`, `vine_copula.py` | Clayton, Gumbel, Student-$t$, Gaussian copulas; Euler CVaR TRC; SLSQP Tail Risk Parity | `stats.t.fit` fallback to empirical rank on line 99; runtime cost of vine backtests. | Verify exact tail dependence $\lambda_L = 2^{-1/\theta}$ (Clayton), $\lambda_U = 2 - 2^{1/\theta}$ (Gumbel), and Euler identity $\sum \text{TRC}_i = \text{CVaR}_\alpha$. |
| `regime_switching.py` | 2/3-state Gaussian HMM (Baum-Welch EM, scaled forward-backward, Viterbi) | EM local optima; covariance singularity in small regimes (`cov_reg = cov + 1e-12 I`). | Verify causal forward filter $\hat{\alpha}_t$ uses only $x_{1:t}$ (inject future shock at $t+1$, assert $\hat{\alpha}_t$ unchanged bit-for-bit). |
| `factor_model.py`, `performance_attribution.py` | Structural factor risk; Brinson-Fachler + Cariño logarithmic linking | Unexplained residual handling if factor universe incomplete. | Verify Brinson identity: $\text{Allocation} + \text{Selection} + \text{Interaction} = R_p - R_b$ across multi-period Cariño link. |
| `execution.py` | Almgren-Chriss trajectory + TWAP/VWAP + Square-Root Law impact | Default calibrated $\eta, \gamma$ assumptions may mislead if treated as live broker quotes. | Verify closed-form $\sinh$ trajectory boundary conditions $x_0 = X_0, x_N = 0$ and $\lambda \to 0 \implies$ TWAP. |
| `analytics/overfitting.py` | CSCV, PBO, Deflated Sharpe Ratio (DSR), MinBTL | `stats.skew`/`kurtosis` precision loss warning on near-constant returns (observed in pytest!). | Guard constant-return runs before moment calculation; verify DSR monotonicity in $N_{trials}$ and $T$. |

---

## 3. Backtesting Bias & Reproducibility Controls

1. **Look-Ahead Bias Control:** Walk-forward training window strictly slices `prices.iloc[t - train_window : t]` (never including `t`). Causal HMM filter uses `_forward_pass` ($\alpha_t$) rather than smoothed $\gamma_t$.
2. **Survivorship & Delisting Bias:** Must add explicit dataset-level `universe_completeness` / `survivorship_warning` metadata so users uploading surviving-only CSVs see a mandatory warning in Backtest & PDF Tear Sheet outputs.
3. **Corporate Actions:** Integrate `corporate_actions` PIT adjustment factor into backtest price series preparation when `strict_pit=True`.
4. **Reproducibility:** Every persisted backtest, optimization, and report must pin `dataset_id`, `snapshot_id` (`manifest_sha256`), `calculation_version` (`1.0.0`), `random_seed` (for Monte Carlo / Copula), and full constraint/cost JSON.
