"""Add Phase 8.2.2 research persistence, snapshot linkages, and reproducibility columns.

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-12-08 00:22:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b8c9d0e1f2a3"
down_revision: Union[str, Sequence[str], None] = "a7b8c9d0e1f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_RUN_SNAPSHOT_TABLES: tuple[str, ...] = (
    "optimization_runs",
    "risk_simulation_runs",
    "scenario_runs",
    "performance_reports",
)

_EXCLUSIVITY_CHECK_NAME = "ck_research_experiment_runs_result_payload_exclusivity"
_EXCLUSIVITY_CHECK_SQL = (
    "result_payload_json IS NULL OR ("
    "backtest_id IS NULL AND "
    "performance_report_id IS NULL AND "
    "risk_simulation_id IS NULL AND "
    "optimization_run_id IS NULL AND "
    "scenario_run_id IS NULL"
    ")"
)


def _add_snapshot_id_column(inspector: sa.Inspector, table_name: str) -> None:
    existing_cols = {col["name"] for col in inspector.get_columns(table_name)}
    if "snapshot_id" in existing_cols:
        return
    with op.batch_alter_table(table_name) as batch_op:
        batch_op.add_column(sa.Column("snapshot_id", sa.String(length=36), nullable=True))
        batch_op.create_foreign_key(
            f"fk_{table_name}_snapshot_id",
            "dataset_snapshots",
            ["snapshot_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index(f"ix_{table_name}_snapshot_id", ["snapshot_id"])


def _drop_snapshot_id_column(inspector: sa.Inspector, table_name: str) -> None:
    existing_cols = {col["name"] for col in inspector.get_columns(table_name)}
    if "snapshot_id" not in existing_cols:
        return
    fk_name = f"fk_{table_name}_snapshot_id"
    ix_name = f"ix_{table_name}_snapshot_id"
    existing_fks = {fk["name"] for fk in inspector.get_foreign_keys(table_name) if fk.get("name")}
    existing_ixs = {ix["name"] for ix in inspector.get_indexes(table_name) if ix.get("name")}
    with op.batch_alter_table(table_name) as batch_op:
        if fk_name in existing_fks:
            batch_op.drop_constraint(fk_name, type_="foreignkey")
        if ix_name in existing_ixs:
            batch_op.drop_index(ix_name)
        batch_op.drop_column("snapshot_id")


def upgrade() -> None:
    """Apply additive Phase 8.2.2 schema updates across research and run tables."""
    conn = op.get_bind()
    is_sqlite = conn.dialect.name == "sqlite"
    if is_sqlite:
        # SQLite batch table rebuilds drop/rename parent tables; disable FK cascades
        # outside a transaction per SQLite's ALTER TABLE procedure, then re-enable.
        with op.get_context().autocommit_block():
            op.execute(sa.text("PRAGMA foreign_keys=OFF"))

    try:
        inspector = sa.inspect(conn)
        existing_tables = set(inspector.get_table_names())

        # 1. Add nullable snapshot_id to domain run tables lacking it
        for table_name in _RUN_SNAPSHOT_TABLES:
            if table_name in existing_tables:
                _add_snapshot_id_column(inspector, table_name)

        # 2. Extend research_experiments with workspace_type and snapshot_id
        if "research_experiments" in existing_tables:
            exp_cols = {col["name"] for col in inspector.get_columns("research_experiments")}
            with op.batch_alter_table("research_experiments") as batch_op:
                if "workspace_type" not in exp_cols:
                    batch_op.add_column(
                        sa.Column(
                            "workspace_type",
                            sa.String(length=50),
                            nullable=False,
                            server_default="backtesting",
                        )
                    )
                    batch_op.create_index("ix_research_experiments_workspace_type", ["workspace_type"])
                if "snapshot_id" not in exp_cols:
                    batch_op.add_column(sa.Column("snapshot_id", sa.String(length=36), nullable=True))
                    batch_op.create_foreign_key(
                        "fk_research_experiments_snapshot_id",
                        "dataset_snapshots",
                        ["snapshot_id"],
                        ["id"],
                        ondelete="SET NULL",
                    )
                    batch_op.create_index("ix_research_experiments_snapshot_id", ["snapshot_id"])

        # 3. Extend research_experiment_runs with workspace metadata, typed run FKs, payload, and exclusivity check
        if "research_experiment_runs" in existing_tables:
            run_cols = {col["name"] for col in inspector.get_columns("research_experiment_runs")}
            with op.batch_alter_table("research_experiment_runs") as batch_op:
                if "workspace_type" not in run_cols:
                    batch_op.add_column(
                        sa.Column(
                            "workspace_type",
                            sa.String(length=50),
                            nullable=False,
                            server_default="backtesting",
                        )
                    )
                    batch_op.create_index("ix_research_experiment_runs_workspace_type", ["workspace_type"])
                if "model_name" not in run_cols:
                    batch_op.add_column(sa.Column("model_name", sa.String(length=80), nullable=True))
                if "model_version" not in run_cols:
                    batch_op.add_column(sa.Column("model_version", sa.String(length=32), nullable=True))
                if "random_seed" not in run_cols:
                    batch_op.add_column(sa.Column("random_seed", sa.Integer(), nullable=True))
                if "optimization_run_id" not in run_cols:
                    batch_op.add_column(sa.Column("optimization_run_id", sa.String(length=36), nullable=True))
                    batch_op.create_foreign_key(
                        "fk_research_experiment_runs_optimization_run_id",
                        "optimization_runs",
                        ["optimization_run_id"],
                        ["id"],
                        ondelete="SET NULL",
                    )
                    batch_op.create_index("ix_research_experiment_runs_optimization_run_id", ["optimization_run_id"])
                if "scenario_run_id" not in run_cols:
                    batch_op.add_column(sa.Column("scenario_run_id", sa.String(length=36), nullable=True))
                    batch_op.create_foreign_key(
                        "fk_research_experiment_runs_scenario_run_id",
                        "scenario_runs",
                        ["scenario_run_id"],
                        ["id"],
                        ondelete="SET NULL",
                    )
                    batch_op.create_index("ix_research_experiment_runs_scenario_run_id", ["scenario_run_id"])
                if "result_payload_json" not in run_cols:
                    batch_op.add_column(sa.Column("result_payload_json", sa.Text(), nullable=True))
                if "reproducibility_json" not in run_cols:
                    batch_op.add_column(sa.Column("reproducibility_json", sa.Text(), nullable=True))
                batch_op.create_check_constraint(_EXCLUSIVITY_CHECK_NAME, _EXCLUSIVITY_CHECK_SQL)
    finally:
        if is_sqlite:
            with op.get_context().autocommit_block():
                op.execute(sa.text("PRAGMA foreign_keys=ON"))

    if is_sqlite:
        violations = conn.execute(sa.text("PRAGMA foreign_key_check")).fetchall()
        if violations:
            raise RuntimeError(
                f"SQLite foreign_key_check failed after upgrade to b8c9d0e1f2a3: {violations}"
            )


def downgrade() -> None:
    """Revert Phase 8.2.2 additive schema changes in reverse dependency order."""
    conn = op.get_bind()
    is_sqlite = conn.dialect.name == "sqlite"
    if is_sqlite:
        with op.get_context().autocommit_block():
            op.execute(sa.text("PRAGMA foreign_keys=OFF"))

    try:
        inspector = sa.inspect(conn)
        existing_tables = set(inspector.get_table_names())

        # 1. Revert research_experiment_runs
        if "research_experiment_runs" in existing_tables:
            run_cols = {col["name"] for col in inspector.get_columns("research_experiment_runs")}
            run_fks = {fk["name"] for fk in inspector.get_foreign_keys("research_experiment_runs") if fk.get("name")}
            run_ixs = {ix["name"] for ix in inspector.get_indexes("research_experiment_runs") if ix.get("name")}
            run_cks = {ck["name"] for ck in inspector.get_check_constraints("research_experiment_runs") if ck.get("name")}
            with op.batch_alter_table("research_experiment_runs") as batch_op:
                if _EXCLUSIVITY_CHECK_NAME in run_cks:
                    batch_op.drop_constraint(_EXCLUSIVITY_CHECK_NAME, type_="check")
                if "reproducibility_json" in run_cols:
                    batch_op.drop_column("reproducibility_json")
                if "result_payload_json" in run_cols:
                    batch_op.drop_column("result_payload_json")
                if "scenario_run_id" in run_cols:
                    if "fk_research_experiment_runs_scenario_run_id" in run_fks:
                        batch_op.drop_constraint("fk_research_experiment_runs_scenario_run_id", type_="foreignkey")
                    if "ix_research_experiment_runs_scenario_run_id" in run_ixs:
                        batch_op.drop_index("ix_research_experiment_runs_scenario_run_id")
                    batch_op.drop_column("scenario_run_id")
                if "optimization_run_id" in run_cols:
                    if "fk_research_experiment_runs_optimization_run_id" in run_fks:
                        batch_op.drop_constraint("fk_research_experiment_runs_optimization_run_id", type_="foreignkey")
                    if "ix_research_experiment_runs_optimization_run_id" in run_ixs:
                        batch_op.drop_index("ix_research_experiment_runs_optimization_run_id")
                    batch_op.drop_column("optimization_run_id")
                if "random_seed" in run_cols:
                    batch_op.drop_column("random_seed")
                if "model_version" in run_cols:
                    batch_op.drop_column("model_version")
                if "model_name" in run_cols:
                    batch_op.drop_column("model_name")
                if "workspace_type" in run_cols:
                    if "ix_research_experiment_runs_workspace_type" in run_ixs:
                        batch_op.drop_index("ix_research_experiment_runs_workspace_type")
                    batch_op.drop_column("workspace_type")

        # 2. Revert research_experiments
        if "research_experiments" in existing_tables:
            exp_cols = {col["name"] for col in inspector.get_columns("research_experiments")}
            exp_fks = {fk["name"] for fk in inspector.get_foreign_keys("research_experiments") if fk.get("name")}
            exp_ixs = {ix["name"] for ix in inspector.get_indexes("research_experiments") if ix.get("name")}
            with op.batch_alter_table("research_experiments") as batch_op:
                if "snapshot_id" in exp_cols:
                    if "fk_research_experiments_snapshot_id" in exp_fks:
                        batch_op.drop_constraint("fk_research_experiments_snapshot_id", type_="foreignkey")
                    if "ix_research_experiments_snapshot_id" in exp_ixs:
                        batch_op.drop_index("ix_research_experiments_snapshot_id")
                    batch_op.drop_column("snapshot_id")
                if "workspace_type" in exp_cols:
                    if "ix_research_experiments_workspace_type" in exp_ixs:
                        batch_op.drop_index("ix_research_experiments_workspace_type")
                    batch_op.drop_column("workspace_type")

        # 3. Revert domain run snapshot_id columns
        for table_name in reversed(_RUN_SNAPSHOT_TABLES):
            if table_name in existing_tables:
                _drop_snapshot_id_column(inspector, table_name)
    finally:
        if is_sqlite:
            with op.get_context().autocommit_block():
                op.execute(sa.text("PRAGMA foreign_keys=ON"))

    if is_sqlite:
        violations = conn.execute(sa.text("PRAGMA foreign_key_check")).fetchall()
        if violations:
            raise RuntimeError(
                f"SQLite foreign_key_check failed after downgrade from b8c9d0e1f2a3: {violations}"
            )
