from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import verify_secret
from app.db.models import AttendanceLog, ManagerOverride, Worker
from app.db.session import get_db
from app.dependencies.auth import Principal, require_admin_principal
from app.dependencies.subscription import require_feature
from app.dependencies.tenant import TenantContext
from app.schemas import (
    ActiveStaffResponse,
    ManagerOverrideClockInRequest,
    WorkerClockInRequest,
    WorkerClockInResponse,
)
from app.services.geo import haversine_distance_m

router = APIRouter(prefix="/workers", tags=["workers"])


def _normalize_bssid(value: str | None) -> str | None:
    if value is None:
        return None
    return value.strip().lower().replace("-", ":")


def _device_flags(
    *,
    mock_location: str | None,
    device_integrity: str | None,
    location_provider: str | None,
    device_signature: str | None,
) -> list[str]:
    flags: list[str] = []
    if mock_location and mock_location.lower() in {"1", "true", "yes"}:
        flags.append("mock_location_header")
    if device_integrity and device_integrity.lower() not in {"pass", "ok", "hardware_backed"}:
        flags.append("failed_device_integrity")
    if location_provider and location_provider.lower() in {"mock", "developer", "emulator"}:
        flags.append("suspicious_location_provider")
    if device_signature and len(device_signature) < 24:
        flags.append("weak_device_signature")
    return flags


@router.post("/clock-in", response_model=WorkerClockInResponse)
async def clock_in_worker(
    payload: WorkerClockInRequest,
    tenant: TenantContext = Depends(require_feature("worker_clock_in")),
    db: AsyncSession = Depends(get_db),
    x_device_integrity: str | None = Header(default=None),
    x_device_signature: str | None = Header(default=None),
    x_location_provider: str | None = Header(default=None),
    x_mock_location: str | None = Header(default=None),
) -> WorkerClockInResponse:
    try:
        flags = _device_flags(
            mock_location=x_mock_location,
            device_integrity=x_device_integrity,
            location_provider=x_location_provider,
            device_signature=x_device_signature,
        )
        if {"mock_location_header", "failed_device_integrity", "suspicious_location_provider"} & set(flags):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Device integrity validation failed.",
            )

        configured_bssid = _normalize_bssid(tenant.router_bssid)
        provided_bssid = _normalize_bssid(payload.connected_bssid)
        configured_public_ip = tenant.public_ip_address.strip() if tenant.public_ip_address else None
        provided_public_ip = payload.gateway_public_ip.strip()
        if not configured_bssid and not configured_public_ip:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Network fingerprint is not configured.",
            )
        if configured_bssid != provided_bssid and configured_public_ip != provided_public_ip:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Network fingerprint validation failed.",
            )

        worker = await db.scalar(
            select(Worker).where(Worker.tenant_id == tenant.id, Worker.id == payload.worker_id)
        )
        if worker is None or not verify_secret(payload.pin_code, worker.pin_code):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid worker or PIN.",
            )

        distance_meters = haversine_distance_m(
            float(worker.geo_lat),
            float(worker.geo_long),
            payload.current_lat,
            payload.current_long,
        )
        is_valid_gps = distance_meters <= get_settings().gps_radius_meters
        if not is_valid_gps:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Geofencing validation failed.",
            )

        existing_open_log = await db.scalar(
            select(AttendanceLog).where(
                AttendanceLog.tenant_id == tenant.id,
                AttendanceLog.worker_id == worker.id,
                AttendanceLog.clock_out_time.is_(None),
            )
        )
        if existing_open_log is not None:
            return WorkerClockInResponse(
                attendance_log_id=existing_open_log.id,
                worker_id=worker.id,
                is_valid_gps=existing_open_log.is_valid_gps,
                is_manual_override=existing_open_log.is_manual_override,
                distance_meters=round(distance_meters, 2),
                clock_in_time=existing_open_log.clock_in_time,
            )

        attendance_log = AttendanceLog(
            tenant_id=tenant.id,
            worker_id=worker.id,
            is_valid_gps=True,
            device_signature=x_device_signature,
            suspicious_device_flags=",".join(flags) if flags else None,
        )
        db.add(attendance_log)
        await db.commit()
        await db.refresh(attendance_log)

        return WorkerClockInResponse(
            attendance_log_id=attendance_log.id,
            worker_id=worker.id,
            is_valid_gps=attendance_log.is_valid_gps,
            is_manual_override=attendance_log.is_manual_override,
            distance_meters=round(distance_meters, 2),
            clock_in_time=attendance_log.clock_in_time,
        )

    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.post("/clock-in/override", response_model=WorkerClockInResponse)
async def manager_override_clock_in(
    payload: ManagerOverrideClockInRequest,
    tenant: TenantContext = Depends(require_feature("worker_clock_in")),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_admin_principal),
    x_device_integrity: str | None = Header(default=None),
    x_location_provider: str | None = Header(default=None),
    x_mock_location: str | None = Header(default=None),
) -> WorkerClockInResponse:
    try:
        worker = await db.scalar(
            select(Worker).where(Worker.tenant_id == tenant.id, Worker.id == payload.worker_id)
        )
        if worker is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Worker not found.")

        distance_meters = haversine_distance_m(
            float(worker.geo_lat),
            float(worker.geo_long),
            payload.current_lat,
            payload.current_long,
        )
        flags = _device_flags(
            mock_location=x_mock_location,
            device_integrity=x_device_integrity,
            location_provider=x_location_provider,
            device_signature=payload.device_signature,
        )

        attendance_log = AttendanceLog(
            tenant_id=tenant.id,
            worker_id=worker.id,
            is_valid_gps=False,
            is_manual_override=True,
            device_signature=payload.device_signature,
            suspicious_device_flags=",".join(flags) if flags else None,
            override_reason=payload.reason,
        )
        db.add(attendance_log)
        await db.flush()

        db.add(
            ManagerOverride(
                tenant_id=tenant.id,
                worker_id=worker.id,
                manager_id=principal.id,
                attendance_log_id=attendance_log.id,
                reason=payload.reason,
                severity="severe",
                device_signature=payload.device_signature,
                suspicious_device_flags=",".join(flags) if flags else None,
            )
        )
        await db.commit()
        await db.refresh(attendance_log)

        return WorkerClockInResponse(
            attendance_log_id=attendance_log.id,
            worker_id=worker.id,
            is_valid_gps=False,
            is_manual_override=True,
            distance_meters=round(distance_meters, 2),
            clock_in_time=attendance_log.clock_in_time,
        )
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.get("/active", response_model=list[ActiveStaffResponse])
async def get_active_staff(
    tenant: TenantContext = Depends(require_feature("worker_clock_in")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> list[ActiveStaffResponse]:
    rows = (
        await db.execute(
            select(Worker.id, Worker.full_name, Worker.assigned_role, AttendanceLog.clock_in_time)
            .join(
                AttendanceLog,
                and_(
                    AttendanceLog.tenant_id == Worker.tenant_id,
                    AttendanceLog.worker_id == Worker.id,
                ),
            )
            .where(
                Worker.tenant_id == tenant.id,
                AttendanceLog.clock_out_time.is_(None),
            )
            .order_by(AttendanceLog.clock_in_time.asc())
        )
    ).all()

    return [
        ActiveStaffResponse(
            worker_id=row.id,
            full_name=row.full_name,
            assigned_role=row.assigned_role,
            clock_in_time=row.clock_in_time,
        )
        for row in rows
    ]
