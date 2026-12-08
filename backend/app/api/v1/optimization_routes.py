"""
API routes for durable optimization-run history and security audit logs.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.v1.snapshot_errors import snapshot_error_to_http_exception
from app.auth.dependencies import get_current_active_user
from app.db.models import UserModel
from app.db.session import get_db
from app.market_data.snapshot_service import SnapshotError
from app.portfolio.optimization_run_service import (
    OptimizationRunCreateRequest,
    OptimizationRunResponse,
    create_persisted_optimization_run,
    delete_persisted_optimization_run,
    get_persisted_optimization_run,
    list_persisted_optimization_runs,
)
from app.security.audit import AuditLogResponse, list_audit_logs

router = APIRouter(tags=["Research History & Security Audit"])


@router.post(
    "/optimization-runs",
    response_model=OptimizationRunResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Execute and Persist Optimization Run",
)
def create_optimization_run_route(
    request: OptimizationRunCreateRequest,
    current_user: Annotated[UserModel, Depends(get_current_active_user)],
    session: Annotated[Session, Depends(get_db)],
) -> OptimizationRunResponse:
    try:
        return create_persisted_optimization_run(session, current_user, request)
    except SnapshotError as exc:
        raise snapshot_error_to_http_exception(exc) from exc


@router.get(
    "/optimization-runs",
    response_model=list[OptimizationRunResponse],
    summary="List Persisted Optimization Runs",
)
def list_optimization_runs_route(
    current_user: Annotated[UserModel, Depends(get_current_active_user)],
    session: Annotated[Session, Depends(get_db)],
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    dataset_id: str | None = None,
    portfolio_id: str | None = None,
) -> list[OptimizationRunResponse]:
    return list_persisted_optimization_runs(
        session,
        current_user,
        limit=limit,
        offset=offset,
        dataset_id=dataset_id,
        portfolio_id=portfolio_id,
    )


@router.get(
    "/optimization-runs/{run_id}",
    response_model=OptimizationRunResponse,
    summary="Get Persisted Optimization Run",
)
def get_optimization_run_route(
    run_id: str,
    current_user: Annotated[UserModel, Depends(get_current_active_user)],
    session: Annotated[Session, Depends(get_db)],
) -> OptimizationRunResponse:
    return get_persisted_optimization_run(session, current_user, run_id)


@router.delete(
    "/optimization-runs/{run_id}",
    summary="Delete Persisted Optimization Run",
)
def delete_optimization_run_route(
    run_id: str,
    current_user: Annotated[UserModel, Depends(get_current_active_user)],
    session: Annotated[Session, Depends(get_db)],
) -> dict[str, str]:
    return delete_persisted_optimization_run(session, current_user, run_id)


@router.get(
    "/audit-logs",
    response_model=list[AuditLogResponse],
    summary="List Security Audit Logs",
    description="Returns append-only security audit events for the authenticated user (or all users for admin).",
)
def list_audit_logs_route(
    current_user: Annotated[UserModel, Depends(get_current_active_user)],
    session: Annotated[Session, Depends(get_db)],
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    return list_audit_logs(
        session,
        user_id=current_user.id,
        is_admin=(current_user.role == "admin"),
        limit=limit,
        offset=offset,
    )
