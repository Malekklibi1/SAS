from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import MenuCategory, MenuItem, Tenant
from app.db.session import get_db
from app.dependencies.auth import Principal, require_admin_principal
from app.dependencies.subscription import require_feature
from app.dependencies.tenant import TenantContext
from app.routers.alerts import _notify_tenant_alerts
from app.schemas import (
    MenuCategoryCreateRequest,
    MenuCategoryResponse,
    MenuCategoryUpdateRequest,
    MenuConfigResponse,
    MenuItemCreateRequest,
    MenuItemManagementResponse,
    MenuItemUpdateRequest,
    VenueMenuPreferencesResponse,
)

router = APIRouter(prefix="/api/menu", tags=["menu-management"])


def _money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.001"))


def _rate(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.0001"))


async def _touch_menu_version(db: AsyncSession, tenant_id: UUID) -> None:
    """Increment the shared version read by QR clients through the SSE stream."""
    await db.execute(
        update(Tenant)
        .where(Tenant.id == tenant_id)
        .values(menu_version=Tenant.menu_version + 1)
    )


async def _active_category_or_404(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    category_id: UUID,
    lock: bool = False,
) -> MenuCategory:
    query = select(MenuCategory).where(
        MenuCategory.tenant_id == tenant_id,
        MenuCategory.id == category_id,
        MenuCategory.is_active.is_(True),
    )
    if lock:
        query = query.with_for_update()
    category = await db.scalar(query)
    if category is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Menu category not found.")
    return category


async def _menu_item_or_404(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    item_id: UUID,
    lock: bool = False,
) -> MenuItem:
    query = select(MenuItem).where(
        MenuItem.tenant_id == tenant_id,
        MenuItem.id == item_id,
        MenuItem.is_deleted.is_(False),
    )
    if lock:
        query = query.with_for_update()
    item = await db.scalar(query)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Menu item not found.")
    return item


async def _notify_menu_changed(tenant_id: UUID) -> None:
    # Active SSE streams also poll every two seconds; this wakes local workers immediately.
    try:
        await _notify_tenant_alerts(tenant_id)
    except Exception:
        # The durable menu_version remains authoritative if this process-local wake-up fails.
        return


@router.get("/config", response_model=MenuConfigResponse)
async def get_menu_config(
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> MenuConfigResponse:
    tenant_row = await db.scalar(select(Tenant).where(Tenant.id == tenant.id))
    if tenant_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")

    categories = (
        await db.scalars(
            select(MenuCategory)
            .where(MenuCategory.tenant_id == tenant.id, MenuCategory.is_active.is_(True))
            .order_by(MenuCategory.sort_order.asc(), MenuCategory.name.asc())
        )
    ).all()
    items = (
        await db.scalars(
            select(MenuItem)
            .where(MenuItem.tenant_id == tenant.id, MenuItem.is_deleted.is_(False))
            .order_by(MenuItem.category_id.asc(), MenuItem.sort_order.asc(), MenuItem.name.asc())
        )
    ).all()

    return MenuConfigResponse(
        menu_version=tenant_row.menu_version,
        categories=[MenuCategoryResponse.model_validate(category) for category in categories],
        items=[MenuItemManagementResponse.model_validate(item) for item in items],
        preferences=VenueMenuPreferencesResponse(
            business_name=tenant.business_name,
            wifi_ssid=tenant.wifi_ssid,
            wifi_password=tenant.wifi_password,
        ),
    )


@router.post("/categories", response_model=MenuCategoryResponse, status_code=status.HTTP_201_CREATED)
async def create_menu_category(
    payload: MenuCategoryCreateRequest,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> MenuCategoryResponse:
    try:
        sort_order = payload.sort_order
        if sort_order is None:
            current_max = await db.scalar(
                select(func.max(MenuCategory.sort_order)).where(
                    MenuCategory.tenant_id == tenant.id,
                    MenuCategory.is_active.is_(True),
                )
            )
            sort_order = (current_max if current_max is not None else -1) + 1

        category = MenuCategory(
            tenant_id=tenant.id,
            name=payload.name,
            description=payload.description,
            sort_order=sort_order,
            is_active=True,
        )
        db.add(category)
        await _touch_menu_version(db, tenant.id)
        await db.commit()
        await db.refresh(category)
        await _notify_menu_changed(tenant.id)
        return MenuCategoryResponse.model_validate(category)
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A menu category with this name already exists.",
        ) from exc
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.put("/categories/{category_id}", response_model=MenuCategoryResponse)
async def update_menu_category(
    category_id: UUID,
    payload: MenuCategoryUpdateRequest,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> MenuCategoryResponse:
    try:
        category = await _active_category_or_404(
            db, tenant_id=tenant.id, category_id=category_id, lock=True
        )
        for field, value in payload.model_dump(exclude_unset=True).items():
            setattr(category, field, value)
        await _touch_menu_version(db, tenant.id)
        await db.commit()
        await db.refresh(category)
        await _notify_menu_changed(tenant.id)
        return MenuCategoryResponse.model_validate(category)
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A menu category with this name already exists.",
        ) from exc
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.delete("/categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_menu_category(
    category_id: UUID,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> Response:
    try:
        category = await _active_category_or_404(
            db, tenant_id=tenant.id, category_id=category_id, lock=True
        )
        item_count = await db.scalar(
            select(func.count(MenuItem.id)).where(
                MenuItem.tenant_id == tenant.id,
                MenuItem.category_id == category.id,
                MenuItem.is_deleted.is_(False),
            )
        )
        if item_count:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Move or delete every item before deleting this category.",
            )

        category.is_active = False
        await _touch_menu_version(db, tenant.id)
        await db.commit()
        await _notify_menu_changed(tenant.id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.post("/items", response_model=MenuItemManagementResponse, status_code=status.HTTP_201_CREATED)
async def create_menu_item(
    payload: MenuItemCreateRequest,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> MenuItemManagementResponse:
    try:
        category = await _active_category_or_404(
            db, tenant_id=tenant.id, category_id=payload.category_id, lock=True
        )
        sort_order = payload.sort_order
        if sort_order is None:
            current_max = await db.scalar(
                select(func.max(MenuItem.sort_order)).where(
                    MenuItem.tenant_id == tenant.id,
                    MenuItem.category_id == category.id,
                    MenuItem.is_deleted.is_(False),
                )
            )
            sort_order = (current_max if current_max is not None else -1) + 1

        item = MenuItem(
            tenant_id=tenant.id,
            category_id=category.id,
            name=payload.name,
            description=payload.description,
            price=_money(payload.price),
            vat_rate=_rate(payload.vat_rate),
            stock_quantity=payload.stock_quantity,
            low_stock_threshold=payload.low_stock_threshold,
            sort_order=sort_order,
            is_available=payload.is_available,
            is_deleted=False,
        )
        db.add(item)
        await _touch_menu_version(db, tenant.id)
        await db.commit()
        await db.refresh(item)
        await _notify_menu_changed(tenant.id)
        return MenuItemManagementResponse.model_validate(item)
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.put("/items/{item_id}", response_model=MenuItemManagementResponse)
async def update_menu_item(
    item_id: UUID,
    payload: MenuItemUpdateRequest,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> MenuItemManagementResponse:
    try:
        item = await _menu_item_or_404(db, tenant_id=tenant.id, item_id=item_id, lock=True)
        changes = payload.model_dump(exclude_unset=True)
        if "category_id" in changes:
            category_id = changes["category_id"]
            if category_id is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="category_id cannot be null.",
                )
            await _active_category_or_404(
                db, tenant_id=tenant.id, category_id=category_id, lock=True
            )
        if "price" in changes and changes["price"] is not None:
            changes["price"] = _money(changes["price"])
        if "vat_rate" in changes and changes["vat_rate"] is not None:
            changes["vat_rate"] = _rate(changes["vat_rate"])
        for field, value in changes.items():
            setattr(item, field, value)

        await _touch_menu_version(db, tenant.id)
        await db.commit()
        await db.refresh(item)
        await _notify_menu_changed(tenant.id)
        return MenuItemManagementResponse.model_validate(item)
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.delete("/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_menu_item(
    item_id: UUID,
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> Response:
    try:
        item = await _menu_item_or_404(db, tenant_id=tenant.id, item_id=item_id, lock=True)

        # Soft deletion preserves historical order FKs and already serialized print jobs.
        item.is_available = False
        item.is_deleted = True
        item.deleted_at = datetime.now(UTC)
        await _touch_menu_version(db, tenant.id)
        await db.commit()
        await _notify_menu_changed(tenant.id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise
