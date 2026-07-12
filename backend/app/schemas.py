from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


class AdminLoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class WorkerLoginRequest(BaseModel):
    worker_id: UUID
    pin_code: str = Field(min_length=4, max_length=32)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class TableCreateRequest(BaseModel):
    table_number: str = Field(min_length=1, max_length=32)
    has_power_outlet: bool = False
    is_quiet_zone: bool = False
    is_screen_view: bool = False


class TableCreateResponse(BaseModel):
    id: UUID
    table_number: str
    qr_code_secure_token: str
    qr_path: str
    has_power_outlet: bool
    is_quiet_zone: bool
    is_screen_view: bool
    minimum_spend_amount: Decimal


class MenuItemPublic(BaseModel):
    id: UUID
    category_id: UUID
    name: str
    description: str | None
    price: Decimal
    dynamic_price: Decimal | None = None
    promo_label: str | None = None
    stock_quantity: int
    is_available: bool

    model_config = ConfigDict(from_attributes=True)


class MenuCategoryPublic(BaseModel):
    id: UUID
    name: str
    description: str | None
    sort_order: int

    model_config = ConfigDict(from_attributes=True)


class MenuCategoryCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=300)
    sort_order: int | None = Field(default=None, ge=0)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("Category name cannot be blank.")
        return normalized

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        normalized = value.strip() if value else None
        return normalized or None


class MenuCategoryUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=300)
    sort_order: int | None = Field(default=None, ge=0)
    is_active: bool | None = None

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("Category name cannot be blank.")
        return normalized

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        normalized = value.strip() if value else None
        return normalized or None

    @model_validator(mode="after")
    def require_change(self) -> MenuCategoryUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("At least one category field must be supplied.")
        for field in ("name", "sort_order", "is_active"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null.")
        return self


class MenuCategoryResponse(BaseModel):
    id: UUID
    name: str
    description: str | None
    sort_order: int
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class MenuItemCreateRequest(BaseModel):
    category_id: UUID
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=700)
    price: Decimal = Field(ge=Decimal("0.000"), max_digits=10, decimal_places=3)
    vat_rate: Decimal = Field(
        default=Decimal("0.0700"), ge=Decimal("0"), le=Decimal("1"), max_digits=5, decimal_places=4
    )
    stock_quantity: int = Field(default=0, ge=0, le=1_000_000)
    low_stock_threshold: int = Field(default=5, ge=0, le=1_000_000)
    sort_order: int | None = Field(default=None, ge=0)
    is_available: bool = True

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("Menu item name cannot be blank.")
        return normalized

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        normalized = value.strip() if value else None
        return normalized or None


class MenuItemUpdateRequest(BaseModel):
    category_id: UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=700)
    price: Decimal | None = Field(default=None, ge=Decimal("0.000"), max_digits=10, decimal_places=3)
    vat_rate: Decimal | None = Field(
        default=None, ge=Decimal("0"), le=Decimal("1"), max_digits=5, decimal_places=4
    )
    stock_quantity: int | None = Field(default=None, ge=0, le=1_000_000)
    low_stock_threshold: int | None = Field(default=None, ge=0, le=1_000_000)
    sort_order: int | None = Field(default=None, ge=0)
    is_available: bool | None = None

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("Menu item name cannot be blank.")
        return normalized

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        normalized = value.strip() if value else None
        return normalized or None

    @model_validator(mode="after")
    def require_change(self) -> MenuItemUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("At least one menu item field must be supplied.")
        required_fields = (
            "category_id",
            "name",
            "price",
            "vat_rate",
            "stock_quantity",
            "low_stock_threshold",
            "sort_order",
            "is_available",
        )
        for field in required_fields:
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null.")
        return self


class MenuItemManagementResponse(BaseModel):
    id: UUID
    category_id: UUID
    name: str
    description: str | None
    price: Decimal
    vat_rate: Decimal
    stock_quantity: int
    low_stock_threshold: int
    sort_order: int
    is_available: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class VenueMenuPreferencesResponse(BaseModel):
    business_name: str
    currency_code: Literal["TND"] = "TND"
    price_scale: int = 3
    default_vat_rate: Decimal = Decimal("0.0700")
    default_fodec_rate: Decimal = Decimal("0.0100")
    tax_stamp_amount: Decimal = Decimal("1.000")
    wifi_ssid: str | None
    wifi_password: str | None


class MenuConfigResponse(BaseModel):
    menu_version: int
    categories: list[MenuCategoryResponse]
    items: list[MenuItemManagementResponse]
    preferences: VenueMenuPreferencesResponse


class RecommendedPairingResponse(BaseModel):
    source_item_id: UUID
    paired_item_id: UUID
    label: str = Field(min_length=1, max_length=220)
    confidence: float = Field(ge=0, le=1)


class PublicMenuResponse(BaseModel):
    table_id: UUID
    tenant_name: str
    table_number: str
    menu_version: int
    wifi_ssid: str | None
    wifi_password: str | None
    has_power_outlet: bool
    is_quiet_zone: bool
    minimum_spend_amount: Decimal
    promo_banner: str | None = None
    recommended_pairings: list[RecommendedPairingResponse] = Field(default_factory=list)
    categories: list[MenuCategoryPublic]
    items: list[MenuItemPublic]


class PublicOrderSessionRequest(BaseModel):
    qr_token: str = Field(min_length=16, max_length=128)
    client_fingerprint: str = Field(min_length=8, max_length=256)


class PublicOrderSessionResponse(BaseModel):
    session_token: str
    expires_at: datetime
    max_orders_per_session: int


class PublicOrderLineRequest(BaseModel):
    menu_item_id: UUID
    quantity: int = Field(gt=0, le=99)
    special_instructions: str | None = Field(default=None, max_length=500)


class PublicOrderCreateRequest(BaseModel):
    qr_token: str = Field(min_length=16, max_length=128)
    client_session_token: str = Field(min_length=32, max_length=256)
    client_order_id: str | None = Field(default=None, min_length=8, max_length=96)
    items: list[PublicOrderLineRequest] = Field(min_length=1, max_length=50)


class PublicOrderLineResponse(BaseModel):
    id: UUID
    menu_item_id: UUID
    name: str
    quantity: int
    unit_price_ht: Decimal
    tva_rate: Decimal
    fodec_rate: Decimal
    item_status: str
    special_instructions: str | None
    line_total_ht: Decimal
    line_total_tva: Decimal
    line_total_fodec: Decimal
    line_total_ttc: Decimal


class PublicOrderResponse(BaseModel):
    id: UUID
    client_order_id: str | None
    table_number: str
    order_status: str
    is_verified_by_manager: bool
    total_ht: Decimal
    total_tva: Decimal
    total_fodec: Decimal
    tax_stamp_amount: Decimal
    total_ttc: Decimal
    subtotal_amount: Decimal
    total_amount: Decimal
    created_at: datetime
    items: list[PublicOrderLineResponse]


class WorkflowClientSubmitRequest(BaseModel):
    table_number: str = Field(min_length=1, max_length=32)
    qr_token: str = Field(min_length=16, max_length=128)
    client_session_token: str = Field(min_length=32, max_length=256)
    client_mutation_id: str = Field(min_length=8, max_length=96)
    client_fingerprint: str = Field(min_length=8, max_length=256)
    items: list[PublicOrderLineRequest] = Field(min_length=1, max_length=50)


class WorkflowOrderResponse(BaseModel):
    id: UUID
    tracking_hash: str
    lifecycle_status: Literal[
        "pending_verification",
        "verified_by_server",
        "in_kitchen",
        "ready",
        "partially_paid",
        "completed",
        "cancelled",
    ]
    legacy_order_status: str
    table_id: UUID
    table_number: str
    last_known_table_id: UUID | None
    assigned_server_id: UUID | None
    state_version: int
    total_ht: Decimal
    total_tva: Decimal
    total_fodec: Decimal
    tax_stamp_amount: Decimal
    total_ttc: Decimal
    amount_paid: Decimal
    amount_outstanding: Decimal
    modification_flags: list[dict[str, Any]]
    table_transfer_log: list[dict[str, Any]]
    sub_invoices: list[dict[str, Any]]
    created_at: datetime
    updated_at: datetime
    items: list[PublicOrderLineResponse]


class WorkflowVerifyResponse(BaseModel):
    order: WorkflowOrderResponse
    kitchen_event: dict[str, bool | str]
    print_queue_id: UUID | None


class WorkflowTransferRequest(BaseModel):
    target_table_id: UUID
    expected_state_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=300)


class WorkflowPaymentRequest(BaseModel):
    amount_ttc: Decimal = Field(gt=Decimal("0.000"), max_digits=10, decimal_places=3)
    received_amount: Decimal | None = Field(
        default=None, gt=Decimal("0.000"), max_digits=10, decimal_places=3
    )
    payment_method: Literal["cash", "digital"]
    selected_order_item_ids: list[UUID] = Field(default_factory=list, max_length=50)
    expected_state_version: int = Field(ge=1)


class WorkflowPaymentResponse(BaseModel):
    order: WorkflowOrderResponse
    sub_invoice: dict[str, Any]
    change_due: Decimal


class WorkflowStreamPayload(BaseModel):
    generated_at: datetime
    tenant_id: UUID
    orders: list[WorkflowOrderResponse]


class OrderVerifyResponse(BaseModel):
    order: PublicOrderResponse
    kitchen_event: dict[str, str | bool]


class OrderItemMutation(BaseModel):
    action: Literal["set_quantity", "cancel", "swap"]
    order_item_id: UUID
    quantity: int | None = Field(default=None, ge=0, le=99)
    replacement_menu_item_id: UUID | None = None


class OrderItemsPatchRequest(BaseModel):
    mutations: list[OrderItemMutation] = Field(min_length=1, max_length=30)


class WorkflowModifyRequest(OrderItemsPatchRequest):
    expected_state_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=300)


class SplitAllocationLine(BaseModel):
    order_item_id: UUID
    quantity: int = Field(gt=0, le=99)


class SplitInvoiceRequest(BaseModel):
    invoices: list[list[SplitAllocationLine]] = Field(min_length=2, max_length=12)


class SplitInvoiceLineResponse(BaseModel):
    order_item_id: UUID
    name: str
    quantity: int
    total_ht: Decimal


class SplitInvoiceResponse(BaseModel):
    invoice_number: int
    lines: list[SplitInvoiceLineResponse]
    total_ht: Decimal
    total_tva: Decimal
    total_fodec: Decimal
    tax_stamp_amount: Decimal
    total_ttc: Decimal


class SplitInvoiceSummaryResponse(BaseModel):
    order_id: UUID
    invoices: list[SplitInvoiceResponse]
    control_total_ht: Decimal
    control_total_tva: Decimal
    control_total_fodec: Decimal
    control_total_ttc: Decimal


class StockUpdateRequest(BaseModel):
    stock_quantity: int = Field(ge=0)
    is_available: bool | None = None


class StockItemResponse(BaseModel):
    id: UUID
    name: str
    stock_quantity: int
    is_available: bool

    model_config = ConfigDict(from_attributes=True)


class WorkerClockInRequest(BaseModel):
    worker_id: UUID
    pin_code: str = Field(min_length=4, max_length=12)
    current_lat: float = Field(ge=-90, le=90)
    current_long: float = Field(ge=-180, le=180)
    connected_bssid: str = Field(min_length=11, max_length=32)
    gateway_public_ip: str = Field(min_length=7, max_length=64)


class WorkerClockInResponse(BaseModel):
    attendance_log_id: UUID
    worker_id: UUID
    is_valid_gps: bool
    is_manual_override: bool = False
    distance_meters: float
    clock_in_time: datetime


class ManagerOverrideClockInRequest(BaseModel):
    worker_id: UUID
    current_lat: float = Field(ge=-90, le=90)
    current_long: float = Field(ge=-180, le=180)
    reason: str = Field(min_length=12, max_length=500)
    device_signature: str | None = Field(default=None, max_length=255)


class ActiveStaffResponse(BaseModel):
    worker_id: UUID
    full_name: str
    assigned_role: str
    clock_in_time: datetime


class RevenuePoint(BaseModel):
    period_start: datetime
    revenue: Decimal


class CashShiftOpenRequest(BaseModel):
    opening_cash: Decimal = Field(ge=Decimal("0.000"))


class CashShiftResponse(BaseModel):
    id: UUID
    user_id: UUID
    opening_cash: Decimal
    closing_cash_calculated: Decimal | None
    closing_cash_actual: Decimal | None
    shift_status: str
    opened_at: datetime
    closed_at: datetime | None
    z_report_hash: str | None


class CashShiftCloseRequest(BaseModel):
    closing_cash_actual: Decimal = Field(ge=Decimal("0.000"))


class CashShiftCloseResponse(BaseModel):
    shift: CashShiftResponse
    cash_sales_total: Decimal
    digital_sales_total: Decimal
    expected_closing_cash: Decimal
    discrepancy: Decimal
    z_report_payload: dict[str, str | int]


class ActiveShiftSnapshotResponse(BaseModel):
    shift: CashShiftResponse
    cash_sales_total: Decimal
    digital_sales_total: Decimal
    expected_closing_cash: Decimal


class ReceiptQueueResponse(BaseModel):
    print_queue_id: UUID
    print_status: str
    job_type: str


class PrintJobResponse(BaseModel):
    id: UUID
    job_type: str
    binary_payload: str
    retry_count: int
    created_at: datetime


class PrintPollResponse(BaseModel):
    jobs: list[PrintJobResponse]


class PrintFailureRequest(BaseModel):
    error_log: str = Field(min_length=1, max_length=2000)


class TableAlertCreateRequest(BaseModel):
    alert_type: Literal[
        "call_waiter",
        "request_bill",
        "request_charger_ios",
        "request_charger_android",
    ]
    client_session_token: str = Field(min_length=32, max_length=256)
    client_fingerprint: str = Field(min_length=8, max_length=256)


class TableAlertResponse(BaseModel):
    id: UUID
    table_id: UUID
    table_number: str
    alert_type: str
    status: str
    created_at: datetime


class ParkingAlertCreateRequest(BaseModel):
    alert_type: Literal["chingal_approaching", "blocking_car"]
    message: str = Field(min_length=4, max_length=700)
    connected_bssid: str | None = Field(default=None, min_length=11, max_length=32)
    gateway_public_ip: str | None = Field(default=None, min_length=7, max_length=64)


class ParkingAlertResponse(BaseModel):
    id: UUID
    alert_type: str
    message: str
    created_at: datetime


class AlertStreamPayload(BaseModel):
    generated_at: datetime
    tenant_id: UUID
    menu_version: int
    table_alerts: list[TableAlertResponse]
    parking_alerts: list[ParkingAlertResponse]


class KitchenOrderItem(BaseModel):
    id: UUID
    name: str
    quantity: int
    item_status: str
    special_instructions: str | None


class KitchenOrderEvent(BaseModel):
    id: UUID
    table_number: str
    order_status: str
    lifecycle_status: str
    elapsed_seconds: int
    urgency: Literal["green", "amber", "red"]
    flash: bool
    audio: dict[str, str | bool]
    modification_callouts: list[dict[str, Any]] = Field(default_factory=list)
    items: list[KitchenOrderItem]


class KitchenStreamPayload(BaseModel):
    generated_at: datetime
    tenant_id: UUID
    orders: list[KitchenOrderEvent]


class AiGrowthInsightResponse(BaseModel):
    id: UUID
    insight_type: Literal["dynamic_pricing_event", "inventory_liquidation", "smart_upsell"]
    trigger_context: dict[str, Any]
    recommended_action: str
    potential_revenue_gain: Decimal
    status: Literal["pending", "applied", "dismissed"]
    created_at: datetime
    applied_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class ServiceTableStatusResponse(BaseModel):
    id: UUID
    table_number: str
    status: Literal["vacant", "active", "bill_requested", "emergency_call"]
    active_order_count: int = Field(ge=0)
    oldest_order_seconds: int | None = Field(default=None, ge=0)
    active_order_id: UUID | None = None
    lifecycle_status: str | None = None
    assigned_server_id: UUID | None = None
    claimed_by_me: bool = False
    state_version: int | None = Field(default=None, ge=1)
