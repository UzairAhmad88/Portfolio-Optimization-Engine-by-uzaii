"""Create optimization_runs, institutional_reports, revoked_tokens, and audit_logs tables.

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-12-06 22:20:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "a7b8c9d0e1f2"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "optimization_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("portfolio_id", sa.String(length=36), nullable=True),
        sa.Column("dataset_id", sa.String(length=36), nullable=True),
        sa.Column("dataset_hash", sa.String(length=64), nullable=True),
        sa.Column("optimization_method", sa.String(length=64), nullable=False),
        sa.Column("optimization_objective", sa.String(length=64), nullable=False),
        sa.Column("risk_free_rate", sa.Numeric(precision=10, scale=6), nullable=False),
        sa.Column("constraints_json", sa.Text(), nullable=True),
        sa.Column("requested_config_json", sa.Text(), nullable=False),
        sa.Column("effective_config_json", sa.Text(), nullable=False),
        sa.Column("weights_json", sa.Text(), nullable=True),
        sa.Column("expected_return", sa.Numeric(precision=14, scale=8), nullable=True),
        sa.Column("expected_volatility", sa.Numeric(precision=14, scale=8), nullable=True),
        sa.Column("sharpe_ratio", sa.Numeric(precision=14, scale=8), nullable=True),
        sa.Column("solver_status", sa.String(length=50), nullable=False),
        sa.Column("solver_warnings_json", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("engine_version", sa.String(length=20), nullable=False),
        sa.Column("reproducibility_json", sa.Text(), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["dataset_id"], ["datasets.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["portfolio_id"], ["portfolios.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_optimization_runs_id", "optimization_runs", ["id"])
    op.create_index("ix_optimization_runs_user_id", "optimization_runs", ["user_id"])
    op.create_index("ix_optimization_runs_portfolio_id", "optimization_runs", ["portfolio_id"])
    op.create_index("ix_optimization_runs_dataset_id", "optimization_runs", ["dataset_id"])
    op.create_index("ix_optimization_runs_user_created", "optimization_runs", ["user_id", "created_at"])

    op.create_table(
        "institutional_reports",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("backtest_id", sa.String(length=36), nullable=True),
        sa.Column("optimization_run_id", sa.String(length=36), nullable=True),
        sa.Column("experiment_id", sa.String(length=36), nullable=True),
        sa.Column("report_type", sa.String(length=50), nullable=False),
        sa.Column("report_title", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("report_version", sa.String(length=20), nullable=False),
        sa.Column("dataset_hash", sa.String(length=64), nullable=True),
        sa.Column("metadata_json", sa.Text(), nullable=True),
        sa.Column("artifact_key", sa.String(length=255), nullable=True),
        sa.Column("artifact_sha256", sa.String(length=64), nullable=True),
        sa.Column("artifact_size_bytes", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["backtest_id"], ["backtest_runs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["experiment_id"], ["research_experiments.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["optimization_run_id"], ["optimization_runs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_institutional_reports_id", "institutional_reports", ["id"])
    op.create_index("ix_institutional_reports_user_id", "institutional_reports", ["user_id"])
    op.create_index("ix_institutional_reports_backtest_id", "institutional_reports", ["backtest_id"])
    op.create_index("ix_institutional_reports_optimization_run_id", "institutional_reports", ["optimization_run_id"])
    op.create_index("ix_institutional_reports_experiment_id", "institutional_reports", ["experiment_id"])
    op.create_index("ix_institutional_reports_user_created", "institutional_reports", ["user_id", "created_at"])

    op.create_table(
        "revoked_tokens",
        sa.Column("jti", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("token_type", sa.String(length=30), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.String(length=100), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("jti"),
    )
    op.create_index("ix_revoked_tokens_user_id", "revoked_tokens", ["user_id"])
    op.create_index("ix_revoked_tokens_expires_at", "revoked_tokens", ["expires_at"])

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("resource_type", sa.String(length=64), nullable=True),
        sa.Column("resource_id", sa.String(length=64), nullable=True),
        sa.Column("outcome", sa.String(length=30), nullable=False),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("source_ip", sa.String(length=64), nullable=True),
        sa.Column("metadata_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_logs_id", "audit_logs", ["id"])
    op.create_index("ix_audit_logs_user_id", "audit_logs", ["user_id"])
    op.create_index("ix_audit_logs_event_type", "audit_logs", ["event_type"])
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])
    op.create_index("ix_audit_logs_user_created", "audit_logs", ["user_id", "created_at"])
    op.create_index("ix_audit_logs_event_created", "audit_logs", ["event_type", "created_at"])


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("revoked_tokens")
    op.drop_table("institutional_reports")
    op.drop_table("optimization_runs")
