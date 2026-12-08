"""Shared HTTP exception mapping for domain snapshot exceptions."""

from __future__ import annotations

from fastapi import HTTPException, status

from app.market_data.snapshot_service import (
    SnapshotError,
    SnapshotIntegrityError,
    SnapshotNotFoundError,
    SnapshotPermissionError,
    SnapshotValidationError,
)


def snapshot_error_to_http_exception(exc: SnapshotError) -> HTTPException:
    """
    Translates domain SnapshotError instances into safe, consistent HTTPExceptions
    without leaking private payloads, hashes, or internal database details.
    """
    if isinstance(exc, SnapshotNotFoundError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, SnapshotPermissionError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, SnapshotIntegrityError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, SnapshotValidationError):
        return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Snapshot operation could not be completed.",
    )
