from typing import Literal

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Order, OrderStatus
from app.db.session import get_db
from app.dependencies.auth import Principal, require_admin_principal
from app.dependencies.subscription import require_feature
from app.dependencies.tenant import TenantContext
from app.schemas import RevenuePoint

router = APIRouter(prefix="/metrics", tags=["financial-metrics"])

Period = Literal["daily", "weekly", "yearly"]

PERIOD_TO_DATE_TRUNC: dict[str, str] = {
    "daily": "day",
    "weekly": "week",
    "yearly": "year",
}


@router.get("/revenue", response_model=list[RevenuePoint])
async def get_revenue_metrics(
    period: Period = "daily",
    tenant: TenantContext = Depends(require_feature("financial_metrics")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> list[RevenuePoint]:
    bucket = func.date_trunc(PERIOD_TO_DATE_TRUNC[period], Order.created_at).label("period_start")
    rows = (
        await db.execute(
            select(bucket, func.coalesce(func.sum(Order.total_ttc), 0).label("revenue"))
            .where(Order.tenant_id == tenant.id, Order.order_status == OrderStatus.PAID)
            .group_by(bucket)
            .order_by(bucket.asc())
        )
    ).all()

    return [RevenuePoint(period_start=row.period_start, revenue=row.revenue) for row in rows]
