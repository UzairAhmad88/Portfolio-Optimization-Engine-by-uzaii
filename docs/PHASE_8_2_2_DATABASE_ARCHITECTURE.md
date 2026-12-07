# QPE — Phase 8.2.2A Database Architecture

**Baseline:** `main` @ `4f51d45d8ddc2b5152cf4039f0c0f1b98880b455`  
**Alembic Revision:** `b8c9d0e1f2a3` (revises `a7b8c9d0e1f2`)  
**Scope:** Implemented database schema, constraints, foreign-key relationships, and provenance rules (`Phase 8.2.2A`). Snapshot service wiring (`Phase 8.2.2B`) and unified experiment execution (`Phase 8.2.3`) are explicitly separated and not yet implemented.

---

## 1. Model & Relationship Inventory

Implemented in `backend/app/db/models.py`:

| Model / Table | New Columns | Foreign Keys (`ON DELETE`) | Indexes |
|---|---|---|---|
| `OptimizationRunModel` (`optimization_runs`) | `snapshot_id` (`String(36)`, nullable) | `fk_optimization_runs_snapshot_id` → `dataset_snapshots.id` (`SET NULL`) | `ix_optimization_runs_snapshot_id` |
| `RiskSimulationRunModel` (`risk_simulation_runs`) | `snapshot_id` (`String(36)`, nullable) | `fk_risk_simulation_runs_snapshot_id` → `dataset_snapshots.id` (`SET NULL`) | `ix_risk_simulation_runs_snapshot_id` |
| `ScenarioRunModel` (`scenario_runs`) | `snapshot_id` (`String(36)`, nullable) | `fk_scenario_runs_snapshot_id` → `dataset_snapshots.id` (`SET NULL`) | `ix_scenario_runs_snapshot_id` |
| `PerformanceReportModel` (`performance_reports`) | `snapshot_id` (`String(36)`, nullable) | `fk_performance_reports_snapshot_id` → `dataset_snapshots.id` (`SET NULL`) | `ix_performance_reports_snapshot_id` |
| `ResearchExperimentModel` (`research_experiments`) | `workspace_type` (`String(50)`, `NOT NULL`, default `"backtesting"`), `snapshot_id` (`String(36)`, nullable) | `fk_research_experiments_snapshot_id` → `dataset_snapshots.id` (`SET NULL`) | `ix_research_experiments_workspace_type`, `ix_research_experiments_snapshot_id` |
| `ResearchExperimentRunModel` (`research_experiment_runs`) | `workspace_type` (`String(50)`, `NOT NULL`, default `"backtesting"`), `model_name` (`String(80)`, nullable), `model_version` (`String(32)`, nullable), `random_seed` (`Integer`, nullable), `optimization_run_id` (`String(36)`, nullable), `scenario_run_id` (`String(36)`, nullable), `result_payload_json` (`Text`, nullable), `reproducibility_json` (`Text`, nullable) | `fk_research_experiment_runs_optimization_run_id` → `optimization_runs.id` (`SET NULL`), `fk_research_experiment_runs_scenario_run_id` → `scenario_runs.id` (`SET NULL`) | `ix_research_experiment_runs_workspace_type`, `ix_research_experiment_runs_optimization_run_id`, `ix_research_experiment_runs_scenario_run_id` |

Unchanged models: `BacktestRunModel` (already has `snapshot_id`), `InstitutionalReportModel` (already links `backtest_id`, `optimization_run_id`, `experiment_id`), and `DatasetSnapshotModel`.

---

## 2. Result Payload Exclusivity Policy

`ResearchExperimentRunModel` enforces database-level check constraint `ck_research_experiment_runs_result_payload_exclusivity`:

```sql
result_payload_json IS NULL OR (
    backtest_id IS NULL AND
    performance_report_id IS NULL AND
    risk_simulation_id IS NULL AND
    optimization_run_id IS NULL AND
    scenario_run_id IS NULL
)
```

- **Dedicated-table runs** (`backtest_runs`, `performance_reports`, `risk_simulation_runs`, `optimization_runs`, `scenario_runs`) reference their domain record(s) via typed nullable FKs (including legitimate combinations such as `backtest_id` + `performance_report_id`) and leave `result_payload_json` as `NULL`.
- **Ephemeral-workspace runs** (workspaces without a dedicated run table) store their structured output in `result_payload_json` with all five domain-run FKs set to `NULL`.

---

## 3. Workspace Type Semantics

Defined in `backend/app/db/models.py` without a rigid database `ENUM`:
- `DEFAULT_WORKSPACE_TYPE = "backtesting"` (preserving all legacy rows via `server_default="backtesting"`).
- `SUPPORTED_WORKSPACE_TYPES`: `backtesting`, `optimization`, `efficient_frontier`, `portfolio_comparison`, `risk_analytics`, `black_litterman`, `risk_parity`, `robust_optimization`, `factor_investing`, `multi_asset`, `execution`, `regime_switching`, `performance_attribution`, `copula_tail_risk`, `risk_simulation`, `scenario_analysis`, `performance`.
- `strategy_type` on `ResearchExperimentModel` is preserved unchanged for backtest strategy archetypes; unknown `workspace_type` values will be rejected at the service/API validation boundary in Phase 8.2.3.

---

## 4. Snapshot Provenance & Deletion Implications

- All `snapshot_id` FKs use `ON DELETE SET NULL` so deleting a snapshot never orphans references or destroys historical experiment/run records.
- Deleting a snapshot clears the live `snapshot_id` FK (`NULL`), which distinguishes **current snapshot availability** from **original execution provenance**.
- Future execution services (Phase 8.2.2B / 8.2.3) must record the original `snapshot_id` and `manifest_sha256` in `reproducibility_json` before any snapshot deletion can occur, and fail closed (`SnapshotNotFoundError`) if replay is attempted after snapshot deletion.
- Legacy rows created before `b8c9d0e1f2a3` retain `NULL` for new nullable fields without fabricated provenance.

---

## 5. Phase Separation

- **Completed in 8.2.2A:** SQLAlchemy models, `SUPPORTED_WORKSPACE_TYPES`, Alembic revision `b8c9d0e1f2a3`, SQLite & PostgreSQL migration/ORM tests, and Phase 8.2.2 documentation.
- **Deferred to 8.2.2B:** Wiring `resolve_snapshot_price_panel()` into `optimization_run_service.py`, `risk_simulation/service.py`, `scenarios/service.py`, and `performance/service.py`.
- **Deferred to 8.2.3:** Unified `ResearchService` execution across all `workspace_type` values, `result_payload_json` persistence, and `POST /research/runs/{run_id}/reproduce`.
