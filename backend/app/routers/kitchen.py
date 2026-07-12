from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_access_token
from app.db.models import MenuItem, Order, OrderItem, OrderItemStatus, OrderStatus, RestaurantTable
from app.db.session import get_db
from app.dependencies.auth import Principal, require_admin_principal
from app.dependencies.subscription import require_feature
from app.dependencies.tenant import TenantContext
from app.schemas import KitchenOrderEvent, KitchenOrderItem, KitchenStreamPayload
from app.models.order_lifecycle import OrderStatus as LifecycleOrderStatus, assert_transition

router = APIRouter(prefix="/kitchen", tags=["kitchen"])


def _urgency(elapsed_seconds: int) -> tuple[str, bool]:
    if elapsed_seconds > 20 * 60:
        return "red", True
    if elapsed_seconds > 12 * 60:
        return "amber", False
    return "green", False


def _assert_stream_token(access_token: str, tenant: TenantContext) -> None:
    claims = decode_access_token(access_token)
    if claims.get("actor_type") != "tenant_admin" or claims.get("tenant_id") != str(tenant.id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Kitchen stream token rejected.")


async def _kitchen_payload(db: AsyncSession, tenant: TenantContext) -> KitchenStreamPayload:
    rows = (
        await db.execute(
            select(Order, RestaurantTable.table_number, OrderItem, MenuItem.name)
            .join(
                RestaurantTable,
                (RestaurantTable.tenant_id == Order.tenant_id)
                & (RestaurantTable.id == Order.table_id),
            )
            .join(OrderItem, (OrderItem.tenant_id == Order.tenant_id) & (OrderItem.order_id == Order.id))
            .join(MenuItem, (MenuItem.tenant_id == OrderItem.tenant_id) & (MenuItem.id == OrderItem.menu_item_id))
            .where(
                Order.tenant_id == tenant.id,
                Order.is_verified_by_manager.is_(True),
                Order.order_status.in_([OrderStatus.PENDING, OrderStatus.COOKING]),
                OrderItem.item_status != OrderItemStatus.CANCELED,
            )
            .order_by(Order.created_at.asc(), RestaurantTable.table_number.asc())
        )
    ).all()

    grouped: dict[str, KitchenOrderEvent] = {}
    now = datetime.now(UTC)
    for order, table_number, order_item, item_name in rows:
        elapsed_seconds = max(0, int((now - order.created_at).total_seconds()))
        urgency, flash = _urgency(elapsed_seconds)
        order_id = str(order.id)
        if order_id not in grouped:
            grouped[order_id] = KitchenOrderEvent(
                id=order.id,
                table_number=table_number,
                order_status=order.order_status.value
                if isinstance(order.order_status, OrderStatus)
                else str(order.order_status),
                lifecycle_status=(
                    order.lifecycle_status.value
                    if isinstance(order.lifecycle_status, LifecycleOrderStatus)
                    else str(order.lifecycle_status)
                ),
                elapsed_seconds=elapsed_seconds,
                urgency=urgency,  # type: ignore[arg-type]
                flash=flash,
                audio={"play": elapsed_seconds < 10, "sound": "new-order"},
                modification_callouts=[
                    flag
                    for flag in list(order.modification_flags or [])[-5:]
                    if flag.get("kitchen_callout")
                ],
                items=[],
            )
        grouped[order_id].items.append(
            KitchenOrderItem(
                id=order_item.id,
                name=item_name,
                quantity=order_item.quantity,
                item_status=order_item.item_status.value
                if isinstance(order_item.item_status, OrderItemStatus)
                else str(order_item.item_status),
                special_instructions=order_item.special_instructions,
            )
        )

    return KitchenStreamPayload(
        generated_at=now,
        tenant_id=tenant.id,
        orders=list(grouped.values()),
    )


@router.get("/stream")
async def stream_kitchen_orders(
    access_token: str = Query(min_length=16),
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    _assert_stream_token(access_token, tenant)

    async def event_generator():
        while True:
            payload = await _kitchen_payload(db, tenant)
            yield f"event: kitchen-orders\ndata: {payload.model_dump_json()}\n\n"
            await asyncio.sleep(5)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.get("/active", response_model=KitchenStreamPayload)
async def get_active_kitchen_orders(
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    access_token: str = Query(min_length=16),
) -> KitchenStreamPayload:
    _assert_stream_token(access_token, tenant)
    return await _kitchen_payload(db, tenant)


@router.post("/orders/{order_id}/ready")
async def mark_kitchen_order_ready(
    order_id: UUID,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> dict[str, str]:
    try:
        order = await db.scalar(
            select(Order)
            .where(Order.tenant_id == tenant.id, Order.id == order_id)
            .with_for_update()
        )
        if order is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
        if order.order_status == OrderStatus.PAID:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Paid orders cannot be changed from the kitchen display.",
            )
        if order.order_status == OrderStatus.SERVED:
            return {"order_id": str(order.id), "order_status": OrderStatus.SERVED.value}
        if not order.is_verified_by_manager:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Unverified orders cannot be completed.",
            )

        order_items = (
            await db.scalars(
                select(OrderItem)
                .where(OrderItem.tenant_id == tenant.id, OrderItem.order_id == order.id)
                .with_for_update()
            )
        ).all()
        for order_item in order_items:
            if order_item.item_status != OrderItemStatus.CANCELED:
                order_item.item_status = OrderItemStatus.SERVED
        order.order_status = OrderStatus.SERVED
        lifecycle = (
            order.lifecycle_status
            if isinstance(order.lifecycle_status, LifecycleOrderStatus)
            else LifecycleOrderStatus(str(order.lifecycle_status))
        )
        assert_transition(lifecycle, LifecycleOrderStatus.READY)
        order.lifecycle_status = LifecycleOrderStatus.READY
        order.state_version += 1
        await db.commit()
        return {"order_id": str(order.id), "order_status": OrderStatus.SERVED.value}
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise
