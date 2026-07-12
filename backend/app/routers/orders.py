from __future__ import annotations

import base64
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
import hashlib
import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    CashShift,
    MenuItem,
    Order,
    OrderItem,
    OrderItemStatus,
    OrderStatus,
    PrintJobType,
    PrintQueue,
    PrintStatus,
    PublicOrderSession,
    RestaurantTable,
    ShiftStatus,
    StockAdjustment,
    StockAdjustmentReason,
)
from app.db.session import get_db
from app.dependencies.auth import Principal, require_admin_principal
from app.dependencies.subscription import require_feature
from app.dependencies.tenant import TenantContext
from app.schemas import (
    OrderItemsPatchRequest,
    OrderVerifyResponse,
    PublicOrderCreateRequest,
    PublicOrderLineResponse,
    PublicOrderResponse,
    PublicOrderSessionRequest,
    PublicOrderSessionResponse,
    ReceiptQueueResponse,
    SplitInvoiceLineResponse,
    SplitInvoiceRequest,
    SplitInvoiceResponse,
    SplitInvoiceSummaryResponse,
)
from app.models.order_lifecycle import OrderStatus as LifecycleOrderStatus
from app.services.escpos import build_escpos_receipt

router = APIRouter(tags=["orders"])

TIMBRE_FISCAL_TND = Decimal("1.000")
MONEY_QUANTUM = Decimal("0.001")
DEFAULT_TVA_RATE = Decimal("0.0700")
DEFAULT_FODEC_RATE = Decimal("0.0100")
SESSION_TTL_MINUTES = 90
MAX_ORDERS_PER_SESSION = 5


def _money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_QUANTUM)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _fingerprint_hash(fingerprint: str, client_host: str | None) -> str:
    return hashlib.sha256(f"{fingerprint}:{client_host or 'unknown'}".encode("utf-8")).hexdigest()


def _effective_menu_price(item: MenuItem) -> Decimal:
    now = datetime.now(UTC)
    if item.dynamic_price is not None and item.promo_expires_at and item.promo_expires_at > now:
        return item.dynamic_price
    return item.price


def _order_status_value(order: Order) -> str:
    return order.order_status.value if isinstance(order.order_status, OrderStatus) else str(order.order_status)


def _item_status_value(item: OrderItem) -> str:
    return item.item_status.value if isinstance(item.item_status, OrderItemStatus) else str(item.item_status)


def _line_components(item: OrderItem, quantity: int | None = None) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    line_quantity = quantity if quantity is not None else item.quantity
    total_ht = _money(item.unit_price_ht * line_quantity)
    total_tva = _money(total_ht * item.tva_rate)
    total_fodec = _money(total_ht * item.fodec_rate)
    total_ttc = _money(total_ht + total_tva + total_fodec)
    return total_ht, total_tva, total_fodec, total_ttc


def _compute_order_totals(order_items: list[OrderItem]) -> tuple[Decimal, Decimal, Decimal, Decimal, Decimal]:
    active_items = [
        item for item in order_items if _item_status_value(item) != OrderItemStatus.CANCELED.value
    ]
    total_ht = sum((_line_components(item)[0] for item in active_items), Decimal("0.000"))
    total_tva = sum((_line_components(item)[1] for item in active_items), Decimal("0.000"))
    total_fodec = sum((_line_components(item)[2] for item in active_items), Decimal("0.000"))
    tax_stamp = TIMBRE_FISCAL_TND if active_items else Decimal("0.000")
    total_ttc = _money(total_ht + total_tva + total_fodec + tax_stamp)
    return _money(total_ht), _money(total_tva), _money(total_fodec), tax_stamp, total_ttc


def _apply_order_totals(order: Order, order_items: list[OrderItem]) -> None:
    total_ht, total_tva, total_fodec, tax_stamp, total_ttc = _compute_order_totals(order_items)
    order.total_ht = total_ht
    order.total_tva = total_tva
    order.total_fodec = total_fodec
    order.tax_stamp_amount = tax_stamp
    order.total_ttc = total_ttc
    order.subtotal_amount = total_ht
    order.total_amount = total_ttc


async def _get_table_or_404(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    table_number: str,
) -> RestaurantTable:
    table = await db.scalar(
        select(RestaurantTable).where(
            RestaurantTable.tenant_id == tenant.id,
            RestaurantTable.table_number == table_number,
        )
    )
    if table is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Table not found.")
    return table


async def _get_active_cash_shift(
    *,
    db: AsyncSession,
    tenant: TenantContext,
) -> CashShift:
    shift = await db.scalar(
        select(CashShift)
        .where(CashShift.tenant_id == tenant.id, CashShift.shift_status == ShiftStatus.OPEN)
        .with_for_update()
    )
    if shift is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No active cash shift is open for this tenant.",
        )
    return shift


def _enqueue_print_job(
    *,
    tenant: TenantContext,
    job_type: PrintJobType,
    payload: bytes,
) -> PrintQueue:
    return PrintQueue(
        tenant_id=tenant.id,
        job_type=job_type,
        binary_payload=base64.b64encode(payload).decode("ascii"),
        print_status=PrintStatus.PENDING,
    )


async def _build_order_response(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    order: Order,
    table: RestaurantTable | None = None,
) -> PublicOrderResponse:
    if table is None:
        table = await db.scalar(
            select(RestaurantTable).where(
                RestaurantTable.tenant_id == tenant.id,
                RestaurantTable.id == order.table_id,
            )
        )
    if table is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order table not found.")

    rows = (
        await db.execute(
            select(OrderItem, MenuItem.name)
            .join(
                MenuItem,
                (MenuItem.tenant_id == OrderItem.tenant_id)
                & (MenuItem.id == OrderItem.menu_item_id),
            )
            .where(OrderItem.tenant_id == tenant.id, OrderItem.order_id == order.id)
            .order_by(MenuItem.name.asc())
        )
    ).all()

    return PublicOrderResponse(
        id=order.id,
        client_order_id=order.client_order_id,
        table_number=table.table_number,
        order_status=_order_status_value(order),
        is_verified_by_manager=order.is_verified_by_manager,
        total_ht=order.total_ht,
        total_tva=order.total_tva,
        total_fodec=order.total_fodec,
        tax_stamp_amount=order.tax_stamp_amount,
        total_ttc=order.total_ttc,
        subtotal_amount=order.subtotal_amount,
        total_amount=order.total_amount,
        created_at=order.created_at,
        items=[
            PublicOrderLineResponse(
                id=order_item.id,
                menu_item_id=order_item.menu_item_id,
                name=name,
                quantity=order_item.quantity,
                unit_price_ht=order_item.unit_price_ht,
                tva_rate=order_item.tva_rate,
                fodec_rate=order_item.fodec_rate,
                item_status=_item_status_value(order_item),
                special_instructions=order_item.special_instructions,
                line_total_ht=_line_components(order_item)[0],
                line_total_tva=_line_components(order_item)[1],
                line_total_fodec=_line_components(order_item)[2],
                line_total_ttc=_line_components(order_item)[3],
            )
            for order_item, name in rows
        ],
    )


async def _validate_public_session(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    table: RestaurantTable,
    session_token: str,
    fingerprint: str | None,
    request: Request,
) -> PublicOrderSession:
    session = await db.scalar(
        select(PublicOrderSession)
        .where(
            PublicOrderSession.tenant_id == tenant.id,
            PublicOrderSession.table_id == table.id,
            PublicOrderSession.session_token_hash == _token_hash(session_token),
        )
        .with_for_update()
    )
    if session is None or session.is_revoked or session.expires_at <= datetime.now(UTC):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid public order session.")

    if session.order_count >= MAX_ORDERS_PER_SESSION:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many public orders from this table session.",
        )

    if fingerprint:
        expected_fingerprint = _fingerprint_hash(fingerprint, request.client.host if request.client else None)
        if expected_fingerprint != session.client_fingerprint_hash:
            session.failed_count += 1
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Public order session fingerprint mismatch.",
            )

    return session


async def _lock_order_items(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    order_id: UUID,
) -> list[OrderItem]:
    return (
        await db.scalars(
            select(OrderItem)
            .where(OrderItem.tenant_id == tenant.id, OrderItem.order_id == order_id)
            .order_by(OrderItem.id.asc())
            .with_for_update()
        )
    ).all()


async def _lock_menu_item(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    menu_item_id: UUID,
) -> MenuItem:
    item = await db.scalar(
        select(MenuItem)
        .where(MenuItem.tenant_id == tenant.id, MenuItem.id == menu_item_id)
        .with_for_update()
    )
    if item is None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Menu item not found.")
    if not item.is_available:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{item.name} is not available.",
        )
    return item


async def _reserve_stock_for_items(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    order_items: list[OrderItem],
) -> None:
    quantities: Counter[UUID] = Counter()
    for order_item in order_items:
        if _item_status_value(order_item) != OrderItemStatus.CANCELED.value:
            quantities[order_item.menu_item_id] += order_item.quantity

    for menu_item_id, quantity in quantities.items():
        item = await _lock_menu_item(db=db, tenant=tenant, menu_item_id=menu_item_id)
        if item.stock_quantity < quantity:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Insufficient stock for {item.name}.",
            )
        item.stock_quantity -= quantity


@router.post(
    "/public/table/{table_number}/session",
    response_model=PublicOrderSessionResponse,
)
async def create_public_order_session(
    table_number: str,
    payload: PublicOrderSessionRequest,
    request: Request,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
) -> PublicOrderSessionResponse:
    try:
        table = await _get_table_or_404(db=db, tenant=tenant, table_number=table_number)
        if payload.qr_token != table.qr_code_secure_token:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid QR token.")

        token = secrets.token_urlsafe(48)
        expires_at = datetime.now(UTC) + timedelta(minutes=SESSION_TTL_MINUTES)
        session = PublicOrderSession(
            tenant_id=tenant.id,
            table_id=table.id,
            session_token_hash=_token_hash(token),
            client_fingerprint_hash=_fingerprint_hash(
                payload.client_fingerprint,
                request.client.host if request.client else None,
            ),
            expires_at=expires_at,
        )
        db.add(session)
        await db.commit()
        return PublicOrderSessionResponse(
            session_token=token,
            expires_at=expires_at,
            max_orders_per_session=MAX_ORDERS_PER_SESSION,
        )
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.post("/public/table/{table_number}/orders", response_model=PublicOrderResponse)
async def create_public_table_order(
    table_number: str,
    payload: PublicOrderCreateRequest,
    request: Request,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    x_client_fingerprint: str | None = Header(default=None),
) -> PublicOrderResponse:
    try:
        table = await _get_table_or_404(db=db, tenant=tenant, table_number=table_number)
        if payload.qr_token != table.qr_code_secure_token:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid QR token.")

        session = await _validate_public_session(
            db=db,
            tenant=tenant,
            table=table,
            session_token=payload.client_session_token,
            fingerprint=x_client_fingerprint,
            request=request,
        )

        if payload.client_order_id:
            existing_order = await db.scalar(
                select(Order).where(
                    Order.tenant_id == tenant.id,
                    Order.client_order_id == payload.client_order_id,
                )
            )
            if existing_order is not None:
                return await _build_order_response(
                    db=db,
                    tenant=tenant,
                    order=existing_order,
                    table=table,
                )

        active_shift = await _get_active_cash_shift(db=db, tenant=tenant)
        requested_quantities: Counter[UUID] = Counter()
        requested_instructions: defaultdict[UUID, list[str]] = defaultdict(list)
        for line in payload.items:
            requested_quantities[line.menu_item_id] += line.quantity
            if requested_quantities[line.menu_item_id] > 99:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Combined item quantity cannot exceed 99.",
                )
            if line.special_instructions:
                instruction = line.special_instructions.strip()
                if instruction and instruction not in requested_instructions[line.menu_item_id]:
                    requested_instructions[line.menu_item_id].append(instruction)

        order_items: list[OrderItem] = []
        for item_id, quantity in requested_quantities.items():
            item = await _lock_menu_item(db=db, tenant=tenant, menu_item_id=item_id)
            if item.is_deleted or not item.is_available or item.stock_quantity <= 0:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"{item.name} is out of stock.",
                )
            if item.stock_quantity < quantity:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Insufficient stock for {item.name}.",
                )
            order_items.append(
                OrderItem(
                    tenant_id=tenant.id,
                    menu_item_id=item.id,
                    quantity=quantity,
                    unit_price_ht=_effective_menu_price(item),
                    tva_rate=item.vat_rate,
                    fodec_rate=DEFAULT_FODEC_RATE,
                    item_status=OrderItemStatus.PENDING,
                    special_instructions=(
                        " / ".join(requested_instructions[item.id])[:500]
                        if requested_instructions[item.id]
                        else None
                    ),
                )
            )

        order = Order(
            tenant_id=tenant.id,
            table_id=table.id,
            cash_shift_id=active_shift.id,
            public_session_id=session.id,
            client_order_id=payload.client_order_id,
            order_status=OrderStatus.PENDING_VERIFICATION,
            is_verified_by_manager=False,
        )
        _apply_order_totals(order, order_items)
        minimum_spend_is_active = (
            table.minimum_spend_amount > 0
            and (
                table.minimum_spend_expires_at is None
                or table.minimum_spend_expires_at > datetime.now(UTC)
            )
        )
        if minimum_spend_is_active and order.total_ht < table.minimum_spend_amount:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "Minimum spend for this table is "
                    f"{table.minimum_spend_amount:.3f} TND."
                ),
            )
        db.add(order)
        await db.flush()

        for order_item in order_items:
            order_item.order_id = order.id
            db.add(order_item)

        session.order_count += 1
        session.last_used_at = datetime.now(UTC)

        await db.commit()
        await db.refresh(order)
        return await _build_order_response(db=db, tenant=tenant, order=order, table=table)

    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.post("/orders/{order_id}/verify", response_model=OrderVerifyResponse)
async def verify_order_for_kitchen(
    order_id: UUID,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_admin_principal),
) -> OrderVerifyResponse:
    try:
        order = await db.scalar(
            select(Order)
            .where(Order.tenant_id == tenant.id, Order.id == order_id)
            .with_for_update()
        )
        if order is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")

        active_shift = await _get_active_cash_shift(db=db, tenant=tenant)
        if order.cash_shift_id is None:
            order.cash_shift_id = active_shift.id
        elif order.cash_shift_id != active_shift.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Order belongs to a closed or different cash shift.",
            )

        order_items = await _lock_order_items(db=db, tenant=tenant, order_id=order.id)
        if not order_items:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Order has no items.")

        should_enqueue_kitchen_print = not order.is_verified_by_manager
        if should_enqueue_kitchen_print:
            await _reserve_stock_for_items(db=db, tenant=tenant, order_items=order_items)
            order.is_verified_by_manager = True
            order.verified_by_manager_id = principal.id
            order.verified_at = datetime.now(UTC)
            order.order_status = OrderStatus.PENDING
            order.lifecycle_status = LifecycleOrderStatus.VERIFIED_BY_SERVER
            order.state_version += 1

        _apply_order_totals(order, order_items)
        if should_enqueue_kitchen_print:
            order_payload = await _build_order_response(db=db, tenant=tenant, order=order)
            db.add(
                _enqueue_print_job(
                    tenant=tenant,
                    job_type=PrintJobType.KITCHEN_ORDER,
                    payload=build_escpos_receipt(
                        tenant_name=tenant.business_name,
                        table_number=order_payload.table_number,
                        order=order_payload,
                    ),
                )
            )
        await db.commit()
        await db.refresh(order)
        return OrderVerifyResponse(
            order=await _build_order_response(db=db, tenant=tenant, order=order),
            kitchen_event={"queued": True, "audio": True, "event": "order_verified"},
        )
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.patch("/orders/{order_id}/items", response_model=PublicOrderResponse)
async def patch_order_items(
    order_id: UUID,
    payload: OrderItemsPatchRequest,
    tenant: TenantContext = Depends(require_feature("stock_management")),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_admin_principal),
) -> PublicOrderResponse:
    try:
        order = await db.scalar(
            select(Order)
            .where(Order.tenant_id == tenant.id, Order.id == order_id)
            .with_for_update()
        )
        if order is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
        active_shift = await _get_active_cash_shift(db=db, tenant=tenant)
        if order.cash_shift_id != active_shift.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Order belongs to a closed or different cash shift.",
            )
        if _order_status_value(order) == OrderStatus.PAID.value:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Paid orders cannot be changed.")

        order_items = await _lock_order_items(db=db, tenant=tenant, order_id=order.id)
        order_item_by_id = {item.id: item for item in order_items}

        for mutation in payload.mutations:
            order_item = order_item_by_id.get(mutation.order_item_id)
            if order_item is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order item not found.")
            if _item_status_value(order_item) == OrderItemStatus.CANCELED.value:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Canceled order items cannot be modified.",
                )

            old_quantity = order_item.quantity
            cooked = _item_status_value(order_item) in {
                OrderItemStatus.COOKING.value,
                OrderItemStatus.SERVED.value,
            }
            stock_was_reserved = order.is_verified_by_manager

            async def remove_quantity(quantity_to_remove: int) -> None:
                if quantity_to_remove <= 0:
                    return
                if stock_was_reserved and not cooked:
                    menu_item = await _lock_menu_item(
                        db=db,
                        tenant=tenant,
                        menu_item_id=order_item.menu_item_id,
                    )
                    menu_item.stock_quantity += quantity_to_remove
                elif stock_was_reserved and cooked:
                    db.add(
                        StockAdjustment(
                            tenant_id=tenant.id,
                            menu_item_id=order_item.menu_item_id,
                            quantity_changed=Decimal(-quantity_to_remove),
                            reason=StockAdjustmentReason.WASTE,
                            manager_id=principal.id,
                        )
                    )

            async def add_quantity(menu_item_id: UUID, quantity_to_add: int) -> MenuItem:
                menu_item = await _lock_menu_item(db=db, tenant=tenant, menu_item_id=menu_item_id)
                if stock_was_reserved:
                    if menu_item.stock_quantity < quantity_to_add:
                        raise HTTPException(
                            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"Insufficient stock for {menu_item.name}.",
                        )
                    menu_item.stock_quantity -= quantity_to_add
                return menu_item

            if mutation.action == "cancel":
                await remove_quantity(old_quantity)
                order_item.item_status = OrderItemStatus.CANCELED
            elif mutation.action == "set_quantity":
                if mutation.quantity is None:
                    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Quantity required.")
                if mutation.quantity == 0:
                    await remove_quantity(old_quantity)
                    order_item.item_status = OrderItemStatus.CANCELED
                elif mutation.quantity < old_quantity:
                    await remove_quantity(old_quantity - mutation.quantity)
                    order_item.quantity = mutation.quantity
                elif mutation.quantity > old_quantity:
                    await add_quantity(order_item.menu_item_id, mutation.quantity - old_quantity)
                    order_item.quantity = mutation.quantity
            elif mutation.action == "swap":
                if mutation.replacement_menu_item_id is None:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail="Replacement menu item is required.",
                    )
                replacement_quantity = mutation.quantity or old_quantity
                await remove_quantity(old_quantity)
                replacement = await add_quantity(mutation.replacement_menu_item_id, replacement_quantity)
                order_item.item_status = OrderItemStatus.CANCELED
                new_order_item = OrderItem(
                    tenant_id=tenant.id,
                    order_id=order.id,
                    menu_item_id=replacement.id,
                    quantity=replacement_quantity,
                    unit_price_ht=_effective_menu_price(replacement),
                    tva_rate=replacement.vat_rate,
                    fodec_rate=DEFAULT_FODEC_RATE,
                    item_status=OrderItemStatus.PENDING,
                )
                db.add(new_order_item)
                order_items.append(new_order_item)

        _apply_order_totals(order, order_items)
        await db.commit()
        await db.refresh(order)
        return await _build_order_response(db=db, tenant=tenant, order=order)
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


def _allocate_money(raw_values: list[Decimal], target_total: Decimal) -> list[Decimal]:
    floors = [value.quantize(MONEY_QUANTUM, rounding=ROUND_DOWN) for value in raw_values]
    remainder_units = int((target_total - sum(floors, Decimal("0.000"))) / MONEY_QUANTUM)
    remainders = sorted(
        enumerate(value - floors[index] for index, value in enumerate(raw_values)),
        key=lambda pair: pair[1],
        reverse=True,
    )
    for index, _ in remainders[:remainder_units]:
        floors[index] += MONEY_QUANTUM
    return floors


@router.post("/orders/{order_id}/split", response_model=SplitInvoiceSummaryResponse)
async def split_order_bill(
    order_id: UUID,
    payload: SplitInvoiceRequest,
    tenant: TenantContext = Depends(require_feature("financial_metrics")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> SplitInvoiceSummaryResponse:
    order = await db.scalar(select(Order).where(Order.tenant_id == tenant.id, Order.id == order_id))
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")

    rows = (
        await db.execute(
            select(OrderItem, MenuItem.name)
            .join(
                MenuItem,
                (MenuItem.tenant_id == OrderItem.tenant_id)
                & (MenuItem.id == OrderItem.menu_item_id),
            )
            .where(
                OrderItem.tenant_id == tenant.id,
                OrderItem.order_id == order.id,
                OrderItem.item_status != OrderItemStatus.CANCELED,
            )
        )
    ).all()
    item_by_id = {order_item.id: (order_item, name) for order_item, name in rows}

    allocated_quantities: defaultdict[UUID, int] = defaultdict(int)
    invoice_raw_tva: list[Decimal] = []
    invoice_raw_fodec: list[Decimal] = []
    invoice_ht: list[Decimal] = []
    invoice_lines: list[list[SplitInvoiceLineResponse]] = []

    for invoice in payload.invoices:
        lines: list[SplitInvoiceLineResponse] = []
        raw_tva = Decimal("0.000")
        raw_fodec = Decimal("0.000")
        total_ht = Decimal("0.000")
        for allocation in invoice:
            if allocation.order_item_id not in item_by_id:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid split item.")
            order_item, name = item_by_id[allocation.order_item_id]
            allocated_quantities[allocation.order_item_id] += allocation.quantity
            line_ht = _money(order_item.unit_price_ht * allocation.quantity)
            total_ht += line_ht
            raw_tva += line_ht * order_item.tva_rate
            raw_fodec += line_ht * order_item.fodec_rate
            lines.append(
                SplitInvoiceLineResponse(
                    order_item_id=order_item.id,
                    name=name,
                    quantity=allocation.quantity,
                    total_ht=line_ht,
                )
            )
        invoice_lines.append(lines)
        invoice_ht.append(_money(total_ht))
        invoice_raw_tva.append(raw_tva)
        invoice_raw_fodec.append(raw_fodec)

    for order_item_id, (order_item, _) in item_by_id.items():
        if allocated_quantities[order_item_id] != order_item.quantity:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Split allocations must exactly cover every active item quantity.",
            )

    allocated_tva = _allocate_money(invoice_raw_tva, order.total_tva)
    allocated_fodec = _allocate_money(invoice_raw_fodec, order.total_fodec)
    invoices = [
        SplitInvoiceResponse(
            invoice_number=index + 1,
            lines=lines,
            total_ht=invoice_ht[index],
            total_tva=allocated_tva[index],
            total_fodec=allocated_fodec[index],
            tax_stamp_amount=TIMBRE_FISCAL_TND,
            total_ttc=_money(
                invoice_ht[index] + allocated_tva[index] + allocated_fodec[index] + TIMBRE_FISCAL_TND
            ),
        )
        for index, lines in enumerate(invoice_lines)
    ]

    return SplitInvoiceSummaryResponse(
        order_id=order.id,
        invoices=invoices,
        control_total_ht=sum((invoice.total_ht for invoice in invoices), Decimal("0.000")),
        control_total_tva=sum((invoice.total_tva for invoice in invoices), Decimal("0.000")),
        control_total_fodec=sum((invoice.total_fodec for invoice in invoices), Decimal("0.000")),
        control_total_ttc=sum((invoice.total_ttc for invoice in invoices), Decimal("0.000")),
    )


@router.post("/orders/{order_id}/receipt/print", response_model=ReceiptQueueResponse)
async def enqueue_order_receipt_print(
    order_id: UUID,
    tenant: TenantContext = Depends(require_feature("financial_metrics")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> ReceiptQueueResponse:
    try:
        order = await db.scalar(select(Order).where(Order.tenant_id == tenant.id, Order.id == order_id))
        if order is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
        payload = await _build_order_response(db=db, tenant=tenant, order=order)
        job = _enqueue_print_job(
            tenant=tenant,
            job_type=PrintJobType.CLIENT_RECEIPT,
            payload=build_escpos_receipt(
                tenant_name=tenant.business_name,
                table_number=payload.table_number,
                order=payload,
            ),
        )
        db.add(job)
        await db.commit()
        await db.refresh(job)
        return ReceiptQueueResponse(
            print_queue_id=job.id,
            print_status=job.print_status.value
            if isinstance(job.print_status, PrintStatus)
            else str(job.print_status),
            job_type=job.job_type.value if isinstance(job.job_type, PrintJobType) else str(job.job_type),
        )
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise
