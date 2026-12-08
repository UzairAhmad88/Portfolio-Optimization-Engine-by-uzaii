# QPE — Phase 8.2.2B Snapshot Persistence Wiring Architecture Audit

**Baseline:** `main` @ `f719e5cb20084bd0e10b624df5cb17cf80b21c24`  
**Alembic Head:** `b8c9d0e1f2a3`  
**CI Status:** GitHub Actions run `47935052109` — all 4 jobs passed (`backend-tests`, `postgres-integration`, `frontend-build-and-test`, `docker-compose-verification`).  
**Scope:** Strictly read-only architecture audit for Phase 8.2.2B snapshot persistence wiring. No application code, models, migrations, or databases were modified.

---

## 1. Phase 8.2.2A Schema Foundation (Verified)

In `backend/app/db/models.py` and `backend/alembic/versions/b8c9d0e1f2a3_phase8_2_2_research_persistence.py`:
- **Snapshot FKs (`String(36)`, `ForeignKey("dataset_snapshots.id", ondelete="SET NULL")`, nullable, indexed):**
  - Already existed: `BacktestRunModel.snapshot_id`, `ResearchExperimentRunModel.snapshot_id`.
  - Added in 8.2.2A: `OptimizationRunModel.snapshot_id`, `RiskSimulationRunModel.snapshot_id`, `ScenarioRunModel.snapshot_id`, `PerformanceReportModel.snapshot_id`, `ResearchExperimentModel.snapshot_id`.
- **Typed Domain-Run FKs on `ResearchExperimentRunModel` (`ondelete="SET NULL"`):**
  - `backtest_id`, `performance_report_id`, `risk_simulation_id`, `optimization_run_id`, `scenario_run_id`.
- **Exclusivity Constraint:** `ck_research_experiment_runs_result_payload_exclusivity` enforces `result_payload_json IS NULL` whenever any of the 5 typed domain-run FKs is non-NULL.
- **Workspace Validation Constants:** `DEFAULT_WORKSPACE_TYPE = "backtesting"` and `SUPPORTED_WORKSPACE_TYPES` (`17` identifiers).
- **Existing Usage of `resolve_snapshot_price_panel()`:** Currently called **only** in `backend/app/backtesting/service.py` (`L50`, `L82`). Every other quantitative service still reads mutable `PriceBarModel` rows via `get_dataset_rows()`.

---

## 2. Persisted Execution Workflows Audit

### A. Optimization Runs (`OptimizationRunModel`)
- **Current Flow:** `OptimizationPage.tsx` → `apiClient.createOptimizationRun()` → `POST /api/v1/optimization-runs` (`optimization_routes.py:28`) → `create_persisted_optimization_run()` (`optimization_run_service.py:88`) → `execute_portfolio_optimization()` (`optimization_service.py`) → `_prepare_portfolio_market_data()` → `get_dataset_rows(dataset_id)`.
- **Findings:**
  - `OptimizationRunCreateRequest` (`optimization_run_service.py:28`) accepts `optimization_request` and `portfolio_id`, with **no `snapshot_id`**.
  - `OptimizationRunModel` receives `snapshot_id=None`, `dataset_hash` from `DatasetModel`, and `reproducibility_json` containing only `{dataset_id, dataset_hash, engine_version, objective, covariance_method}`.
  - `create_persisted_optimization_run` enforces dataset access (`check_dataset_access`) and portfolio ownership (`port.user_id == current_user.id or admin`), but does not resolve or verify any snapshot.

### B. Risk Simulations (`RiskSimulationRunModel`)
- **Current Flow:**
  - **Persisted path:** `POST /api/v1/risk-simulations` (`risk_simulation_routes.py:35`) → `execute_risk_simulation()` (`risk_simulation/service.py:149`) → `prepare_simulation_data()` → `get_dataset_rows(dataset_id)` → `RiskSimulationRunModel`.
  - **Ephemeral path:** `POST /api/v1/risk-simulations/var-cvar` (`risk_simulation_routes.py:70`) → `calculate_standalone_var_cvar()` (`risk_simulation/service.py:388`) → `prepare_simulation_data()` (no DB persistence).
- **Findings:** `RiskSimulationRequest` and `VaRCVaRStandaloneRequest` have no `snapshot_id`. `prepare_simulation_data()` queries mutable `get_dataset_rows(dataset_id)`, and `RiskSimulationRunModel.snapshot_id` is never populated.

### C. Scenario Analysis (`ScenarioRunModel`)
- **Current Flow:**
  - **Persisted paths:** `POST /api/v1/scenarios/run` and `POST /api/v1/scenarios/stress-test` (`scenario_routes.py:35, 69`) → `execute_scenario_analysis()` (`scenarios/service.py:139`) → `prepare_scenario_data()` → `get_dataset_rows(dataset_id)` → `ScenarioRunModel`.
  - **Ephemeral path:** `POST /api/v1/scenarios/sensitivity` (`scenario_routes.py:86`) → `execute_sensitivity_analysis()` (`scenarios/service.py:275`) → `prepare_scenario_data()` (no DB persistence).
- **Findings:** `ScenarioRequest` and `SensitivityRequest` have no `snapshot_id`. `prepare_scenario_data()` queries mutable `get_dataset_rows(dataset_id)`, and `ScenarioRunModel.snapshot_id` is never populated.

### D. Performance Reports (`PerformanceReportModel`)
- **Current Flow:** `PerformancePage.tsx` → `POST /api/v1/performance/analyze` or `POST /api/v1/performance/backtests/{backtest_id}/evaluate` (`performance_routes.py:32, 68`) → `execute_performance_analysis()` (`performance/service.py:128`) → `PerformanceReportModel`.
- **Findings:**
  - `PerformanceAnalysisRequest` has no `snapshot_id`.
  - When `req.backtest_id` is supplied (`L152-L198`), `execute_performance_analysis` loads `BacktestRunModel.equity_curve`, **but** still calls `get_dataset_rows(req.dataset_id)` (`L139`) for benchmark and constituent prices, **does not** inherit `backtest.snapshot_id` onto `PerformanceReportModel.snapshot_id`, and **does not** verify `req.dataset_id == backtest.dataset_id` or `req.snapshot_id == backtest.snapshot_id`.
  - When `req.backtest_id` is `None` (`L199-L209`), both portfolio and benchmark prices come from mutable `get_dataset_rows(req.dataset_id)`.

### E. Research Experiments (`ResearchExperimentModel`, `ResearchExperimentRunModel`)
- **Current Flow:** `ResearchService.create_experiment()` & `execute_experiment_run()` (`backend/app/research/service.py:63, 288`).
- **Findings:**
  - `create_experiment()` does not persist `workspace_type` or `snapshot_id` from the request.
  - `execute_experiment_run()` propagates `snapshot_id` only for backtests (`L361-L369`), not for `benchmark_attribution` (`L394`) or `monte_carlo_risk` (`L447`), and does not yet populate `reproducibility_json` with `{snapshot_id, manifest_sha256}` before potential snapshot deletion.

---

## 3. Snapshot Ownership & Integrity Gaps (`snapshot_service.py`)

Inspected `resolve_snapshot_price_panel()` (`backend/app/market_data/snapshot_service.py:242-360`):
1. **No `expected_dataset_id` validation:** `resolve_snapshot_price_panel()` accepts `snapshot_id` without verifying `snapshot.dataset_id == expected_dataset_id`. A user owning Dataset A and Dataset B could attach Dataset B's snapshot to a run claiming `dataset_id = A`.
2. **Orphaned `snapshot.user_id is None` bypass:** Line 268 checks `if user.role != "admin" and snapshot.user_id and snapshot.user_id != user.id:`. When `snapshot.user_id` is `None` (e.g., creator deleted via `ON DELETE SET NULL`), dataset-level access (`check_dataset_access`) is skipped.
3. **Exception mapping:** Domain services need consistent translation of `SnapshotNotFoundError` (`404`), `SnapshotPermissionError` (`403`), `SnapshotIntegrityError` (`409`), and `SnapshotValidationError` (`422`) with zero fallback to `get_dataset_rows()`.

---

## 4. Audit of the 12 Ephemeral Research Workspaces

All 12 workspaces currently query mutable `get_dataset_rows(dataset_id)`, have **no `snapshot_id`**, and have **no DB persistence**:

| # | Frontend Page | API Route(s) | Backend Service | Dedicated Run Model? | Future Persistence Target |
|---|---|---|---|---|---|
| 1 | `EfficientFrontierPage` | `POST /api/v1/portfolios/efficient-frontier` | `portfolio/optimization_service.py` | None | `ResearchExperimentRunModel.result_payload_json` (8.2.3) |
| 2 | `PortfolioComparisonPage` | `POST /api/v1/portfolios/compare` | `portfolio/optimization_service.py` | None | `ResearchExperimentRunModel.result_payload_json` (8.2.3) |
| 3 | `RiskAnalyticsPage` | `POST /api/v1/portfolios/compare` | `portfolio/optimization_service.py` | None | `ResearchExperimentRunModel.result_payload_json` (8.2.3) |
| 4 | `BlackLittermanPage` | `POST /api/v1/black-litterman/{optimize,backtest}` | `black_litterman/service.py` | None | `ResearchExperimentRunModel.result_payload_json` (8.2.3) |
| 5 | `RiskParityPage` | `POST /api/v1/risk-parity/{optimize,backtest}` | `risk_parity/service.py` | None | `ResearchExperimentRunModel.result_payload_json` (8.2.3) |
| 6 | `RobustOptimizationPage` | `POST /api/v1/robust-optimization/{optimize,sensitivity,backtest}` | `robust/service.py` | None | `ResearchExperimentRunModel.result_payload_json` (8.2.3) |
| 7 | `FactorInvestingPage` | `POST /api/v1/factor-investing/{attribution,optimize,backtest}` | `factor_investing/service.py` | None | `ResearchExperimentRunModel.result_payload_json` (8.2.3) |
| 8 | `MultiAssetPage` | `POST /api/v1/multi-asset/{optimize,backtest}` | `multi_asset/service.py` | None | `ResearchExperimentRunModel.result_payload_json` (8.2.3) |
| 9 | `ExecutionPage` | `POST /api/v1/execution/{schedule,impact}` | `execution/service.py` | None | `ResearchExperimentRunModel.result_payload_json` (8.2.3) |
| 10 | `RegimeSwitchingPage` | `POST /api/v1/regime-switching/{detect,backtest}` | `regime_switching/service.py` | None | `ResearchExperimentRunModel.result_payload_json` (8.2.3) |
| 11 | `BrinsonAttributionPage` | `POST /api/v1/attribution/{brinson,factor}` | `performance_attribution/service.py` | None | `ResearchExperimentRunModel.result_payload_json` (8.2.3) |
| 12 | `CopulaTailRiskPage` | `POST /api/v1/copula/*` (8 endpoints) | `copula/service.py` | None | `ResearchExperimentRunModel.result_payload_json` (8.2.3) |
