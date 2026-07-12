from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import combinations
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    AiGrowthInsight,
    AiInsightStatus,
    AiInsightType,
    EventCalendar,
    MenuItem,
    Order,
    OrderItem,
    OrderItemStatus,
    OrderStatus,
    RestaurantTable,
)
from app.db.session import get_db
from app.dependencies.auth import Principal, require_admin_principal
from app.dependencies.subscription import require_feature
from app.dependencies.tenant import TenantContext
from app.schemas import AiGrowthInsightResponse

router = APIRouter(prefix="/api/insights", tags=["ai-growth-insights"])

MONEY_QUANTUM = Decimal("0.001")
RUSH_SURCHARGE = Decimal("5.000")
FLASH_DISCOUNT = Decimal("0.20")
ACTIVE_ORDER_STATUSES = (
    OrderStatus.PENDING,
    OrderStatus.COOKING,
    OrderStatus.SERVED,
    OrderStatus.PAID,
)
COFFEE_TERMS = ("cafe", "café", "coffee", "direct", "espresso", "expresso", "capucin", "kahwa")
PASTRY_TERMS = ("fondant", "croissant", "cake", "gateau", "gâteau", "makroudh", "baklawa", "pastry")


def _money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_QUANTUM)


def _effective_price(item: MenuItem, now: datetime) -> Decimal:
    if item.dynamic_price is not None and item.promo_expires_at and item.promo_expires_at > now:
        return item.dynamic_price
    return item.price


def _contains_any(value: str, terms: tuple[str, ...]) -> bool:
    normalized = value.casefold()
    return any(term in normalized for term in terms)


async def _find_or_create_insight(
    *,
    db: AsyncSession,
    tenant_id: UUID,
    insight_type: AiInsightType,
    dedupe_key: str,
    trigger_context: dict[str, object],
    recommended_action: str,
    potential_revenue_gain: Decimal,
) -> AiGrowthInsight:
    existing = await db.scalar(
        select(AiGrowthInsight).where(
            AiGrowthInsight.tenant_id == tenant_id,
            AiGrowthInsight.trigger_context["dedupe_key"].astext == dedupe_key,
        )
    )
    if existing is not None:
        return existing

    insight = AiGrowthInsight(
        tenant_id=tenant_id,
        insight_type=insight_type.value,
        trigger_context={**trigger_context, "dedupe_key": dedupe_key},
        recommended_action=recommended_action,
        potential_revenue_gain=_money(potential_revenue_gain),
        status=AiInsightStatus.PENDING.value,
    )
    db.add(insight)
    await db.flush()
    return insight


async def _generate_dynamic_pricing_insight(
    *, db: AsyncSession, tenant: TenantContext, now: datetime
) -> None:
    event = await db.scalar(
        select(EventCalendar)
        .where(
            EventCalendar.tenant_id == tenant.id,
            EventCalendar.event_time >= now,
            EventCalendar.event_time <= now + timedelta(hours=4),
        )
        .order_by(EventCalendar.event_time.asc())
        .limit(1)
    )
    if event is None:
        return

    all_tables = (
        await db.scalars(
            select(RestaurantTable)
            .where(RestaurantTable.tenant_id == tenant.id)
            .order_by(RestaurantTable.table_number.asc())
        )
    ).all()
    if not all_tables:
        return

    screen_tables = [table for table in all_tables if table.is_screen_view]
    target_tables = screen_tables or all_tables
    expected_turns = Decimal("3")
    potential_gain = (
        Decimal(len(target_tables)) * RUSH_SURCHARGE * event.base_multiplier * expected_turns
    )
    event_label = event.event_time.astimezone(UTC).isoformat()
    rush_expires_at = event.event_time + timedelta(hours=4)
    await _find_or_create_insight(
        db=db,
        tenant_id=tenant.id,
        insight_type=AiInsightType.DYNAMIC_PRICING_EVENT,
        dedupe_key=f"event:{event.id}:rush-v1",
        trigger_context={
            "event_id": str(event.id),
            "event_name": event.event_name,
            "event_time": event_label,
            "base_multiplier": str(event.base_multiplier),
            "table_ids": [str(table.id) for table in target_tables],
            "screen_tables_only": bool(screen_tables),
            "minimum_spend_amount": str(RUSH_SURCHARGE),
            "surcharge_amount": str(RUSH_SURCHARGE),
            "minimum_spend_expires_at": rush_expires_at.astimezone(UTC).isoformat(),
        },
        recommended_action=(
            f"Activer le Forfait Rush +5 TND pour {event.event_name} sur "
            f"{len(target_tables)} table(s) à forte demande."
        ),
        potential_revenue_gain=potential_gain,
    )


async def _generate_inventory_insights(
    *, db: AsyncSession, tenant: TenantContext, now: datetime
) -> None:
    cutoff = now - timedelta(hours=48)
    recent_sales = (
        select(
            OrderItem.menu_item_id.label("menu_item_id"),
            func.coalesce(func.sum(OrderItem.quantity), 0).label("units_sold"),
        )
        .join(
            Order,
            and_(Order.tenant_id == OrderItem.tenant_id, Order.id == OrderItem.order_id),
        )
        .where(
            OrderItem.tenant_id == tenant.id,
            Order.created_at >= cutoff,
            Order.order_status.in_(ACTIVE_ORDER_STATUSES),
            OrderItem.item_status != OrderItemStatus.CANCELED,
        )
        .group_by(OrderItem.menu_item_id)
        .subquery()
    )
    rows = (
        await db.execute(
            select(
                MenuItem,
                func.coalesce(recent_sales.c.units_sold, 0).label("units_sold"),
            )
            .outerjoin(recent_sales, recent_sales.c.menu_item_id == MenuItem.id)
            .where(
                MenuItem.tenant_id == tenant.id,
                MenuItem.is_deleted.is_(False),
                MenuItem.is_available.is_(True),
                MenuItem.stock_quantity >= 8,
                func.coalesce(recent_sales.c.units_sold, 0) <= 2,
                or_(MenuItem.promo_expires_at.is_(None), MenuItem.promo_expires_at <= now),
            )
            .order_by(MenuItem.stock_quantity.desc(), MenuItem.name.asc())
            .limit(4)
        )
    ).all()

    for item, units_sold in rows:
        promo_price = _money(item.price * (Decimal("1.00") - FLASH_DISCOUNT))
        expected_units = Decimal(min(item.stock_quantity, 6))
        await _find_or_create_insight(
            db=db,
            tenant_id=tenant.id,
            insight_type=AiInsightType.INVENTORY_LIQUIDATION,
            dedupe_key=f"liquidation:{item.id}:{now.date().isoformat()}",
            trigger_context={
                "menu_item_id": str(item.id),
                "menu_item_name": item.name,
                "stock_quantity": item.stock_quantity,
                "units_sold_48h": int(units_sold),
                "discount_percent": 20,
                "promo_price": str(promo_price),
                "promo_duration_hours": 6,
                "promo_label": f"Happy Hour -20% sur {item.name}",
            },
            recommended_action=f"Lancer une Happy Hour : -20 % sur {item.name} pendant 6 heures.",
            potential_revenue_gain=promo_price * expected_units,
        )


async def _generate_upsell_insight(
    *, db: AsyncSession, tenant: TenantContext, now: datetime
) -> None:
    telemetry_rows = (
        await db.execute(
            select(OrderItem.order_id, OrderItem.menu_item_id, MenuItem.name)
            .join(
                Order,
                and_(Order.tenant_id == OrderItem.tenant_id, Order.id == OrderItem.order_id),
            )
            .join(
                MenuItem,
                and_(MenuItem.tenant_id == OrderItem.tenant_id, MenuItem.id == OrderItem.menu_item_id),
            )
            .where(
                OrderItem.tenant_id == tenant.id,
                Order.created_at >= now - timedelta(days=30),
                Order.order_status.in_(ACTIVE_ORDER_STATUSES),
                OrderItem.item_status != OrderItemStatus.CANCELED,
            )
        )
    ).all()

    order_items: dict[UUID, set[UUID]] = defaultdict(set)
    item_names: dict[UUID, str] = {}
    for order_id, menu_item_id, item_name in telemetry_rows:
        order_items[order_id].add(menu_item_id)
        item_names[menu_item_id] = item_name

    pair_counts: Counter[tuple[UUID, UUID]] = Counter()
    for menu_item_ids in order_items.values():
        for first, second in combinations(sorted(menu_item_ids, key=str), 2):
            pair_counts[(first, second)] += 1

    catalog = (
        await db.scalars(
            select(MenuItem).where(
                MenuItem.tenant_id == tenant.id,
                MenuItem.is_deleted.is_(False),
                MenuItem.is_available.is_(True),
                MenuItem.stock_quantity > 0,
            )
        )
    ).all()
    catalog_by_id = {item.id: item for item in catalog}
    pairings: list[dict[str, object]] = []

    for (first_id, second_id), count in pair_counts.most_common(6):
        first = catalog_by_id.get(first_id)
        second = catalog_by_id.get(second_id)
        if first is None or second is None:
            continue
        if _contains_any(second.name, COFFEE_TERMS) or _contains_any(first.name, PASTRY_TERMS):
            first, second = second, first
        confidence = min(0.95, 0.45 + (count / max(len(order_items), 1)))
        pairings.append(
            {
                "source_item_id": str(first.id),
                "source_item_name": first.name,
                "paired_item_id": str(second.id),
                "paired_item_name": second.name,
                "label": f"Ajoutez {second.name} avec {first.name}",
                "confidence": round(confidence, 2),
                "orders_together": count,
            }
        )
        if len(pairings) == 3:
            break

    if not pairings:
        coffees = [item for item in catalog if _contains_any(item.name, COFFEE_TERMS)]
        pastries = [item for item in catalog if _contains_any(item.name, PASTRY_TERMS)]
        if coffees and pastries:
            source, paired = coffees[0], pastries[0]
            pairings.append(
                {
                    "source_item_id": str(source.id),
                    "source_item_name": source.name,
                    "paired_item_id": str(paired.id),
                    "paired_item_name": paired.name,
                    "label": f"Ajoutez {paired.name} avec {source.name}",
                    "confidence": 0.55,
                    "orders_together": 0,
                }
            )

    if not pairings:
        return

    primary = pairings[0]
    paired_item = catalog_by_id.get(UUID(str(primary["paired_item_id"])))
    if paired_item is None:
        return
    confidence = Decimal(str(primary["confidence"]))
    potential_gain = _effective_price(paired_item, now) * Decimal("5") * confidence
    pairing_key = f"{primary['source_item_id']}:{primary['paired_item_id']}"
    await _find_or_create_insight(
        db=db,
        tenant_id=tenant.id,
        insight_type=AiInsightType.SMART_UPSELL,
        dedupe_key=f"upsell:{pairing_key}:{now.date().isoformat()}",
        trigger_context={"pairings": pairings, "telemetry_window_days": 30},
        recommended_action=(
            f"Activer l'upsell {primary['source_item_name']} + {primary['paired_item_name']} "
            "dans le panier client."
        ),
        potential_revenue_gain=potential_gain,
    )


@router.get("/active", response_model=list[AiGrowthInsightResponse])
async def get_active_insights(
    tenant: TenantContext = Depends(require_feature("financial_metrics")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> list[AiGrowthInsightResponse]:
    try:
        # Serializes generation per tenant so concurrent dashboard refreshes stay idempotent.
        await db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
            {"lock_key": f"ai-growth-insights:{tenant.id}"},
        )
        now = datetime.now(UTC)
        await _generate_dynamic_pricing_insight(db=db, tenant=tenant, now=now)
        await _generate_inventory_insights(db=db, tenant=tenant, now=now)
        await _generate_upsell_insight(db=db, tenant=tenant, now=now)

        active = (
            await db.scalars(
                select(AiGrowthInsight)
                .where(
                    AiGrowthInsight.tenant_id == tenant.id,
                    AiGrowthInsight.status == AiInsightStatus.PENDING.value,
                )
                .order_by(
                    AiGrowthInsight.potential_revenue_gain.desc(),
                    AiGrowthInsight.created_at.desc(),
                )
            )
        ).all()
        await db.commit()
        return [AiGrowthInsightResponse.model_validate(insight) for insight in active]
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise


@router.post("/{insight_id}/apply", response_model=AiGrowthInsightResponse)
async def apply_insight(
    insight_id: UUID,
    tenant: TenantContext = Depends(require_feature("financial_metrics")),
    db: AsyncSession = Depends(get_db),
    _: Principal = Depends(require_admin_principal),
) -> AiGrowthInsightResponse:
    try:
        insight = await db.scalar(
            select(AiGrowthInsight)
            .where(AiGrowthInsight.tenant_id == tenant.id, AiGrowthInsight.id == insight_id)
            .with_for_update()
        )
        if insight is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Insight not found.")
        if insight.status == AiInsightStatus.APPLIED.value:
            await db.commit()
            return AiGrowthInsightResponse.model_validate(insight)
        if insight.status == AiInsightStatus.DISMISSED.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Dismissed insights cannot be applied.",
            )

        context = insight.trigger_context
        now = datetime.now(UTC)
        if insight.insight_type == AiInsightType.DYNAMIC_PRICING_EVENT.value:
            raw_table_ids = context.get("table_ids", [])
            table_ids = [UUID(str(table_id)) for table_id in raw_table_ids]
            minimum_spend = _money(Decimal(str(context.get("minimum_spend_amount", "5.000"))))
            raw_expiry = str(context["minimum_spend_expires_at"])
            minimum_spend_expires_at = datetime.fromisoformat(raw_expiry.replace("Z", "+00:00"))
            if minimum_spend_expires_at.tzinfo is None:
                minimum_spend_expires_at = minimum_spend_expires_at.replace(tzinfo=UTC)
            if minimum_spend_expires_at <= now:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This rush pricing recommendation has expired.",
                )
            if minimum_spend < 0:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Invalid minimum spend configuration.",
                )
            tables = (
                await db.scalars(
                    select(RestaurantTable)
                    .where(
                        RestaurantTable.tenant_id == tenant.id,
                        RestaurantTable.id.in_(table_ids),
                    )
                    .with_for_update()
                )
            ).all()
            if len(tables) != len(set(table_ids)):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="One or more target tables are unavailable.",
                )
            for table in tables:
                table.minimum_spend_amount = max(table.minimum_spend_amount, minimum_spend)
                if (
                    table.minimum_spend_expires_at is None
                    or table.minimum_spend_expires_at < minimum_spend_expires_at
                ):
                    table.minimum_spend_expires_at = minimum_spend_expires_at

        elif insight.insight_type == AiInsightType.INVENTORY_LIQUIDATION.value:
            menu_item_id = UUID(str(context["menu_item_id"]))
            item = await db.scalar(
                select(MenuItem)
                .where(MenuItem.tenant_id == tenant.id, MenuItem.id == menu_item_id)
                .with_for_update()
            )
            if item is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Menu item not found.")
            promo_price = _money(Decimal(str(context["promo_price"])))
            if promo_price <= 0 or promo_price >= item.price:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Invalid promotional price.",
                )
            duration_hours = min(max(int(context.get("promo_duration_hours", 6)), 1), 24)
            item.dynamic_price = promo_price
            item.promo_label = str(context.get("promo_label", "Happy Hour -20%"))[:180]
            item.promo_expires_at = now + timedelta(hours=duration_hours)

        elif insight.insight_type != AiInsightType.SMART_UPSELL.value:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Unsupported insight type.",
            )

        insight.status = AiInsightStatus.APPLIED.value
        insight.applied_at = now
        await db.commit()
        await db.refresh(insight)
        return AiGrowthInsightResponse.model_validate(insight)
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Insight payload is invalid.",
        ) from exc
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        raise
