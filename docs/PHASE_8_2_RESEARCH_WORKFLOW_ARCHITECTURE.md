# QPE — Phase 8.2 Research Workflow Persistence & Reproducibility Architecture

**Repository:** `https://github.com/UzairAhmad88/Portfolio-Optimization-Engine-by-uzaii`
**Branch:** `main`
**HEAD:** `a45cd23f18ed92f471062f4153ab2e8e4a844035`
**Alembic Head:** `a7b8c9d0e1f2`
**Scope:** Architecture specification + Session 8.2.1 frontend foundation implemented locally (`0` backend/migration changes).

### 1.0 Session 8.2.1 Frontend Foundation (Implemented Locally)
- **`AuthContext` & `DatasetContext`:** Auth-gated dataset loading (`useOptionalAuth()`), user-switch state reset, logout state clearing, stale async response protection, and `datasetError` handling.
- **`OptimizationPage.tsx`:** Passes `initialPortfolio?.portfolio_id` to `createOptimizationRun`, reloads saved `optimization_result` into the results panel without mutating portfolio allocations, and surfaces `deleteOptimizationRun` errors.
- **`ReportsPage.tsx` & `ConfirmDialog.tsx`:** Surfaces `createReportRecord`, `downloadReportRecord`, and `deleteReportRecord` errors cleanly (no `.catch(() => {})` or native `alert()`/`confirm()`), and replaces native dialogs in `PerformancePage.tsx` and `ResearchLabPage.tsx` with accessible `<ConfirmDialog>`.
- **`SnapshotSelector.tsx`:** Reusable controlled selector wired to `GET /datasets/{id}/snapshots` and `POST /datasets/{id}/snapshots` (backend `snapshot_id` parameters on Optimization/Risk/Scenario/Research routes remain pending Sessions 8.2.2–8.2.3).

---

## 1. Current State Verified by Inspection

### 1.1 Existing Persisted Capabilities
| Domain | DB Model (`backend/app/db/models.py`) | `snapshot_id` Bound? | `portfolio_id` Bound? | Ownership Isolation |
|---|---|---|---|---|
| Datasets & Snapshots | `DatasetModel`, `DatasetSnapshotModel` (immutable `frozen_payload_json`, `manifest_sha256`) | Self | N/A | `user_id` / `is_shared` / `admin` |
| Portfolios | `PortfolioModel`, `PortfolioAllocationModel` | N/A | Self | `user_id` / `admin` |
| Optimization Runs | `OptimizationRunModel` (`optimization_runs`) | **No** (`dataset_hash` only) | **Yes** (`portfolios.id`) | `user_id` / `admin` |
| Backtests | `BacktestRunModel` (`backtest_runs`) | **Yes** (`dataset_snapshots.id`) | No | `user_id` / `admin` |
| Risk Simulations | `RiskSimulationRunModel` (`risk_simulation_runs`) | **No** | **No** | `user_id` / `admin` |
| Scenarios | `ScenarioRunModel` (`scenario_runs`) | **No** | **No** | `user_id` / `admin` |
| Performance Reports | `PerformanceReportModel` (`performance_reports`) | **No** | No (`backtest_id` FK) | `user_id` / `admin` |
| Research Experiments | `ResearchExperimentModel`, `ResearchExperimentRunModel` | On `Run` (for backtests only) | No | `user_id` / `admin` |
| Institutional Reports | `InstitutionalReportModel` | Via `backtest_id` / `experiment_id` | No | `user_id` / `admin` |

### 1.2 Ephemeral Workspaces (Verified Zero DB Persistence & Zero `snapshot_id`)
1. `EfficientFrontierPage.tsx` (`POST /portfolios/efficient-frontier`)
2. `PortfolioComparisonPage.tsx` (`POST /portfolios/compare`)
3. `RiskAnalyticsPage.tsx` (`POST /portfolios/compare`)
4. `BlackLittermanPage.tsx` (`backend/app/black_litterman/service.py`)
5. `RiskParityPage.tsx` (`backend/app/risk_parity/service.py`)
6. `RobustOptimizationPage.tsx` (`backend/app/robust/service.py`)
7. `FactorInvestingPage.tsx` (`backend/app/factor_investing/service.py`)
8. `MultiAssetPage.tsx` (`backend/app/multi_asset/service.py`)
9. `ExecutionPage.tsx` (`backend/app/execution/service.py`)
10. `RegimeSwitchingPage.tsx` (`backend/app/regime_switching/service.py`)
11. `BrinsonAttributionPage.tsx` (`backend/app/performance_attribution/service.py`)
12. `CopulaTailRiskPage.tsx` (`backend/app/copula/service.py`)

*(Plus standalone `POST /risk-simulations/var-cvar` and `POST /scenarios/sensitivity` endpoints.)*

---

## 2. End-to-End 10-Step Research Lifecycle Mapping

1. **Select Dataset:** `DatasetContext` (`listDatasets` when authenticated) → `DatasetModel`.
2. **Select Immutable Snapshot:** `SnapshotSelector` (`GET /datasets/{id}/snapshots` or `POST /datasets/{id}/snapshots`) → `DatasetSnapshotModel` (`id`, `manifest_sha256`, `as_of_date`, `point_in_time_status`).
3. **Create Research Experiment:** `POST /research/experiments` → `ResearchExperimentModel` (`user_id` from JWT, `workspace_type`, `dataset_id`, `snapshot_id`, `name`, `description`).
4. **Select Workspace / Model:** `workspace_type` enum (`backtesting`, `optimization`, `efficient_frontier`, `portfolio_comparison`, `black_litterman`, `risk_parity`, `robust_optimization`, `factor_investing`, `multi_asset`, `execution`, `regime_switching`, `performance_attribution`, `copula_tail_risk`, `risk_simulation`, `scenario_analysis`, `performance`).
5. **Configure Parameters & Constraints:** Validated via workspace Pydantic request schema; canonicalized (`json.dumps(sort_keys=True)`) to `config_fingerprint` (SHA-256).
6. **Execute Experiment Run:** `POST /research/experiments/{id}/runs` → verifies snapshot integrity via `resolve_snapshot_price_panel()`, executes domain service, records `execution_duration_ms`, `random_seed`, `model_name`, `model_version`.
7. **Persist Inputs, Outputs & Status:** `ResearchExperimentRunModel` links to domain run FK (`backtest_id`, `optimization_run_id`, `risk_simulation_id`, `scenario_run_id`, `performance_report_id`) **without duplicating** those payloads, or stores `result_payload_json` for workspaces without a dedicated run table. Failed runs persist `status="failed"` and `error_message` cleanly.
8. **Revisit Experiment:** `GET /research/experiments`, `GET /research/experiments/{id}`, `GET /research/runs/{run_id}` reload configuration, snapshot provenance, and results into the workspace UI.
9. **Compare Experiments:** `POST /research/comparisons` compares `2..10` succeeded runs (cross-experiment or within-experiment), highlighting config diffs (`config_fingerprint`), snapshot diffs (`snapshot_id`), and KPI deltas.
10. **Reproduce Experiment:** `POST /research/runs/{run_id}/reproduce` re-executes using the exact stored `snapshot_id`, `config_json`, `model_version`, and `random_seed`, failing closed if the snapshot is missing/tampered or the model version is unavailable.

---

## 3. Data Model Architecture (Reuse Without Duplication)

### 3.1 Minimal Additive Extensions to Existing Tables
- **`research_experiments` (`ResearchExperimentModel`):**
  - Add `workspace_type: String(50)` (`nullable=False`, `default="backtesting"`, indexed).
  - Add `snapshot_id: String(36)` (FK `dataset_snapshots.id`, `ondelete="SET NULL"`, `nullable=True`, indexed).
- **`research_experiment_runs` (`ResearchExperimentRunModel`):**
  - Add `workspace_type: String(50)` (`nullable=False`, `default="backtesting"`, indexed).
  - Add `model_name: String(80)` (`nullable=True`), `model_version: String(32)` (`nullable=True`), `random_seed: Integer` (`nullable=True`).
  - Add `optimization_run_id: String(36)` (FK `optimization_runs.id`, `ondelete="SET NULL"`, `nullable=True`, indexed).
  - Add `scenario_run_id: String(36)` (FK `scenario_runs.id`, `ondelete="SET NULL"`, `nullable=True`, indexed).
  - Add `result_payload_json: Text` (`nullable=True`) for workspaces without a separate domain table.
  - Add `reproducibility_json: Text` (`nullable=True`) storing `{engine_version, model_name, model_version, snapshot_id, manifest_sha256, as_of_date, point_in_time_status, adjustment_policy_version, calendar_version, random_seed, config_fingerprint}`.
- **Existing Domain Run Tables (`optimization_runs`, `risk_simulation_runs`, `scenario_runs`, `performance_reports`):**
  - Add `snapshot_id: String(36)` (FK `dataset_snapshots.id`, `ondelete="SET NULL"`, `nullable=True`, indexed).
  - `OptimizationRunModel` already binds `portfolio_id` (`portfolios.id`).

---

## 4. Snapshot, Reproducibility & Security Guarantees

1. **No Silent Substitution:** When `snapshot_id` is supplied (or bound to an experiment), execution **must** call `resolve_snapshot_price_panel(session, snapshot_id, current_user, ...)` (`backend/app/market_data/snapshot_service.py`). If the snapshot is missing (`404`) or fails SHA-256 verification (`SnapshotIntegrityError` → `409`/`500`), execution fails closed and never falls back to mutable `PriceBarModel` rows.
2. **Canonical Configuration & Seeds:** Configurations are canonically serialized (`sort_keys=True`) before SHA-256 hashing. Stochastic workspaces (`risk_simulation`, `copula_tail_risk`, `regime_switching`) persist their explicit `random_seed` (generating and recording a deterministic seed if omitted).
3. **Model & Engine Versioning:** `engine_version` (`1.0.0`) and `model_version` are persisted per run; reproduction checks compatibility and reports unavailable versions explicitly (`422`/`409`).
4. **Strict Ownership Isolation:** Every experiment, run, comparison, and reproduction endpoint uses `current_user = Depends(get_current_active_user)` (never trusting client-supplied `user_id`), verifies `record.user_id == current_user.id or current_user.role == "admin"`, and checks dataset/snapshot ownership via `check_dataset_access` / `resolve_snapshot_price_panel`.
