#!/usr/bin/env python3
"""Standalone weekend-rush field simulation for the Restaurant SaaS platform.

This harness intentionally uses only the Python standard library. It validates the
real PostgreSQL/FastAPI/IndexedDB source contracts, then executes the same business
invariants against a serializable, tenant-isolated in-memory ledger. It is designed
for workstations where PostgreSQL and Docker are unavailable.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
from dataclasses import dataclass, fields
from datetime import UTC, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import os
from pathlib import Path
import secrets
import sys
import time
import traceback
from typing import Any, AsyncIterator, ClassVar
from unittest.mock import patch
from uuid import UUID, uuid4


ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "backend" / "app" / "db" / "schema.sql"
INSIGHTS_ROUTER_PATH = ROOT / "backend" / "app" / "routers" / "insights.py"
ORDERS_ROUTER_PATH = ROOT / "backend" / "app" / "routers" / "orders.py"
TABLES_ROUTER_PATH = ROOT / "backend" / "app" / "routers" / "tables.py"
OFFLINE_ORDERS_PATH = ROOT / "frontend" / "src" / "lib" / "offlineOrders.ts"

MONEY_QUANTUM = Decimal("0.001")
TVA_RATE = Decimal("0.0700")
FODEC_RATE = Decimal("0.0100")
TIMBRE_FISCAL = Decimal("1.000")
FLASH_DISCOUNT = Decimal("0.20")
RUSH_MINIMUM = Decimal("5.000")

TENANT_TABLES = (
    "tenant_admins",
    "cash_shifts",
    "prepaid_subscriptions",
    "restaurant_tables",
    "table_alerts",
    "parking_alerts",
    "menu_items",
    "ai_growth_insights",
    "event_calendars",
    "workers",
    "attendance_logs",
    "public_order_sessions",
    "orders",
    "order_items",
    "stock_adjustments",
    "manager_overrides",
    "print_queue",
)


class Color:
    enabled = os.getenv("NO_COLOR") is None
    RESET = "\033[0m" if enabled else ""
    BOLD = "\033[1m" if enabled else ""
    CYAN = "\033[96m" if enabled else ""
    GREEN = "\033[92m" if enabled else ""
    YELLOW = "\033[93m" if enabled else ""
    RED = "\033[91m" if enabled else ""
    MAGENTA = "\033[95m" if enabled else ""
    DIM = "\033[2m" if enabled else ""


def money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def utc_now() -> datetime:
    return datetime.now(UTC)


def stable_token(*parts: object) -> str:
    material = ":".join(str(part) for part in parts)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def assert_equal(actual: object, expected: object, message: str) -> None:
    if actual != expected:
        raise AssertionError(f"{message}: expected {expected!r}, got {actual!r}")


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


class TenantIsolationError(PermissionError):
    pass


class NetworkUnavailable(ConnectionError):
    pass


class DomainValidationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class TenantContext:
    tenant_id: UUID
    slug: str


@dataclass(slots=True)
class TenantConfig:
    id: UUID
    business_name: str
    slug: str
    router_bssid: str
    config_generation: int = 0
    config_token: str = ""


@dataclass(slots=True)
class RestaurantTable:
    id: UUID
    tenant_id: UUID
    table_number: str
    is_screen_view: bool
    minimum_spend_amount: Decimal = Decimal("0.000")
    minimum_spend_expires_at: datetime | None = None


@dataclass(slots=True)
class EventCalendar:
    id: UUID
    tenant_id: UUID
    event_name: str
    event_time: datetime
    base_multiplier: Decimal = Decimal("1.00")


@dataclass(slots=True)
class MenuItem:
    id: UUID
    tenant_id: UUID
    name: str
    price: Decimal
    stock_quantity: int
    units_sold_48h: int
    dynamic_price: Decimal | None = None
    promo_label: str | None = None
    promo_expires_at: datetime | None = None

    def effective_price(self, now: datetime) -> Decimal:
        if self.dynamic_price is not None and self.promo_expires_at:
            if self.promo_expires_at > now:
                return self.dynamic_price
        return self.price


@dataclass(slots=True)
class GrowthInsight:
    id: UUID
    tenant_id: UUID
    insight_type: str
    trigger_context: dict[str, Any]
    recommended_action: str
    potential_revenue_gain: Decimal
    status: str = "pending"
    mutation_count: int = 0
    applied_at: datetime | None = None


@dataclass(slots=True)
class ClientSession:
    id: UUID
    tenant_id: UUID
    table_id: UUID
    token: str
    config_token: str
    issued_at: datetime


@dataclass(slots=True)
class OrderItem:
    id: UUID
    tenant_id: UUID
    order_id: UUID
    menu_item_id: UUID
    name: str
    quantity: int
    unit_price_ht: Decimal
    item_status: str = "pending"
    special_instructions: str | None = None


@dataclass(slots=True)
class Order:
    id: UUID
    tenant_id: UUID
    table_id: UUID
    client_order_id: str
    total_ht: Decimal
    total_tva: Decimal
    total_fodec: Decimal
    tax_stamp_amount: Decimal
    total_ttc: Decimal
    status: str
    verified: bool
    created_at: datetime


@dataclass(slots=True)
class PrintJob:
    id: UUID
    tenant_id: UUID
    order_id: UUID
    sequence: int
    created_ns: int
    job_type: str
    payload: str
    status: str = "pending"


@dataclass(frozen=True, slots=True)
class ParkingAlert:
    id: UUID
    tenant_id: UUID
    alert_type: str
    message: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class OfflineMutation:
    id: str
    tenant_id: UUID
    order_id: UUID
    mutation_type: str
    payload: dict[str, Any]
    queued_at: datetime
    synced_offline: bool = False


@dataclass(frozen=True, slots=True)
class HttpResult:
    status_code: int
    body: Any


@dataclass(frozen=True, slots=True)
class SyncReport:
    applied: int
    duplicate_acks: int
    failed: int


class MemoryLedger:
    """Serializable in-memory ledger with rollback and explicit tenant checks."""

    STATE_FIELDS: ClassVar[tuple[str, ...]] = (
        "tenants",
        "tables",
        "events",
        "menu_items",
        "insights",
        "sessions",
        "orders",
        "order_items",
        "print_queue",
        "parking_alerts",
        "applied_mutation_ids",
        "client_order_index",
        "print_sequence",
        "last_print_ns",
    )

    def __init__(self) -> None:
        self.tenants: dict[UUID, TenantConfig] = {}
        self.tables: dict[UUID, RestaurantTable] = {}
        self.events: dict[UUID, EventCalendar] = {}
        self.menu_items: dict[UUID, MenuItem] = {}
        self.insights: dict[UUID, GrowthInsight] = {}
        self.sessions: dict[str, ClientSession] = {}
        self.orders: dict[UUID, Order] = {}
        self.order_items: dict[UUID, OrderItem] = {}
        self.print_queue: list[PrintJob] = []
        self.parking_alerts: list[ParkingAlert] = []
        self.applied_mutation_ids: set[str] = set()
        self.client_order_index: dict[tuple[UUID, str], UUID] = {}
        self.print_sequence = 0
        self.last_print_ns = 0
        self._tenant_locks: dict[UUID, asyncio.Lock] = {}

    def _snapshot(self) -> dict[str, Any]:
        return {name: deepcopy(getattr(self, name)) for name in self.STATE_FIELDS}

    def _restore(self, snapshot: dict[str, Any]) -> None:
        for name, value in snapshot.items():
            setattr(self, name, value)

    @asynccontextmanager
    async def transaction(self, tenant_id: UUID) -> AsyncIterator[None]:
        lock = self._tenant_locks.setdefault(tenant_id, asyncio.Lock())
        async with lock:
            snapshot = self._snapshot()
            try:
                yield
            except BaseException:
                self._restore(snapshot)
                raise

    @staticmethod
    def assert_tenant(context: TenantContext, entity: object) -> None:
        entity_tenant_id = getattr(entity, "tenant_id", None)
        if entity_tenant_id != context.tenant_id:
            raise TenantIsolationError("Cross-tenant access was blocked by the memory RLS guard.")

    def tenant(self, context: TenantContext) -> TenantConfig:
        tenant = self.tenants.get(context.tenant_id)
        if tenant is None or tenant.slug != context.slug:
            raise TenantIsolationError("Tenant context is invalid.")
        return tenant

    def tenant_tables(self, context: TenantContext) -> list[RestaurantTable]:
        self.tenant(context)
        return [table for table in self.tables.values() if table.tenant_id == context.tenant_id]

    def tenant_menu_items(self, context: TenantContext) -> list[MenuItem]:
        self.tenant(context)
        return [item for item in self.menu_items.values() if item.tenant_id == context.tenant_id]

    def get_table(self, context: TenantContext, table_id: UUID) -> RestaurantTable:
        table = self.tables.get(table_id)
        if table is None:
            raise DomainValidationError("Table not found.")
        self.assert_tenant(context, table)
        return table

    def get_menu_item(self, context: TenantContext, item_id: UUID) -> MenuItem:
        item = self.menu_items.get(item_id)
        if item is None:
            raise DomainValidationError("Menu item not found.")
        self.assert_tenant(context, item)
        return item

    def get_order(self, context: TenantContext, order_id: UUID) -> Order:
        order = self.orders.get(order_id)
        if order is None:
            raise DomainValidationError("Order not found.")
        self.assert_tenant(context, order)
        return order

    def bump_configuration(self, context: TenantContext, reason: str) -> str:
        tenant = self.tenant(context)
        tenant.config_generation += 1
        tenant.config_token = stable_token(
            tenant.id,
            tenant.config_generation,
            reason,
        )
        return tenant.config_token


class TenantEventBus:
    """Tenant-scoped SSE analogue using one asyncio queue per active client."""

    def __init__(self) -> None:
        self._subscribers: dict[UUID, dict[str, asyncio.Queue[dict[str, Any]]]] = {}
        self._lock = asyncio.Lock()

    async def subscribe(self, tenant_id: UUID, client_token: str) -> asyncio.Queue[dict[str, Any]]:
        async with self._lock:
            tenant_subscribers = self._subscribers.setdefault(tenant_id, {})
            queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=8)
            tenant_subscribers[client_token] = queue
            return queue

    async def broadcast(self, alert: ParkingAlert) -> int:
        payload = {
            "event": "tenant-alerts",
            "tenant_id": str(alert.tenant_id),
            "parking_alert": {
                "id": str(alert.id),
                "alert_type": alert.alert_type,
                "message": alert.message,
                "created_at": alert.created_at.isoformat(),
                "animation": "parking-flash",
            },
        }
        async with self._lock:
            queues = list(self._subscribers.get(alert.tenant_id, {}).values())
            for queue in queues:
                queue.put_nowait(deepcopy(payload))
            return len(queues)


class UltraApi:
    """HTTP-shaped service simulator preserving production transactional semantics."""

    def __init__(self, ledger: MemoryLedger, event_bus: TenantEventBus) -> None:
        self.ledger = ledger
        self.event_bus = event_bus
        self.network_online = True

    def _require_network(self) -> None:
        if not self.network_online:
            raise NetworkUnavailable("Simulated API transport is offline.")

    @staticmethod
    def _insight_body(insight: GrowthInsight, config_token: str) -> dict[str, Any]:
        return {
            "id": str(insight.id),
            "insight_type": insight.insight_type,
            "trigger_context": deepcopy(insight.trigger_context),
            "recommended_action": insight.recommended_action,
            "potential_revenue_gain": str(insight.potential_revenue_gain),
            "status": insight.status,
            "mutation_count": insight.mutation_count,
            "config_token": config_token,
        }

    def _find_insight(self, tenant_id: UUID, dedupe_key: str) -> GrowthInsight | None:
        return next(
            (
                insight
                for insight in self.ledger.insights.values()
                if insight.tenant_id == tenant_id
                and insight.trigger_context.get("dedupe_key") == dedupe_key
            ),
            None,
        )

    async def get_active_insights(self, context: TenantContext) -> HttpResult:
        self._require_network()
        async with self.ledger.transaction(context.tenant_id):
            tenant = self.ledger.tenant(context)
            now = utc_now()
            upcoming_events = sorted(
                (
                    event
                    for event in self.ledger.events.values()
                    if event.tenant_id == context.tenant_id
                    and now <= event.event_time <= now + timedelta(hours=4)
                ),
                key=lambda event: event.event_time,
            )
            if upcoming_events:
                event = upcoming_events[0]
                tables = self.ledger.tenant_tables(context)
                screen_tables = [table for table in tables if table.is_screen_view]
                targets = screen_tables or tables
                dedupe_key = f"event:{event.id}:rush-v1"
                if targets and self._find_insight(context.tenant_id, dedupe_key) is None:
                    gain = money(
                        Decimal(len(targets))
                        * RUSH_MINIMUM
                        * event.base_multiplier
                        * Decimal("3")
                    )
                    insight = GrowthInsight(
                        id=uuid4(),
                        tenant_id=context.tenant_id,
                        insight_type="dynamic_pricing_event",
                        trigger_context={
                            "dedupe_key": dedupe_key,
                            "event_id": str(event.id),
                            "event_name": event.event_name,
                            "table_ids": [str(table.id) for table in targets],
                            "minimum_spend_amount": str(RUSH_MINIMUM),
                            "minimum_spend_expires_at": (
                                event.event_time + timedelta(hours=4)
                            ).isoformat(),
                        },
                        recommended_action=(
                            "+5 TND Dynamic Pricing Spend Surcharge - "
                            f"activate Forfait Rush for {event.event_name}."
                        ),
                        potential_revenue_gain=gain,
                    )
                    self.ledger.insights[insight.id] = insight

            for item in self.ledger.tenant_menu_items(context):
                if item.stock_quantity < 8 or item.units_sold_48h > 2:
                    continue
                dedupe_key = f"liquidation:{item.id}:{now.date().isoformat()}"
                if self._find_insight(context.tenant_id, dedupe_key) is not None:
                    continue
                promo_price = money(item.price * (Decimal("1") - FLASH_DISCOUNT))
                insight = GrowthInsight(
                    id=uuid4(),
                    tenant_id=context.tenant_id,
                    insight_type="inventory_liquidation",
                    trigger_context={
                        "dedupe_key": dedupe_key,
                        "menu_item_id": str(item.id),
                        "menu_item_name": item.name,
                        "promo_price": str(promo_price),
                        "promo_duration_hours": 6,
                        "discount_percent": 20,
                    },
                    recommended_action=f"-20% Flash Promo for low-velocity item {item.name}.",
                    potential_revenue_gain=money(
                        promo_price * Decimal(min(item.stock_quantity, 6))
                    ),
                )
                self.ledger.insights[insight.id] = insight

            active = sorted(
                (
                    insight
                    for insight in self.ledger.insights.values()
                    if insight.tenant_id == context.tenant_id and insight.status == "pending"
                ),
                key=lambda insight: (-insight.potential_revenue_gain, str(insight.id)),
            )
            return HttpResult(
                200,
                [self._insight_body(insight, tenant.config_token) for insight in active],
            )

    async def apply_insight(self, context: TenantContext, insight_id: UUID) -> HttpResult:
        self._require_network()
        async with self.ledger.transaction(context.tenant_id):
            insight = self.ledger.insights.get(insight_id)
            if insight is None or insight.tenant_id != context.tenant_id:
                return HttpResult(404, {"detail": "Insight not found."})
            tenant = self.ledger.tenant(context)
            if insight.status == "applied":
                return HttpResult(200, self._insight_body(insight, tenant.config_token))
            if insight.status != "pending":
                return HttpResult(409, {"detail": "Insight is not applicable."})

            await asyncio.sleep(0)
            now = utc_now()
            if insight.insight_type == "dynamic_pricing_event":
                expires_at = datetime.fromisoformat(
                    str(insight.trigger_context["minimum_spend_expires_at"])
                )
                if expires_at <= now:
                    return HttpResult(409, {"detail": "Rush recommendation expired."})
                for raw_table_id in insight.trigger_context["table_ids"]:
                    table = self.ledger.get_table(context, UUID(str(raw_table_id)))
                    table.minimum_spend_amount = max(
                        table.minimum_spend_amount,
                        Decimal(str(insight.trigger_context["minimum_spend_amount"])),
                    )
                    table.minimum_spend_expires_at = expires_at
            elif insight.insight_type == "inventory_liquidation":
                item = self.ledger.get_menu_item(
                    context,
                    UUID(str(insight.trigger_context["menu_item_id"])),
                )
                item.dynamic_price = Decimal(str(insight.trigger_context["promo_price"]))
                item.promo_label = f"Happy Hour -20% sur {item.name}"
                item.promo_expires_at = now + timedelta(
                    hours=int(insight.trigger_context["promo_duration_hours"])
                )
            else:
                return HttpResult(422, {"detail": "Unsupported insight type."})

            insight.status = "applied"
            insight.applied_at = now
            insight.mutation_count += 1
            config_token = self.ledger.bump_configuration(
                context,
                f"apply:{insight.id}",
            )
            return HttpResult(200, self._insight_body(insight, config_token))

    async def get_table_status_matrix(
        self,
        context: TenantContext,
        connected_bssid: str,
    ) -> HttpResult:
        self._require_network()
        tenant = self.ledger.tenant(context)

        def normalize(value: str) -> str:
            return value.strip().lower().replace("-", ":")

        if normalize(connected_bssid) != normalize(tenant.router_bssid):
            return HttpResult(
                403,
                {
                    "detail": "Venue Wi-Fi fingerprint validation failed.",
                    "lockout": True,
                },
            )

        active_table_ids = {
            order.table_id
            for order in self.ledger.orders.values()
            if order.tenant_id == context.tenant_id and order.status != "paid"
        }
        rows = [
            {
                "id": str(table.id),
                "table_number": table.table_number,
                "status": "active" if table.id in active_table_ids else "vacant",
            }
            for table in sorted(
                self.ledger.tenant_tables(context),
                key=lambda table: int(table.table_number),
            )
        ]
        return HttpResult(200, rows)

    async def issue_client_session(
        self,
        context: TenantContext,
        table_id: UUID,
    ) -> ClientSession:
        self._require_network()
        async with self.ledger.transaction(context.tenant_id):
            self.ledger.get_table(context, table_id)
            tenant = self.ledger.tenant(context)
            token = secrets.token_urlsafe(32)
            session = ClientSession(
                id=uuid4(),
                tenant_id=context.tenant_id,
                table_id=table_id,
                token=token,
                config_token=tenant.config_token,
                issued_at=utc_now(),
            )
            self.ledger.sessions[token] = session
            return deepcopy(session)

    async def broadcast_parking_alert(
        self,
        context: TenantContext,
        message: str,
    ) -> HttpResult:
        self._require_network()
        async with self.ledger.transaction(context.tenant_id):
            self.ledger.tenant(context)
            alert = ParkingAlert(
                id=uuid4(),
                tenant_id=context.tenant_id,
                alert_type="chingal_approaching",
                message=message,
                created_at=utc_now(),
            )
            self.ledger.parking_alerts.append(alert)
        delivered = await self.event_bus.broadcast(alert)
        return HttpResult(
            200,
            {
                "id": str(alert.id),
                "alert_type": alert.alert_type,
                "delivered_clients": delivered,
            },
        )

    async def place_order(
        self,
        context: TenantContext,
        session_token: str,
        client_order_id: str,
        requested_items: list[tuple[UUID, int]],
    ) -> HttpResult:
        self._require_network()
        async with self.ledger.transaction(context.tenant_id):
            session = self.ledger.sessions.get(session_token)
            if session is None or session.tenant_id != context.tenant_id:
                return HttpResult(401, {"detail": "Invalid public order session."})
            existing_id = self.ledger.client_order_index.get(
                (context.tenant_id, client_order_id)
            )
            if existing_id is not None:
                existing = self.ledger.get_order(context, existing_id)
                return HttpResult(200, self._order_body(existing, duplicate=True))

            table = self.ledger.get_table(context, session.table_id)
            if not requested_items:
                return HttpResult(422, {"detail": "Order requires at least one item."})

            now = utc_now()
            order_id = uuid4()
            lines: list[OrderItem] = []
            total_ht = Decimal("0.000")
            for menu_item_id, quantity in requested_items:
                if quantity <= 0:
                    raise DomainValidationError("Order quantity must be positive.")
                item = self.ledger.get_menu_item(context, menu_item_id)
                if item.stock_quantity < quantity:
                    return HttpResult(422, {"detail": f"Insufficient stock for {item.name}."})
                unit_price = item.effective_price(now)
                total_ht += unit_price * quantity
                lines.append(
                    OrderItem(
                        id=uuid4(),
                        tenant_id=context.tenant_id,
                        order_id=order_id,
                        menu_item_id=item.id,
                        name=item.name,
                        quantity=quantity,
                        unit_price_ht=unit_price,
                    )
                )

            total_ht = money(total_ht)
            minimum_is_active = (
                table.minimum_spend_amount > 0
                and (
                    table.minimum_spend_expires_at is None
                    or table.minimum_spend_expires_at > now
                )
            )
            if minimum_is_active and total_ht < table.minimum_spend_amount:
                return HttpResult(422, {"detail": "Active table minimum spend not met."})

            total_tva = money(total_ht * TVA_RATE)
            total_fodec = money(total_ht * FODEC_RATE)
            total_ttc = money(total_ht + total_tva + total_fodec + TIMBRE_FISCAL)
            order = Order(
                id=order_id,
                tenant_id=context.tenant_id,
                table_id=table.id,
                client_order_id=client_order_id,
                total_ht=total_ht,
                total_tva=total_tva,
                total_fodec=total_fodec,
                tax_stamp_amount=TIMBRE_FISCAL,
                total_ttc=total_ttc,
                status="pending_verification",
                verified=False,
                created_at=now,
            )
            self.ledger.orders[order.id] = order
            self.ledger.client_order_index[(context.tenant_id, client_order_id)] = order.id
            for line in lines:
                self.ledger.order_items[line.id] = line
            return HttpResult(200, self._order_body(order, duplicate=False))

    async def verify_order(self, context: TenantContext, order_id: UUID) -> HttpResult:
        self._require_network()
        async with self.ledger.transaction(context.tenant_id):
            order = self.ledger.get_order(context, order_id)
            if order.verified:
                return HttpResult(200, self._order_body(order, duplicate=True))
            if order.status != "pending_verification":
                return HttpResult(409, {"detail": "Order cannot enter the kitchen queue."})

            lines = [
                line
                for line in self.ledger.order_items.values()
                if line.tenant_id == context.tenant_id and line.order_id == order.id
            ]
            if not lines:
                return HttpResult(409, {"detail": "Order has no lines."})
            for line in lines:
                item = self.ledger.get_menu_item(context, line.menu_item_id)
                if item.stock_quantity < line.quantity:
                    return HttpResult(422, {"detail": f"Insufficient stock for {item.name}."})
            for line in lines:
                item = self.ledger.get_menu_item(context, line.menu_item_id)
                item.stock_quantity -= line.quantity
            order.status = "pending"
            order.verified = True

            table = self.ledger.get_table(context, order.table_id)
            self.ledger.print_sequence += 1
            created_ns = max(time.monotonic_ns(), self.ledger.last_print_ns + 1)
            self.ledger.last_print_ns = created_ns
            payload = (
                f"TABLE {table.table_number}\n"
                f"HT {order.total_ht:.3f}\nTVA 7% {order.total_tva:.3f}\n"
                f"FODEC 1% {order.total_fodec:.3f}\n"
                f"TIMBRE {order.tax_stamp_amount:.3f}\n"
                f"TOTAL TTC {order.total_ttc:.3f}"
            )
            self.ledger.print_queue.append(
                PrintJob(
                    id=uuid4(),
                    tenant_id=context.tenant_id,
                    order_id=order.id,
                    sequence=self.ledger.print_sequence,
                    created_ns=created_ns,
                    job_type="kitchen_order",
                    payload=payload,
                )
            )
            return HttpResult(200, self._order_body(order, duplicate=False))

    async def place_and_verify_order(
        self,
        context: TenantContext,
        session_token: str,
        client_order_id: str,
        requested_items: list[tuple[UUID, int]],
    ) -> HttpResult:
        created = await self.place_order(
            context,
            session_token,
            client_order_id,
            requested_items,
        )
        if created.status_code != 200:
            return created
        return await self.verify_order(context, UUID(created.body["id"]))

    @staticmethod
    def _order_body(order: Order, duplicate: bool) -> dict[str, Any]:
        return {
            "id": str(order.id),
            "table_id": str(order.table_id),
            "status": order.status,
            "verified": order.verified,
            "total_ht": str(order.total_ht),
            "total_tva": str(order.total_tva),
            "total_fodec": str(order.total_fodec),
            "tax_stamp_amount": str(order.tax_stamp_amount),
            "total_ttc": str(order.total_ttc),
            "idempotent_replay": duplicate,
        }

    async def apply_offline_mutation(
        self,
        context: TenantContext,
        mutation: OfflineMutation,
    ) -> HttpResult:
        self._require_network()
        async with self.ledger.transaction(context.tenant_id):
            if mutation.tenant_id != context.tenant_id:
                return HttpResult(403, {"detail": "Mutation tenant mismatch."})
            if mutation.id in self.ledger.applied_mutation_ids:
                return HttpResult(200, {"mutation_id": mutation.id, "duplicate": True})

            order = self.ledger.get_order(context, mutation.order_id)
            lines = [
                line
                for line in self.ledger.order_items.values()
                if line.tenant_id == context.tenant_id and line.order_id == order.id
            ]
            if not lines:
                return HttpResult(409, {"detail": "Order has no mutable lines."})

            if mutation.mutation_type == "kitchen_instruction":
                instruction = str(mutation.payload["instruction"]).strip()
                if not instruction:
                    return HttpResult(422, {"detail": "Instruction cannot be empty."})
                lines[0].special_instructions = instruction[:500]
            elif mutation.mutation_type == "mark_ready":
                order.status = "served"
                for line in lines:
                    line.item_status = "served"
            else:
                return HttpResult(422, {"detail": "Unsupported offline mutation."})

            self.ledger.applied_mutation_ids.add(mutation.id)
            return HttpResult(200, {"mutation_id": mutation.id, "duplicate": False})


class SimulatedIndexedDB:
    """Keyed local mutation store matching the browser's idempotent IndexedDB queue."""

    def __init__(self) -> None:
        self._records: dict[str, OfflineMutation] = {}

    def put(self, mutation: OfflineMutation) -> None:
        self._records[mutation.id] = deepcopy(mutation)

    def records(self) -> list[OfflineMutation]:
        return sorted(self._records.values(), key=lambda record: record.queued_at)

    def delete(self, mutation_id: str) -> None:
        self._records.pop(mutation_id, None)

    def __len__(self) -> int:
        return len(self._records)


class OfflineSyncEngine:
    def __init__(self, api: UltraApi, database: SimulatedIndexedDB) -> None:
        self.api = api
        self.database = database

    async def flush(self, context: TenantContext) -> SyncReport:
        applied = 0
        duplicate_acks = 0
        failed = 0
        for mutation in self.database.records():
            # The duplicate call models a timeout where the first ACK is lost and retried.
            first, retry = await asyncio.gather(
                self.api.apply_offline_mutation(context, mutation),
                self.api.apply_offline_mutation(context, mutation),
            )
            results = (first, retry)
            if any(result.status_code != 200 for result in results):
                failed += 1
                continue
            duplicate_acks += sum(bool(result.body["duplicate"]) for result in results)
            applied += 1
            self.database.delete(mutation.id)
        return SyncReport(applied=applied, duplicate_acks=duplicate_acks, failed=failed)


class FieldTestReporter:
    def __init__(self) -> None:
        self.started_at = time.perf_counter()
        self.steps_passed = 0

    def banner(self) -> None:
        print(
            f"{Color.BOLD}{Color.MAGENTA}"
            "\nULTRA FIELD TEST · TUNISIAN WEEKEND RUSH"
            f"{Color.RESET}"
        )
        print(f"{Color.DIM}{'=' * 67}{Color.RESET}")

    def step(self, number: int, title: str) -> float:
        print(f"\n{Color.BOLD}{Color.CYAN}[STEP {number}/5] {title}{Color.RESET}")
        return time.perf_counter()

    def info(self, message: str) -> None:
        print(f"  {Color.YELLOW}›{Color.RESET} {message}")

    def pass_step(self, started_at: float, message: str) -> None:
        elapsed_ms = (time.perf_counter() - started_at) * 1000
        self.steps_passed += 1
        print(
            f"  {Color.GREEN}{Color.BOLD}✓ PASS{Color.RESET} "
            f"{message} {Color.DIM}({elapsed_ms:.1f} ms){Color.RESET}"
        )

    def success(self, ledger: MemoryLedger) -> None:
        elapsed = time.perf_counter() - self.started_at
        print(f"\n{Color.DIM}{'=' * 67}{Color.RESET}")
        print(f"{Color.GREEN}{Color.BOLD}ALL 5 FIELD PHASES PASSED{Color.RESET}")
        print(
            f"{Color.DIM}orders={len(ledger.orders)} · print_jobs={len(ledger.print_queue)} · "
            f"offline_mutations={len(ledger.applied_mutation_ids)} · elapsed={elapsed:.3f}s"
            f"{Color.RESET}"
        )

    def failure(self, error: BaseException) -> None:
        print(f"\n{Color.RED}{Color.BOLD}✗ ULTRA FIELD TEST FAILED{Color.RESET}")
        print(f"{Color.RED}{type(error).__name__}: {error}{Color.RESET}")
        traceback.print_exc()


def validate_production_contracts() -> None:
    required_paths = (
        SCHEMA_PATH,
        INSIGHTS_ROUTER_PATH,
        ORDERS_ROUTER_PATH,
        TABLES_ROUTER_PATH,
        OFFLINE_ORDERS_PATH,
    )
    missing = [str(path) for path in required_paths if not path.is_file()]
    assert_true(not missing, f"Production source files are missing: {missing}")

    schema = SCHEMA_PATH.read_text(encoding="utf-8").lower()
    for table_name in TENANT_TABLES:
        start_marker = f"create table if not exists {table_name} ("
        start = schema.find(start_marker)
        assert_true(start >= 0, f"Schema table {table_name} is missing")
        end = schema.find("\n);", start)
        assert_true(end > start, f"Schema table {table_name} is malformed")
        create_block = schema[start:end]
        assert_true(
            "tenant_id uuid not null" in create_block,
            f"{table_name}.tenant_id must be mandatory",
        )
        assert_true(
            f"alter table {table_name} enable row level security;" in schema,
            f"RLS must be enabled for {table_name}",
        )
        assert_true(
            f"alter table {table_name} force row level security;" in schema,
            f"RLS must be forced for {table_name}",
        )
        policy_marker = f"create policy {table_name}_isolation on {table_name}"
        policy_start = schema.find(policy_marker)
        assert_true(policy_start >= 0, f"Tenant policy missing for {table_name}")
        policy_end = schema.find(";", policy_start)
        policy_block = schema[policy_start:policy_end]
        assert_true("using (tenant_id =" in policy_block, f"USING policy missing for {table_name}")
        assert_true(
            "with check (tenant_id =" in policy_block,
            f"WITH CHECK policy missing for {table_name}",
        )

    insights_source = INSIGHTS_ROUTER_PATH.read_text(encoding="utf-8")
    orders_source = ORDERS_ROUTER_PATH.read_text(encoding="utf-8")
    tables_source = TABLES_ROUTER_PATH.read_text(encoding="utf-8")
    offline_source = OFFLINE_ORDERS_PATH.read_text(encoding="utf-8")
    assert_true('prefix="/api/insights"' in insights_source, "Insights API prefix drifted")
    assert_true('@router.get("/active"' in insights_source, "Active insights route missing")
    assert_true('@router.post("/{insight_id}/apply"' in insights_source, "Apply route missing")
    assert_true('@router.get("/service-grid"' in tables_source, "Service grid route missing")
    assert_true('TIMBRE_FISCAL_TND = Decimal("1.000")' in orders_source, "Tax stamp drifted")
    assert_true('DEFAULT_TVA_RATE = Decimal("0.0700")' in orders_source, "TVA rate drifted")
    assert_true('DEFAULT_FODEC_RATE = Decimal("0.0100")' in orders_source, "FODEC rate drifted")
    assert_true('const DB_NAME = "restaurant-saas-offline"' in offline_source, "IndexedDB missing")
    assert_true('const KITCHEN_ACTIONS_STORE = "kitchenActions"' in offline_source, "KDS queue missing")


def seed_ledger() -> tuple[
    MemoryLedger,
    TenantContext,
    TenantContext,
    list[RestaurantTable],
    dict[str, MenuItem],
]:
    ledger = MemoryLedger()
    tenant_id = uuid4()
    context = TenantContext(tenant_id=tenant_id, slug="cafe-du-lac")
    tenant = TenantConfig(
        id=tenant_id,
        business_name="Café du Lac",
        slug=context.slug,
        router_bssid="AA:BB:CC:DD:EE:FF",
    )
    tenant.config_token = stable_token(tenant.id, tenant.config_generation, "bootstrap")
    ledger.tenants[tenant.id] = tenant

    other_tenant_id = uuid4()
    other_context = TenantContext(tenant_id=other_tenant_id, slug="cafe-rival")
    other_tenant = TenantConfig(
        id=other_tenant_id,
        business_name="Café Rival",
        slug=other_context.slug,
        router_bssid="11:22:33:44:55:66",
    )
    other_tenant.config_token = stable_token(
        other_tenant.id,
        other_tenant.config_generation,
        "bootstrap",
    )
    ledger.tenants[other_tenant.id] = other_tenant

    tables = [
        RestaurantTable(
            id=uuid4(),
            tenant_id=tenant_id,
            table_number=str(number),
            is_screen_view=number <= 3,
        )
        for number in range(1, 6)
    ]
    ledger.tables.update({table.id: table for table in tables})
    rival_table = RestaurantTable(
        id=uuid4(),
        tenant_id=other_tenant_id,
        table_number="99",
        is_screen_view=False,
    )
    ledger.tables[rival_table.id] = rival_table

    items = {
        "Expresso": MenuItem(
            id=uuid4(),
            tenant_id=tenant_id,
            name="Expresso",
            price=Decimal("3.000"),
            stock_quantity=120,
            units_sold_48h=34,
        ),
        "Fondant": MenuItem(
            id=uuid4(),
            tenant_id=tenant_id,
            name="Fondant",
            price=Decimal("8.000"),
            stock_quantity=60,
            units_sold_48h=1,
        ),
        "Chicha": MenuItem(
            id=uuid4(),
            tenant_id=tenant_id,
            name="Chicha",
            price=Decimal("18.000"),
            stock_quantity=30,
            units_sold_48h=12,
        ),
    }
    ledger.menu_items.update({item.id: item for item in items.values()})
    private_item = MenuItem(
        id=uuid4(),
        tenant_id=other_tenant_id,
        name="Private Rival Item",
        price=Decimal("99.000"),
        stock_quantity=10,
        units_sold_48h=0,
    )
    ledger.menu_items[private_item.id] = private_item
    return ledger, context, other_context, tables, items


async def run_field_test() -> int:
    reporter = FieldTestReporter()
    reporter.banner()
    try:
        ledger, context, other_context, tables, items = seed_ledger()
        event_bus = TenantEventBus()
        api = UltraApi(ledger, event_bus)

        started = reporter.step(1, "TENANT & CONFIG VALIDATION")
        validate_production_contracts()
        tenant_owned_dataclasses = (
            RestaurantTable,
            EventCalendar,
            MenuItem,
            GrowthInsight,
            ClientSession,
            OrderItem,
            Order,
            PrintJob,
            ParkingAlert,
            OfflineMutation,
        )
        for entity_type in tenant_owned_dataclasses:
            assert_true(
                "tenant_id" in {item.name for item in fields(entity_type)},
                f"{entity_type.__name__} must require tenant_id",
            )

        baseline_token = ledger.tenant(context).config_token
        try:
            async with ledger.transaction(context.tenant_id):
                ledger.tenant(context).config_generation = 999
                ledger.tenant(context).config_token = "corrupt-partial-write"
                ledger.events[uuid4()] = EventCalendar(
                    id=uuid4(),
                    tenant_id=context.tenant_id,
                    event_name="Rollback Probe",
                    event_time=utc_now(),
                )
                raise DomainValidationError("Forced transactional rollback probe")
        except DomainValidationError:
            pass
        assert_equal(
            ledger.tenant(context).config_generation,
            0,
            "Rollback did not restore configuration generation",
        )
        assert_equal(
            ledger.tenant(context).config_token,
            baseline_token,
            "Rollback did not restore configuration token",
        )
        assert_true(
            all(event.event_name != "Rollback Probe" for event in ledger.events.values()),
            "Rollback retained a partial event write",
        )
        tables = sorted(
            ledger.tenant_tables(context),
            key=lambda table: int(table.table_number),
        )
        items = {item.name: item for item in ledger.tenant_menu_items(context)}

        rival_item = next(
            item for item in ledger.menu_items.values() if item.tenant_id == other_context.tenant_id
        )
        try:
            ledger.get_menu_item(context, rival_item.id)
        except TenantIsolationError:
            pass
        else:
            raise AssertionError("Cross-tenant item access was not blocked")

        derby = EventCalendar(
            id=uuid4(),
            tenant_id=context.tenant_id,
            event_name="Derby Tunisien: EST vs CA",
            event_time=utc_now() + timedelta(hours=2),
            base_multiplier=Decimal("1.50"),
        )
        ledger.events[derby.id] = derby
        reporter.info(f"Tenant={context.slug} · event={derby.event_name} · starts_in=2h")
        reporter.pass_step(
            started,
            "Mandatory tenant mapping, RLS, rollback, and event injection verified",
        )

        started = reporter.step(2, "AI HEURISTICS & ENDPOINTS TRIGGER")
        insights_result = await api.get_active_insights(context)
        assert_equal(insights_result.status_code, 200, "GET /api/insights/active failed")
        dynamic = next(
            insight
            for insight in insights_result.body
            if insight["insight_type"] == "dynamic_pricing_event"
        )
        liquidation = next(
            insight
            for insight in insights_result.body
            if insight["insight_type"] == "inventory_liquidation"
            and insight["trigger_context"]["menu_item_name"] == "Fondant"
        )
        assert_true(
            "+5 TND Dynamic Pricing Spend Surcharge" in dynamic["recommended_action"],
            "Dynamic pricing recommendation text is incorrect",
        )
        assert_true(
            "-20% Flash Promo" in liquidation["recommended_action"],
            "Inventory liquidation recommendation text is incorrect",
        )

        initial_token = ledger.tenant(context).config_token
        race_results = await asyncio.gather(
            *(api.apply_insight(context, UUID(dynamic["id"])) for _ in range(16))
        )
        assert_true(all(result.status_code == 200 for result in race_results), "Apply race failed")
        race_tokens = {result.body["config_token"] for result in race_results}
        assert_equal(len(race_tokens), 1, "Concurrent apply returned divergent config tokens")
        assert_true(initial_token not in race_tokens, "Configuration token did not mutate")
        dynamic_entity = ledger.insights[UUID(dynamic["id"])]
        assert_equal(dynamic_entity.mutation_count, 1, "Dynamic insight was applied more than once")
        assert_equal(ledger.tenant(context).config_generation, 1, "Config generation raced")
        assert_true(
            all(table.minimum_spend_amount == RUSH_MINIMUM for table in tables[:3]),
            "Screen-table rush minimums were not applied",
        )

        liquidation_result = await api.apply_insight(context, UUID(liquidation["id"]))
        assert_equal(liquidation_result.status_code, 200, "Liquidation apply failed")
        assert_equal(items["Fondant"].dynamic_price, Decimal("6.400"), "Flash price is wrong")
        assert_equal(ledger.tenant(context).config_generation, 2, "Liquidation token not versioned")
        reporter.info(
            f"AI insights={len(insights_result.body)} · apply_racers=16 · "
            f"config_generation={ledger.tenant(context).config_generation}"
        )
        reporter.pass_step(started, "Dynamic pricing and liquidation heuristics applied atomically")

        started = reporter.step(3, "NETWORK & HARDWARE LOCKOUT SECURITY")
        denied = await api.get_table_status_matrix(context, "DE:AD:BE:EF:00:01")
        assert_equal(denied.status_code, 403, "Non-compliant BSSID was not rejected")
        assert_true(bool(denied.body["lockout"]), "Server UI lockout flag is missing")
        allowed = await api.get_table_status_matrix(context, "aa-bb-cc-dd-ee-ff")
        assert_equal(allowed.status_code, 200, "Verified BSSID was rejected")
        assert_equal(len(allowed.body), 5, "Table Status Matrix leaked or omitted tables")
        assert_true(
            all(row["status"] == "vacant" for row in allowed.body),
            "Initial table matrix should be vacant",
        )
        reporter.info("Wrong BSSID → 403 lockout · normalized venue BSSID → 200")
        reporter.pass_step(started, "Hardware network fingerprint gate enforced")

        started = reporter.step(4, "REAL-TIME TRANSACTION & RUSH SIMULATION")
        sessions = await asyncio.gather(
            *(api.issue_client_session(context, table.id) for table in tables)
        )
        assert_equal(len({session.token for session in sessions}), 5, "Session tokens collided")
        current_config_token = ledger.tenant(context).config_token
        assert_true(
            all(session.config_token == current_config_token for session in sessions),
            "Client sessions did not receive the latest AI configuration token",
        )
        queues = await asyncio.gather(
            *(event_bus.subscribe(context.tenant_id, session.token) for session in sessions)
        )
        broadcast_started = time.perf_counter()
        alert_result = await api.broadcast_parking_alert(
            context,
            "Alerte Chingal: la dépanneuse entre dans la rue !",
        )
        payloads = await asyncio.gather(
            *(asyncio.wait_for(queue.get(), timeout=0.5) for queue in queues)
        )
        fanout_ms = (time.perf_counter() - broadcast_started) * 1000
        assert_equal(alert_result.body["delivered_clients"], 5, "SSE fan-out count is wrong")
        alert_ids = {payload["parking_alert"]["id"] for payload in payloads}
        assert_equal(len(alert_ids), 1, "SSE clients received inconsistent alert identities")
        assert_true(
            all(payload["parking_alert"]["animation"] == "parking-flash" for payload in payloads),
            "Animated parking payload flag is missing",
        )
        assert_true(fanout_ms < 500, "SSE fan-out exceeded the field-test latency budget")

        initial_espresso_stock = items["Expresso"].stock_quantity
        initial_fondant_stock = items["Fondant"].stock_quantity
        placement_results = await asyncio.gather(
            *(
                api.place_order(
                    context,
                    session.token,
                    f"weekend-rush-table-{index}",
                    [(items["Expresso"].id, 2), (items["Fondant"].id, 1)],
                )
                for index, session in enumerate(sessions, start=1)
            )
        )
        assert_true(
            all(result.status_code == 200 for result in placement_results),
            "Rush order placement failed",
        )
        assert_true(
            all(result.body["status"] == "pending_verification" for result in placement_results),
            "Public orders bypassed manager verification",
        )
        assert_true(
            all(not result.body["verified"] for result in placement_results),
            "Public orders were prematurely verified",
        )
        assert_equal(
            items["Expresso"].stock_quantity,
            initial_espresso_stock,
            "Stock changed before manager verification",
        )
        assert_equal(len(ledger.print_queue), 0, "Print jobs were queued before verification")

        replay = await api.place_order(
            context,
            sessions[0].token,
            "weekend-rush-table-1",
            [(items["Expresso"].id, 2), (items["Fondant"].id, 1)],
        )
        assert_equal(replay.body["id"], placement_results[0].body["id"], "Order replay forked")
        assert_true(bool(replay.body["idempotent_replay"]), "Order replay was not idempotent")
        assert_equal(len(ledger.orders), 5, "Order replay created a duplicate ledger row")

        order_results = await asyncio.gather(
            *(
                api.verify_order(context, UUID(result.body["id"]))
                for result in placement_results
            )
        )
        assert_true(
            all(result.status_code == 200 for result in order_results),
            "Manager verification failed",
        )
        assert_true(
            all(result.body["status"] == "pending" for result in order_results),
            "Verified orders did not enter the kitchen queue",
        )
        expected_ht = Decimal("12.400")
        expected_tva = Decimal("0.868")
        expected_fodec = Decimal("0.124")
        expected_ttc = Decimal("14.392")
        for result in order_results:
            assert_equal(Decimal(result.body["total_ht"]), expected_ht, "HT mismatch")
            assert_equal(Decimal(result.body["total_tva"]), expected_tva, "TVA mismatch")
            assert_equal(Decimal(result.body["total_fodec"]), expected_fodec, "FODEC mismatch")
            assert_equal(
                Decimal(result.body["tax_stamp_amount"]),
                TIMBRE_FISCAL,
                "Timbre Fiscal mismatch",
            )
            assert_equal(Decimal(result.body["total_ttc"]), expected_ttc, "TTC mismatch")

        jobs = sorted(ledger.print_queue, key=lambda job: job.sequence)
        assert_equal([job.sequence for job in jobs], [1, 2, 3, 4, 5], "Print sequence drifted")
        assert_equal(
            [job.created_ns for job in jobs],
            sorted(job.created_ns for job in jobs),
            "Print jobs are not chronological",
        )
        assert_equal(len({job.order_id for job in jobs}), 5, "Print queue duplicated an order")
        assert_true(
            all("TVA 7%" in job.payload and "FODEC 1%" in job.payload for job in jobs),
            "Accounting lines are missing from printer payloads",
        )
        assert_equal(
            items["Expresso"].stock_quantity,
            initial_espresso_stock - 10,
            "Expresso stock decrement is wrong",
        )
        assert_equal(
            items["Fondant"].stock_quantity,
            initial_fondant_stock - 5,
            "Fondant stock decrement is wrong",
        )
        reporter.info(
            f"clients=5 · SSE_fanout={fanout_ms:.2f}ms · orders=5 · print_sequence=1..5"
        )
        reporter.pass_step(started, "Concurrent ordering, taxes, SSE, stock, and printing verified")

        started = reporter.step(5, "FAULT-TOLERANCE & OFFLINE RESILIENCE")
        indexed_db = SimulatedIndexedDB()
        order_ids = [UUID(result.body["id"]) for result in order_results]
        with patch.object(api, "network_online", False):
            try:
                await api.apply_offline_mutation(
                    context,
                    OfflineMutation(
                        id="probe-network-failure",
                        tenant_id=context.tenant_id,
                        order_id=order_ids[0],
                        mutation_type="mark_ready",
                        payload={},
                        queued_at=utc_now(),
                    ),
                )
            except NetworkUnavailable:
                pass
            else:
                raise AssertionError("Mocked network failure did not interrupt the API")

            for index, order_id in enumerate(order_ids, start=1):
                indexed_db.put(
                    OfflineMutation(
                        id=f"instruction:{order_id}",
                        tenant_id=context.tenant_id,
                        order_id=order_id,
                        mutation_type="kitchen_instruction",
                        payload={"instruction": f"Table {index}: sans sucre, service rapide"},
                        queued_at=utc_now(),
                    )
                )
                indexed_db.put(
                    OfflineMutation(
                        id=f"ready:{order_id}",
                        tenant_id=context.tenant_id,
                        order_id=order_id,
                        mutation_type="mark_ready",
                        payload={"ui_flag": "[ PRÊT ]"},
                        queued_at=utc_now() + timedelta(microseconds=1),
                    )
                )

        assert_equal(len(indexed_db), 10, "IndexedDB did not retain every offline mutation")
        assert_true(
            all(not record.synced_offline for record in indexed_db.records()),
            "Offline records were incorrectly marked as synced",
        )
        sync_report = await OfflineSyncEngine(api, indexed_db).flush(context)
        assert_equal(sync_report.applied, 10, "Not every offline mutation was acknowledged")
        assert_equal(sync_report.duplicate_acks, 10, "Retry idempotency was not exercised")
        assert_equal(sync_report.failed, 0, "An offline mutation failed during replay")
        assert_equal(len(indexed_db), 0, "Acknowledged IndexedDB records were not cleared")
        assert_equal(
            len(ledger.applied_mutation_ids),
            10,
            "Backend idempotency ledger contains duplicate or missing mutations",
        )
        for index, order_id in enumerate(order_ids, start=1):
            order = ledger.get_order(context, order_id)
            assert_equal(order.status, "served", f"Order {order_id} did not synchronize [ PRÊT ]")
            lines = [
                line
                for line in ledger.order_items.values()
                if line.order_id == order_id and line.tenant_id == context.tenant_id
            ]
            assert_true(all(line.item_status == "served" for line in lines), "Line readiness lost")
            assert_equal(
                lines[0].special_instructions,
                f"Table {index}: sans sucre, service rapide",
                "Deferred kitchen instruction was lost",
            )
        assert_equal(len(ledger.print_queue), 5, "Offline replay duplicated print jobs")
        reporter.info(
            "network=restored · IndexedDB=10→0 · duplicate retries=10 · [ PRÊT ]=5"
        )
        reporter.pass_step(started, "Offline kitchen instructions and readiness replayed exactly once")

        reporter.success(ledger)
        return 0
    except BaseException as error:
        reporter.failure(error)
        return 1


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    return asyncio.run(run_field_test())


if __name__ == "__main__":
    raise SystemExit(main())
