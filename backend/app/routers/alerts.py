from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import UTC, datetime, timedelta
import hashlib
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_access_token
from app.db.models import (
    AlertStatus,
    ParkingAlert,
    ParkingAlertType,
    PublicOrderSession,
    RestaurantTable,
    TableAlert,
    TableAlertType,
    Tenant,
)
from app.db.session import get_db
from app.dependencies.auth import Principal, require_admin_principal
from app.dependencies.subscription import require_feature
from app.dependencies.tenant import TenantContext
from app.schemas import (
    AlertStreamPayload,
    ParkingAlertCreateRequest,
    ParkingAlertResponse,
    TableAlertCreateRequest,
    TableAlertResponse,
)

router = APIRouter(tags=["alerts"])

PUBLIC_ALERT_WINDOW_MINUTES = 5
_ALERT_SUBSCRIBERS: defaultdict[str, set[asyncio.Queue[None]]] = defaultdict(set)


async def _notify_tenant_alerts(tenant_id: UUID) -> None:
    for queue in list(_ALERT_SUBSCRIBERS[str(tenant_id)]):
        if queue.full():
            continue
        await queue.put(None)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _fingerprint_hash(fingerprint: str, client_host: str | None) -> str:
    return hashlib.sha256(f"{fingerprint}:{client_host or 'unknown'}".encode("utf-8")).hexdigest()


def _normalize_bssid(value: str | None) -> str | None:
    if value is None:
        return None
    return value.strip().lower().replace("-", ":")


def _table_alert_type(value: str | TableAlertType) -> str:
    return value.value if isinstance(value, TableAlertType) else str(value)


def _parking_alert_type(value: str | ParkingAlertType) -> str:
    return value.value if isinstance(value, ParkingAlertType) else str(value)


def _alert_status(value: str | AlertStatus) -> str:
    return value.value if isinstance(value, AlertStatus) else str(value)


def _assert_manager_stream_token(access_token: str, tenant: TenantContext) -> None:
    claims = decode_access_token(access_token)
    if claims.get("actor_type") != "tenant_admin" or claims.get("tenant_id") != str(tenant.id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Alert stream token rejected.")


async def _get_table_or_404(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    table_id: UUID,
) -> RestaurantTable:
    table = await db.scalar(
        select(RestaurantTable).where(
            RestaurantTable.tenant_id == tenant.id,
            RestaurantTable.id == table_id,
        )
    )
    if table is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Table not found.")
    return table


async def _validate_public_session(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    table_id: UUID,
    session_token: str,
    client_fingerprint: str,
    request: Request,
) -> PublicOrderSession:
    session = await db.scalar(
        select(PublicOrderSession).where(
            PublicOrderSession.tenant_id == tenant.id,
            PublicOrderSession.table_id == table_id,
            PublicOrderSession.session_token_hash == _token_hash(session_token),
        )
    )
    if session is None or session.is_revoked or session.expires_at <= datetime.now(UTC):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid public alert session.")

    expected_fingerprint = _fingerprint_hash(
        client_fingerprint,
        request.client.host if request.client else None,
    )
    if expected_fingerprint != session.client_fingerprint_hash:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Public alert session fingerprint mismatch.",
        )

    return session


def _validate_wifi_fingerprint(
    *,
    tenant: TenantContext,
    request: Request,
    payload_bssid: str | None,
    payload_public_ip: str | None,
    header_public_ip: str | None,
) -> None:
    configured_bssid = _normalize_bssid(tenant.router_bssid)
    configured_public_ip = tenant.public_ip_address.strip() if tenant.public_ip_address else None
    request_host = request.client.host if request.client else None

    provided_bssid = _normalize_bssid(payload_bssid)
    provided_public_ip = (payload_public_ip or header_public_ip or request_host or "").strip()

    if not configured_bssid and not configured_public_ip:
        return

    if configured_bssid == provided_bssid or configured_public_ip == provided_public_ip:
        return

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Wi-Fi fingerprint validation failed.",
    )


def _table_alert_response(alert: TableAlert, table_number: str) -> TableAlertResponse:
    return TableAlertResponse(
        id=alert.id,
        table_id=alert.table_id,
        table_number=table_number,
        alert_type=_table_alert_type(alert.alert_type),
        status=_alert_status(alert.status),
        created_at=alert.created_at,
    )


def _parking_alert_response(alert: ParkingAlert) -> ParkingAlertResponse:
    return ParkingAlertResponse(
        id=alert.id,
        alert_type=_parking_alert_type(alert.alert_type),
        message=alert.message,
        created_at=alert.created_at,
    )


async def _alert_stream_payload(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    include_table_alerts: bool,
) -> AlertStreamPayload:
    table_alerts: list[TableAlertResponse] = []
    if include_table_alerts:
        rows = (
            await db.execute(
                select(TableAlert, RestaurantTable.table_number)
                .join(
                    RestaurantTable,
                    (RestaurantTable.tenant_id == TableAlert.tenant_id)
                    & (RestaurantTable.id == TableAlert.table_id),
                )
                .where(
                    TableAlert.tenant_id == tenant.id,
                    TableAlert.status == AlertStatus.PENDING,
                )
                .order_by(TableAlert.created_at.asc())
            )
        ).all()
        table_alerts = [_table_alert_response(alert, table_number) for alert, table_number in rows]

    parking_since = datetime.now(UTC) - timedelta(minutes=PUBLIC_ALERT_WINDOW_MINUTES)
    parking_alerts = (
        await db.scalars(
            select(ParkingAlert)
            .where(
                ParkingAlert.tenant_id == tenant.id,
                ParkingAlert.created_at >= parking_since,
            )
            .order_by(ParkingAlert.created_at.desc())
            .limit(12)
        )
    ).all()

    return AlertStreamPayload(
        generated_at=datetime.now(UTC),
        tenant_id=tenant.id,
        menu_version=(
            await db.scalar(select(Tenant.menu_version).where(Tenant.id == tenant.id))
        ) or tenant.menu_version,
        table_alerts=table_alerts,
        parking_alerts=[_parking_alert_response(alert) for alert in parking_alerts],
    )


@router.post("/tables/{table_id}/alert", response_model=TableAlertResponse)
async def create_table_alert(
    table_id: UUID,
    payload: TableAlertCreateRequest,
    request: Request,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
) -> TableAlertResponse:
    try:
        table = await _get_table_or_404(db=db, tenant=tenant, table_id=table_id)
        await _validate_public_session(
            db=db,
            tenant=tenant,
            table_id=table.id,
            session_token=payload.client_session_token,
            client_fingerprint=payload.client_fingerprint,
            request=request,
        )

        alert = TableAlert(
            tenant_id=tenant.id,
            table_id=table.id,
            alert_type=TableAlertType(payload.alert_type),
            status=AlertStatus.PENDING,
        )
        db.add(alert)
        await db.commit()
        await db.refresh(alert)
        await _notify_tenant_alerts(tenant.id)
        return _table_alert_response(alert, table.table_number)
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.post("/parking/broadcast", response_model=ParkingAlertResponse)
async def broadcast_parking_alert(
    payload: ParkingAlertCreateRequest,
    request: Request,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    x_gateway_public_ip: str | None = Header(default=None),
) -> ParkingAlertResponse:
    try:
        _validate_wifi_fingerprint(
            tenant=tenant,
            request=request,
            payload_bssid=payload.connected_bssid,
            payload_public_ip=payload.gateway_public_ip,
            header_public_ip=x_gateway_public_ip,
        )
        alert = ParkingAlert(
            tenant_id=tenant.id,
            alert_type=ParkingAlertType(payload.alert_type),
            message=payload.message.strip(),
        )
        db.add(alert)
        await db.commit()
        await db.refresh(alert)
        await _notify_tenant_alerts(tenant.id)
        return _parking_alert_response(alert)
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.patch("/table-alerts/{alert_id}/resolve", response_model=TableAlertResponse)
async def resolve_table_alert(
    alert_id: UUID,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> TableAlertResponse:
    try:
        row = (
            await db.execute(
                select(TableAlert, RestaurantTable.table_number)
                .join(
                    RestaurantTable,
                    (RestaurantTable.tenant_id == TableAlert.tenant_id)
                    & (RestaurantTable.id == TableAlert.table_id),
                )
                .where(TableAlert.tenant_id == tenant.id, TableAlert.id == alert_id)
                .with_for_update()
            )
        ).one_or_none()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Table alert not found.")

        alert, table_number = row
        alert.status = AlertStatus.RESOLVED
        alert.resolved_at = datetime.now(UTC)
        await db.commit()
        await db.refresh(alert)
        await _notify_tenant_alerts(tenant.id)
        return _table_alert_response(alert, table_number)
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.get("/alerts/stream")
async def stream_alerts(
    request: Request,
    access_token: str | None = Query(default=None, min_length=16),
    table_id: UUID | None = Query(default=None),
    client_session_token: str | None = Query(default=None, min_length=32, max_length=256),
    client_fingerprint: str | None = Query(default=None, min_length=8, max_length=256),
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    include_table_alerts = False
    if access_token:
        _assert_manager_stream_token(access_token, tenant)
        include_table_alerts = True
    elif table_id and client_session_token and client_fingerprint:
        await _validate_public_session(
            db=db,
            tenant=tenant,
            table_id=table_id,
            session_token=client_session_token,
            client_fingerprint=client_fingerprint,
            request=request,
        )
    else:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Alert stream credentials required.")

    async def event_generator():
        queue: asyncio.Queue[None] = asyncio.Queue(maxsize=1)
        _ALERT_SUBSCRIBERS[str(tenant.id)].add(queue)
        try:
            while True:
                payload = await _alert_stream_payload(
                    db=db,
                    tenant=tenant,
                    include_table_alerts=include_table_alerts,
                )
                yield f"event: tenant-alerts\ndata: {payload.model_dump_json()}\n\n"
                try:
                    await asyncio.wait_for(queue.get(), timeout=2)
                except TimeoutError:
                    pass
        finally:
            _ALERT_SUBSCRIBERS[str(tenant.id)].discard(queue)

    return StreamingResponse(event_generator(), media_type="text/event-stream")
