# QPE — Phase 8.2.2B Implementation Plan

**Baseline:** `main` @ `f719e5cb20084bd0e10b624df5cb17cf80b21c24` (Alembic `b8c9d0e1f2a3`)  
**Goal:** Wire immutable `snapshot_id` resolution and provenance persistence into existing persisted execution services without changing quantitative math or breaking legacy (`snapshot_id=None`) requests.

---

## Task 1 — Harden `resolve_snapshot_price_panel()` & Shared Error Mapping
- **Files:** `backend/app/market_data/snapshot_service.py`
- **Changes:**
  - Add optional `expected_dataset_id: str | None = None` parameter to `resolve_snapshot_price_panel()`; raise `SnapshotValidationError` if `expected_dataset_id` is supplied and `snapshot.dataset_id != expected_dataset_id`.
  - Always enforce `check_dataset_access(session, snapshot.dataset_id, user)` (closing the `snapshot.user_id is None` gap) in addition to owner/admin checks.
  - Add a shared helper (e.g., `raise_snapshot_http_error(exc)`) or consistent FastAPI mapping (`404` / `403` / `409` / `422`).
- **Tests:** Cross-dataset snapshot mismatch rejected (`422`), orphaned `user_id=None` snapshot still gated by dataset ownership (`403`/`404`).

## Task 2 — Wire Snapshot Persistence into Optimization Runs
- **Files:** `backend/app/portfolio/optimization_run_service.py`, `backend/app/portfolio/optimization_service.py`
- **Changes:**
  - Add optional `snapshot_id: str | None = None` to `OptimizationRunCreateRequest` (and `OptimizationRunResponse`).
  - When `snapshot_id` is provided, call `resolve_snapshot_price_panel(snapshot_id, current_user, session, requested_assets=..., expected_dataset_id=dataset_id)` and pass the frozen price panel into optimization data preparation (no mutable `get_dataset_rows()` fallback).
  - Persist `OptimizationRunModel.snapshot_id` and embed `{snapshot_id, manifest_sha256, as_of_date, point_in_time_status}` in `reproducibility_json`.
- **Regression Risk:** Numerical calculations must remain identical to `get_dataset_rows()` when the snapshot holds the same bars.

## Task 3 — Wire Snapshot Persistence into Risk Simulations & Scenarios
- **Files:** `backend/app/risk_simulation/models.py`, `backend/app/risk_simulation/service.py`, `backend/app/scenarios/models.py`, `backend/app/scenarios/service.py`
- **Changes:**
  - Add optional `snapshot_id: str | None = None` to `RiskSimulationRequest`, `VaRCVaRStandaloneRequest`, `RiskSimulationResponse`, `RiskSimulationListItem`, `ScenarioRequest`, `SensitivityRequest`, `ScenarioResponse`, and `ScenarioListItem`.
  - Update `prepare_simulation_data()` and `prepare_scenario_data()` to accept `snapshot_id` and resolve prices via `resolve_snapshot_price_panel(..., expected_dataset_id=dataset_id)` when present.
  - Persist `snapshot_id` on `RiskSimulationRunModel` and `ScenarioRunModel`.

## Task 4 — Wire Snapshot Inheritance & Verification into Performance Reports
- **Files:** `backend/app/performance/models.py`, `backend/app/performance/service.py`
- **Changes:**
  - Add optional `snapshot_id: str | None = None` to `PerformanceAnalysisRequest` and `PerformanceResponse` / `PerformanceReportListItem`.
  - When `req.backtest_id` is provided:
    - Verify `backtest.dataset_id == req.dataset_id` (`422` on mismatch).
    - If `req.snapshot_id` and `backtest.snapshot_id` are both set and differ, reject with `422`.
    - Compute `effective_snapshot_id = req.snapshot_id or backtest.snapshot_id`.
  - When `effective_snapshot_id` is set, extract constituent and benchmark prices via `resolve_snapshot_price_panel(..., expected_dataset_id=req.dataset_id)` (never `get_dataset_rows()`).
  - Persist `PerformanceReportModel.snapshot_id = effective_snapshot_id`.

## Task 5 — Propagate `snapshot_id` in Existing `ResearchService` Dispatches
- **Files:** `backend/app/research/models.py`, `backend/app/research/service.py`
- **Changes:**
  - Accept optional `snapshot_id` on `ExperimentCreateRequest` / `ExperimentResponse` and propagate `exp.snapshot_id` into `execute_experiment_run()` for backtests, `benchmark_attribution` (`PerformanceAnalysisRequest`), and `monte_carlo_risk` (`RiskSimulationRequest`).
  - Record `{snapshot_id, manifest_sha256}` in `ResearchExperimentRunModel.reproducibility_json` when a snapshot is used, preserving provenance if the snapshot is later deleted (`ON DELETE SET NULL`).
- **Explicit Deferral:** Unified execution for the 12 ephemeral workspaces (`result_payload_json`) and `POST /research/runs/{run_id}/reproduce` remain in **Phase 8.2.3**.
