"""
API endpoints for authentication, user registration, session termination, and identity verification.
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.auth.dependencies import extract_token, get_current_active_user
from app.auth.schemas import (
    AuthMessageResponse,
    TokenResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
)
from app.auth.security import create_access_token, decode_access_token, is_production_environment
from app.auth.service import (
    AccountDisabledError,
    AuthenticationError,
    RateLimitExceededError,
    UserAlreadyExistsError,
    authenticate_user,
    register_user,
)
from app.db.models import RevokedTokenModel, UserModel
from app.db.session import get_db
from app.security.audit import record_audit_event

logger = logging.getLogger("app.api.v1.auth")
router = APIRouter(prefix="/auth", tags=["Authentication & Access Control"])


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register New User Account",
    description="Registers a new named researcher or administrator account with a hashed password.",
    responses={
        409: {"description": "Email address already registered."},
        422: {"description": "Password or email validation failed."},
    },
)
def register_user_endpoint(
    request: UserRegisterRequest,
    session: Annotated[Session, Depends(get_db)],
) -> UserResponse:
    try:
        user = register_user(session, request)
        record_audit_event(
            session,
            event_type="auth.register",
            action="register",
            outcome="success",
            user_id=user.id,
            resource_type="user",
            resource_id=user.id,
        )
        return UserResponse.model_validate(user)
    except UserAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Authenticate User and Create Session",
    description="Validates user credentials, returns a JWT bearer token, and sets a secure HttpOnly session cookie.",
    responses={
        401: {"description": "Invalid email or password."},
        403: {"description": "Account is disabled."},
        429: {"description": "Too many failed attempts; account temporarily locked."},
    },
)
def login_endpoint(
    login_req: UserLoginRequest,
    raw_request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_db)],
) -> TokenResponse:
    client_ip = raw_request.client.host if raw_request.client else "unknown"
    try:
        user = authenticate_user(session, login_req, client_identifier=client_ip)
    except RateLimitExceededError as exc:
        record_audit_event(
            session,
            event_type="auth.login",
            action="login",
            outcome="denied",
            source_ip=client_ip,
            metadata={"reason": "rate_limit_exceeded"},
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
        ) from exc
    except AuthenticationError as exc:
        record_audit_event(
            session,
            event_type="auth.login",
            action="login",
            outcome="failure",
            source_ip=client_ip,
            metadata={"reason": "invalid_credentials"},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except AccountDisabledError as exc:
        record_audit_event(
            session,
            event_type="auth.login",
            action="login",
            outcome="denied",
            source_ip=client_ip,
            metadata={"reason": "account_disabled"},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc

    access_token = create_access_token(
        subject=user.id,
        claims={"email": user.email, "role": user.role},
    )
    record_audit_event(
        session,
        event_type="auth.login",
        action="login",
        outcome="success",
        user_id=user.id,
        resource_type="session",
        source_ip=client_ip,
    )

    # Configure HttpOnly cookie for web browser session security (enforce Secure in production)
    cookie_secure_env = os.environ.get("COOKIE_SECURE", "").strip().lower()
    if is_production_environment():
        is_secure = cookie_secure_env not in ("false", "0", "no")
    else:
        is_secure = cookie_secure_env in ("true", "1", "yes")
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=is_secure,
        samesite="lax",
        max_age=3600 * 24,  # 24 hours
        path="/",
    )

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        user=UserResponse.model_validate(user),
    )


@router.post(
    "/logout",
    response_model=AuthMessageResponse,
    summary="Log Out User",
    description="Revokes the active JWT (if presented) and clears the HttpOnly access token cookie.",
)
def logout_endpoint(
    raw_request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_db)],
) -> AuthMessageResponse:
    token = extract_token(raw_request)
    client_ip = raw_request.client.host if raw_request.client else "unknown"
    if token:
        try:
            payload = decode_access_token(token)
            jti = payload.get("jti")
            sub = payload.get("sub")
            exp_ts = payload.get("exp")
            if jti and exp_ts:
                # Purge expired revocation records opportunistically
                now_utc = datetime.now(timezone.utc)
                session.execute(
                    delete(RevokedTokenModel).where(RevokedTokenModel.expires_at < now_utc)
                )
                if session.get(RevokedTokenModel, str(jti)) is None:
                    session.add(
                        RevokedTokenModel(
                            jti=str(jti),
                            user_id=str(sub) if sub else None,
                            token_type="access",
                            expires_at=datetime.fromtimestamp(int(exp_ts), tz=timezone.utc),
                            revoked_at=now_utc,
                            reason="user_logout",
                        )
                    )
                record_audit_event(
                    session,
                    event_type="auth.token_revoked",
                    action="logout_revoke",
                    outcome="success",
                    user_id=str(sub) if sub else None,
                    resource_type="jwt",
                    resource_id=str(jti),
                    source_ip=client_ip,
                    commit=False,
                )
                session.commit()
        except Exception:
            # Expired or invalid token presented on logout still clears cookie cleanly
            pass

    response.delete_cookie(
        key="access_token",
        path="/",
        httponly=True,
        samesite="lax",
    )
    return AuthMessageResponse(detail="Successfully logged out.")


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Get Current User Profile",
    description="Returns the identity and role profile of the currently authenticated user.",
    responses={
        401: {"description": "Unauthenticated or invalid/expired session."},
        403: {"description": "User account is disabled."},
    },
)
def get_current_user_profile(
    current_user: Annotated[UserModel, Depends(get_current_active_user)],
) -> UserResponse:
    return UserResponse.model_validate(current_user)
