"""
Persistent optimization-run service: executes portfolio optimization,
stores durable records in `optimization_runs`, enforces ownership isolation,
and logs audit events.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import json
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import check_dataset_access
from app.db.models import OptimizationRunModel, PortfolioModel, UserModel
from app.market_data.repository import get_dataset_by_id
from app.market_data.snapshot_service import resolve_snapshot_price_panel
from app.portfolio.models import OptimizationRequest, OptimizationResponse
from app.portfolio.optimization_service import execute_portfolio_optimization
from app.security.audit import record_audit_event


class OptimizationRunCreateRequest(BaseModel):
    optimization_request: OptimizationRequest
    portfolio_id: str | None = Field(default=None, description="Optional persistent portfolio ID.")
    snapshot_id: str | None = Field(default=None, description="Optional immutable dataset snapshot ID.")


class OptimizationRunResponse(BaseModel):
    id: str
    user_id: str
    portfolio_id: str | None = None
    dataset_id: str | None = None
    snapshot_id: str | None = None
    dataset_hash: str | None = None
    optimization_method: str
    optimization_objective: str
    risk_free_rate: float
    weights: dict[str, float] | None = None
    expected_return: float | None = None
    expected_volatility: float | None = None
    sharpe_ratio: float | None = None
    solver_status: str
    solver_warnings: list[str] = Field(default_factory=list)
    status: str
    error_message: str | None = None
    engine_version: str
    reproducibility: dict[str, Any] = Field(default_factory=dict)
    optimization_result: OptimizationResponse | None = Field(
        default=None,
        description="Full OptimizationResponse returned on creation to avoid duplicate execution.",
    )
    executed_at: str
    created_at: str


def _model_to_response(m: OptimizationRunModel) -> OptimizationRunResponse:
    weights = json.loads(m.weights_json) if m.weights_json else None
    warnings = json.loads(m.solver_warnings_json) if m.solver_warnings_json else []
    repro = json.loads(m.reproducibility_json) if m.reproducibility_json else {}
    return OptimizationRunResponse(
        id=m.id,
        user_id=m.user_id,
        portfolio_id=m.portfolio_id,
        dataset_id=m.dataset_id,
        snapshot_id=m.snapshot_id,
        dataset_hash=m.dataset_hash,
        optimization_method=m.optimization_method,
        optimization_objective=m.optimization_objective,
        risk_free_rate=float(m.risk_free_rate),
        weights=weights,
        expected_return=float(m.expected_return) if m.expected_return is not None else None,
        expected_volatility=float(m.expected_volatility) if m.expected_volatility is not None else None,
        sharpe_ratio=float(m.sharpe_ratio) if m.sharpe_ratio is not None else None,
        solver_status=m.solver_status,
        solver_warnings=warnings,
        status=m.status,
        error_message=m.error_message,
        engine_version=m.engine_version,
        reproducibility=repro,
        executed_at=m.executed_at.isoformat(),
        created_at=m.created_at.isoformat(),
    )


def create_persisted_optimization_run(
    session: Session,
    current_user: UserModel,
    req: OptimizationRunCreateRequest,
) -> OptimizationRunResponse:
    opt_req = req.optimization_request
    dataset_id = opt_req.portfolio.dataset_id
    check_dataset_access(session, dataset_id, current_user)

    portfolio_id = req.portfolio_id
    if portfolio_id is not None:
        port = session.get(PortfolioModel, portfolio_id)
        if port is None or (port.user_id != current_user.id and current_user.role != "admin"):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Portfolio '{portfolio_id}' was not found.",
            )

    ds_model = get_dataset_by_id(session, dataset_id)
    dataset_hash = ds_model.content_sha256 if ds_model is not None else None

    snapshot_used_id: str | None = None
    snapshot_provenance: dict[str, Any] | None = None
    if req.snapshot_id is not None:
        clean_prices, resolved_assets, snap_currency, _periods, snapshot_provenance = (
            resolve_snapshot_price_panel(
                snapshot_id=req.snapshot_id,
                user=current_user,
                session=session,
                requested_assets=opt_req.portfolio.assets,
                start_date=opt_req.portfolio.start_date,
                end_date=opt_req.portfolio.end_date,
                expected_dataset_id=dataset_id,
            )
        )
        snapshot_used_id = req.snapshot_id
        result = execute_portfolio_optimization(
            opt_req,
            snapshot_price_df=clean_prices,
            snapshot_assets=resolved_assets,
            snapshot_currency=snap_currency,
        )
    else:
        result = execute_portfolio_optimization(opt_req)

    now_utc = datetime.now(timezone.utc)
    run_id = str(uuid4())

    requested_cfg = opt_req.model_dump(mode="json")
    cov_method = "sample"
    effective_cfg = {
        "dataset_id": dataset_id,
        "snapshot_id": snapshot_used_id,
        "objective": str(opt_req.objective),
        "covariance_method": cov_method,
        "risk_free_rate": float(opt_req.risk_free_rate),
        "assets": list(opt_req.portfolio.assets),
    }
    constraints_json = json.dumps(opt_req.portfolio.constraints.model_dump(mode="json")) if opt_req.portfolio.constraints else None
    solver_status_val = str(result.solver_diagnostics.status) if result.solver_diagnostics else ("optimal" if result.is_success else "failed")

    repro_payload: dict[str, Any] = {
        "dataset_id": dataset_id,
        "dataset_hash": dataset_hash,
        "engine_version": "1.0.0",
        "objective": str(opt_req.objective),
        "covariance_method": cov_method,
    }
    if snapshot_used_id and snapshot_provenance is not None:
        repro_payload.update(
            {
                "snapshot_id": snapshot_used_id,
                "manifest_sha256": snapshot_provenance.get("manifest_sha256"),
                "as_of_date": snapshot_provenance.get("as_of_date"),
                "point_in_time_status": snapshot_provenance.get("point_in_time_status"),
                "verified_replay": True,
            }
        )

    if result.is_success and result.metrics is not None:
        exp_ret = Decimal(str(round(float(result.metrics.expected_return), 8)))
        exp_vol = Decimal(str(round(float(result.metrics.volatility), 8)))
        sharpe = Decimal(str(round(float(result.metrics.sharpe_ratio), 8))) if result.metrics.sharpe_ratio is not None else None
        model = OptimizationRunModel(
            id=run_id,
            user_id=current_user.id,
            portfolio_id=portfolio_id,
            dataset_id=dataset_id,
            snapshot_id=snapshot_used_id,
            dataset_hash=dataset_hash,
            optimization_method=cov_method,
            optimization_objective=str(opt_req.objective),
            risk_free_rate=Decimal(str(round(float(opt_req.risk_free_rate), 6))),
            constraints_json=constraints_json,
            requested_config_json=json.dumps(requested_cfg),
            effective_config_json=json.dumps(effective_cfg),
            weights_json=json.dumps(result.weights),
            expected_return=exp_ret,
            expected_volatility=exp_vol,
            sharpe_ratio=sharpe,
            solver_status=solver_status_val,
            solver_warnings_json=json.dumps(result.warnings or []),
            status="completed",
            error_message=None,
            engine_version="1.0.0",
            reproducibility_json=json.dumps(repro_payload),
            executed_at=now_utc,
            created_at=now_utc,
        )
        session.add(model)
        record_audit_event(
            session,
            event_type="optimization_run.created",
            action="create",
            outcome="success",
            user_id=current_user.id,
            resource_type="optimization_run",
            resource_id=run_id,
            metadata={"dataset_id": dataset_id, "snapshot_id": snapshot_used_id, "objective": str(opt_req.objective)},
            commit=False,
        )
        session.commit()
        session.refresh(model)
        resp = _model_to_response(model)
        resp.optimization_result = result
        return resp

    # Failed optimization: never store as completed
    err_msg = "; ".join(result.errors) if result.errors else "Optimization solver failed."
    model = OptimizationRunModel(
        id=run_id,
        user_id=current_user.id,
        portfolio_id=portfolio_id,
        dataset_id=dataset_id,
        snapshot_id=snapshot_used_id,
        dataset_hash=dataset_hash,
        optimization_method=cov_method,
        optimization_objective=str(opt_req.objective),
        risk_free_rate=Decimal(str(round(float(opt_req.risk_free_rate), 6))),
        constraints_json=constraints_json,
        requested_config_json=json.dumps(requested_cfg),
        effective_config_json=json.dumps(effective_cfg),
        weights_json=None,
        expected_return=None,
        expected_volatility=None,
        sharpe_ratio=None,
        solver_status=solver_status_val,
        solver_warnings_json=json.dumps(result.warnings or []),
        status="failed",
        error_message=err_msg,
        engine_version="1.0.0",
        reproducibility_json=json.dumps(repro_payload),
        executed_at=now_utc,
        created_at=now_utc,
    )
    session.add(model)
    record_audit_event(
        session,
        event_type="optimization_run.failed",
        action="create",
        outcome="failure",
        user_id=current_user.id,
        resource_type="optimization_run",
        resource_id=run_id,
        metadata={"dataset_id": dataset_id, "error": err_msg},
        commit=False,
    )
    session.commit()
    session.refresh(model)
    resp = _model_to_response(model)
    resp.optimization_result = result
    return resp


def list_persisted_optimization_runs(
    session: Session,
    current_user: UserModel,
    *,
    limit: int = 50,
    offset: int = 0,
    dataset_id: str | None = None,
    portfolio_id: str | None = None,
) -> list[OptimizationRunResponse]:
    stmt = select(OptimizationRunModel)
    if current_user.role != "admin":
        stmt = stmt.where(OptimizationRunModel.user_id == current_user.id)
    if dataset_id:
        stmt = stmt.where(OptimizationRunModel.dataset_id == dataset_id)
    if portfolio_id:
        stmt = stmt.where(OptimizationRunModel.portfolio_id == portfolio_id)
    stmt = stmt.order_by(OptimizationRunModel.created_at.desc()).limit(limit).offset(offset)
    rows = list(session.scalars(stmt).all())
    return [_model_to_response(r) for r in rows]


def get_persisted_optimization_run(
    session: Session,
    current_user: UserModel,
    run_id: str,
) -> OptimizationRunResponse:
    m = session.get(OptimizationRunModel, run_id)
    if m is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Optimization run '{run_id}' was not found.",
        )
    if m.user_id != current_user.id and current_user.role != "admin":
        record_audit_event(
            session,
            event_type="auth.access_denied",
            action="read",
            outcome="denied",
            user_id=current_user.id,
            resource_type="optimization_run",
            resource_id=run_id,
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Optimization run '{run_id}' was not found.",
        )
    return _model_to_response(m)


def delete_persisted_optimization_run(
    session: Session,
    current_user: UserModel,
    run_id: str,
) -> dict[str, str]:
    m = session.get(OptimizationRunModel, run_id)
    if m is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Optimization run '{run_id}' was not found.",
        )
    if m.user_id != current_user.id and current_user.role != "admin":
        record_audit_event(
            session,
            event_type="auth.access_denied",
            action="delete",
            outcome="denied",
            user_id=current_user.id,
            resource_type="optimization_run",
            resource_id=run_id,
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Optimization run '{run_id}' was not found.",
        )
    session.delete(m)
    record_audit_event(
        session,
        event_type="optimization_run.deleted",
        action="delete",
        outcome="success",
        user_id=current_user.id,
        resource_type="optimization_run",
        resource_id=run_id,
        commit=False,
    )
    session.commit()
    return {"status": "deleted", "id": run_id}
