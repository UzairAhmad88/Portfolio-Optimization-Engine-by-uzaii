# QPE — Phase 8.0 Current State Assessment

**Repository:** `https://github.com/UzairAhmad88/Portfolio-Optimization-Engine-by-uzaii`
**Branch:** `main`
**HEAD:** `eb17e0dbb11e3d595a9fa8bf63d7c07c0e9490a7`
**Alembic Head:** `a7b8c9d0e1f2`
**Assessment Scope:** Code-verified audit of Quantitative Research (13 areas), Market Data & Data Integrity, End-to-End Workflows, Product Quality, and Security. No application code was modified.

---

## 1. Executive Summary

The Quantitative Portfolio Optimization Engine (QPE) has established a substantial full-stack foundation: a FastAPI + SQLAlchemy + Alembic backend (with PostgreSQL 16 and Docker Compose CI verification passing at run `47709103449`), a 23-page React/TypeScript frontend, deterministic dataset snapshotting (`DatasetSnapshotModel`), institutional PDF artifact generation with SHA-256 verification, and comprehensive unit/integration test suites (Phase 8.0 baseline: `787` backend tests passing locally with `4` PostgreSQL/Windows-bash skips and `101` frontend tests passing; updated after Phase 8.1.2 remediation to `798` backend tests passing with `4` skips and `102` frontend tests passing).

However, direct code inspection in Phase 8.0 revealed **six P0 correctness, security, and data-integrity defects** (all **remediated and verified in Phase 8.1**, uncommitted locally) alongside several **P1 research-credibility gaps** that remain for Phase 8.2+:

1. **Privilege Escalation on Registration — REMEDIATED (Phase 8.1):** Public `UserRegisterRequest.role` (`backend/app/auth/schemas.py`) is now locked to `Literal["researcher"]`, `register_user` (`backend/app/auth/service.py`) assigns `role="researcher"` server-side, and `provision_admin_user` handles authorized internal admin provisioning.
2. **Fail-Open JWT Revocation — REMEDIATED (Phase 8.1):** `get_current_user` (`backend/app/auth/dependencies.py`) now fails closed with `503 Service Unavailable` (without leaking DB internals or token details) if the `RevokedTokenModel` lookup fails.
3. **CSV `adjusted_close` vs `adj_close` Mismatch — REMEDIATED (Phase 8.1):** `backend/app/market_data/service.py` validates both `adjusted_close` and `adj_close` (rejecting conflicting values, keeping missing values as `None`), and `repository.py` persists `adjusted_close` / `adj_close` into `PriceBarModel.adj_close`.
4. **In-Memory LRU Eviction Deleting DB Rows — REMEDIATED (Phase 8.1):** `set_dataset_registry_capacity()` and `register_csv_dataset()` (`backend/app/market_data/service.py`) now evict only from `_DATASETS` in memory and never delete `DatasetModel` rows; cache misses reload cleanly from the database.
5. **Robust Optimization `ELLIPSOIDAL` Defect — REMEDIATED (Phase 8.1 & 8.1.2):** `backend/app/quant/robust_optimization.py` now optimizes the exact ellipsoidal penalty `w^T mu_hat - sqrt(w^T M w)` (where $M = \frac{\kappa^2}{T}\Sigma_{\text{shrunk}}$ or $\text{diag}(\delta_i^2)$) with analytical gradients for `MEAN_VARIANCE_UTILITY` and `MAX_SHARPE`, enforces `max_gross_exposure` during optimization across `BOX` and `ELLIPSOIDAL`, returns `OptimizationStatus.NON_POSITIVE_EXCESS_RETURNS` when no positive worst-case excess return exists in `MAX_SHARPE`, and computes portfolio-consistent `worst_case_return_vector` ($\hat{\mu} - \frac{Mw^*}{\sqrt{w^{*T}Mw^*}}$ for `ELLIPSOIDAL`, sign-aware $\hat{\mu} - \text{sign}(w^*)\delta$ for `BOX`) so `w^T @ worst_case_return_vector == worst_case_expected_return_robust`.
6. **Missing `Content-Type: application/json` in 26 `apiClient` Calls — REMEDIATED (Phase 8.1):** `secureFetch` (`frontend/src/api/client.ts`) now centrally sets `Content-Type: application/json` on string/JSON bodies when unset, deletes `Content-Type` on `FormData` so the browser generates the multipart boundary, and leaves bodyless requests untouched.

---

## 2. Evidence-Based Maturity Assessment (13 Quantitative Research Areas)

| # | Area | State | Primary Entry Points | App & Persistence Wiring | Key Limitations & Gaps |
|---|---|---|---|---|---|
| 1 | **Markowitz MVO** | Implemented | `backend/app/quant/optimization.py`, `constraints.py`, `portfolio/optimization_service.py`, `optimization_run_service.py` | `/api/v1/portfolio/optimize` (stateless), `/api/v1/optimization-runs` (`OptimizationRunModel`), `OptimizationPage.tsx` | Uses raw sample mean & sample covariance (`ddof=1`); single-period; no TC/turnover penalty, cardinality, integer lots, or borrow costs; `OptimizationRunModel` binds `dataset_hash` without `snapshot_id`. |
| 2 | **Efficient Frontier** | Implemented | `backend/app/quant/optimization.py` (`generate_efficient_frontier`), `optimization_service.py` | `/api/v1/portfolio/efficient-frontier`, `EfficientFrontierPage.tsx` (stateless) | Same sample mean/cov limitations; no persistence or `snapshot_id` binding; no shrinkage/robust frontier toggle. |
| 3 | **Black-Litterman** | Implemented | `backend/app/quant/black_litterman.py`, `black_litterman/service.py` | `/api/v1/black-litterman/*`, `BlackLittermanPage.tsx` (stateless) | Diagonal `Omega` only (no correlated views); `max_sharpe` uses finite-diff `SLSQP` (`grad_fn=None`); no persistence or `snapshot_id` binding. |
| 4 | **Risk Parity & HRP** | Implemented | `backend/app/quant/risk_parity.py`, `risk_parity/service.py` | `/api/v1/risk-parity/*`, `RiskParityPage.tsx` (stateless) | Long-only only; box-constrained ERC uses non-convex `SLSQP` without analytical gradient; no HERC; no persistence or `snapshot_id` binding. |
| 5 | **Covariance & Ledoit-Wolf** | Partial | `backend/app/quant/covariance.py`, `robust_optimization.py` | Hardcoded `"ledoit_wolf"` in `backtesting/engine.py:130`; `"sample"` in `optimization_service.py` | Not user-selectable in MVO/Frontier/BL/RiskParity; missing optimal constant-correlation target, EWMA, DCC-GARCH, and RMT eigenvalue denoising. |
| 6 | **Robust Optimization** | **Partial (Defect)** | `backend/app/quant/robust_optimization.py`, `robust/service.py` | `/api/v1/robust/*`, `RobustOptimizationPage.tsx` (stateless) | **Critical:** `ELLIPSOIDAL` branch computes `ret_nom - delta_vec` (identical to `BOX`) with no SOCP/quadratic penalty; manual shrinkage `intensity` only; stateless. |
| 7 | **VaR & CVaR** | Implemented | `backend/app/quant/var_cvar.py`, `risk_simulation/engine.py`, `quant/execution.py` | `/api/v1/risk-simulations` (`RiskSimulationRunModel`), `/var-cvar` (stateless), `MonteCarloPage.tsx`, `RiskAnalyticsPage.tsx` | Parametric assumes i.i.d. Normal; overlapping historical windows without block-bootstrap; no Kupiec/Christoffersen VaR backtesting; no `snapshot_id` binding. |
| 8 | **Copula & Tail Risk** | Implemented | `backend/app/quant/copula_tail_risk.py`, `vine_copula.py`, `vine_backtest.py`, `copula/service.py` | `/api/v1/copula/*`, `CopulaTailRiskPage.tsx` (stateless) | C-Vine and D-Vine only (no general R-Vine MST); no rotated Archimedean copulas (Clayton clamps `tau > 0`); no Cramér-von Mises GoF; stateless. |
| 9 | **Regime Detection & HMM** | Implemented | `backend/app/quant/regime_switching.py` (`GaussianHMM`), `regime_switching/service.py` | `/api/v1/regime-switching/*`, `RegimeSwitchingPage.tsx` (stateless) | `num_states in {2, 3}` only; Gaussian emissions only (no Student-t); single deterministic init (no multi-start EM); no AIC/BIC state selection; stateless. |
| 10 | **Factor Models & Attribution** | Implemented (Proxy Factors) | `backend/app/quant/factor_model.py`, `dynamic_factor_backtest.py`, `performance_attribution.py` | `/api/v1/factors/*`, `/api/v1/attribution/*`, `FactorInvestingPage.tsx`, `BrinsonAttributionPage.tsx` (stateless) | **Major limitation:** `construct_synthetic_factors_from_returns` constructs proxy SMB/HML/MOM from asset returns rather than external/fundamental factor data; no HAC SEs; Brinson uses static weights unless external weights supplied; stateless. |
| 11 | **Walk-Forward Optimization** | Implemented | `backend/app/backtesting/engine.py`, `backtesting/service.py` | `/api/v1/backtests` (`BacktestRunModel`), `BacktestingPage.tsx` | Hardcodes `InvestmentConstraints(allow_short=False, 0..1)` and `SLSQP` (`max_sharpe`/`min_variance`); cannot run HRP/BL/Robust in main backtester; rolling window only. |
| 12 | **Backtesting, TC & Liquidity** | Implemented | `backend/app/backtesting/engine.py`, `costs.py`, `quant/execution.py`, `quant/tca.py` | `/api/v1/backtests` (`BacktestRunModel`), `/api/v1/execution/*` (stateless), `BacktestingPage.tsx`, `ExecutionPage.tsx` | Daily close-to-close only; ADV participation breaches emit warnings without clipping/deferring fills; no shorting, margin/borrow costs, integer lots, or cash interest. |
| 13 | **Overfitting Diagnostics** | Implemented | `backend/app/analytics/overfitting.py`, `research/service.py` | `/api/v1/research/experiments/{id}/overfitting-diagnostics`, `ResearchLabPage.tsx` | Experiments/runs persisted (`ResearchExperimentModel`, `ResearchExperimentRunModel`), diagnostics computed on-demand; assumes independent trials (no `N_eff` clustering) and i.i.d. returns (no Lo 2002 autocorrelation). |

---

## 3. Market Data & Data Integrity Assessment

- **Ingestion & Providers (`Partial`):** Only `CSVUploadAdapter` (`is_live=False`) is registered in `ProviderRegistry` (`adapters.py:492`). `DeterministicMockProviderAdapter` is unregistered, `fetch_provider_bars()` is not wired to any API route, and **no live market-data provider is configured**. `service.py:23` validates `"adjusted_close"` while `repository.py:198` reads `r.get("adj_close")`.
- **Snapshots & Provenance (`Implemented`):** Hierarchical SHA-256 manifests (`manifest.py`), immutable `frozen_payload_json` (`snapshot_service.py`), fail-closed `SnapshotIntegrityError` replay, and integration with `backtesting/service.py`. Gap: `_DATASETS` LRU eviction (`service.py:436-441`) deletes persistent `DatasetModel` rows.
- **Corporate Actions & PIT (`Partial`):** `CorporateActionLedger` (`corporate_actions.py`), `AdjustmentPolicy` (`adjustments.py`), and `filter_point_in_time_actions()` (`point_in_time.py`) are implemented and tested, but **opt-in** (`use_point_in_time=False`, `strict_pit=False` by default in `prepare_backtest_data()`). Static CSV universes have **survivorship bias** (no delisting/index-membership history), `PriceBarModel` lacks `ingestion_timestamp`, and `SymbolMappingRegistry` is not wired into ingestion/queries.
- **Quality, Calendars & Caching (`Partial`):** `quality.py` flags discontinuities/stale series/OHLC inversions on-demand (no Winsorization/z-score outlier handling, not gated on upload). `USCalendar` and `PSXCalendar` (lunar holidays only through `2026`) exist, but `align_cross_market_sessions()` is not wired into backtesting/snapshots. `MarketDataCache` and `execute_with_retry()` work in-memory; no circuit breaker or distributed cache exists.

---

## 4. Workflows, Product Quality & Security Assessment

- **Workflow & Persistence Asymmetry:** Nine domains persist to DB (`DatasetModel`, `PortfolioModel`, `OptimizationRunModel`, `BacktestRunModel`, `PerformanceReportModel`, `RiskSimulationRunModel`, `ScenarioRunModel`, `ResearchExperimentModel`, `InstitutionalReportModel`), while **12 research endpoints/pages remain completely ephemeral**. `OptimizationPage.tsx:108` omits `portfolio_id` when calling `createOptimizationRun` and lacks run comparison/reload.
- **Frontend Client & UX Bugs:**
  - `DatasetContext.tsx:72-77` calls `refreshSavedDatasets()` before authentication, triggering a `401` on the login screen and not auto-refreshing upon login.
  - `frontend/src/api/client.ts:630-948` omits `Content-Type: application/json` on 26 `POST`/`PATCH` methods.
  - `ReportsPage.tsx:171` silently swallows archive errors with `.catch(() => {})`; native `alert()` is used in `PerformancePage.tsx`, `ReportsPage.tsx`, and `ResearchLabPage.tsx`; stale `Stage XX` / `Session 10` labels appear in 5 pages.
- **Security & Ops:**
  - Ownership checks (`user_id == current_user.id or role == "admin"`), audit log redaction (`security/audit.py`), and PDF SHA-256 verification (`reports/storage.py`) are well-structured, **except** self-assigned `admin` role on `/auth/register` (`auth/schemas.py:31-33`) and fail-open exception handling in `get_current_user` (`auth/dependencies.py:114-115`).
  - No E2E browser test suite (Playwright/Cypress) exists; `ExecutionPage` emits 2 React `act(...)` warnings in Vitest.
