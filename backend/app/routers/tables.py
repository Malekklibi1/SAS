from collections import Counter, defaultdict
from datetime import UTC, datetime
import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AlertStatus, Order, OrderStatus, RestaurantTable, TableAlert, TableAlertType
from app.db.session import get_db
from app.dependencies.auth import Principal, require_admin_principal
from app.dependencies.subscription import require_feature
from app.dependencies.tenant import TenantContext
from app.schemas import ServiceTableStatusResponse, TableCreateRequest, TableCreateResponse

router = APIRouter(prefix="/tables", tags=["tables"])


def _normalize_bssid(value: str | None) -> str | None:
    return value.strip().lower().replace("-", ":") if value else None


def _assert_venue_network(
    tenant: TenantContext,
    connected_bssid: str | None,
    gateway_public_ip: str | None,
) -> None:
    configured_bssid = _normalize_bssid(tenant.router_bssid)
    configured_ip = tenant.public_ip_address.strip() if tenant.public_ip_address else None
    if configured_bssid:
        if _normalize_bssid(connected_bssid) != configured_bssid:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Venue Wi-Fi fingerprint validation failed.",
            )
        return
    if configured_ip and gateway_public_ip and gateway_public_ip.strip() == configured_ip:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Venue network fingerprint is missing or invalid.",
    )


@router.post("", response_model=TableCreateResponse)
async def create_table(
    payload: TableCreateRequest,
    tenant: TenantContext = Depends(require_feature("table_creation")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> TableCreateResponse:
    try:
        token = secrets.token_urlsafe(32)
        table = RestaurantTable(
            tenant_id=tenant.id,
            table_number=payload.table_number,
            qr_code_secure_token=token,
            has_power_outlet=payload.has_power_outlet,
            is_quiet_zone=payload.is_quiet_zone,
            is_screen_view=payload.is_screen_view,
        )
        db.add(table)
        await db.commit()
        await db.refresh(table)

        return TableCreateResponse(
            id=table.id,
            table_number=table.table_number,
            qr_code_secure_token=table.qr_code_secure_token,
            qr_path=f"/table/{table.table_number}?qr_token={table.qr_code_secure_token}",
            has_power_outlet=table.has_power_outlet,
            is_quiet_zone=table.is_quiet_zone,
            is_screen_view=table.is_screen_view,
            minimum_spend_amount=table.minimum_spend_amount,
        )
    except Exception:
        await db.rollback()
        raise


@router.get("/service-grid", response_model=list[ServiceTableStatusResponse])
async def get_service_table_grid(
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_admin_principal),
    x_connected_bssid: str | None = Header(default=None),
    x_gateway_public_ip: str | None = Header(default=None),
) -> list[ServiceTableStatusResponse]:
    _assert_venue_network(tenant, x_connected_bssid, x_gateway_public_ip)

    tables = (
        await db.scalars(
            select(RestaurantTable)
            .where(RestaurantTable.tenant_id == tenant.id)
            .order_by(RestaurantTable.table_number.asc())
        )
    ).all()
    order_rows = (
        await db.execute(
            select(
                Order.id,
                Order.table_id,
                Order.created_at,
                Order.lifecycle_status,
                Order.assigned_server_id,
                Order.state_version,
            ).where(
                Order.tenant_id == tenant.id,
                Order.order_status.in_(
                    [
                        OrderStatus.PENDING_VERIFICATION,
                        OrderStatus.PENDING,
                        OrderStatus.COOKING,
                        OrderStatus.SERVED,
                    ]
                ),
            )
        )
    ).all()
    alert_rows = (
        await db.execute(
            select(TableAlert.table_id, TableAlert.alert_type).where(
                TableAlert.tenant_id == tenant.id,
                TableAlert.status == AlertStatus.PENDING,
            )
        )
    ).all()

    order_counts: Counter[object] = Counter(row.table_id for row in order_rows)
    order_times: defaultdict[object, list[datetime]] = defaultdict(list)
    oldest_order_by_table: dict[object, object] = {}
    for row in order_rows:
        order_times[row.table_id].append(row.created_at)
        existing = oldest_order_by_table.get(row.table_id)
        if existing is None or row.created_at < existing.created_at:  # type: ignore[union-attr]
            oldest_order_by_table[row.table_id] = row
    alerts_by_table: defaultdict[object, set[str]] = defaultdict(set)
    for row in alert_rows:
        alert_type = row.alert_type.value if isinstance(row.alert_type, TableAlertType) else str(row.alert_type)
        alerts_by_table[row.table_id].add(alert_type)

    now = datetime.now(UTC)
    response: list[ServiceTableStatusResponse] = []
    for table in tables:
        table_alerts = alerts_by_table[table.id]
        table_status = "vacant"
        if TableAlertType.CALL_WAITER.value in table_alerts:
            table_status = "emergency_call"
        elif TableAlertType.REQUEST_BILL.value in table_alerts:
            table_status = "bill_requested"
        elif order_counts[table.id]:
            table_status = "active"

        oldest_order_seconds = None
        if order_times[table.id]:
            oldest_order = min(order_times[table.id])
            oldest_order_seconds = max(0, int((now - oldest_order).total_seconds()))
        active_order = oldest_order_by_table.get(table.id)
        response.append(
            ServiceTableStatusResponse(
                id=table.id,
                table_number=table.table_number,
                status=table_status,  # type: ignore[arg-type]
                active_order_count=order_counts[table.id],
                oldest_order_seconds=oldest_order_seconds,
                active_order_id=active_order.id if active_order is not None else None,  # type: ignore[union-attr]
                lifecycle_status=(
                    str(active_order.lifecycle_status.value)
                    if active_order is not None and hasattr(active_order.lifecycle_status, "value")  # type: ignore[union-attr]
                    else str(active_order.lifecycle_status)  # type: ignore[union-attr]
                    if active_order is not None
                    else None
                ),
                assigned_server_id=(
                    active_order.assigned_server_id if active_order is not None else None  # type: ignore[union-attr]
                ),
                claimed_by_me=(
                    active_order is not None
                    and active_order.assigned_server_id == principal.id  # type: ignore[union-attr]
                ),
                state_version=(
                    active_order.state_version if active_order is not None else None  # type: ignore[union-attr]
                ),
            )
        )
    return response
