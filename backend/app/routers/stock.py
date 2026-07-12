from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import MenuItem
from app.db.session import get_db
from app.dependencies.auth import Principal, require_admin_principal
from app.dependencies.subscription import require_feature
from app.dependencies.tenant import TenantContext
from app.schemas import StockItemResponse, StockUpdateRequest

router = APIRouter(prefix="/stock", tags=["stock"])


@router.get("/live", response_model=list[StockItemResponse])
async def get_live_stock(
    tenant: TenantContext = Depends(require_feature("stock_management")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> list[StockItemResponse]:
    items = (
        await db.scalars(
            select(MenuItem)
            .where(MenuItem.tenant_id == tenant.id, MenuItem.is_deleted.is_(False))
            .order_by(MenuItem.stock_quantity.asc(), MenuItem.name.asc())
        )
    ).all()
    return [StockItemResponse.model_validate(item) for item in items]


@router.patch("/menu-items/{menu_item_id}", response_model=StockItemResponse)
async def update_menu_item_stock(
    menu_item_id: UUID,
    payload: StockUpdateRequest,
    tenant: TenantContext = Depends(require_feature("stock_management")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> StockItemResponse:
    try:
        item = await db.scalar(
            select(MenuItem).where(
                MenuItem.tenant_id == tenant.id,
                MenuItem.id == menu_item_id,
                MenuItem.is_deleted.is_(False),
            )
        )
        if item is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Menu item not found.")

        item.stock_quantity = payload.stock_quantity
        if payload.is_available is not None:
            item.is_available = payload.is_available

        await db.commit()
        await db.refresh(item)
        return StockItemResponse.model_validate(item)
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise
