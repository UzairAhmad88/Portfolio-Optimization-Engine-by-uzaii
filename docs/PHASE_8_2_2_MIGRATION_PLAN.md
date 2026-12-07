# QPE — Phase 8.2.2A Migration Plan

**Revision ID:** `b8c9d0e1f2a3`  
**Down Revision:** `a7b8c9d0e1f2`  
**Migration File:** `backend/alembic/versions/b8c9d0e1f2a3_phase8_2_2_research_persistence.py`

---

## 1. Upgrade Operations

1. **Domain Run Tables** (`optimization_runs`, `risk_simulation_runs`, `scenario_runs`, `performance_reports`):
   - Add nullable `snapshot_id` (`String(36)`).
   - Create named FK `fk_<table>_snapshot_id` → `dataset_snapshots.id` (`ON DELETE SET NULL`).
   - Create named index `ix_<table>_snapshot_id`.
2. **`research_experiments`:**
   - Add non-nullable `workspace_type` (`String(50)`, `server_default="backtesting"`) + `ix_research_experiments_workspace_type`.
   - Add nullable `snapshot_id` (`String(36)`) + `fk_research_experiments_snapshot_id` (`ON DELETE SET NULL`) + `ix_research_experiments_snapshot_id`.
3. **`research_experiment_runs`:**
   - Add `workspace_type` (`String(50)`, `NOT NULL`, `server_default="backtesting"`) + `ix_research_experiment_runs_workspace_type`.
   - Add nullable `model_name` (`String(80)`), `model_version` (`String(32)`), `random_seed` (`Integer`).
   - Add nullable `optimization_run_id` (`String(36)`) + `fk_research_experiment_runs_optimization_run_id` (`ON DELETE SET NULL`) + `ix_research_experiment_runs_optimization_run_id`.
   - Add nullable `scenario_run_id` (`String(36)`) + `fk_research_experiment_runs_scenario_run_id` (`ON DELETE SET NULL`) + `ix_research_experiment_runs_scenario_run_id`.
   - Add nullable `result_payload_json` (`Text`) and `reproducibility_json` (`Text`).
   - Create check constraint `ck_research_experiment_runs_result_payload_exclusivity`.

---

## 2. Downgrade Operations

Reverts all additions in strict reverse dependency order:
1. `research_experiment_runs`: drop check constraint, `reproducibility_json`, `result_payload_json`, `scenario_run_id` (FK/index/col), `optimization_run_id` (FK/index/col), `random_seed`, `model_version`, `model_name`, `workspace_type` (index/col).
2. `research_experiments`: drop `snapshot_id` (FK/index/col) and `workspace_type` (index/col).
3. `performance_reports`, `scenario_runs`, `risk_simulation_runs`, `optimization_runs`: drop `fk_<table>_snapshot_id`, `ix_<table>_snapshot_id`, and `snapshot_id`.

---

## 3. SQLite & PostgreSQL Compatibility

- All table alterations use `op.batch_alter_table(...)` with explicit FK, index, and check constraint names so SQLite table rebuilds and `downgrade()` operate reliably.
- **SQLite `PRAGMA foreign_keys` safeguard:** Because `backend/app/db/session.py` enables `PRAGMA foreign_keys=ON` on connect, SQLite `batch_alter_table("research_experiments")` dropping/recreating the parent table would trigger `ON DELETE CASCADE` on `research_experiment_runs`. The migration runs `PRAGMA foreign_keys=OFF` inside `op.get_context().autocommit_block()` for SQLite `upgrade()`/`downgrade()` and restores `PRAGMA foreign_keys=ON` in `finally`.
- No historical migrations (`0a14be571daa` through `a7b8c9d0e1f2`) were modified.

---

## 4. Safe Execution Procedure (Isolated / CI Only)

```bash
cd backend
alembic upgrade head
alembic current
```

Rollback verification (isolated test databases only):

```bash
cd backend
alembic downgrade a7b8c9d0e1f2
alembic upgrade head
```
