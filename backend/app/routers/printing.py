from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import PrintQueue, PrintStatus
from app.db.session import get_db
from app.dependencies.auth import Principal, require_admin_principal
from app.dependencies.subscription import require_feature
from app.dependencies.tenant import TenantContext
from app.schemas import PrintFailureRequest, PrintJobResponse, PrintPollResponse

router = APIRouter(prefix="/printing", tags=["printing"])

MAX_PRINT_RETRIES = 5
MAX_POLL_LIMIT = 25


def _status_value(job: PrintQueue) -> str:
    return job.print_status.value if isinstance(job.print_status, PrintStatus) else str(job.print_status)


def _job_type_value(job: PrintQueue) -> str:
    return job.job_type.value if hasattr(job.job_type, "value") else str(job.job_type)


def _job_response(job: PrintQueue) -> PrintJobResponse:
    return PrintJobResponse(
        id=job.id,
        job_type=_job_type_value(job),
        binary_payload=job.binary_payload,
        retry_count=job.retry_count,
        created_at=job.created_at,
    )


@router.get("/poll", response_model=PrintPollResponse)
async def poll_print_queue(
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
    limit: int = Query(default=10, ge=1, le=MAX_POLL_LIMIT),
    x_printer_terminal_id: str | None = Header(default=None),
) -> PrintPollResponse:
    del x_printer_terminal_id
    try:
        now = datetime.now(UTC)
        jobs = (
            await db.scalars(
                select(PrintQueue)
                .where(
                    PrintQueue.tenant_id == tenant.id,
                    PrintQueue.next_attempt_at <= now,
                    or_(
                        PrintQueue.print_status == PrintStatus.PENDING,
                        (
                            (PrintQueue.print_status == PrintStatus.FAILED)
                            & (PrintQueue.retry_count < MAX_PRINT_RETRIES)
                        ),
                    ),
                )
                .order_by(PrintQueue.created_at.asc())
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        ).all()

        for job in jobs:
            job.print_status = PrintStatus.SENT
            job.sent_at = now

        await db.commit()
        return PrintPollResponse(jobs=[_job_response(job) for job in jobs])
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.post("/{job_id}/fail", response_model=PrintJobResponse)
async def mark_print_job_failed(
    job_id: UUID,
    payload: PrintFailureRequest,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> PrintJobResponse:
    try:
        job = await db.scalar(
            select(PrintQueue)
            .where(PrintQueue.tenant_id == tenant.id, PrintQueue.id == job_id)
            .with_for_update()
        )
        if job is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Print job not found.")

        job.retry_count += 1
        job.print_status = PrintStatus.FAILED
        job.error_log = payload.error_log
        backoff_seconds = min(300, 2 ** min(job.retry_count, 8))
        job.next_attempt_at = datetime.now(UTC) + timedelta(seconds=backoff_seconds)
        job.sent_at = None

        await db.commit()
        await db.refresh(job)
        return _job_response(job)
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise
