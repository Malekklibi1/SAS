from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.models.order_lifecycle import OrderLifecycleMixin


class Base(DeclarativeBase):
    pass


class SubscriptionTier(StrEnum):
    LIGHT = "Light"
    PRO = "Pro"
    FULL = "Full"


class WorkerRole(StrEnum):
    WAITER = "waiter"
    CASHIER = "cashier"
    ADMIN = "admin"


class OrderStatus(StrEnum):
    PENDING_VERIFICATION = "pending_verification"
    PENDING = "pending"
    COOKING = "cooking"
    SERVED = "served"
    PAID = "paid"


class OrderItemStatus(StrEnum):
    PENDING = "pending"
    COOKING = "cooking"
    SERVED = "served"
    CANCELED = "canceled"


class StockAdjustmentReason(StrEnum):
    WASTE = "waste"
    SPOILAGE = "spoilage"
    THEFT = "theft"
    MANUAL_RECOUNT = "manual_recount"


class ShiftStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class PrintJobType(StrEnum):
    KITCHEN_ORDER = "kitchen_order"
    CLIENT_RECEIPT = "client_receipt"


class PrintStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


class PaymentMethod(StrEnum):
    CASH = "cash"
    DIGITAL = "digital"


class TableAlertType(StrEnum):
    CALL_WAITER = "call_waiter"
    REQUEST_BILL = "request_bill"
    REQUEST_CHARGER_IOS = "request_charger_ios"
    REQUEST_CHARGER_ANDROID = "request_charger_android"


class AlertStatus(StrEnum):
    PENDING = "pending"
    RESOLVED = "resolved"


class ParkingAlertType(StrEnum):
    CHINGAL_APPROACHING = "chingal_approaching"
    BLOCKING_CAR = "blocking_car"


class AiInsightType(StrEnum):
    DYNAMIC_PRICING_EVENT = "dynamic_pricing_event"
    INVENTORY_LIQUIDATION = "inventory_liquidation"
    SMART_UPSELL = "smart_upsell"


class AiInsightStatus(StrEnum):
    PENDING = "pending"
    APPLIED = "applied"
    DISMISSED = "dismissed"


class TenantScopedMixin:
    """Shared tenant column for every tenant-owned model.

    Query code must filter on this value, and PostgreSQL RLS policies in `schema.sql`
    enforce it again at the database layer.
    """

    tenant_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    business_name: Mapped[str] = mapped_column(String(180), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    router_bssid: Mapped[str | None] = mapped_column(String(32))
    public_ip_address: Mapped[str | None] = mapped_column(String(64))
    wifi_ssid: Mapped[str | None] = mapped_column(String(120))
    wifi_password: Mapped[str | None] = mapped_column(String(120))
    menu_version: Mapped[int] = mapped_column(nullable=False, default=1)
    subscription_tier: Mapped[SubscriptionTier] = mapped_column(
        SAEnum(
            SubscriptionTier,
            values_callable=lambda values: [item.value for item in values],
            name="subscription_tier",
        ),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    admins: Mapped[list[TenantAdmin]] = relationship(back_populates="tenant")

    __table_args__ = (
        CheckConstraint("subscription_tier in ('Light', 'Pro', 'Full')", name="ck_tenant_tier"),
    )


class TenantAdmin(TenantScopedMixin, Base):
    __tablename__ = "tenant_admins"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    tenant: Mapped[Tenant] = relationship(back_populates="admins")

    __table_args__ = (
        UniqueConstraint("tenant_id", "email", name="uq_tenant_admin_email"),
        Index("ix_tenant_admins_tenant_id", "tenant_id"),
    )


class RestaurantTable(TenantScopedMixin, Base):
    __tablename__ = "restaurant_tables"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    table_number: Mapped[str] = mapped_column(String(32), nullable=False)
    qr_code_secure_token: Mapped[str] = mapped_column(String(96), nullable=False, unique=True)
    has_power_outlet: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_quiet_zone: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_screen_view: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    minimum_spend_amount: Mapped[Decimal] = mapped_column(
        Numeric(10, 3), nullable=False, default=Decimal("0.000")
    )
    minimum_spend_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("tenant_id", "table_number", name="uq_restaurant_table_number"),
        UniqueConstraint("tenant_id", "id", name="uq_restaurant_tables_tenant_id_id"),
        CheckConstraint("minimum_spend_amount >= 0", name="ck_restaurant_tables_minimum_spend"),
        Index("ix_restaurant_tables_tenant_id", "tenant_id"),
        Index("ix_restaurant_tables_tenant_workspace", "tenant_id", "has_power_outlet", "is_quiet_zone"),
        Index("ix_restaurant_tables_tenant_screen", "tenant_id", "is_screen_view"),
        Index("ix_restaurant_tables_tenant_minimum_expiry", "tenant_id", "minimum_spend_expires_at"),
    )


class TableAlert(TenantScopedMixin, Base):
    __tablename__ = "table_alerts"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    table_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    alert_type: Mapped[TableAlertType] = mapped_column(
        SAEnum(
            TableAlertType,
            values_callable=lambda values: [item.value for item in values],
            name="table_alert_type",
        ),
        nullable=False,
    )
    status: Mapped[AlertStatus] = mapped_column(
        SAEnum(
            AlertStatus,
            values_callable=lambda values: [item.value for item in values],
            name="alert_status",
        ),
        nullable=False,
        default=AlertStatus.PENDING,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "table_id"],
            ["restaurant_tables.tenant_id", "restaurant_tables.id"],
            ondelete="CASCADE",
            name="fk_table_alerts_table_same_tenant",
        ),
        CheckConstraint(
            "alert_type in ('call_waiter', 'request_bill', 'request_charger_ios', 'request_charger_android')",
            name="ck_table_alerts_type",
        ),
        CheckConstraint("status in ('pending', 'resolved')", name="ck_table_alerts_status"),
        UniqueConstraint("tenant_id", "id", name="uq_table_alerts_tenant_id_id"),
        Index("ix_table_alerts_tenant_status_created", "tenant_id", "status", "created_at"),
        Index("ix_table_alerts_tenant_table_status", "tenant_id", "table_id", "status"),
    )


class ParkingAlert(TenantScopedMixin, Base):
    __tablename__ = "parking_alerts"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    alert_type: Mapped[ParkingAlertType] = mapped_column(
        SAEnum(
            ParkingAlertType,
            values_callable=lambda values: [item.value for item in values],
            name="parking_alert_type",
        ),
        nullable=False,
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint("alert_type in ('chingal_approaching', 'blocking_car')", name="ck_parking_alerts_type"),
        CheckConstraint("length(trim(message)) > 0", name="ck_parking_alerts_message_nonempty"),
        UniqueConstraint("tenant_id", "id", name="uq_parking_alerts_tenant_id_id"),
        Index("ix_parking_alerts_tenant_type_created", "tenant_id", "alert_type", "created_at"),
    )


class MenuCategory(TenantScopedMixin, Base):
    __tablename__ = "menu_categories"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(300))
    sort_order: Mapped[int] = mapped_column(nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    items: Mapped[list[MenuItem]] = relationship(back_populates="category")

    __table_args__ = (
        CheckConstraint("length(trim(name)) > 0", name="ck_menu_categories_name_nonempty"),
        CheckConstraint("sort_order >= 0", name="ck_menu_categories_sort_order_positive"),
        UniqueConstraint("tenant_id", "id", name="uq_menu_categories_tenant_id_id"),
        UniqueConstraint("tenant_id", "name", name="uq_menu_categories_tenant_name"),
        Index("ix_menu_categories_tenant_sort", "tenant_id", "is_active", "sort_order"),
    )


class MenuItem(TenantScopedMixin, Base):
    __tablename__ = "menu_items"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    category_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(String(700))
    price: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    dynamic_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    promo_label: Mapped[str | None] = mapped_column(String(180))
    promo_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    vat_rate: Mapped[Decimal] = mapped_column(
        Numeric(5, 4), nullable=False, default=Decimal("0.0700")
    )
    stock_quantity: Mapped[int] = mapped_column(nullable=False, default=0)
    low_stock_threshold: Mapped[int] = mapped_column(nullable=False, default=5)
    sort_order: Mapped[int] = mapped_column(nullable=False, default=0)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    category: Mapped[MenuCategory] = relationship(back_populates="items")

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "category_id"],
            ["menu_categories.tenant_id", "menu_categories.id"],
            ondelete="RESTRICT",
            name="fk_menu_items_category_same_tenant",
        ),
        CheckConstraint("length(trim(name)) > 0", name="ck_menu_items_name_nonempty"),
        CheckConstraint("price >= 0", name="ck_menu_items_price_positive"),
        CheckConstraint("dynamic_price IS NULL OR dynamic_price >= 0", name="ck_menu_items_dynamic_price_positive"),
        CheckConstraint("vat_rate >= 0 AND vat_rate <= 1", name="ck_menu_items_vat_rate"),
        CheckConstraint("stock_quantity >= 0", name="ck_menu_items_stock_positive"),
        CheckConstraint("low_stock_threshold >= 0", name="ck_menu_items_low_stock_threshold"),
        CheckConstraint("sort_order >= 0", name="ck_menu_items_sort_order_positive"),
        UniqueConstraint("tenant_id", "id", name="uq_menu_items_tenant_id_id"),
        Index("ix_menu_items_tenant_id_available", "tenant_id", "is_available"),
        Index(
            "ix_menu_items_tenant_category_sort",
            "tenant_id",
            "category_id",
            "is_deleted",
            "sort_order",
        ),
        Index("ix_menu_items_tenant_promo", "tenant_id", "promo_expires_at"),
    )


class AiGrowthInsight(TenantScopedMixin, Base):
    __tablename__ = "ai_growth_insights"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    insight_type: Mapped[str] = mapped_column(String(50), nullable=False)
    trigger_context: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)
    potential_revenue_gain: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=AiInsightStatus.PENDING.value
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "insight_type in ('dynamic_pricing_event', 'inventory_liquidation', 'smart_upsell')",
            name="ck_ai_growth_insights_type",
        ),
        CheckConstraint(
            "status in ('pending', 'applied', 'dismissed')",
            name="ck_ai_growth_insights_status",
        ),
        CheckConstraint(
            "potential_revenue_gain >= 0",
            name="ck_ai_growth_insights_gain_positive",
        ),
        UniqueConstraint("tenant_id", "id", name="uq_ai_growth_insights_tenant_id_id"),
        Index("ix_ai_growth_insights_tenant_status_created", "tenant_id", "status", "created_at"),
        Index("ix_ai_growth_insights_tenant_type_status", "tenant_id", "insight_type", "status"),
    )


class EventCalendar(TenantScopedMixin, Base):
    __tablename__ = "event_calendars"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    event_name: Mapped[str] = mapped_column(Text, nullable=False)
    event_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    base_multiplier: Mapped[Decimal] = mapped_column(
        Numeric(3, 2), nullable=False, default=Decimal("1.00")
    )

    __table_args__ = (
        CheckConstraint("length(trim(event_name)) > 0", name="ck_event_calendars_name_nonempty"),
        CheckConstraint("base_multiplier > 0", name="ck_event_calendars_multiplier_positive"),
        UniqueConstraint("tenant_id", "id", name="uq_event_calendars_tenant_id_id"),
        Index("ix_event_calendars_tenant_time", "tenant_id", "event_time"),
    )


class Worker(TenantScopedMixin, Base):
    __tablename__ = "workers"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    pin_code: Mapped[str] = mapped_column(String(255), nullable=False)
    assigned_role: Mapped[WorkerRole] = mapped_column(
        SAEnum(
            WorkerRole,
            values_callable=lambda values: [item.value for item in values],
            name="worker_role",
        ),
        nullable=False,
    )
    geo_lat: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    geo_long: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)

    __table_args__ = (
        CheckConstraint("assigned_role in ('waiter', 'cashier', 'admin')", name="ck_worker_role"),
        CheckConstraint("geo_lat between -90 and 90", name="ck_worker_geo_lat"),
        CheckConstraint("geo_long between -180 and 180", name="ck_worker_geo_long"),
        UniqueConstraint("tenant_id", "id", name="uq_workers_tenant_id_id"),
        Index("ix_workers_tenant_id_role", "tenant_id", "assigned_role"),
    )


class AttendanceLog(TenantScopedMixin, Base):
    __tablename__ = "attendance_logs"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    worker_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    clock_in_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    clock_out_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_valid_gps: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_manual_override: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    device_signature: Mapped[str | None] = mapped_column(String(255))
    suspicious_device_flags: Mapped[str | None] = mapped_column(Text)
    override_reason: Mapped[str | None] = mapped_column(String(500))

    worker: Mapped[Worker] = relationship()

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "worker_id"],
            ["workers.tenant_id", "workers.id"],
            ondelete="CASCADE",
            name="fk_attendance_worker_same_tenant",
        ),
        Index("ix_attendance_logs_tenant_id_worker_open", "tenant_id", "worker_id", "clock_out_time"),
    )


class Order(OrderLifecycleMixin, TenantScopedMixin, Base):
    __tablename__ = "orders"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    table_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    cash_shift_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    client_order_id: Mapped[str | None] = mapped_column(String(96))
    public_session_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    subtotal_amount: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False, default=0)
    tax_stamp_amount: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False, default=0)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False, default=0)
    total_ht: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False, default=0)
    total_tva: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False, default=0)
    total_fodec: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False, default=0)
    total_ttc: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False, default=0)
    is_verified_by_manager: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    verified_by_manager_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    order_status: Mapped[OrderStatus] = mapped_column(
        SAEnum(
            OrderStatus,
            values_callable=lambda values: [item.value for item in values],
            name="order_status",
        ),
        nullable=False,
        default=OrderStatus.PENDING,
    )
    payment_method: Mapped[PaymentMethod] = mapped_column(
        SAEnum(
            PaymentMethod,
            values_callable=lambda values: [item.value for item in values],
            name="payment_method",
        ),
        nullable=False,
        default=PaymentMethod.CASH,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    table: Mapped[RestaurantTable] = relationship()
    items: Mapped[list[OrderItem]] = relationship(back_populates="order", cascade="all, delete-orphan")

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "table_id"],
            ["restaurant_tables.tenant_id", "restaurant_tables.id"],
            ondelete="RESTRICT",
            name="fk_orders_table_same_tenant",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "public_session_id"],
            ["public_order_sessions.tenant_id", "public_order_sessions.id"],
            ondelete="RESTRICT",
            name="fk_orders_public_session_same_tenant",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "verified_by_manager_id"],
            ["tenant_admins.tenant_id", "tenant_admins.id"],
            ondelete="RESTRICT",
            name="fk_orders_verified_manager_same_tenant",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "cash_shift_id"],
            ["cash_shifts.tenant_id", "cash_shifts.id"],
            ondelete="RESTRICT",
            name="fk_orders_cash_shift_same_tenant",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "assigned_server_id"],
            ["workers.tenant_id", "workers.id"],
            ondelete="RESTRICT",
            name="fk_orders_assigned_server_same_tenant",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "last_known_table_id"],
            ["restaurant_tables.tenant_id", "restaurant_tables.id"],
            ondelete="RESTRICT",
            name="fk_orders_last_table_same_tenant",
        ),
        CheckConstraint("subtotal_amount >= 0", name="ck_orders_subtotal_positive"),
        CheckConstraint("tax_stamp_amount >= 0", name="ck_orders_tax_stamp_positive"),
        CheckConstraint("total_amount >= 0", name="ck_orders_total_positive"),
        CheckConstraint("total_ht >= 0", name="ck_orders_total_ht_positive"),
        CheckConstraint("total_tva >= 0", name="ck_orders_total_tva_positive"),
        CheckConstraint("total_fodec >= 0", name="ck_orders_total_fodec_positive"),
        CheckConstraint("total_ttc >= 0", name="ck_orders_total_ttc_positive"),
        CheckConstraint(
            "total_ttc = total_ht + total_tva + total_fodec + tax_stamp_amount",
            name="ck_orders_total_ttc_matches_components",
        ),
        CheckConstraint(
            "total_amount = total_ttc and subtotal_amount = total_ht",
            name="ck_orders_total_matches_subtotal_plus_tax",
        ),
        CheckConstraint(
            "order_status in ('pending_verification', 'pending', 'cooking', 'served', 'paid')",
            name="ck_order_status",
        ),
        CheckConstraint(
            "lifecycle_status in ('pending_verification', 'verified_by_server', 'in_kitchen', "
            "'ready', 'partially_paid', 'completed', 'cancelled')",
            name="ck_orders_lifecycle_status",
        ),
        CheckConstraint("state_version > 0", name="ck_orders_state_version_positive"),
        CheckConstraint("payment_method in ('cash', 'digital')", name="ck_orders_payment_method"),
        UniqueConstraint("tenant_id", "id", name="uq_orders_tenant_id_id"),
        Index("ix_orders_tenant_id_status_created", "tenant_id", "order_status", "created_at"),
        Index("ix_orders_tenant_shift_status", "tenant_id", "cash_shift_id", "order_status"),
        Index(
            "ix_orders_tenant_lifecycle_updated",
            "tenant_id",
            "lifecycle_status",
            "lifecycle_updated_at",
        ),
        Index("ix_orders_tenant_assigned_server", "tenant_id", "assigned_server_id"),
        Index(
            "uq_orders_tenant_tracking_hash",
            "tenant_id",
            "client_tracking_hash",
            unique=True,
            postgresql_where=text("client_tracking_hash IS NOT NULL"),
        ),
        Index(
            "uq_orders_tenant_client_order_id",
            "tenant_id",
            "client_order_id",
            unique=True,
            postgresql_where=client_order_id.is_not(None),
        ),
    )


class OrderItem(TenantScopedMixin, Base):
    __tablename__ = "order_items"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    order_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    menu_item_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    quantity: Mapped[int] = mapped_column(nullable=False)
    unit_price_ht: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    tva_rate: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, default=Decimal("0.0700"))
    fodec_rate: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, default=Decimal("0.0100"))
    special_instructions: Mapped[str | None] = mapped_column(String(500))
    item_status: Mapped[OrderItemStatus] = mapped_column(
        SAEnum(
            OrderItemStatus,
            values_callable=lambda values: [item.value for item in values],
            name="order_item_status",
        ),
        nullable=False,
        default=OrderItemStatus.PENDING,
    )

    order: Mapped[Order] = relationship(back_populates="items")
    menu_item: Mapped[MenuItem] = relationship()

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "order_id"],
            ["orders.tenant_id", "orders.id"],
            ondelete="CASCADE",
            name="fk_order_items_order_same_tenant",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "menu_item_id"],
            ["menu_items.tenant_id", "menu_items.id"],
            ondelete="RESTRICT",
            name="fk_order_items_menu_item_same_tenant",
        ),
        CheckConstraint("quantity > 0", name="ck_order_items_quantity_positive"),
        CheckConstraint("unit_price_ht >= 0", name="ck_order_items_unit_price_ht_positive"),
        CheckConstraint("tva_rate >= 0", name="ck_order_items_tva_rate_positive"),
        CheckConstraint("fodec_rate >= 0", name="ck_order_items_fodec_rate_positive"),
        CheckConstraint(
            "item_status in ('pending', 'cooking', 'served', 'canceled')",
            name="ck_order_items_status",
        ),
        Index("ix_order_items_tenant_id_order_id", "tenant_id", "order_id"),
    )


class StockAdjustment(TenantScopedMixin, Base):
    __tablename__ = "stock_adjustments"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    menu_item_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    quantity_changed: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    reason: Mapped[StockAdjustmentReason] = mapped_column(
        SAEnum(
            StockAdjustmentReason,
            values_callable=lambda values: [item.value for item in values],
            name="stock_adjustment_reason",
        ),
        nullable=False,
    )
    manager_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "menu_item_id"],
            ["menu_items.tenant_id", "menu_items.id"],
            ondelete="RESTRICT",
            name="fk_stock_adjustments_menu_item_same_tenant",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "manager_id"],
            ["tenant_admins.tenant_id", "tenant_admins.id"],
            ondelete="RESTRICT",
            name="fk_stock_adjustments_manager_same_tenant",
        ),
        CheckConstraint("quantity_changed <> 0", name="ck_stock_adjustments_quantity_nonzero"),
        Index("ix_stock_adjustments_tenant_item_created", "tenant_id", "menu_item_id", "created_at"),
    )


class CashShift(TenantScopedMixin, Base):
    __tablename__ = "cash_shifts"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    opening_cash: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    closing_cash_calculated: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    closing_cash_actual: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    shift_status: Mapped[ShiftStatus] = mapped_column(
        SAEnum(
            ShiftStatus,
            values_callable=lambda values: [item.value for item in values],
            name="shift_status",
        ),
        nullable=False,
        default=ShiftStatus.OPEN,
    )
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    z_report_payload: Mapped[str | None] = mapped_column(Text)
    z_report_hash: Mapped[str | None] = mapped_column(String(128))

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["tenant_admins.tenant_id", "tenant_admins.id"],
            ondelete="RESTRICT",
            name="fk_cash_shifts_user_same_tenant",
        ),
        CheckConstraint("opening_cash >= 0", name="ck_cash_shifts_opening_cash_positive"),
        CheckConstraint(
            "closing_cash_calculated IS NULL OR closing_cash_calculated >= 0",
            name="ck_cash_shifts_closing_calculated_positive",
        ),
        CheckConstraint(
            "closing_cash_actual IS NULL OR closing_cash_actual >= 0",
            name="ck_cash_shifts_closing_actual_positive",
        ),
        CheckConstraint("shift_status in ('open', 'closed')", name="ck_cash_shifts_status"),
        CheckConstraint(
            "(shift_status = 'open' AND closed_at IS NULL) OR "
            "(shift_status = 'closed' AND closed_at IS NOT NULL AND "
            "closing_cash_calculated IS NOT NULL AND closing_cash_actual IS NOT NULL AND "
            "z_report_hash IS NOT NULL)",
            name="ck_cash_shifts_closed_report_complete",
        ),
        UniqueConstraint("tenant_id", "id", name="uq_cash_shifts_tenant_id_id"),
        Index(
            "uq_cash_shifts_one_open_per_tenant",
            "tenant_id",
            unique=True,
            postgresql_where=text("shift_status = 'open'"),
        ),
        Index("ix_cash_shifts_tenant_status_opened", "tenant_id", "shift_status", "opened_at"),
    )


class PrintQueue(TenantScopedMixin, Base):
    __tablename__ = "print_queue"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    job_type: Mapped[PrintJobType] = mapped_column(
        SAEnum(
            PrintJobType,
            values_callable=lambda values: [item.value for item in values],
            name="print_job_type",
        ),
        nullable=False,
    )
    binary_payload: Mapped[str] = mapped_column(Text, nullable=False)
    print_status: Mapped[PrintStatus] = mapped_column(
        SAEnum(
            PrintStatus,
            values_callable=lambda values: [item.value for item in values],
            name="print_status",
        ),
        nullable=False,
        default=PrintStatus.PENDING,
    )
    retry_count: Mapped[int] = mapped_column(nullable=False, default=0)
    error_log: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("retry_count >= 0", name="ck_print_queue_retry_count_positive"),
        CheckConstraint("job_type in ('kitchen_order', 'client_receipt')", name="ck_print_queue_job_type"),
        CheckConstraint("print_status in ('pending', 'sent', 'failed')", name="ck_print_queue_status"),
        UniqueConstraint("tenant_id", "id", name="uq_print_queue_tenant_id_id"),
        Index("ix_print_queue_tenant_status_next", "tenant_id", "print_status", "next_attempt_at"),
    )


class PrepaidSubscription(TenantScopedMixin, Base):
    __tablename__ = "prepaid_subscriptions"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    credits_remaining_days: Mapped[int] = mapped_column(nullable=False)
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    hard_lock_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    __table_args__ = (
        CheckConstraint("credits_remaining_days >= 0", name="ck_prepaid_credits_nonnegative"),
        UniqueConstraint("tenant_id", name="uq_prepaid_subscriptions_tenant"),
        UniqueConstraint("tenant_id", "id", name="uq_prepaid_subscriptions_tenant_id_id"),
        Index("ix_prepaid_subscriptions_tenant_active", "tenant_id", "is_active"),
    )


class PublicOrderSession(TenantScopedMixin, Base):
    __tablename__ = "public_order_sessions"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    table_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    session_token_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    client_fingerprint_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    order_count: Mapped[int] = mapped_column(nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(nullable=False, default=0)
    is_revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "table_id"],
            ["restaurant_tables.tenant_id", "restaurant_tables.id"],
            ondelete="CASCADE",
            name="fk_public_order_sessions_table_same_tenant",
        ),
        UniqueConstraint("tenant_id", "id", name="uq_public_order_sessions_tenant_id_id"),
        UniqueConstraint("tenant_id", "session_token_hash", name="uq_public_order_sessions_token_hash"),
        Index("ix_public_order_sessions_tenant_table", "tenant_id", "table_id"),
    )


class ManagerOverride(TenantScopedMixin, Base):
    __tablename__ = "manager_overrides"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    worker_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    manager_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    attendance_log_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    severity: Mapped[str] = mapped_column(String(24), nullable=False, default="severe")
    device_signature: Mapped[str | None] = mapped_column(String(255))
    suspicious_device_flags: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "worker_id"],
            ["workers.tenant_id", "workers.id"],
            ondelete="CASCADE",
            name="fk_manager_overrides_worker_same_tenant",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "manager_id"],
            ["tenant_admins.tenant_id", "tenant_admins.id"],
            ondelete="RESTRICT",
            name="fk_manager_overrides_manager_same_tenant",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "attendance_log_id"],
            ["attendance_logs.tenant_id", "attendance_logs.id"],
            ondelete="CASCADE",
            name="fk_manager_overrides_attendance_same_tenant",
        ),
        Index("ix_manager_overrides_tenant_worker_created", "tenant_id", "worker_id", "created_at"),
    )
