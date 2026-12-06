"""
Application-level security audit logging service and query helpers.

Limitations:
- Records are append-only at the application layer (no update/delete APIs exposed),
  but database-level immutability (e.g. PostgreSQL triggers/WORM storage) is not
  enforced in local SQLite/dev deployments and cryptographic hash-chaining is not
  claimed unless explicitly added.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any
from uuid import uuid4

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AuditLogModel

CONTROLLED_EVENT_TYPES: frozenset[str] = frozenset([
    "auth.login",
    "auth.logout",
    "auth.register",
    "auth.token_revoked",
    "auth.access_denied",
    "portfolio.ownership_violation",
    "optimization_run.created",
    "optimization_run.failed",
    "optimization_run.deleted",
    "report.generated",
    "report.generation_failed",
    "report.downloaded",
    "report.deleted",
    "account.updated",
])

_SENSITIVE_KEYS: frozenset[str] = frozenset([
    "password",
    "hashed_password",
    "token",
    "access_token",
    "refresh_token",
    "jwt",
    "secret",
    "api_key",
    "authorization",
    "cookie",
])


def sanitize_audit_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Removes or redacts any sensitive credential keys before persistence."""
    if not metadata:
        return {}
    clean: dict[str, Any] = {}
    for k, v in metadata.items():
        lk = str(k).strip().lower()
        if any(s in lk for s in _SENSITIVE_KEYS):
            clean[str(k)] = "[REDACTED]"
        elif isinstance(v, dict):
            clean[str(k)] = sanitize_audit_metadata(v)
        else:
            clean[str(k)] = v
    return clean


def record_audit_event(
    session: Session,
    *,
    event_type: str,
    action: str,
    outcome: str,
    user_id: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    correlation_id: str | None = None,
    source_ip: str | None = None,
    metadata: dict[str, Any] | None = None,
    commit: bool = True,
) -> AuditLogModel:
    """
    Appends a sanitized security audit event to the audit_logs table.
    """
    safe_meta = sanitize_audit_metadata(metadata)
    entry = AuditLogModel(
        id=str(uuid4()),
        user_id=user_id,
        event_type=event_type if event_type in CONTROLLED_EVENT_TYPES else f"custom.{event_type}",
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        correlation_id=correlation_id,
        source_ip=source_ip,
        metadata_json=json.dumps(safe_meta) if safe_meta else None,
        created_at=datetime.now(timezone.utc),
    )
    session.add(entry)
    if commit:
        session.commit()
        session.refresh(entry)
    else:
        session.flush()
    return entry


def list_audit_logs(
    session: Session,
    *,
    user_id: str | None = None,
    is_admin: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """
    Lists audit log entries. Non-admin users can ONLY view their own events.
    """
    stmt = select(AuditLogModel)
    if not is_admin:
        if not user_id:
            return []
        stmt = stmt.where(AuditLogModel.user_id == user_id)
    stmt = stmt.order_by(AuditLogModel.created_at.desc()).limit(limit).offset(offset)
    rows = list(session.scalars(stmt).all())
    out: list[dict[str, Any]] = []
    for r in rows:
        meta = {}
        if r.metadata_json:
            try:
                meta = json.loads(r.metadata_json)
            except Exception:
                meta = {}
        out.append(
            {
                "id": r.id,
                "user_id": r.user_id,
                "event_type": r.event_type,
                "action": r.action,
                "resource_type": r.resource_type,
                "resource_id": r.resource_id,
                "outcome": r.outcome,
                "correlation_id": r.correlation_id,
                "source_ip": r.source_ip,
                "metadata": meta,
                "created_at": r.created_at.isoformat(),
            }
        )
    return out


class AuditLogResponse(BaseModel):
    id: str
    user_id: str | None
    event_type: str
    action: str
    resource_type: str | None
    resource_id: str | None
    outcome: str
    correlation_id: str | None
    source_ip: str | None
    metadata: dict[str, Any]
    created_at: str
