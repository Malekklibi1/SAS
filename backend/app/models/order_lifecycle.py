from __future__ import annotations

import hashlib
import json
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, Enum as SAEnum, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column


class OrderStatus(StrEnum):
    PENDING_VERIFICATION = "pending_verification"
    VERIFIED_BY_SERVER = "verified_by_server"
    IN_KITCHEN = "in_kitchen"
    READY = "ready"
    PARTIALLY_PAID = "partially_paid"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


ALLOWED_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.PENDING_VERIFICATION: frozenset(
        {OrderStatus.VERIFIED_BY_SERVER, OrderStatus.CANCELLED}
    ),
    OrderStatus.VERIFIED_BY_SERVER: frozenset(
        {OrderStatus.IN_KITCHEN, OrderStatus.READY, OrderStatus.CANCELLED}
    ),
    OrderStatus.IN_KITCHEN: frozenset({OrderStatus.READY, OrderStatus.CANCELLED}),
    OrderStatus.READY: frozenset(
        {OrderStatus.PARTIALLY_PAID, OrderStatus.COMPLETED, OrderStatus.CANCELLED}
    ),
    OrderStatus.PARTIALLY_PAID: frozenset({OrderStatus.COMPLETED}),
    OrderStatus.COMPLETED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
}


def assert_transition(current: OrderStatus, target: OrderStatus) -> None:
    if current == target:
        return
    if target not in ALLOWED_TRANSITIONS[current]:
        raise ValueError(f"Invalid order transition: {current.value} -> {target.value}.")


def deterministic_tracking_hash(
    *,
    tenant_id: UUID,
    table_number: str,
    client_mutation_id: str,
    client_fingerprint: str,
    items: list[dict[str, Any]],
) -> str:
    canonical_items = sorted(
        (
            {
                "menu_item_id": str(item["menu_item_id"]),
                "quantity": int(item["quantity"]),
                "special_instructions": str(item.get("special_instructions") or "").strip(),
            }
            for item in items
        ),
        key=lambda item: (item["menu_item_id"], item["special_instructions"]),
    )
    canonical_payload = json.dumps(
        {
            "tenant_id": str(tenant_id),
            "table_number": table_number.strip(),
            "client_mutation_id": client_mutation_id.strip(),
            "client_fingerprint": client_fingerprint.strip(),
            "items": canonical_items,
        },
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()


class OrderLifecycleMixin:
    """Columns embedded into the existing orders table for zero-downtime migration."""

    lifecycle_status: Mapped[OrderStatus] = mapped_column(
        SAEnum(
            OrderStatus,
            values_callable=lambda values: [item.value for item in values],
            name="order_lifecycle_status",
        ),
        nullable=False,
        default=OrderStatus.PENDING_VERIFICATION,
    )
    assigned_server_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    client_tracking_hash: Mapped[str | None] = mapped_column(String(64))
    parent_order_id: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    sub_invoice_id: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    last_known_table_id: Mapped[UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    table_transfer_log: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    modification_flags: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    state_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    lifecycle_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
