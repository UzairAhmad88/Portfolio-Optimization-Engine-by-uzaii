"""
FastAPI route definitions for persistent user-owned portfolios and allocations.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_active_user
from app.db.models import UserModel
from app.db.session import get_db
from app.portfolio.crud_service import (
    create_user_portfolio,
    delete_user_portfolio,
    get_user_portfolio,
    list_user_portfolios,
    update_user_portfolio,
)
from app.portfolio.models import (
    PortfolioCreateRequest,
    PortfolioRecordResponse,
    PortfolioUpdateRequest,
)

router = APIRouter(prefix="/portfolios", tags=["Persistent Portfolios"])


@router.get(
    "",
    response_model=list[PortfolioRecordResponse],
    summary="List Saved Portfolios",
    description="Lists persistent portfolios owned by the authenticated user, ordered by most recently updated.",
)
def list_portfolios_route(
    current_user: Annotated[UserModel, Depends(get_current_active_user)],
    session: Annotated[Session, Depends(get_db)],
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[PortfolioRecordResponse]:
    return list_user_portfolios(session=session, current_user=current_user, limit=limit, offset=offset)


@router.post(
    "",
    response_model=PortfolioRecordResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create Persistent Portfolio",
    description="Creates a new user-owned portfolio and its fixed-precision asset allocations transactionally.",
)
def create_portfolio_route(
    payload: PortfolioCreateRequest,
    current_user: Annotated[UserModel, Depends(get_current_active_user)],
    session: Annotated[Session, Depends(get_db)],
) -> PortfolioRecordResponse:
    return create_user_portfolio(session=session, current_user=current_user, payload=payload)


@router.get(
    "/{portfolio_id}",
    response_model=PortfolioRecordResponse,
    summary="Get Saved Portfolio",
    description="Retrieves a saved portfolio and its allocations if owned by the authenticated user.",
)
def get_portfolio_route(
    portfolio_id: str,
    current_user: Annotated[UserModel, Depends(get_current_active_user)],
    session: Annotated[Session, Depends(get_db)],
) -> PortfolioRecordResponse:
    return get_user_portfolio(session=session, current_user=current_user, portfolio_id=portfolio_id)


@router.put(
    "/{portfolio_id}",
    response_model=PortfolioRecordResponse,
    summary="Update Saved Portfolio",
    description="Atomically updates portfolio metadata and replaces allocations for an owned portfolio.",
)
def update_portfolio_route(
    portfolio_id: str,
    payload: PortfolioUpdateRequest,
    current_user: Annotated[UserModel, Depends(get_current_active_user)],
    session: Annotated[Session, Depends(get_db)],
) -> PortfolioRecordResponse:
    return update_user_portfolio(
        session=session,
        current_user=current_user,
        portfolio_id=portfolio_id,
        payload=payload,
    )


@router.delete(
    "/{portfolio_id}",
    summary="Delete Saved Portfolio",
    description="Deletes an owned portfolio and cascades deletion to its allocations.",
)
def delete_portfolio_route(
    portfolio_id: str,
    current_user: Annotated[UserModel, Depends(get_current_active_user)],
    session: Annotated[Session, Depends(get_db)],
) -> dict[str, str]:
    return delete_user_portfolio(session=session, current_user=current_user, portfolio_id=portfolio_id)
