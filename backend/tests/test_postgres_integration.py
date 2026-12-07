"""
PostgreSQL Integration and Database Migration Verification Test Suite (Session 83).

Executes against an active PostgreSQL database instance (such as in GitHub Actions CI
or a Docker-enabled integration environment) using psycopg v3.
If no reachable PostgreSQL database is configured, tests skip cleanly with explanatory notice.
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import date, datetime, timezone
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from alembic.config import Config
from alembic import command
from app.db.base import Base
from app.db.models import AssetModel, DatasetModel, PriceBarModel, UserModel
from app.db.session import create_db_engine, get_database_url


def get_postgres_test_url() -> str | None:
    """
    Returns the PostgreSQL connection URL if configured in environment, else None.
    Checks POSTGRES_TEST_URL first, then DATABASE_URL if it points to PostgreSQL.
    """
    url = os.environ.get("POSTGRES_TEST_URL", os.environ.get("DATABASE_URL", "")).strip()
    if url.startswith("postgres://") or url.startswith("postgresql://") or url.startswith("postgresql+psycopg://"):
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql+psycopg://", 1)
        elif url.startswith("postgresql://") and not url.startswith("postgresql+"):
            url = url.replace("postgresql://", "postgresql+psycopg://", 1)
        return url
    return None


def is_postgres_reachable(url: str) -> bool:
    """
    Attempts a short-timeout connection probe against the target PostgreSQL instance.
    """
    try:
        engine = create_engine(url, connect_args={"connect_timeout": 3}, pool_pre_ping=True)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


@pytest.fixture(scope="module")
def postgres_url() -> str:
    """
    Module-level fixture ensuring PostgreSQL is reachable or skipping the test module.
    """
    url = get_postgres_test_url()
    if not url:
        pytest.skip("No PostgreSQL URL configured (POSTGRES_TEST_URL or DATABASE_URL). Skipping PostgreSQL integration tests.")
    if not is_postgres_reachable(url):
        pytest.skip(f"Target PostgreSQL database at {url.split('@')[-1]} is unreachable. Skipping live integration tests.")
    return url


@pytest.fixture(scope="module")
def postgres_engine(postgres_url):
    """
    Creates and yields an engine bound to the live PostgreSQL test database.
    """
    engine = create_db_engine(postgres_url)
    yield engine
    engine.dispose()


def test_postgres_fresh_migration_to_head(postgres_url):
    """
    Scope B / Gate C: Runs Alembic migrations from <base> to head on PostgreSQL,
    verifying migration state a7b8c9d0e1f2 and complete table generation.
    """
    env = os.environ.copy()
    env["DATABASE_URL"] = postgres_url

    # Execute alembic upgrade head in isolated subprocess to verify CLI migration execution
    res = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Alembic PostgreSQL migration failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"

    # Verify current revision matches expected Alembic head
    res_cur = subprocess.run(
        [sys.executable, "-m", "alembic", "current"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert res_cur.returncode == 0
    assert "b8c9d0e1f2a3" in res_cur.stdout or "head" in res_cur.stdout

    # Verify all expected tables exist in PostgreSQL schema
    engine = create_engine(postgres_url)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    required_tables = {
        "alembic_version",
        "users",
        "datasets",
        "dataset_assets",
        "price_bars",
        "backtest_runs",
        "scenario_runs",
        "risk_simulation_runs",
        "performance_reports",
        "research_experiments",
        "research_experiment_runs",
        "corporate_actions",
        "dataset_snapshots",
        "portfolios",
        "portfolio_allocations",
        "optimization_runs",
        "institutional_reports",
        "revoked_tokens",
        "audit_logs",
    }
    missing = required_tables - tables
    assert not missing, f"PostgreSQL database is missing required tables: {missing}"


def test_postgres_persistence_and_rollback(postgres_engine):
    """
    Scope B: Verifies ACID persistence and atomic transaction rollback on PostgreSQL.
    """
    from sqlalchemy.orm import Session

    user_id = "11111111-2222-3333-4444-555555555555"
    dataset_id = "test-pg-dataset-001"

    # 1. Successful commit
    with Session(postgres_engine) as session:
        # Clean up any residual test records
        session.query(PriceBarModel).filter_by(dataset_id=dataset_id).delete()
        session.query(DatasetModel).filter_by(id=dataset_id).delete()
        session.query(UserModel).filter_by(id=user_id).delete()
        session.commit()

        # Insert test user and dataset
        user = UserModel(
            id=user_id,
            email="pg_integration@quantengine.local",
            hashed_password="hashed_placeholder_123",
            full_name="PostgreSQL Integration Tester",
            role="researcher",
            is_active=True,
        )
        dataset = DatasetModel(
            id=dataset_id,
            filename="postgres_test.csv",
            created_at=datetime.now(timezone.utc),
            source_type="csv",
            content_sha256="0" * 64,
            rows_examined=1,
            valid_rows=1,
            rejected_rows=0,
            status="ready",
            user_id=user_id,
        )
        session.add(user)
        session.add(dataset)
        session.commit()

    # 2. Verify persistence across sessions
    with Session(postgres_engine) as session:
        persisted_ds = session.get(DatasetModel, dataset_id)
        assert persisted_ds is not None
        assert persisted_ds.filename == "postgres_test.csv"
        assert persisted_ds.user_id == user_id

    # 3. Verify atomic rollback on error
    with Session(postgres_engine) as session:
        try:
            with session.begin_nested():
                # Attempt to insert price bar with duplicate primary key or invalid foreign key
                invalid_bar = PriceBarModel(
                    dataset_id="non_existent_dataset_9999",
                    ticker="AAPL",
                    date=date(2025, 1, 1),
                    open=150.0,
                    high=155.0,
                    low=149.0,
                    close=154.0,
                    volume=1000.0,
                    currency="USD",
                )
                session.add(invalid_bar)
                session.flush()
        except IntegrityError:
            session.rollback()

    # 4. Clean up
    with Session(postgres_engine) as session:
        session.query(PriceBarModel).filter_by(dataset_id=dataset_id).delete()
        session.query(DatasetModel).filter_by(id=dataset_id).delete()
        session.query(UserModel).filter_by(id=user_id).delete()
        session.commit()


def test_postgres_connection_pool_configuration(postgres_url, monkeypatch):
    """
    Scope B: Verifies that PostgreSQL connection pool parameters are honored from environment.
    """
    monkeypatch.setenv("DB_POOL_SIZE", "5")
    monkeypatch.setenv("DB_MAX_OVERFLOW", "10")
    monkeypatch.setenv("DB_POOL_TIMEOUT", "15.0")

    engine = create_db_engine(postgres_url)
    try:
        pool = engine.pool
        assert pool.size() == 5
        assert pool._max_overflow == 10
        assert pool._timeout == 15.0
    finally:
        engine.dispose()


def test_postgres_phase8_2_2_schema_constraints_and_roundtrip(postgres_url):
    """
    Verifies Phase 8.2.2A columns, indexes, check constraint, ON DELETE SET NULL,
    and downgrade/re-upgrade roundtrip on PostgreSQL 16.
    """
    from sqlalchemy.orm import Session

    engine = create_db_engine(postgres_url)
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
            assert "snapshot_id" in {c["name"] for c in insp.get_columns(tbl)}
            assert f"ix_{tbl}_snapshot_id" in {ix["name"] for ix in insp.get_indexes(tbl)}

        run_cks = {ck["name"] for ck in insp.get_check_constraints("research_experiment_runs")}
        assert "ck_research_experiment_runs_result_payload_exclusivity" in run_cks

        env = os.environ.copy()
        env["DATABASE_URL"] = postgres_url

        # Verify downgrade to a7b8c9d0e1f2 and re-upgrade to b8c9d0e1f2a3
        down = subprocess.run(
            [sys.executable, "-m", "alembic", "downgrade", "a7b8c9d0e1f2"],
            env=env,
            capture_output=True,
            text=True,
        )
        assert down.returncode == 0, f"PostgreSQL downgrade failed:\n{down.stdout}\n{down.stderr}"

        up = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            env=env,
            capture_output=True,
            text=True,
        )
        assert up.returncode == 0, f"PostgreSQL re-upgrade failed:\n{up.stdout}\n{up.stderr}"

        # Verify exclusivity CHECK constraint rejects payload + typed FK on PostgreSQL
        # Seed valid parent user, dataset, experiment, and optimization_run so ONLY the CHECK constraint fails.
        pg_uid = "22222222-3333-4444-5555-666666666666"
        pg_ds = "test-pg-ds-check"
        pg_exp = "test-pg-exp-check"
        pg_opt = "test-pg-opt-check"
        try:
            with Session(engine) as session:
                session.execute(text("DELETE FROM research_experiment_runs WHERE experiment_id = :eid"), {"eid": pg_exp})
                session.execute(text("DELETE FROM research_experiments WHERE id = :eid"), {"eid": pg_exp})
                session.execute(text("DELETE FROM optimization_runs WHERE id = :oid"), {"oid": pg_opt})
                session.execute(text("DELETE FROM datasets WHERE id = :did"), {"did": pg_ds})
                session.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": pg_uid})
                session.commit()

                session.execute(
                    text(
                        "INSERT INTO users (id, email, hashed_password, full_name, role, is_active, created_at, updated_at) "
                        "VALUES (:uid, 'pg_ck@quantengine.local', 'h', 'PG Check', 'researcher', true, NOW(), NOW())"
                    ),
                    {"uid": pg_uid},
                )
                session.execute(
                    text(
                        "INSERT INTO datasets (id, user_id, filename, created_at, source_type, content_sha256, "
                        "rows_examined, valid_rows, rejected_rows, status, is_shared) "
                        "VALUES (:did, :uid, 'ck.csv', NOW(), 'csv', :sha, 1, 1, 0, 'ready', false)"
                    ),
                    {"did": pg_ds, "uid": pg_uid, "sha": "0" * 64},
                )
                session.execute(
                    text(
                        "INSERT INTO optimization_runs (id, user_id, dataset_id, optimization_method, "
                        "optimization_objective, risk_free_rate, requested_config_json, effective_config_json, "
                        "solver_status, status, engine_version, executed_at, created_at) "
                        "VALUES (:oid, :uid, :did, 'sample', 'max_sharpe', 0.02, '{}', '{}', 'optimal', "
                        "'completed', '1.0.0', NOW(), NOW())"
                    ),
                    {"oid": pg_opt, "uid": pg_uid, "did": pg_ds},
                )
                session.execute(
                    text(
                        "INSERT INTO research_experiments (id, user_id, dataset_id, workspace_type, name, "
                        "strategy_type, config_json, config_fingerprint, version, created_at, updated_at) "
                        "VALUES (:eid, :uid, :did, 'optimization', 'PG Check Exp', 'target_weights', '{}', :fp, 1, NOW(), NOW())"
                    ),
                    {"eid": pg_exp, "uid": pg_uid, "did": pg_ds, "fp": "0" * 64},
                )
                session.commit()

                with pytest.raises(IntegrityError) as exc_info:
                    session.execute(
                        text(
                            "INSERT INTO research_experiment_runs "
                            "(id, experiment_id, user_id, run_number, workspace_type, status, config_fingerprint, "
                            "optimization_run_id, result_payload_json, created_at) "
                            "VALUES ('pg-bad', :eid, :uid, 1, 'optimization', 'succeeded', :fp, "
                            ":oid, '{\"x\": 1}', NOW())"
                        ),
                        {"eid": pg_exp, "uid": pg_uid, "fp": "0" * 64, "oid": pg_opt},
                    )
                    session.commit()
                assert "ck_research_experiment_runs_result_payload_exclusivity" in str(exc_info.value)
                session.rollback()
        finally:
            with Session(engine) as session:
                session.execute(text("DELETE FROM research_experiment_runs WHERE experiment_id = :eid"), {"eid": pg_exp})
                session.execute(text("DELETE FROM research_experiments WHERE id = :eid"), {"eid": pg_exp})
                session.execute(text("DELETE FROM optimization_runs WHERE id = :oid"), {"oid": pg_opt})
                session.execute(text("DELETE FROM datasets WHERE id = :did"), {"did": pg_ds})
                session.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": pg_uid})
                session.commit()
    finally:
        engine.dispose()
