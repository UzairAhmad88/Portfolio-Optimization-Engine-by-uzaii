"""
Persistent portfolio CRUD service with Decimal allocation validation,
transactional integrity, dataset verification, and strict user ownership enforcement.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.auth.dependencies import check_dataset_access
from app.db.models import AssetModel, PortfolioAllocationModel, PortfolioModel, UserModel
from app.portfolio.models import (
    InvestmentConstraintsModel,
    PortfolioAllocationInput,
    PortfolioAllocationResponse,
    PortfolioCreateRequest,
    PortfolioDefinition,
    PortfolioRecordResponse,
    PortfolioUpdateRequest,
)

WEIGHT_QUANT = Decimal("0.00000001")
TOTAL_WEIGHT_TOLERANCE = Decimal("0.0001")


def _validate_allocations_and_constraints(
    allocations: list[PortfolioAllocationInput],
    constraints: InvestmentConstraintsModel | None,
) -> list[tuple[str, Decimal]]:
    """
    Validates portfolio allocations using Decimal arithmetic.
    Rejects duplicates, out-of-bounds weights, and total weights outside tolerance.
    Never silently normalizes weights.
    """
    seen_symbols: set[str] = set()
    normalized: list[tuple[str, Decimal]] = []

    allow_short = constraints.allow_short if constraints else False
    min_w = Decimal(str(constraints.default_min_weight)) if constraints else Decimal("0.0")
    max_w = Decimal(str(constraints.default_max_weight)) if constraints else Decimal("1.0")
    target_total = Decimal(str(constraints.target_total_weight)) if constraints else Decimal("1.0")

    for item in allocations:
        sym = item.symbol.strip().upper()
        if sym in seen_symbols:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Duplicate asset symbol '{sym}' in portfolio allocations.",
            )
        seen_symbols.add(sym)

        q_weight = item.weight.quantize(WEIGHT_QUANT, rounding=ROUND_HALF_UP)

        if not allow_short and q_weight < Decimal("0"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Negative weight ({q_weight}) for '{sym}' is prohibited when allow_short is false.",
            )
        if q_weight < min_w - TOTAL_WEIGHT_TOLERANCE or q_weight > max_w + TOTAL_WEIGHT_TOLERANCE:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Weight ({q_weight}) for '{sym}' violates constraint bounds "
                    f"[{min_w}, {max_w}]."
                ),
            )
        normalized.append((sym, q_weight))

    if normalized:
        total_weight = sum((w for _, w in normalized), Decimal("0"))
        if abs(total_weight - target_total) > TOTAL_WEIGHT_TOLERANCE:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Total allocation weight ({total_weight:.6f}) must equal target total weight "
                    f"({target_total:.4f}) within {TOTAL_WEIGHT_TOLERANCE}."
                ),
            )

        if constraints and constraints.max_gross_exposure is not None:
            gross = sum((abs(w) for _, w in normalized), Decimal("0"))
            max_gross = Decimal(str(constraints.max_gross_exposure))
            if gross > max_gross + TOTAL_WEIGHT_TOLERANCE:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Gross exposure ({gross:.6f}) exceeds max_gross_exposure ({max_gross}).",
                )

    return normalized


def _validate_dataset_linkage(
    session: Session,
    current_user: UserModel,
    dataset_id: str | None,
    symbols: list[str],
) -> None:
    """Verifies dataset access and (when allocations are present) asset membership."""
    if not dataset_id:
        return
    check_dataset_access(session, dataset_id, current_user)
    if not symbols:
        return

    rows = session.scalars(
        select(AssetModel).where(AssetModel.dataset_id == dataset_id)
    ).all()
    available_tokens: set[str] = set()
    for row in rows:
        available_tokens.add(row.ticker.strip().upper())
        available_tokens.add(row.asset_id.strip().upper())

    missing = [s for s in symbols if s not in available_tokens]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Asset symbol(s) {missing} were not found in dataset '{dataset_id}'.",
        )


def _serialize_portfolio(record: PortfolioModel) -> PortfolioRecordResponse:
    constraints_dict = record.get_constraints()
    constraints_obj = (
        InvestmentConstraintsModel(**constraints_dict) if constraints_dict else None
    )
    alloc_responses: list[PortfolioAllocationResponse] = []
    total_dec = Decimal("0")

    for alloc in record.allocations:
        w_dec = Decimal(str(alloc.weight)).quantize(WEIGHT_QUANT)
        total_dec += w_dec
        alloc_responses.append(
            PortfolioAllocationResponse(
                id=alloc.id,
                symbol=alloc.symbol,
                weight=float(w_dec),
                weight_decimal=f"{w_dec:.8f}",
                created_at=alloc.created_at.isoformat(),
                updated_at=alloc.updated_at.isoformat(),
            )
        )

    return PortfolioRecordResponse(
        id=record.id,
        user_id=record.user_id,
        dataset_id=record.dataset_id,
        name=record.name,
        description=record.description,
        constraints=constraints_obj,
        allocations=alloc_responses,
        asset_count=len(alloc_responses),
        total_weight=float(total_dec),
        created_at=record.created_at.isoformat(),
        updated_at=record.updated_at.isoformat(),
    )


def _get_owned_portfolio_or_404(
    session: Session,
    current_user: UserModel,
    portfolio_id: str,
) -> PortfolioModel:
    """
    Retrieves portfolio by ID enforcing strict ownership.
    Returns HTTP 404 for both missing and unauthorized records to avoid existence leakage.
    """
    stmt = (
        select(PortfolioModel)
        .options(selectinload(PortfolioModel.allocations))
        .where(PortfolioModel.id == portfolio_id)
    )
    record = session.scalar(stmt)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Portfolio '{portfolio_id}' not found.",
        )
    if record.user_id != current_user.id and current_user.role != "admin":
        try:
            from app.security.audit import record_audit_event
            record_audit_event(
                session,
                event_type="portfolio.ownership_violation",
                action="access",
                outcome="denied",
                user_id=current_user.id,
                resource_type="portfolio",
                resource_id=portfolio_id,
            )
        except Exception:
            pass
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Portfolio '{portfolio_id}' not found.",
        )
    return record


def list_user_portfolios(
    session: Session,
    current_user: UserModel,
    limit: int = 50,
    offset: int = 0,
) -> list[PortfolioRecordResponse]:
    stmt = (
        select(PortfolioModel)
        .options(selectinload(PortfolioModel.allocations))
    )
    if current_user.role != "admin":
        stmt = stmt.where(PortfolioModel.user_id == current_user.id)
    stmt = stmt.order_by(PortfolioModel.updated_at.desc()).limit(limit).offset(offset)
    records = session.scalars(stmt).all()
    return [_serialize_portfolio(r) for r in records]


def create_user_portfolio(
    session: Session,
    current_user: UserModel,
    payload: PortfolioCreateRequest,
) -> PortfolioRecordResponse:
    normalized = _validate_allocations_and_constraints(
        payload.allocations, payload.constraints
    )
    _validate_dataset_linkage(
        session, current_user, payload.dataset_id, [sym for sym, _ in normalized]
    )

    now_utc = datetime.now(timezone.utc)
    portfolio = PortfolioModel(
        id=str(uuid4()),
        user_id=current_user.id,
        dataset_id=payload.dataset_id,
        name=payload.name,
        description=payload.description,
        constraints_json=json.dumps(payload.constraints.model_dump())
        if payload.constraints
        else None,
        created_at=now_utc,
        updated_at=now_utc,
    )
    for sym, weight_dec in normalized:
        portfolio.allocations.append(
            PortfolioAllocationModel(
                id=str(uuid4()),
                symbol=sym,
                weight=weight_dec,
                created_at=now_utc,
                updated_at=now_utc,
            )
        )

    session.add(portfolio)
    session.commit()
    session.refresh(portfolio)
    return _serialize_portfolio(portfolio)


def get_user_portfolio(
    session: Session,
    current_user: UserModel,
    portfolio_id: str,
) -> PortfolioRecordResponse:
    record = _get_owned_portfolio_or_404(session, current_user, portfolio_id)
    return _serialize_portfolio(record)


def update_user_portfolio(
    session: Session,
    current_user: UserModel,
    portfolio_id: str,
    payload: PortfolioUpdateRequest,
) -> PortfolioRecordResponse:
    record = _get_owned_portfolio_or_404(session, current_user, portfolio_id)

    normalized = _validate_allocations_and_constraints(
        payload.allocations, payload.constraints
    )
    _validate_dataset_linkage(
        session, current_user, payload.dataset_id, [sym for sym, _ in normalized]
    )

    now_utc = datetime.now(timezone.utc)
    record.name = payload.name
    record.description = payload.description
    record.dataset_id = payload.dataset_id
    record.constraints_json = (
        json.dumps(payload.constraints.model_dump()) if payload.constraints else None
    )
    record.updated_at = now_utc

    # Atomically replace allocations inside the same transaction
    record.allocations.clear()
    session.flush()

    for sym, weight_dec in normalized:
        record.allocations.append(
            PortfolioAllocationModel(
                id=str(uuid4()),
                portfolio_id=record.id,
                symbol=sym,
                weight=weight_dec,
                created_at=now_utc,
                updated_at=now_utc,
            )
        )

    session.commit()
    session.refresh(record)
    return _serialize_portfolio(record)


def delete_user_portfolio(
    session: Session,
    current_user: UserModel,
    portfolio_id: str,
) -> dict[str, str]:
    record = _get_owned_portfolio_or_404(session, current_user, portfolio_id)
    session.delete(record)
    session.commit()
    return {"status": "deleted", "id": portfolio_id}


def to_portfolio_definition(record: PortfolioRecordResponse) -> PortfolioDefinition:
    """
    Converts a persisted PortfolioRecordResponse into a PortfolioDefinition
    compatible with Optimization, Efficient Frontier, and Backtesting endpoints
    without mutating the stored portfolio.
    """
    if not record.dataset_id:
        raise ValueError("Portfolio must be linked to a dataset_id for quantitative execution.")
    return PortfolioDefinition(
        portfolio_id=record.id,
        name=record.name,
        dataset_id=record.dataset_id,
        assets=[a.symbol for a in record.allocations],
        constraints=record.constraints or InvestmentConstraintsModel(),
    )
