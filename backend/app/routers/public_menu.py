from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    AiGrowthInsight,
    AiInsightStatus,
    AiInsightType,
    MenuCategory,
    MenuItem,
    RestaurantTable,
)
from app.db.session import get_db
from app.dependencies.subscription import require_feature
from app.dependencies.tenant import TenantContext
from app.schemas import (
    MenuCategoryPublic,
    MenuItemPublic,
    PublicMenuResponse,
    RecommendedPairingResponse,
)

router = APIRouter(prefix="/public", tags=["public-menu"])


@router.get("/table/{table_number}/menu", response_model=PublicMenuResponse)
async def get_public_table_menu(
    table_number: str,
    qr_token: str = Query(min_length=16),
    tenant: TenantContext = Depends(require_feature("qr_menu")),
    db: AsyncSession = Depends(get_db),
) -> PublicMenuResponse:
    table = await db.scalar(
        select(RestaurantTable).where(
            RestaurantTable.tenant_id == tenant.id,
            RestaurantTable.table_number == table_number,
        )
    )
    if table is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Table not found.")

    if qr_token != table.qr_code_secure_token:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid QR token.")

    categories = (
        await db.scalars(
            select(MenuCategory)
            .where(MenuCategory.tenant_id == tenant.id, MenuCategory.is_active.is_(True))
            .order_by(MenuCategory.sort_order.asc(), MenuCategory.name.asc())
        )
    ).all()
    category_ids = [category.id for category in categories]
    items = (
        await db.scalars(
            select(MenuItem)
            .where(
                MenuItem.tenant_id == tenant.id,
                MenuItem.category_id.in_(category_ids),
                MenuItem.is_available.is_(True),
                MenuItem.is_deleted.is_(False),
                MenuItem.stock_quantity > 0,
            )
            .order_by(MenuItem.category_id, MenuItem.sort_order, MenuItem.name)
        )
    ).all()

    now = datetime.now(UTC)
    public_items = [
        MenuItemPublic(
            id=item.id,
            category_id=item.category_id,
            name=item.name,
            description=item.description,
            price=item.price,
            dynamic_price=(
                item.dynamic_price
                if item.dynamic_price is not None
                and item.promo_expires_at is not None
                and item.promo_expires_at > now
                else None
            ),
            promo_label=(
                item.promo_label
                if item.promo_expires_at is not None and item.promo_expires_at > now
                else None
            ),
            stock_quantity=item.stock_quantity,
            is_available=item.is_available,
        )
        for item in items
    ]
    available_item_ids = {item.id for item in items}
    pairing_insights = (
        await db.scalars(
            select(AiGrowthInsight)
            .where(
                AiGrowthInsight.tenant_id == tenant.id,
                AiGrowthInsight.insight_type == AiInsightType.SMART_UPSELL.value,
                AiGrowthInsight.status == AiInsightStatus.APPLIED.value,
            )
            .order_by(AiGrowthInsight.applied_at.desc())
            .limit(3)
        )
    ).all()
    recommended_pairings: list[RecommendedPairingResponse] = []
    seen_pairs: set[tuple[UUID, UUID]] = set()
    for insight in pairing_insights:
        for raw_pairing in insight.trigger_context.get("pairings", []):
            try:
                source_item_id = UUID(str(raw_pairing["source_item_id"]))
                paired_item_id = UUID(str(raw_pairing["paired_item_id"]))
                pair_key = (source_item_id, paired_item_id)
                if (
                    pair_key in seen_pairs
                    or source_item_id not in available_item_ids
                    or paired_item_id not in available_item_ids
                ):
                    continue
                recommended_pairings.append(
                    RecommendedPairingResponse(
                        source_item_id=source_item_id,
                        paired_item_id=paired_item_id,
                        label=str(raw_pairing["label"]),
                        confidence=float(raw_pairing["confidence"]),
                    )
                )
                seen_pairs.add(pair_key)
            except (KeyError, TypeError, ValueError):
                continue

    active_promo = next((item.promo_label for item in public_items if item.promo_label), None)
    minimum_spend_is_active = (
        table.minimum_spend_amount > 0
        and (
            table.minimum_spend_expires_at is None
            or table.minimum_spend_expires_at > now
        )
    )
    promo_banner = active_promo
    if promo_banner is None and minimum_spend_is_active:
        promo_banner = f"Forfait Rush actif : minimum {table.minimum_spend_amount:.3f} TND."

    return PublicMenuResponse(
        table_id=table.id,
        tenant_name=tenant.business_name,
        table_number=table.table_number,
        menu_version=tenant.menu_version,
        wifi_ssid=tenant.wifi_ssid,
        wifi_password=tenant.wifi_password,
        has_power_outlet=table.has_power_outlet,
        is_quiet_zone=table.is_quiet_zone,
        minimum_spend_amount=(table.minimum_spend_amount if minimum_spend_is_active else 0),
        promo_banner=promo_banner,
        recommended_pairings=recommended_pairings,
        categories=[MenuCategoryPublic.model_validate(category) for category in categories],
        items=public_items,
    )
