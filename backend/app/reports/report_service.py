"""
Durable institutional report persistence and secure artifact download service.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Any, Callable, Literal
from uuid import uuid4

from fastapi import HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import BacktestRunModel, InstitutionalReportModel, UserModel
from app.market_data.repository import get_dataset_by_id
from app.reports.assembler import ReportAssemblerService
from app.reports.pdf_templates import (
    render_fact_sheet_html,
    render_tear_sheet_html,
    render_unified_report_html,
)
from app.reports.renderer import render_html_to_pdf
from app.reports.storage import (
    ArtifactStorageBackend,
    ArtifactStorageError,
    default_artifact_storage,
)
from app.security.audit import record_audit_event

ReportType = Literal["fact_sheet", "tear_sheet", "unified"]


class InstitutionalReportCreateRequest(BaseModel):
    backtest_id: str
    report_type: ReportType = "unified"
    report_title: str | None = Field(default=None, max_length=200)
    benchmark_asset: str | None = None
    experiment_id: str | None = None


class InstitutionalReportRecordResponse(BaseModel):
    id: str
    user_id: str
    backtest_id: str | None = None
    optimization_run_id: str | None = None
    experiment_id: str | None = None
    report_type: str
    report_title: str
    status: str
    report_version: str
    dataset_hash: str | None = None
    artifact_sha256: str | None = None
    artifact_size_bytes: int | None = None
    error_message: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    generated_at: str
    created_at: str


def _to_response(m: InstitutionalReportModel) -> InstitutionalReportRecordResponse:
    meta = json.loads(m.metadata_json) if m.metadata_json else {}
    return InstitutionalReportRecordResponse(
        id=m.id,
        user_id=m.user_id,
        backtest_id=m.backtest_id,
        optimization_run_id=m.optimization_run_id,
        experiment_id=m.experiment_id,
        report_type=m.report_type,
        report_title=m.report_title,
        status=m.status,
        report_version=m.report_version,
        dataset_hash=m.dataset_hash,
        artifact_sha256=m.artifact_sha256,
        artifact_size_bytes=m.artifact_size_bytes,
        error_message=m.error_message,
        metadata=meta,
        generated_at=m.generated_at.isoformat(),
        created_at=m.created_at.isoformat(),
    )


def create_persisted_report(
    session: Session,
    current_user: UserModel,
    req: InstitutionalReportCreateRequest,
    *,
    storage: ArtifactStorageBackend = default_artifact_storage,
    pdf_renderer: Callable[[str], bytes] = render_html_to_pdf,
) -> InstitutionalReportRecordResponse:
    bt = session.get(BacktestRunModel, req.backtest_id)
    if bt is None or (bt.user_id != current_user.id and current_user.role != "admin"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Backtest '{req.backtest_id}' was not found.",
        )

    ds = get_dataset_by_id(session, bt.dataset_id) if bt.dataset_id else None
    dataset_hash = ds.content_sha256 if ds is not None else None
    report_id = str(uuid4())
    now_utc = datetime.now(timezone.utc)
    title = req.report_title or f"{bt.name} — {req.report_type.replace('_', ' ').title()}"

    try:
        if req.report_type == "fact_sheet":
            payload = ReportAssemblerService.assemble_fact_sheet(
                backtest_id=req.backtest_id,
                current_user=current_user,
                db=session,
                benchmark_asset=req.benchmark_asset,
            )
            html_doc = render_fact_sheet_html(payload)
        elif req.report_type == "tear_sheet":
            payload = ReportAssemblerService.assemble_tear_sheet(
                backtest_id=req.backtest_id,
                current_user=current_user,
                db=session,
                benchmark_asset=req.benchmark_asset,
            )
            html_doc = render_tear_sheet_html(payload)
        else:
            payload = ReportAssemblerService.assemble_unified_report(
                backtest_id=req.backtest_id,
                current_user=current_user,
                db=session,
                benchmark_asset=req.benchmark_asset,
                experiment_id=req.experiment_id,
            )
            html_doc = render_unified_report_html(payload)

        pdf_bytes = pdf_renderer(html_doc)
        artifact_key, sha_hex, size_bytes = storage.save_pdf(report_id, pdf_bytes)

        model = InstitutionalReportModel(
            id=report_id,
            user_id=current_user.id,
            backtest_id=req.backtest_id,
            experiment_id=req.experiment_id,
            report_type=req.report_type,
            report_title=title,
            status="completed",
            report_version="1.0.0",
            dataset_hash=dataset_hash,
            metadata_json=json.dumps(
                {
                    "benchmark_asset": req.benchmark_asset,
                    "storage_backend": type(storage).__name__,
                }
            ),
            artifact_key=artifact_key,
            artifact_sha256=sha_hex,
            artifact_size_bytes=size_bytes,
            error_message=None,
            generated_at=now_utc,
            created_at=now_utc,
        )
        session.add(model)
        record_audit_event(
            session,
            event_type="report.generated",
            action="create",
            outcome="success",
            user_id=current_user.id,
            resource_type="institutional_report",
            resource_id=report_id,
            metadata={"backtest_id": req.backtest_id, "report_type": req.report_type},
            commit=False,
        )
        session.commit()
        session.refresh(model)
        return _to_response(model)

    except HTTPException:
        raise
    except Exception as exc:
        err_msg = str(exc)
        failed_model = InstitutionalReportModel(
            id=report_id,
            user_id=current_user.id,
            backtest_id=req.backtest_id,
            experiment_id=req.experiment_id,
            report_type=req.report_type,
            report_title=title,
            status="failed",
            report_version="1.0.0",
            dataset_hash=dataset_hash,
            metadata_json=json.dumps({"benchmark_asset": req.benchmark_asset}),
            artifact_key=None,
            artifact_sha256=None,
            artifact_size_bytes=None,
            error_message=err_msg,
            generated_at=now_utc,
            created_at=now_utc,
        )
        session.add(failed_model)
        record_audit_event(
            session,
            event_type="report.generation_failed",
            action="create",
            outcome="failure",
            user_id=current_user.id,
            resource_type="institutional_report",
            resource_id=report_id,
            metadata={"backtest_id": req.backtest_id, "error": err_msg},
            commit=False,
        )
        session.commit()
        session.refresh(failed_model)
        return _to_response(failed_model)


def list_persisted_reports(
    session: Session,
    current_user: UserModel,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[InstitutionalReportRecordResponse]:
    stmt = select(InstitutionalReportModel)
    if current_user.role != "admin":
        stmt = stmt.where(InstitutionalReportModel.user_id == current_user.id)
    stmt = stmt.order_by(InstitutionalReportModel.created_at.desc()).limit(limit).offset(offset)
    return [_to_response(r) for r in session.scalars(stmt).all()]


def get_persisted_report(
    session: Session,
    current_user: UserModel,
    report_id: str,
) -> InstitutionalReportRecordResponse:
    m = session.get(InstitutionalReportModel, report_id)
    if m is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Institutional report '{report_id}' was not found.",
        )
    if m.user_id != current_user.id and current_user.role != "admin":
        record_audit_event(
            session,
            event_type="auth.access_denied",
            action="read",
            outcome="denied",
            user_id=current_user.id,
            resource_type="institutional_report",
            resource_id=report_id,
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Institutional report '{report_id}' was not found.",
        )
    return _to_response(m)


def download_persisted_report(
    session: Session,
    current_user: UserModel,
    report_id: str,
    *,
    storage: ArtifactStorageBackend = default_artifact_storage,
) -> tuple[bytes, str]:
    m = session.get(InstitutionalReportModel, report_id)
    if m is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Institutional report '{report_id}' was not found.",
        )
    if m.user_id != current_user.id and current_user.role != "admin":
        record_audit_event(
            session,
            event_type="auth.access_denied",
            action="download",
            outcome="denied",
            user_id=current_user.id,
            resource_type="institutional_report",
            resource_id=report_id,
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Institutional report '{report_id}' was not found.",
        )
    if m.status != "completed" or not m.artifact_key:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Report artifact is unavailable because generation did not complete.",
        )
    try:
        pdf_bytes = storage.read_pdf(m.artifact_key, expected_sha256=m.artifact_sha256)
    except ArtifactStorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    record_audit_event(
        session,
        event_type="report.downloaded",
        action="download",
        outcome="success",
        user_id=current_user.id,
        resource_type="institutional_report",
        resource_id=report_id,
    )
    safe_name = f"{m.report_type}_{m.id[:8]}.pdf"
    return pdf_bytes, safe_name


def delete_persisted_report(
    session: Session,
    current_user: UserModel,
    report_id: str,
    *,
    storage: ArtifactStorageBackend = default_artifact_storage,
) -> dict[str, str]:
    m = session.get(InstitutionalReportModel, report_id)
    if m is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Institutional report '{report_id}' was not found.",
        )
    if m.user_id != current_user.id and current_user.role != "admin":
        record_audit_event(
            session,
            event_type="auth.access_denied",
            action="delete",
            outcome="denied",
            user_id=current_user.id,
            resource_type="institutional_report",
            resource_id=report_id,
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Institutional report '{report_id}' was not found.",
        )
    if m.artifact_key:
        try:
            storage.delete_pdf(m.artifact_key)
        except ArtifactStorageError:
            pass
    session.delete(m)
    record_audit_event(
        session,
        event_type="report.deleted",
        action="delete",
        outcome="success",
        user_id=current_user.id,
        resource_type="institutional_report",
        resource_id=report_id,
        commit=False,
    )
    session.commit()
    return {"status": "deleted", "id": report_id}
