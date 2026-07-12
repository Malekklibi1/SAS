from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import ForeignKeyConstraint

from app.db.models import Base
from app.models.order_lifecycle import OrderStatus, assert_transition, deterministic_tracking_hash


SCHEMA = (Path(__file__).parents[1] / "app" / "db" / "schema.sql").read_text(
    encoding="utf-8"
).lower()


def test_order_lifecycle_allows_only_operational_transitions() -> None:
    assert_transition(OrderStatus.PENDING_VERIFICATION, OrderStatus.VERIFIED_BY_SERVER)
    assert_transition(OrderStatus.VERIFIED_BY_SERVER, OrderStatus.IN_KITCHEN)
    assert_transition(OrderStatus.IN_KITCHEN, OrderStatus.READY)
    assert_transition(OrderStatus.READY, OrderStatus.PARTIALLY_PAID)
    assert_transition(OrderStatus.PARTIALLY_PAID, OrderStatus.COMPLETED)

    with pytest.raises(ValueError, match="Invalid order transition"):
        assert_transition(OrderStatus.PENDING_VERIFICATION, OrderStatus.COMPLETED)
    with pytest.raises(ValueError, match="Invalid order transition"):
        assert_transition(OrderStatus.COMPLETED, OrderStatus.IN_KITCHEN)


def test_tracking_hash_is_deterministic_and_line_order_independent() -> None:
    tenant_id = uuid4()
    coffee_id = uuid4()
    pastry_id = uuid4()
    first = deterministic_tracking_hash(
        tenant_id=tenant_id,
        table_number="4",
        client_mutation_id="offline-mutation-001",
        client_fingerprint="device-fingerprint-001",
        items=[
            {"menu_item_id": coffee_id, "quantity": 2},
            {"menu_item_id": pastry_id, "quantity": 1},
        ],
    )
    replay = deterministic_tracking_hash(
        tenant_id=tenant_id,
        table_number="4",
        client_mutation_id="offline-mutation-001",
        client_fingerprint="device-fingerprint-001",
        items=[
            {"menu_item_id": pastry_id, "quantity": 1},
            {"menu_item_id": coffee_id, "quantity": 2},
        ],
    )
    changed = deterministic_tracking_hash(
        tenant_id=tenant_id,
        table_number="4",
        client_mutation_id="offline-mutation-001",
        client_fingerprint="device-fingerprint-001",
        items=[{"menu_item_id": coffee_id, "quantity": 3}],
    )

    assert first == replay
    assert len(first) == 64
    assert changed != first


def test_order_server_and_last_table_foreign_keys_are_tenant_composite() -> None:
    orders = Base.metadata.tables["orders"]
    constraints = {
        constraint.name: constraint
        for constraint in orders.constraints
        if isinstance(constraint, ForeignKeyConstraint)
    }

    server_fk = constraints["fk_orders_assigned_server_same_tenant"]
    assert list(server_fk.column_keys) == ["tenant_id", "assigned_server_id"]
    assert [element.target_fullname for element in server_fk.elements] == [
        "workers.tenant_id",
        "workers.id",
    ]
    table_fk = constraints["fk_orders_last_table_same_tenant"]
    assert list(table_fk.column_keys) == ["tenant_id", "last_known_table_id"]
    assert table_fk.ondelete == "RESTRICT"


def test_schema_contains_lifecycle_idempotency_and_json_audit_guards() -> None:
    assert "create type order_lifecycle_status as enum" in SCHEMA
    assert "client_tracking_hash varchar(64)" in SCHEMA
    assert "table_transfer_log jsonb not null default '[]'::jsonb" in SCHEMA
    assert "modification_flags jsonb not null default '[]'::jsonb" in SCHEMA
    assert "create unique index if not exists uq_orders_tenant_tracking_hash" in SCHEMA
