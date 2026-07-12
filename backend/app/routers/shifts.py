from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
import hashlib
import json

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CashShift, Order, OrderStatus, PaymentMethod, ShiftStatus
from app.db.session import get_db
from app.dependencies.auth import Principal, require_admin_principal
from app.dependencies.subscription import require_feature
from app.dependencies.tenant import TenantContext
from app.schemas import (
    ActiveShiftSnapshotResponse,
    CashShiftCloseRequest,
    CashShiftCloseResponse,
    CashShiftOpenRequest,
    CashShiftResponse,
)

router = APIRouter(prefix="/shifts", tags=["cash-shifts"])
MONEY_QUANTUM = Decimal("0.001")


def _shift_status_value(shift: CashShift) -> str:
    return shift.shift_status.value if isinstance(shift.shift_status, ShiftStatus) else str(shift.shift_status)


def _payment_method_value(value: PaymentMethod) -> str:
    return value.value if isinstance(value, PaymentMethod) else str(value)


def _money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_QUANTUM)


def _shift_response(shift: CashShift) -> CashShiftResponse:
    return CashShiftResponse(
        id=shift.id,
        user_id=shift.user_id,
        opening_cash=shift.opening_cash,
        closing_cash_calculated=shift.closing_cash_calculated,
        closing_cash_actual=shift.closing_cash_actual,
        shift_status=_shift_status_value(shift),
        opened_at=shift.opened_at,
        closed_at=shift.closed_at,
        z_report_hash=shift.z_report_hash,
    )


async def _sum_paid_orders(
    *,
    db: AsyncSession,
    tenant: TenantContext,
    shift_id: object,
    payment_method: PaymentMethod,
) -> Decimal:
    total = await db.scalar(
        select(func.coalesce(func.sum(Order.total_ttc), 0)).where(
            Order.tenant_id == tenant.id,
            Order.cash_shift_id == shift_id,
            Order.order_status == OrderStatus.PAID,
            Order.payment_method == payment_method,
        )
    )
    return _money(Decimal(total or 0))


@router.post("/open", response_model=CashShiftResponse)
async def open_cash_shift(
    payload: CashShiftOpenRequest,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_admin_principal),
) -> CashShiftResponse:
    try:
        existing_open_shift = await db.scalar(
            select(CashShift).where(
                CashShift.tenant_id == tenant.id,
                CashShift.shift_status == ShiftStatus.OPEN,
            )
        )
        if existing_open_shift is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A cash shift is already open.")

        shift = CashShift(
            tenant_id=tenant.id,
            user_id=principal.id,
            opening_cash=_money(payload.opening_cash),
            shift_status=ShiftStatus.OPEN,
        )
        db.add(shift)
        await db.commit()
        await db.refresh(shift)
        return _shift_response(shift)
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.get("/active", response_model=ActiveShiftSnapshotResponse)
async def get_active_cash_shift(
    tenant: TenantContext = Depends(require_feature("financial_metrics")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> ActiveShiftSnapshotResponse:
    shift = await db.scalar(
        select(CashShift).where(
            CashShift.tenant_id == tenant.id,
            CashShift.shift_status == ShiftStatus.OPEN,
        )
    )
    if shift is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No open cash shift found.")
    cash_total = await _sum_paid_orders(
        db=db,
        tenant=tenant,
        shift_id=shift.id,
        payment_method=PaymentMethod.CASH,
    )
    digital_total = await _sum_paid_orders(
        db=db,
        tenant=tenant,
        shift_id=shift.id,
        payment_method=PaymentMethod.DIGITAL,
    )
    return ActiveShiftSnapshotResponse(
        shift=_shift_response(shift),
        cash_sales_total=cash_total,
        digital_sales_total=digital_total,
        expected_closing_cash=_money(shift.opening_cash + cash_total),
    )


@router.post("/close", response_model=CashShiftCloseResponse)
async def close_cash_shift(
    payload: CashShiftCloseRequest,
    tenant: TenantContext = Depends(require_feature("financial_metrics")),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(require_admin_principal),
) -> CashShiftCloseResponse:
    try:
        shift = await db.scalar(
            select(CashShift)
            .where(CashShift.tenant_id == tenant.id, CashShift.shift_status == ShiftStatus.OPEN)
            .with_for_update()
        )
        if shift is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No open cash shift found.")

        cash_total = await _sum_paid_orders(
            db=db,
            tenant=tenant,
            shift_id=shift.id,
            payment_method=PaymentMethod.CASH,
        )
        digital_total = await _sum_paid_orders(
            db=db,
            tenant=tenant,
            shift_id=shift.id,
            payment_method=PaymentMethod.DIGITAL,
        )
        expected_closing_cash = _money(shift.opening_cash + cash_total)
        closing_cash_actual = _money(payload.closing_cash_actual)
        discrepancy = _money(closing_cash_actual - expected_closing_cash)
        closed_at = datetime.now(UTC)

        z_report_payload: dict[str, str | int] = {
            "tenant_id": str(tenant.id),
            "tenant_slug": tenant.slug,
            "shift_id": str(shift.id),
            "opened_at": shift.opened_at.isoformat(),
            "closed_at": closed_at.isoformat(),
            "closed_by": str(principal.id),
            "opening_cash": str(_money(shift.opening_cash)),
            "cash_sales_total": str(cash_total),
            "digital_sales_total": str(digital_total),
            "expected_closing_cash": str(expected_closing_cash),
            "closing_cash_actual": str(closing_cash_actual),
            "discrepancy": str(discrepancy),
            "cash_payment_method": _payment_method_value(PaymentMethod.CASH),
            "digital_payment_method": _payment_method_value(PaymentMethod.DIGITAL),
        }
        canonical_payload = json.dumps(z_report_payload, sort_keys=True, separators=(",", ":"))

        shift.closing_cash_calculated = expected_closing_cash
        shift.closing_cash_actual = closing_cash_actual
        shift.shift_status = ShiftStatus.CLOSED
        shift.closed_at = closed_at
        shift.z_report_payload = canonical_payload
        shift.z_report_hash = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()

        await db.commit()
        await db.refresh(shift)

        return CashShiftCloseResponse(
            shift=_shift_response(shift),
            cash_sales_total=cash_total,
            digital_sales_total=digital_total,
            expected_closing_cash=expected_closing_cash,
            discrepancy=discrepancy,
            z_report_payload=z_report_payload,
        )
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise
