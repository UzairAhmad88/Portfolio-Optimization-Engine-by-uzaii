"""Focused SQLite migration, schema constraint, and ORM relationship tests for Phase 8.2.2A."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    DEFAULT_WORKSPACE_TYPE,
    SUPPORTED_WORKSPACE_TYPES,
    BacktestRunModel,
    DatasetModel,
    DatasetSnapshotModel,
    OptimizationRunModel,
    PerformanceReportModel,
    ResearchExperimentModel,
    ResearchExperimentRunModel,
    RiskSimulationRunModel,
    ScenarioRunModel,
    UserModel,
)
from app.db.session import create_db_engine

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _run_alembic(db_url: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["DATABASE_URL"] = db_url
    env["PYTHONPATH"] = str(BACKEND_DIR)
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
    )


def test_fresh_sqlite_migration_and_roundtrip_downgrade(tmp_path: Path) -> None:
    db_path = tmp_path / "fresh_phase8_2_2.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    up = _run_alembic(db_url, "upgrade", "head")
    assert up.returncode == 0, f"upgrade head failed:\n{up.stdout}\n{up.stderr}"

    cur = _run_alembic(db_url, "current")
    assert cur.returncode == 0
    assert "b8c9d0e1f2a3" in cur.stdout

    engine = create_db_engine(db_url)
    try:
        insp = inspect(engine)
        for tbl in (
            "optimization_runs",
            "risk_simulation_runs",
            "scenario_runs",
            "performance_reports",
            "research_experiments",
            "research_experiment_runs",
        ):
            cols = {c["name"] for c in insp.get_columns(tbl)}
            assert "snapshot_id" in cols, f"{tbl} missing snapshot_id"
            ixs = {ix["name"] for ix in insp.get_indexes(tbl)}
            assert f"ix_{tbl}_snapshot_id" in ixs, f"{tbl} missing snapshot index"

        exp_cols = {c["name"] for c in insp.get_columns("research_experiments")}
        assert "workspace_type" in exp_cols
        run_cols = {c["name"] for c in insp.get_columns("research_experiment_runs")}
        assert {
            "workspace_type",
            "model_name",
            "model_version",
            "random_seed",
            "optimization_run_id",
            "scenario_run_id",
            "result_payload_json",
            "reproducibility_json",
        }.issubset(run_cols)
        run_cks = {ck["name"] for ck in insp.get_check_constraints("research_experiment_runs")}
        assert "ck_research_experiment_runs_result_payload_exclusivity" in run_cks
    finally:
        engine.dispose()

    # Downgrade to previous head and re-upgrade
    down = _run_alembic(db_url, "downgrade", "a7b8c9d0e1f2")
    assert down.returncode == 0, f"downgrade failed:\n{down.stdout}\n{down.stderr}"

    cur_down = _run_alembic(db_url, "current")
    assert "a7b8c9d0e1f2" in cur_down.stdout

    engine_down = create_db_engine(db_url)
    try:
        insp_down = inspect(engine_down)
        assert "snapshot_id" not in {c["name"] for c in insp_down.get_columns("optimization_runs")}
        assert "workspace_type" not in {c["name"] for c in insp_down.get_columns("research_experiments")}
        assert "result_payload_json" not in {c["name"] for c in insp_down.get_columns("research_experiment_runs")}
    finally:
        engine_down.dispose()

    re_up = _run_alembic(db_url, "upgrade", "head")
    assert re_up.returncode == 0, f"re-upgrade failed:\n{re_up.stdout}\n{re_up.stderr}"


def test_legacy_records_preserved_on_upgrade_from_a7b8c9d0e1f2(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_upgrade.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    up_prev = _run_alembic(db_url, "upgrade", "a7b8c9d0e1f2")
    assert up_prev.returncode == 0, up_prev.stderr

    now_iso = datetime.now(timezone.utc).isoformat()
    engine = create_db_engine(db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, email, hashed_password, full_name, role, is_active, created_at, updated_at) "
                    "VALUES ('u-leg', 'leg@qpe.io', 'hash', 'Legacy User', 'researcher', 1, :now, :now)"
                ),
                {"now": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO datasets (id, user_id, filename, created_at, source_type, content_sha256, "
                    "rows_examined, valid_rows, rejected_rows, status, is_shared) "
                    "VALUES ('ds-leg', 'u-leg', 'legacy.csv', :now, 'csv', :sha, 10, 10, 0, 'ready', 0)"
                ),
                {"now": now_iso, "sha": "a" * 64},
            )
            conn.execute(
                text(
                    "INSERT INTO research_experiments (id, user_id, dataset_id, name, strategy_type, config_json, "
                    "config_fingerprint, version, created_at, updated_at) "
                    "VALUES ('exp-leg', 'u-leg', 'ds-leg', 'Legacy Exp', 'equal_weight', '{}', :fp, 1, :now, :now)"
                ),
                {"now": now_iso, "fp": "b" * 64},
            )
            conn.execute(
                text(
                    "INSERT INTO research_experiment_runs (id, experiment_id, user_id, run_number, status, "
                    "config_fingerprint, created_at) "
                    "VALUES ('run-leg', 'exp-leg', 'u-leg', 1, 'succeeded', :fp, :now)"
                ),
                {"now": now_iso, "fp": "b" * 64},
            )
            conn.execute(
                text(
                    "INSERT INTO optimization_runs (id, user_id, dataset_id, optimization_method, optimization_objective, "
                    "risk_free_rate, requested_config_json, effective_config_json, solver_status, status, engine_version, "
                    "executed_at, created_at) "
                    "VALUES ('opt-leg', 'u-leg', 'ds-leg', 'sample', 'max_sharpe', 0.02, '{}', '{}', 'optimal', "
                    "'completed', '1.0.0', :now, :now)"
                ),
                {"now": now_iso},
            )
    finally:
        engine.dispose()

    up_head = _run_alembic(db_url, "upgrade", "head")
    assert up_head.returncode == 0, f"upgrade from legacy failed:\n{up_head.stdout}\n{up_head.stderr}"

    engine_after = create_db_engine(db_url)
    try:
        with Session(engine_after) as session:
            exp = session.get(ResearchExperimentModel, "exp-leg")
            assert exp is not None
            assert exp.name == "Legacy Exp"
            assert exp.strategy_type == "equal_weight"
            assert exp.workspace_type == DEFAULT_WORKSPACE_TYPE
            assert exp.snapshot_id is None

            run = session.get(ResearchExperimentRunModel, "run-leg")
            assert run is not None
            assert run.workspace_type == DEFAULT_WORKSPACE_TYPE
            assert run.snapshot_id is None
            assert run.model_name is None
            assert run.model_version is None
            assert run.random_seed is None
            assert run.optimization_run_id is None
            assert run.scenario_run_id is None
            assert run.result_payload_json is None
            assert run.reproducibility_json is None

            opt = session.get(OptimizationRunModel, "opt-leg")
            assert opt is not None
            assert opt.snapshot_id is None
    finally:
        engine_after.dispose()


def test_orm_relationships_fk_integrity_on_delete_set_null_and_exclusivity(tmp_path: Path) -> None:
    db_path = tmp_path / "orm_fk_checks.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    up = _run_alembic(db_url, "upgrade", "head")
    assert up.returncode == 0, up.stderr

    assert DEFAULT_WORKSPACE_TYPE in SUPPORTED_WORKSPACE_TYPES
    assert {"optimization", "black_litterman", "scenario_analysis"}.issubset(SUPPORTED_WORKSPACE_TYPES)

    engine = create_db_engine(db_url)
    try:
        with Session(engine) as session:
            user = UserModel(
                id="u-1",
                email="u1@qpe.io",
                hashed_password="h",
                full_name="User One",
                role="researcher",
                is_active=True,
            )
            ds = DatasetModel(
                id="ds-1",
                user_id="u-1",
                filename="prices.csv",
                source_type="csv",
                content_sha256="c" * 64,
                rows_examined=10,
                valid_rows=10,
                rejected_rows=0,
                status="ready",
            )
            snap = DatasetSnapshotModel(
                id="snap-1",
                dataset_id="ds-1",
                user_id="u-1",
                tag="v1",
                snapshot_type="manual",
                manifest_sha256="d" * 64,
                manifest_json="{}",
            )
            bt = BacktestRunModel(
                id="bt-1",
                user_id="u-1",
                dataset_id="ds-1",
                snapshot_id="snap-1",
                name="BT 1",
                strategy_type="equal_weight",
                rebalance_frequency="monthly",
            )
            perf = PerformanceReportModel(
                id="perf-1",
                user_id="u-1",
                dataset_id="ds-1",
                backtest_id="bt-1",
                snapshot_id="snap-1",
                name="Perf 1",
                benchmark_asset="SPY",
            )
            opt = OptimizationRunModel(
                id="opt-1",
                user_id="u-1",
                dataset_id="ds-1",
                snapshot_id="snap-1",
                optimization_method="sample",
                optimization_objective="max_sharpe",
                requested_config_json="{}",
                effective_config_json="{}",
                solver_status="optimal",
            )
            scen = ScenarioRunModel(
                id="scen-1",
                user_id="u-1",
                dataset_id="ds-1",
                snapshot_id="snap-1",
                name="Shock 1",
                scenario_type="custom_asset_shock",
                percentage_change=-0.05,
                absolute_change=-5000.0,
            )
            risk = RiskSimulationRunModel(
                id="risk-1",
                user_id="u-1",
                dataset_id="ds-1",
                snapshot_id="snap-1",
                name="MC 1",
                distribution="multivariate_normal",
                rebalance_policy="buy_and_hold",
            )
            exp = ResearchExperimentModel(
                id="exp-1",
                user_id="u-1",
                dataset_id="ds-1",
                snapshot_id="snap-1",
                workspace_type="optimization",
                name="Opt Exp",
                strategy_type="target_weights",
                config_json="{}",
                config_fingerprint="e" * 64,
            )
            session.add_all([user, ds, snap, bt, perf, opt, scen, risk, exp])
            session.commit()

            # Legitimate multi-FK run (backtest + performance report) with NULL result_payload_json
            run_bt = ResearchExperimentRunModel(
                id="run-bt",
                experiment_id="exp-1",
                user_id="u-1",
                run_number=1,
                workspace_type="backtesting",
                snapshot_id="snap-1",
                config_fingerprint="e" * 64,
                backtest_id="bt-1",
                performance_report_id="perf-1",
                result_payload_json=None,
                reproducibility_json=json.dumps({"snapshot_id": "snap-1", "manifest_sha256": "d" * 64}),
            )
            # Ephemeral workspace run with result_payload_json and NULL domain FKs
            run_bl = ResearchExperimentRunModel(
                id="run-bl",
                experiment_id="exp-1",
                user_id="u-1",
                run_number=2,
                workspace_type="black_litterman",
                model_name="black_litterman",
                model_version="1.0.0",
                random_seed=42,
                snapshot_id="snap-1",
                config_fingerprint="e" * 64,
                result_payload_json=json.dumps({"posterior_weights": {"AAPL": 0.5}}),
            )
            # Optimization run linked via typed FK
            run_opt = ResearchExperimentRunModel(
                id="run-opt",
                experiment_id="exp-1",
                user_id="u-1",
                run_number=3,
                workspace_type="optimization",
                snapshot_id="snap-1",
                config_fingerprint="e" * 64,
                optimization_run_id="opt-1",
                scenario_run_id="scen-1",
            )
            session.add_all([run_bt, run_bl, run_opt])
            session.commit()

            assert run_opt.optimization_run is opt
            assert run_opt.scenario_run is scen
            assert opt.snapshot is snap
            assert risk.snapshot is snap
            assert scen.snapshot is snap
            assert perf.snapshot is snap
            assert exp.snapshot is snap
            assert run_bl.get_result_payload() == {"posterior_weights": {"AAPL": 0.5}}
            assert run_bt.get_reproducibility()["snapshot_id"] == "snap-1"

            # Check constraint rejects duplicating domain run in result_payload_json
            bad_dup = ResearchExperimentRunModel(
                id="run-bad-dup",
                experiment_id="exp-1",
                user_id="u-1",
                run_number=4,
                workspace_type="optimization",
                config_fingerprint="e" * 64,
                optimization_run_id="opt-1",
                result_payload_json='{"duplicate": true}',
            )
            session.add(bad_dup)
            with pytest.raises(IntegrityError):
                session.commit()
            session.rollback()

            # Invalid FK rejected under SQLite PRAGMA foreign_keys=ON
            bad_fk = ResearchExperimentRunModel(
                id="run-bad-fk",
                experiment_id="exp-1",
                user_id="u-1",
                run_number=5,
                workspace_type="optimization",
                snapshot_id="nonexistent-snap",
                config_fingerprint="e" * 64,
            )
            session.add(bad_fk)
            with pytest.raises(IntegrityError):
                session.commit()
            session.rollback()

            # Deleting referenced domain runs sets research-run FK to NULL
            session.delete(session.get(OptimizationRunModel, "opt-1"))
            session.delete(session.get(ScenarioRunModel, "scen-1"))
            session.commit()
            session.expire_all()
            reloaded_opt_run = session.get(ResearchExperimentRunModel, "run-opt")
            assert reloaded_opt_run is not None
            assert reloaded_opt_run.optimization_run_id is None
            assert reloaded_opt_run.scenario_run_id is None

            # Deleting snapshot sets snapshot_id FK to NULL while preserving reproducibility_json provenance
            session.delete(session.get(DatasetSnapshotModel, "snap-1"))
            session.commit()
            session.expire_all()
            reloaded_bt_run = session.get(ResearchExperimentRunModel, "run-bt")
            assert reloaded_bt_run is not None
            assert reloaded_bt_run.snapshot_id is None
            assert reloaded_bt_run.get_reproducibility()["snapshot_id"] == "snap-1"
            assert session.get(ResearchExperimentModel, "exp-1").snapshot_id is None
            assert session.get(RiskSimulationRunModel, "risk-1").snapshot_id is None
            assert session.get(PerformanceReportModel, "perf-1").snapshot_id is None
    finally:
        engine.dispose()


def test_populated_downgrade_and_reupgrade_preserves_records(tmp_path: Path) -> None:
    db_path = tmp_path / "populated_downgrade.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    up_prev = _run_alembic(db_url, "upgrade", "a7b8c9d0e1f2")
    assert up_prev.returncode == 0, up_prev.stderr

    now_iso = datetime.now(timezone.utc).isoformat()
    engine = create_db_engine(db_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, email, hashed_password, full_name, role, is_active, created_at, updated_at) "
                    "VALUES ('u-dn', 'dn@qpe.io', 'hash', 'Downgrade User', 'researcher', 1, :now, :now)"
                ),
                {"now": now_iso},
            )
            conn.execute(
                text(
                    "INSERT INTO datasets (id, user_id, filename, created_at, source_type, content_sha256, "
                    "rows_examined, valid_rows, rejected_rows, status, is_shared) "
                    "VALUES ('ds-dn', 'u-dn', 'dn.csv', :now, 'csv', :sha, 5, 5, 0, 'ready', 0)"
                ),
                {"now": now_iso, "sha": "f" * 64},
            )
            conn.execute(
                text(
                    "INSERT INTO research_experiments (id, user_id, dataset_id, name, strategy_type, config_json, "
                    "config_fingerprint, version, created_at, updated_at) "
                    "VALUES ('exp-dn', 'u-dn', 'ds-dn', 'Downgrade Exp', 'target_weights', '{}', :fp, 1, :now, :now)"
                ),
                {"now": now_iso, "fp": "1" * 64},
            )
            conn.execute(
                text(
                    "INSERT INTO research_experiment_runs (id, experiment_id, user_id, run_number, status, "
                    "config_fingerprint, created_at) "
                    "VALUES ('run-dn', 'exp-dn', 'u-dn', 1, 'succeeded', :fp, :now)"
                ),
                {"now": now_iso, "fp": "1" * 64},
            )
    finally:
        engine.dispose()

    # Upgrade to b8c9d0e1f2a3 then downgrade back to a7b8c9d0e1f2
    up_head = _run_alembic(db_url, "upgrade", "head")
    assert up_head.returncode == 0, up_head.stderr

    down = _run_alembic(db_url, "downgrade", "a7b8c9d0e1f2")
    assert down.returncode == 0, f"populated downgrade failed:\n{down.stdout}\n{down.stderr}"

    engine_down = create_db_engine(db_url)
    try:
        with engine_down.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT e.id, e.name, e.strategy_type, r.id, r.run_number, r.status "
                    "FROM research_experiments e "
                    "JOIN research_experiment_runs r ON r.experiment_id = e.id "
                    "WHERE e.id = 'exp-dn'"
                )
            ).fetchone()
            assert row is not None
            assert row[0] == "exp-dn"
            assert row[1] == "Downgrade Exp"
            assert row[2] == "target_weights"
            assert row[3] == "run-dn"
            assert row[4] == 1
            assert row[5] == "succeeded"
    finally:
        engine_down.dispose()

    # Re-upgrade to head and confirm new schema + preserved data remain valid
    re_up = _run_alembic(db_url, "upgrade", "head")
    assert re_up.returncode == 0, re_up.stderr

    engine_final = create_db_engine(db_url)
    try:
        with Session(engine_final) as session:
            exp = session.get(ResearchExperimentModel, "exp-dn")
            run = session.get(ResearchExperimentRunModel, "run-dn")
            assert exp is not None
            assert run is not None
            assert exp.workspace_type == DEFAULT_WORKSPACE_TYPE
            assert run.workspace_type == DEFAULT_WORKSPACE_TYPE
            assert run.experiment is exp
            assert exp.runs == [run]
    finally:
        engine_final.dispose()
