from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
from datetime import UTC, datetime
from decimal import Decimal
import hashlib
import json
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_access_token
from app.db.models import (
    MenuItem,
    Order,
    OrderItem,
    OrderItemStatus,
    OrderStatus as LegacyOrderStatus,
    PaymentMethod,
    PrintJobType,
    RestaurantTable,
    StockAdjustment,
    StockAdjustmentReason,
)
from app.db.session import get_db
from app.dependencies.auth import (
    Principal,
    require_cashier_principal,
    require_server_principal,
    require_staff_principal,
)
from app.dependencies.subscription import require_feature
from app.dependencies.tenant import TenantContext
from app.models.order_lifecycle import (
    OrderStatus,
    assert_transition,
    deterministic_tracking_hash,
)
from app.routers.orders import (
    DEFAULT_FODEC_RATE,
    _apply_order_totals,
    _build_order_response,
    _effective_menu_price,
    _enqueue_print_job,
    _get_active_cash_shift,
    _get_table_or_404,
    _lock_menu_item,
    _lock_order_items,
    _line_components,
    _reserve_stock_for_items,
    _validate_public_session,
)
from app.schemas import (
    WorkflowClientSubmitRequest,
    WorkflowModifyRequest,
    WorkflowOrderResponse,
    WorkflowPaymentRequest,
    WorkflowPaymentResponse,
    WorkflowStreamPayload,
    WorkflowTransferRequest,
    WorkflowVerifyResponse,
)
from app.services.escpos import build_escpos_receipt

router = APIRouter(prefix="/api/orders", tags=["order-workflow"])

MONEY_QUANTUM = Decimal("0.001")
TERMINAL_STATES = {OrderStatus.COMPLETED, OrderStatus.CANCELLED}
_WORKFLOW_SUBSCRIBERS: defaultdict[str, set[asyncio.Queue[None]]] = defaultdict(set)


def _money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_QUANTUM)


def _lifecycle(order: Order) -> OrderStatus:
    value = order.lifecycle_status
    return value if isinstance(value, OrderStatus) else OrderStatus(str(value))


def _legacy_status(order: Order) -> str:
    value = order.order_status
    return value.value if isinstance(value, LegacyOrderStatus) else str(value)


def _append_json(current: list[dict[str, object]] | None, entry: dict[str, object]) -> list[dict[str, object]]:
    return [*(current or []), entry]


def _assert_state_version(order: Order, expected: int) -> None:
    if order.state_version != expected:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Order changed on another device. Refresh before retrying.",
                "current_state_version": order.state_version,
            },
        )


def _assert_server_lock(order: Order, principal: Principal, *, allow_claim: bool = False) -> None:
    if principal.is_admin:
        return
    if order.assigned_server_id is None:
        if allow_claim:
            order.assigned_server_id = principal.id
            return
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="Take ownership of this table session before modifying it.",
        )
    if order.assigned_server_id != principal.id:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="Table session is locked by another server.",
        )


async def _notify_workflow(tenant_id: UUID) -> None:
    for queue in tuple(_WORKFLOW_SUBSCRIBERS[str(tenant_id)]):
        try:
            queue.put_nowait(None)
        except asyncio.QueueFull:
            continue


async def _get_order_for_update(db: AsyncSession, tenant_id: UUID, order_id: UUID) -> Order:
    order = await db.scalar(
        select(Order)
        .where(Order.tenant_id == tenant_id, Order.id == order_id)
        .with_for_update()
    )
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
    return order


async def _workflow_response(
    *, db: AsyncSession, tenant: TenantContext, order: Order
) -> WorkflowOrderResponse:
    public_order = await _build_order_response(db=db, tenant=tenant, order=order)
    sub_invoices = list(order.sub_invoice_id or [])
    amount_paid = _money(
        sum((Decimal(str(invoice.get("amount_ttc", "0"))) for invoice in sub_invoices), Decimal("0"))
    )
    return WorkflowOrderResponse(
        id=order.id,
        tracking_hash=order.client_tracking_hash or f"legacy-{order.id}",
        lifecycle_status=_lifecycle(order).value,
        legacy_order_status=_legacy_status(order),
        table_id=order.table_id,
        table_number=public_order.table_number,
        last_known_table_id=order.last_known_table_id,
        assigned_server_id=order.assigned_server_id,
        state_version=order.state_version,
        total_ht=order.total_ht,
        total_tva=order.total_tva,
        total_fodec=order.total_fodec,
        tax_stamp_amount=order.tax_stamp_amount,
        total_ttc=order.total_ttc,
        amount_paid=amount_paid,
        amount_outstanding=_money(max(Decimal("0"), order.total_ttc - amount_paid)),
        modification_flags=list(order.modification_flags or []),
        table_transfer_log=list(order.table_transfer_log or []),
        sub_invoices=sub_invoices,
        created_at=order.created_at,
        updated_at=order.lifecycle_updated_at,
        items=public_order.items,
    )


@router.post(
    "/client-submit",
    response_model=WorkflowOrderResponse,
    status_code=status.HTTP_201_CREATED,
)
async def client_submit_order(
    payload: WorkflowClientSubmitRequest,
    request: Request,
    x_client_fingerprint: str | None = Header(default=None),
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
) -> WorkflowOrderResponse:
    try:
        if x_client_fingerprint and x_client_fingerprint != payload.client_fingerprint:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Client fingerprint mismatch.",
            )
        tracking_hash = deterministic_tracking_hash(
            tenant_id=tenant.id,
            table_number=payload.table_number,
            client_mutation_id=payload.client_mutation_id,
            client_fingerprint=payload.client_fingerprint,
            items=[item.model_dump(mode="python") for item in payload.items],
        )
        await db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:tracking_hash))"),
            {"tracking_hash": tracking_hash},
        )
        existing = await db.scalar(
            select(Order).where(
                Order.tenant_id == tenant.id,
                Order.client_tracking_hash == tracking_hash,
            )
        )
        if existing is not None:
            return await _workflow_response(db=db, tenant=tenant, order=existing)
        existing_mutation = await db.scalar(
            select(Order).where(
                Order.tenant_id == tenant.id,
                Order.client_order_id == payload.client_mutation_id,
            )
        )
        if existing_mutation is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Client mutation ID was already used with a different payload.",
            )

        table = await _get_table_or_404(db=db, tenant=tenant, table_number=payload.table_number)
        if payload.qr_token != table.qr_code_secure_token:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid QR token.")
        session = await _validate_public_session(
            db=db,
            tenant=tenant,
            table_id=table.id,
            session_token=payload.client_session_token,
            client_fingerprint=payload.client_fingerprint,
            request=request,
        )
        active_shift = await _get_active_cash_shift(db=db, tenant=tenant)

        quantities: Counter[UUID] = Counter()
        instructions: defaultdict[UUID, list[str]] = defaultdict(list)
        for line in payload.items:
            quantities[line.menu_item_id] += line.quantity
            if quantities[line.menu_item_id] > 99:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Combined item quantity cannot exceed 99.",
                )
            if line.special_instructions and line.special_instructions.strip():
                instructions[line.menu_item_id].append(line.special_instructions.strip())

        order_items: list[OrderItem] = []
        for menu_item_id, quantity in quantities.items():
            menu_item = await _lock_menu_item(
                db=db, tenant=tenant, menu_item_id=menu_item_id
            )
            if (
                menu_item.is_deleted
                or not menu_item.is_available
                or menu_item.stock_quantity < quantity
            ):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"{menu_item.name} is unavailable or has insufficient stock.",
                )
            order_items.append(
                OrderItem(
                    tenant_id=tenant.id,
                    menu_item_id=menu_item.id,
                    quantity=quantity,
                    unit_price_ht=_effective_menu_price(menu_item),
                    tva_rate=menu_item.vat_rate,
                    fodec_rate=DEFAULT_FODEC_RATE,
                    special_instructions=" / ".join(instructions[menu_item.id])[:500] or None,
                    item_status=OrderItemStatus.PENDING,
                )
            )

        order = Order(
            tenant_id=tenant.id,
            table_id=table.id,
            last_known_table_id=table.id,
            cash_shift_id=active_shift.id,
            public_session_id=session.id,
            client_order_id=payload.client_mutation_id,
            client_tracking_hash=tracking_hash,
            lifecycle_status=OrderStatus.PENDING_VERIFICATION,
            order_status=LegacyOrderStatus.PENDING_VERIFICATION,
            state_version=1,
        )
        _apply_order_totals(order, order_items)
        db.add(order)
        await db.flush()
        for order_item in order_items:
            order_item.order_id = order.id
            db.add(order_item)
        session.order_count += 1
        session.last_used_at = datetime.now(UTC)
        await db.commit()
        await db.refresh(order)
        await _notify_workflow(tenant.id)
        return await _workflow_response(db=db, tenant=tenant, order=order)
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.post("/{order_id}/claim", response_model=WorkflowOrderResponse)
async def claim_order_session(
    order_id: UUID,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_server_principal),
) -> WorkflowOrderResponse:
    try:
        order = await _get_order_for_update(db, tenant.id, order_id)
        if _lifecycle(order) in TERMINAL_STATES:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Order is closed.")
        _assert_server_lock(order, principal, allow_claim=True)
        order.state_version += 1
        await db.commit()
        await db.refresh(order)
        await _notify_workflow(tenant.id)
        return await _workflow_response(db=db, tenant=tenant, order=order)
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.get("/{order_id}/track", response_model=WorkflowOrderResponse)
async def track_client_order(
    order_id: UUID,
    tracking_hash: str = Query(min_length=64, max_length=64),
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
) -> WorkflowOrderResponse:
    order = await db.scalar(
        select(Order).where(
            Order.tenant_id == tenant.id,
            Order.id == order_id,
            Order.client_tracking_hash == tracking_hash,
        )
    )
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tracked order not found.")
    return await _workflow_response(db=db, tenant=tenant, order=order)


@router.post("/{order_id}/server-verify", response_model=WorkflowVerifyResponse)
async def server_verify_order(
    order_id: UUID,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_server_principal),
) -> WorkflowVerifyResponse:
    try:
        order = await _get_order_for_update(db, tenant.id, order_id)
        _assert_server_lock(order, principal, allow_claim=True)
        current = _lifecycle(order)
        if current != OrderStatus.PENDING_VERIFICATION:
            return WorkflowVerifyResponse(
                order=await _workflow_response(db=db, tenant=tenant, order=order),
                kitchen_event={"queued": False, "audio": False, "event": "already_verified"},
                print_queue_id=None,
            )

        active_shift = await _get_active_cash_shift(db=db, tenant=tenant)
        if order.cash_shift_id != active_shift.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Order belongs to a closed or different cash shift.",
            )
        order_items = await _lock_order_items(db=db, tenant=tenant, order_id=order.id)
        if not order_items:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Order has no items.",
            )
        await _reserve_stock_for_items(db=db, tenant=tenant, order_items=order_items)
        assert_transition(current, OrderStatus.VERIFIED_BY_SERVER)
        order.lifecycle_status = OrderStatus.VERIFIED_BY_SERVER
        order.order_status = LegacyOrderStatus.PENDING
        order.is_verified_by_manager = True
        if principal.actor_type == "tenant_admin":
            order.verified_by_manager_id = principal.id
        order.verified_at = datetime.now(UTC)
        order.state_version += 1
        order.modification_flags = _append_json(
            order.modification_flags,
            {
                "event": "verified_by_server",
                "actor_id": str(principal.id),
                "created_at": datetime.now(UTC).isoformat(),
                "priority": "normal",
            },
        )
        _apply_order_totals(order, order_items)
        await db.flush()
        public_order = await _build_order_response(db=db, tenant=tenant, order=order)
        print_job = _enqueue_print_job(
            tenant=tenant,
            job_type=PrintJobType.KITCHEN_ORDER,
            payload=build_escpos_receipt(
                tenant_name=tenant.business_name,
                table_number=public_order.table_number,
                order=public_order,
            ),
        )
        db.add(print_job)
        await db.commit()
        await db.refresh(order)
        await _notify_workflow(tenant.id)
        return WorkflowVerifyResponse(
            order=await _workflow_response(db=db, tenant=tenant, order=order),
            kitchen_event={"queued": True, "audio": True, "event": "order_verified"},
            print_queue_id=print_job.id,
        )
    except HTTPException:
        await db.rollback()
        raise
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except Exception:
        await db.rollback()
        raise


@router.post("/{order_id}/kitchen-accept", response_model=WorkflowOrderResponse)
async def kitchen_accept_order(
    order_id: UUID,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_staff_principal),
) -> WorkflowOrderResponse:
    try:
        order = await _get_order_for_update(db, tenant.id, order_id)
        assert_transition(_lifecycle(order), OrderStatus.IN_KITCHEN)
        order.lifecycle_status = OrderStatus.IN_KITCHEN
        order.order_status = LegacyOrderStatus.COOKING
        order.state_version += 1
        await db.commit()
        await db.refresh(order)
        await _notify_workflow(tenant.id)
        return await _workflow_response(db=db, tenant=tenant, order=order)
    except HTTPException:
        await db.rollback()
        raise
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except Exception:
        await db.rollback()
        raise


@router.put("/{order_id}/modify", response_model=WorkflowOrderResponse)
async def modify_order(
    order_id: UUID,
    payload: WorkflowModifyRequest,
    tenant: TenantContext = Depends(require_feature("stock_management")),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_server_principal),
) -> WorkflowOrderResponse:
    try:
        order = await _get_order_for_update(db, tenant.id, order_id)
        _assert_state_version(order, payload.expected_state_version)
        _assert_server_lock(order, principal)
        lifecycle = _lifecycle(order)
        if lifecycle in TERMINAL_STATES or lifecycle == OrderStatus.COMPLETED:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Closed order cannot change.")
        order_items = await _lock_order_items(db=db, tenant=tenant, order_id=order.id)
        item_by_id = {item.id: item for item in order_items}
        reserved = order.is_verified_by_manager
        cooked = lifecycle in {OrderStatus.IN_KITCHEN, OrderStatus.READY}
        mutation_summary: list[dict[str, object]] = []

        for mutation in payload.mutations:
            order_item = item_by_id.get(mutation.order_item_id)
            if order_item is None or order_item.item_status == OrderItemStatus.CANCELED:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Active order item not found.",
                )
            old_quantity = order_item.quantity

            async def remove_quantity(quantity: int) -> None:
                if quantity <= 0 or not reserved:
                    return
                if cooked:
                    if principal.actor_type == "tenant_admin":
                        db.add(
                            StockAdjustment(
                                tenant_id=tenant.id,
                                menu_item_id=order_item.menu_item_id,
                                quantity_changed=Decimal(-quantity),
                                reason=StockAdjustmentReason.WASTE,
                                manager_id=principal.id,
                            )
                        )
                    return
                menu_item = await _lock_menu_item(
                    db=db, tenant=tenant, menu_item_id=order_item.menu_item_id
                )
                menu_item.stock_quantity += quantity

            async def add_quantity(menu_item_id: UUID, quantity: int) -> MenuItem:
                menu_item = await _lock_menu_item(
                    db=db, tenant=tenant, menu_item_id=menu_item_id
                )
                if reserved:
                    if menu_item.stock_quantity < quantity:
                        raise HTTPException(
                            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"Insufficient stock for {menu_item.name}.",
                        )
                    menu_item.stock_quantity -= quantity
                return menu_item

            if mutation.action == "cancel":
                await remove_quantity(old_quantity)
                order_item.item_status = OrderItemStatus.CANCELED
            elif mutation.action == "set_quantity":
                if mutation.quantity is None:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail="Quantity is required.",
                    )
                if mutation.quantity == 0:
                    await remove_quantity(old_quantity)
                    order_item.item_status = OrderItemStatus.CANCELED
                elif mutation.quantity < old_quantity:
                    await remove_quantity(old_quantity - mutation.quantity)
                    order_item.quantity = mutation.quantity
                elif mutation.quantity > old_quantity:
                    await add_quantity(
                        order_item.menu_item_id, mutation.quantity - old_quantity
                    )
                    order_item.quantity = mutation.quantity
            elif mutation.action == "swap":
                if mutation.replacement_menu_item_id is None:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail="Replacement menu item is required.",
                    )
                replacement_quantity = mutation.quantity or old_quantity
                await remove_quantity(old_quantity)
                replacement = await add_quantity(
                    mutation.replacement_menu_item_id, replacement_quantity
                )
                order_item.item_status = OrderItemStatus.CANCELED
                replacement_line = OrderItem(
                    tenant_id=tenant.id,
                    order_id=order.id,
                    menu_item_id=replacement.id,
                    quantity=replacement_quantity,
                    unit_price_ht=_effective_menu_price(replacement),
                    tva_rate=replacement.vat_rate,
                    fodec_rate=DEFAULT_FODEC_RATE,
                    item_status=OrderItemStatus.PENDING,
                )
                db.add(replacement_line)
                order_items.append(replacement_line)
            mutation_summary.append(
                {
                    "action": mutation.action,
                    "order_item_id": str(mutation.order_item_id),
                    "old_quantity": old_quantity,
                    "new_quantity": mutation.quantity,
                }
            )

        _apply_order_totals(order, order_items)
        order.state_version += 1
        order.modification_flags = _append_json(
            order.modification_flags,
            {
                "event": "order_modified",
                "priority": "critical" if cooked else "normal",
                "kitchen_callout": cooked,
                "reason": payload.reason,
                "actor_id": str(principal.id),
                "mutations": mutation_summary,
                "created_at": datetime.now(UTC).isoformat(),
            },
        )
        await db.commit()
        await db.refresh(order)
        await _notify_workflow(tenant.id)
        return await _workflow_response(db=db, tenant=tenant, order=order)
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.post("/{order_id}/transfer-table", response_model=WorkflowOrderResponse)
async def transfer_order_table(
    order_id: UUID,
    payload: WorkflowTransferRequest,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_server_principal),
) -> WorkflowOrderResponse:
    try:
        order = await _get_order_for_update(db, tenant.id, order_id)
        _assert_state_version(order, payload.expected_state_version)
        _assert_server_lock(order, principal)
        if _lifecycle(order) in TERMINAL_STATES:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Closed order cannot move.")
        target = await db.scalar(
            select(RestaurantTable)
            .where(
                RestaurantTable.tenant_id == tenant.id,
                RestaurantTable.id == payload.target_table_id,
            )
            .with_for_update()
        )
        if target is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target table not found.")
        if target.id == order.table_id:
            return await _workflow_response(db=db, tenant=tenant, order=order)
        previous_table_id = order.table_id
        order.last_known_table_id = previous_table_id
        order.table_id = target.id
        order.state_version += 1
        order.table_transfer_log = _append_json(
            order.table_transfer_log,
            {
                "from_table_id": str(previous_table_id),
                "to_table_id": str(target.id),
                "to_table_number": target.table_number,
                "reason": payload.reason,
                "actor_id": str(principal.id),
                "created_at": datetime.now(UTC).isoformat(),
            },
        )
        await db.commit()
        await db.refresh(order)
        await _notify_workflow(tenant.id)
        return await _workflow_response(db=db, tenant=tenant, order=order)
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.get("/checkout-queue", response_model=list[WorkflowOrderResponse])
async def checkout_queue(
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_cashier_principal),
) -> list[WorkflowOrderResponse]:
    orders = (
        await db.scalars(
            select(Order)
            .where(
                Order.tenant_id == tenant.id,
                Order.lifecycle_status.in_([OrderStatus.READY, OrderStatus.PARTIALLY_PAID]),
            )
            .order_by(Order.lifecycle_updated_at.asc())
        )
    ).all()
    return [await _workflow_response(db=db, tenant=tenant, order=order) for order in orders]


@router.post("/{order_id}/payments", response_model=WorkflowPaymentResponse)
async def register_order_payment(
    order_id: UUID,
    payload: WorkflowPaymentRequest,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_cashier_principal),
) -> WorkflowPaymentResponse:
    try:
        order = await _get_order_for_update(db, tenant.id, order_id)
        _assert_state_version(order, payload.expected_state_version)
        current = _lifecycle(order)
        if current not in {OrderStatus.READY, OrderStatus.PARTIALLY_PAID}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only ready orders can be paid.",
            )
        invoices = list(order.sub_invoice_id or [])
        already_paid = sum(
            (Decimal(str(invoice.get("amount_ttc", "0"))) for invoice in invoices),
            Decimal("0"),
        )
        outstanding = _money(order.total_ttc - already_paid)
        amount = _money(payload.amount_ttc)
        if amount > outstanding:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Payment exceeds outstanding amount {outstanding:.3f} TND.",
            )
        received = _money(payload.received_amount or amount)
        if received < amount:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Received amount is below the amount to collect.",
            )
        if payload.selected_order_item_ids:
            selected_items = (
                await db.scalars(
                    select(OrderItem).where(
                        OrderItem.tenant_id == tenant.id,
                        OrderItem.order_id == order.id,
                        OrderItem.id.in_(payload.selected_order_item_ids),
                        OrderItem.item_status != OrderItemStatus.CANCELED,
                    )
                )
            ).all()
            if {item.id for item in selected_items} != set(payload.selected_order_item_ids):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Split invoice contains an item outside this order.",
                )
            previously_invoiced_ids = {
                str(item_id)
                for invoice in invoices
                for item_id in invoice.get("selected_order_item_ids", [])
            }
            if previously_invoiced_ids.intersection(
                str(item_id) for item_id in payload.selected_order_item_ids
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="At least one selected line was already paid.",
                )
            exact_split_total = _money(
                sum((_line_components(item)[3] for item in selected_items), Decimal("0"))
                + order.tax_stamp_amount
            )
            if amount != exact_split_total:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Exact split total is {exact_split_total:.3f} TND including tax stamp.",
                )

        invoice_id = uuid4()
        created_at = datetime.now(UTC).isoformat()
        invoice_payload: dict[str, object] = {
            "sub_invoice_id": str(invoice_id),
            "sequence": len(invoices) + 1,
            "amount_ttc": str(amount),
            "received_amount": str(received),
            "change_due": str(_money(received - amount)),
            "payment_method": payload.payment_method,
            "selected_order_item_ids": [str(item_id) for item_id in payload.selected_order_item_ids],
            "cashier_id": str(principal.id),
            "created_at": created_at,
        }
        invoice_payload["z_report_hash"] = hashlib.sha256(
            json.dumps(invoice_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        invoices.append(invoice_payload)
        order.sub_invoice_id = invoices
        if payload.selected_order_item_ids:
            order.parent_order_id = _append_json(
                order.parent_order_id,
                {
                    "sub_invoice_id": str(invoice_id),
                    "order_item_ids": [str(item_id) for item_id in payload.selected_order_item_ids],
                },
            )
        total_paid = _money(already_paid + amount)
        target = (
            OrderStatus.COMPLETED if total_paid >= order.total_ttc else OrderStatus.PARTIALLY_PAID
        )
        assert_transition(current, target)
        order.lifecycle_status = target
        order.payment_method = PaymentMethod(payload.payment_method)
        order.order_status = (
            LegacyOrderStatus.PAID if target == OrderStatus.COMPLETED else LegacyOrderStatus.SERVED
        )
        order.state_version += 1
        await db.commit()
        await db.refresh(order)
        await _notify_workflow(tenant.id)
        return WorkflowPaymentResponse(
            order=await _workflow_response(db=db, tenant=tenant, order=order),
            sub_invoice=invoice_payload,
            change_due=_money(received - amount),
        )
    except HTTPException:
        await db.rollback()
        raise
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except Exception:
        await db.rollback()
        raise


async def _stream_orders(db: AsyncSession, tenant: TenantContext) -> list[WorkflowOrderResponse]:
    orders = (
        await db.scalars(
            select(Order)
            .where(
                Order.tenant_id == tenant.id,
                Order.lifecycle_status.not_in([OrderStatus.COMPLETED, OrderStatus.CANCELLED]),
            )
            .order_by(Order.lifecycle_updated_at.asc())
        )
    ).all()
    return [await _workflow_response(db=db, tenant=tenant, order=order) for order in orders]


@router.get("/stream")
async def stream_order_workflow(
    access_token: str = Query(min_length=16),
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    claims = decode_access_token(access_token)
    if claims.get("tenant_id") != str(tenant.id) or claims.get("actor_type") not in {
        "tenant_admin",
        "worker",
    }:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Workflow stream rejected.")

    async def event_generator():
        queue: asyncio.Queue[None] = asyncio.Queue(maxsize=1)
        _WORKFLOW_SUBSCRIBERS[str(tenant.id)].add(queue)
        try:
            while True:
                payload = WorkflowStreamPayload(
                    generated_at=datetime.now(UTC),
                    tenant_id=tenant.id,
                    orders=await _stream_orders(db, tenant),
                )
                yield f"event: order-workflow\ndata: {payload.model_dump_json()}\n\n"
                try:
                    await asyncio.wait_for(queue.get(), timeout=2)
                except TimeoutError:
                    pass
        finally:
            _WORKFLOW_SUBSCRIBERS[str(tenant.id)].discard(queue)

    return StreamingResponse(event_generator(), media_type="text/event-stream")
