# QPE — Phase 8.2 Implementation Plan

**Baseline:** `main` @ `a45cd23f18ed92f471062f4153ab2e8e4a844035` (Alembic `a7b8c9d0e1f2`)
**Principle:** Dependency-ordered incremental delivery; reuse existing persistence and snapshot services; zero duplicated run payloads.

---

## 1. Component Classification

- **Reuse As-Is:**
  - `DatasetSnapshotModel` & `snapshot_service.py` (`create_dataset_snapshot`, `resolve_snapshot_price_panel`, `verify_snapshot_integrity`).
  - `ResearchExperimentModel` & `ResearchExperimentRunModel` CRUD/comparison/overfitting scaffolding (`backend/app/research/service.py`).
  - `OptimizationRunModel`, `BacktestRunModel`, `RiskSimulationRunModel`, `ScenarioRunModel`, `PerformanceReportModel`, `InstitutionalReportModel`.
  - `SnapshotProvenanceBadge.tsx` and `secureFetch` (`frontend/src/api/client.ts`).
- **Missing / To Build:**
  - `snapshot_id` wiring across `OptimizationRunModel`, `RiskSimulationRunModel`, `ScenarioRunModel`, `PerformanceReportModel`, and the 12 ephemeral quant services.
  - `workspace_type`, `result_payload_json`, `reproducibility_json`, `random_seed`, `model_version`, and `optimization_run_id`/`scenario_run_id` FKs on `ResearchExperimentRunModel`.
  - `POST /research/runs/{run_id}/reproduce` endpoint.
  - Frontend `SnapshotSelector` component, auth-gated `DatasetContext`, `OptimizationPage` run reload & `portfolio_id` wiring, and `Save to Experiment` / `Experiment History` integration across ephemeral pages.

---

## 2. Dependency-Ordered Implementation Sessions

### Session 8.2.1 — Smallest Safe First Unit *(Completed Locally — Pending Commit/Push)*
1. **Auth-gate `DatasetContext.tsx` & `AuthContext.tsx`:** Implemented (`useOptionalAuth`, no `/datasets` fetch while logged out, clears on logout/user switch, sequence-guarded async fetches, `datasetError` state).
2. **Fix `OptimizationPage.tsx`:** Implemented (`portfolio_id` passed to `createOptimizationRun`, "Load"/"Inspect" run reload into results view, `try/catch` + `deletingRunId` on `deleteOptimizationRun`).
3. **Fix `ReportsPage.tsx` & replace `alert()`/`confirm()`:** Implemented (`ConfirmDialog.tsx` created; native `alert()`/`confirm()` removed from `PerformancePage.tsx`, `ReportsPage.tsx`, `ResearchLabPage.tsx`; `createReportRecord`/`downloadReportRecord`/`deleteReportRecord` errors surfaced cleanly).
4. **Add reusable `SnapshotSelector.tsx`:** Implemented against `GET /datasets/{id}/snapshots` & `POST /datasets/{id}/snapshots` (`DatasetSnapshotResponse[]`). Backend `snapshot_id` consumption on non-backtest endpoints remains for Sessions 8.2.2–8.2.3.
5. **Tests & Build:** `phase8-workflow-foundation.test.tsx` (`8 passed`), full `npm test` (`9 files / 110 passed`), `npm run lint` (`0 errors, 59 warnings`), `npm run build` (`built in 847ms`), `git diff --check` (`0`).

### Session 8.2.2 — Alembic Schema Migration & Snapshot Binding on Persisted Run Tables
1. **Alembic Migration (on `a7b8c9d0e1f2`, SQLite-safe `op.batch_alter_table`):**
   - Add `snapshot_id` FK (`dataset_snapshots.id`, `ondelete="SET NULL"`) to `optimization_runs`, `risk_simulation_runs`, `scenario_runs`, `performance_reports`, and `research_experiments`.
   - Add `workspace_type`, `model_name`, `model_version`, `random_seed`, `optimization_run_id`, `scenario_run_id`, `result_payload_json`, `reproducibility_json` to `research_experiment_runs`.
2. **Backend Snapshot Wiring:**
   - Wire `snapshot_id` + `resolve_snapshot_price_panel` into `optimization_run_service.py`, `risk_simulation/service.py`, `scenarios/service.py`, and `performance/service.py`.
3. **Tests:** Alembic upgrade/downgrade data-preservation test + snapshot replay determinism tests for `OptimizationRunModel` and `RiskSimulationRunModel`.

### Session 8.2.3 — Unified Research Experiment Execution, Comparison & Reproduction Backend
1. **Workspace Dispatcher (`backend/app/research/service.py`):**
   - Extend `create_experiment`, `execute_experiment_run`, `compare_experiment_runs`, and `get_experiment_run` to support all workspace types.
   - Wire `snapshot_id` + `resolve_snapshot_price_panel` into the 12 previously ephemeral services (`black_litterman`, `risk_parity`, `robust`, `factor_investing`, `multi_asset`, `execution`, `regime_switching`, `performance_attribution`, `copula`, `efficient_frontier`, `portfolio_compare`).
   - Capture `random_seed`, `model_name`, `model_version`, `reproducibility_json`, and `result_payload_json`.
2. **Reproduction Endpoint:** Implement `POST /api/v1/research/runs/{run_id}/reproduce` with fail-closed snapshot verification and model-version check.
3. **Tests:** Cross-tenant ownership isolation tests, snapshot tampering rejection tests, seed determinism tests, and multi-workspace comparison tests.

### Session 8.2.4 — Frontend Research Workspace Integration & History/Comparison UI
1. Integrate `SnapshotSelector` and `Save to Experiment` / `Load Saved Run` into `OptimizationPage`, `BacktestingPage`, `MonteCarloPage`, `ScenarioAnalysisPage`, `PerformancePage`, and the 12 ephemeral research workspaces.
2. Upgrade `ResearchLabPage.tsx` with `workspace_type` filter, `snapshot_id` binding on creation, inline error/confirmation UI, run reproduction button (`POST /research/runs/{id}/reproduce`), and reproducibility metadata modal/panel.
3. **Tests:** Vitest component tests for experiment creation, snapshot selection, run reload, comparison, and reproduction UI.

### Session 8.2.5 — Integrated Verification & PostgreSQL/Docker CI Gate
1. Run full backend `pytest`, frontend `npm run lint`, `npm test`, `npm run build`, and `git diff --check`.
2. Verify all 4 GitHub Actions jobs (`backend-tests`, `postgres-integration`, `frontend-build-and-test`, `docker-compose-verification`) pass on PostgreSQL 16.
