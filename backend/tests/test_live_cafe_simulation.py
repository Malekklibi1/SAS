from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import asyncpg
import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text

from app.core.config import get_settings
from app.core.security import hash_secret
from app.db.session import AsyncSessionLocal
from app.main import app

pytestmark = pytest.mark.integration


@dataclass(frozen=True)
class CafeFixture:
    tenant_id: UUID
    other_tenant_id: UUID
    manager_email: str
    manager_password: str
    barista_id: UUID
    barista_pin: str
    other_worker_id: UUID
    other_worker_pin: str
    espresso_id: UUID
    chicha_id: UUID
    sold_out_id: UUID
    fondant_id: UUID


def _asyncpg_url() -> str:
    return get_settings().database_url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def _apply_schema_or_skip() -> None:
    schema_path = Path(__file__).parents[1] / "app" / "db" / "schema.sql"
    try:
        connection = await asyncpg.connect(_asyncpg_url(), timeout=5)
    except Exception as exc:
        pytest.skip(f"PostgreSQL is not reachable for live simulation: {exc}")

    try:
        await connection.execute(schema_path.read_text(encoding="utf-8"))
    finally:
        await connection.close()


async def _set_tenant_context(tenant_id: UUID) -> None:
    async with AsyncSessionLocal() as session:
        await session.execute(
            text("SELECT set_config('app.current_tenant', :tenant_id, true)"),
            {"tenant_id": str(tenant_id)},
        )
        await session.execute(text("SET LOCAL row_security = on"))
        await session.commit()


@pytest_asyncio.fixture
async def cafe_du_lac() -> CafeFixture:
    await _apply_schema_or_skip()

    manager_password = "FullTier150DT!"
    barista_pin = "4242"
    other_worker_pin = "9292"

    async with AsyncSessionLocal() as session:
        await session.execute(
            text("DELETE FROM tenants WHERE slug IN ('cafe-du-lac', 'cross-tenant-cafe')")
        )
        await session.commit()

        tenant_id = await session.scalar(
            text(
                """
                INSERT INTO tenants (
                  business_name,
                  slug,
                  subscription_tier,
                  router_bssid,
                  public_ip_address
                )
                VALUES ('Café du Lac', 'cafe-du-lac', 'Full', 'aa:bb:cc:dd:ee:ff', '41.231.10.10')
                RETURNING id
                """
            )
        )
        other_tenant_id = await session.scalar(
            text(
                """
                INSERT INTO tenants (
                  business_name,
                  slug,
                  subscription_tier,
                  router_bssid,
                  public_ip_address
                )
                VALUES ('Cross Tenant Cafe', 'cross-tenant-cafe', 'Full', '11:22:33:44:55:66', '41.231.10.11')
                RETURNING id
                """
            )
        )
        assert tenant_id is not None
        assert other_tenant_id is not None

        await session.execute(
            text("SELECT set_config('app.current_tenant', :tenant_id, true)"),
            {"tenant_id": str(tenant_id)},
        )
        await session.execute(text("SET LOCAL row_security = on"))
        await session.execute(
            text(
                """
                INSERT INTO prepaid_subscriptions (
                  tenant_id,
                  credits_remaining_days,
                  trial_ends_at,
                  hard_lock_date,
                  is_active
                )
                VALUES (:tenant_id, 365, now() + interval '14 days', now() + interval '365 days', true)
                """
            ),
            {"tenant_id": tenant_id},
        )
        await session.execute(
            text(
                """
                INSERT INTO tenant_admins (tenant_id, email, password_hash, full_name)
                VALUES (:tenant_id, :email, :password_hash, 'Leila Manager')
                """
            ),
            {
                "tenant_id": tenant_id,
                "email": "manager@cafedulac.tn",
                "password_hash": hash_secret(manager_password),
            },
        )
        barista_id = await session.scalar(
            text(
                """
                INSERT INTO workers (tenant_id, full_name, pin_code, assigned_role, geo_lat, geo_long)
                VALUES (:tenant_id, 'Nour Barista', :pin, 'waiter', 36.838100, 10.246900)
                RETURNING id
                """
            ),
            {"tenant_id": tenant_id, "pin": hash_secret(barista_pin)},
        )
        espresso_id = await session.scalar(
            text(
                """
                INSERT INTO menu_items
                  (tenant_id, name, description, price, stock_quantity, is_available)
                VALUES
                  (:tenant_id, 'Expresso', 'Short Tunis cafe espresso.', 3.000, 10, true)
                RETURNING id
                """
            ),
            {"tenant_id": tenant_id},
        )
        chicha_id = await session.scalar(
            text(
                """
                INSERT INTO menu_items
                  (tenant_id, name, description, price, stock_quantity, is_available)
                VALUES
                  (:tenant_id, 'Chicha', 'Evening terrace chicha service.', 18.000, 5, true)
                RETURNING id
                """
            ),
            {"tenant_id": tenant_id},
        )
        sold_out_id = await session.scalar(
            text(
                """
                INSERT INTO menu_items
                  (tenant_id, name, description, price, stock_quantity, is_available)
                VALUES
                  (:tenant_id, 'Makroudh', 'Sold-out dessert.', 4.500, 0, true)
                RETURNING id
                """
            ),
            {"tenant_id": tenant_id},
        )
        fondant_id = await session.scalar(
            text(
                """
                INSERT INTO menu_items
                  (tenant_id, name, description, price, stock_quantity, is_available)
                VALUES
                  (:tenant_id, 'Fondant', 'Warm chocolate pastry.', 8.000, 12, true)
                RETURNING id
                """
            ),
            {"tenant_id": tenant_id},
        )

        await session.execute(
            text("SELECT set_config('app.current_tenant', :tenant_id, true)"),
            {"tenant_id": str(other_tenant_id)},
        )
        await session.execute(
            text(
                """
                INSERT INTO prepaid_subscriptions (
                  tenant_id,
                  credits_remaining_days,
                  trial_ends_at,
                  hard_lock_date,
                  is_active
                )
                VALUES (:tenant_id, 365, now() + interval '14 days', now() + interval '365 days', true)
                """
            ),
            {"tenant_id": other_tenant_id},
        )
        other_worker_id = await session.scalar(
            text(
                """
                INSERT INTO workers (tenant_id, full_name, pin_code, assigned_role, geo_lat, geo_long)
                VALUES (:tenant_id, 'Other Tenant Worker', :pin, 'waiter', 36.838100, 10.246900)
                RETURNING id
                """
            ),
            {"tenant_id": other_tenant_id, "pin": hash_secret(other_worker_pin)},
        )
        await session.execute(
            text(
                """
                INSERT INTO menu_items
                  (tenant_id, name, description, price, stock_quantity, is_available)
                VALUES
                  (:tenant_id, 'Private Item', 'Must never leak.', 99.000, 2, true)
                """
            ),
            {"tenant_id": other_tenant_id},
        )
        await session.commit()

    assert barista_id is not None
    assert espresso_id is not None
    assert chicha_id is not None
    assert sold_out_id is not None
    assert fondant_id is not None
    assert other_worker_id is not None

    return CafeFixture(
        tenant_id=tenant_id,
        other_tenant_id=other_tenant_id,
        manager_email="manager@cafedulac.tn",
        manager_password=manager_password,
        barista_id=barista_id,
        barista_pin=barista_pin,
        other_worker_id=other_worker_id,
        other_worker_pin=other_worker_pin,
        espresso_id=espresso_id,
        chicha_id=chicha_id,
        sold_out_id=sold_out_id,
        fondant_id=fondant_id,
    )


@pytest_asyncio.fixture
async def client() -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        yield async_client


async def _login_manager(client: httpx.AsyncClient, cafe: CafeFixture) -> str:
    response = await client.post(
        "/auth/admin/login",
        headers={"x-tenant-slug": "cafe-du-lac"},
        json={"email": cafe.manager_email, "password": cafe.manager_password},
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def _auth_headers(token: str, tenant_slug: str = "cafe-du-lac") -> dict[str, str]:
    return {"authorization": f"Bearer {token}", "x-tenant-slug": tenant_slug}


async def _fetch_order_row(order_id: str, tenant_id: UUID) -> dict[str, Any]:
    async with AsyncSessionLocal() as session:
        await session.execute(
            text("SELECT set_config('app.current_tenant', :tenant_id, true)"),
            {"tenant_id": str(tenant_id)},
        )
        row = (
            await session.execute(
                text(
                    """
                    SELECT id, order_status, total_ht, total_tva, total_fodec, tax_stamp_amount, total_ttc
                    FROM orders
                    WHERE tenant_id = :tenant_id AND id = :order_id
                    """
                ),
                {"tenant_id": tenant_id, "order_id": UUID(order_id)},
            )
        ).mappings().one()
        return dict(row)


async def _fetch_stock(tenant_id: UUID, menu_item_id: UUID) -> int:
    async with AsyncSessionLocal() as session:
        await session.execute(
            text("SELECT set_config('app.current_tenant', :tenant_id, true)"),
            {"tenant_id": str(tenant_id)},
        )
        stock = await session.scalar(
            text(
                """
                SELECT stock_quantity
                FROM menu_items
                WHERE tenant_id = :tenant_id AND id = :menu_item_id
                """
            ),
            {"tenant_id": tenant_id, "menu_item_id": menu_item_id},
        )
        assert stock is not None
        return int(stock)


async def test_live_cafe_du_lac_full_tier_simulation(
    client: httpx.AsyncClient,
    cafe_du_lac: CafeFixture,
) -> None:
    cafe = cafe_du_lac
    token = await _login_manager(client, cafe)

    shift_response = await client.post(
        "/shifts/open",
        headers=_auth_headers(token),
        json={"opening_cash": "250.000"},
    )
    assert shift_response.status_code == 200, shift_response.text
    assert shift_response.json()["shift_status"] == "open"

    table_tokens: dict[int, str] = {}
    for table_number in range(1, 16):
        response = await client.post(
            "/tables",
            headers=_auth_headers(token),
            json={"table_number": str(table_number), "is_screen_view": table_number == 4},
        )
        assert response.status_code == 200, response.text
        table_tokens[table_number] = response.json()["qr_code_secure_token"]

    async with AsyncSessionLocal() as session:
        await session.execute(
            text("SELECT set_config('app.current_tenant', :tenant_id, true)"),
            {"tenant_id": str(cafe.tenant_id)},
        )
        await session.execute(
            text(
                """
                INSERT INTO event_calendars (tenant_id, event_name, event_time, base_multiplier)
                VALUES (:tenant_id, 'Football Match', now() + interval '2 hours', 1.50)
                """
            ),
            {"tenant_id": cafe.tenant_id},
        )
        await session.commit()

    insight_response = await client.get(
        "/api/insights/active",
        headers=_auth_headers(token),
    )
    assert insight_response.status_code == 200, insight_response.text
    insights = insight_response.json()
    insights_by_type = {insight["insight_type"]: insight for insight in insights}
    assert {
        "dynamic_pricing_event",
        "inventory_liquidation",
        "smart_upsell",
    }.issubset(insights_by_type)

    for insight_type in ("dynamic_pricing_event", "smart_upsell"):
        apply_response = await client.post(
            f"/api/insights/{insights_by_type[insight_type]['id']}/apply",
            headers=_auth_headers(token),
        )
        assert apply_response.status_code == 200, apply_response.text
        assert apply_response.json()["status"] == "applied"

    async with AsyncSessionLocal() as session:
        await session.execute(
            text("SELECT set_config('app.current_tenant', :tenant_id, true)"),
            {"tenant_id": str(cafe.tenant_id)},
        )
        rush_minimum = await session.scalar(
            text(
                """
                SELECT minimum_spend_amount
                FROM restaurant_tables
                WHERE tenant_id = :tenant_id AND table_number = '4'
                """
            ),
            {"tenant_id": cafe.tenant_id},
        )
    assert rush_minimum == Decimal("5.000")

    clock_in_response = await client.post(
        "/workers/clock-in",
        headers={"x-tenant-slug": "cafe-du-lac"},
        json={
            "worker_id": str(cafe.barista_id),
            "pin_code": cafe.barista_pin,
            "current_lat": 36.838100,
            "current_long": 10.246900,
            "connected_bssid": "aa:bb:cc:dd:ee:ff",
            "gateway_public_ip": "41.231.10.10",
        },
    )
    assert clock_in_response.status_code == 200, clock_in_response.text
    assert clock_in_response.json()["is_valid_gps"] is True

    fraudulent_clock_in_response = await client.post(
        "/workers/clock-in",
        headers={"x-tenant-slug": "cafe-du-lac"},
        json={
            "worker_id": str(cafe.barista_id),
            "pin_code": cafe.barista_pin,
            "current_lat": 36.842600,
            "current_long": 10.246900,
            "connected_bssid": "aa:bb:cc:dd:ee:ff",
            "gateway_public_ip": "41.231.10.10",
        },
    )
    assert fraudulent_clock_in_response.status_code == 403, fraudulent_clock_in_response.text
    assert fraudulent_clock_in_response.json()["detail"] == "Geofencing validation failed."

    menu_response = await client.get(
        "/public/table/4/menu",
        headers={"x-tenant-slug": "cafe-du-lac"},
        params={"qr_token": table_tokens[4]},
    )
    assert menu_response.status_code == 200, menu_response.text
    menu_names = {item["name"] for item in menu_response.json()["items"]}
    assert {"Expresso", "Chicha"}.issubset(menu_names)
    assert "Makroudh" not in menu_names
    assert menu_response.json()["recommended_pairings"]

    session_response = await client.post(
        "/public/table/4/session",
        headers={"x-tenant-slug": "cafe-du-lac"},
        json={
            "qr_token": table_tokens[4],
            "client_fingerprint": "cafe-du-lac-table-4-device",
        },
    )
    assert session_response.status_code == 200, session_response.text
    session_token = session_response.json()["session_token"]

    order_response = await client.post(
        "/public/table/4/orders",
        headers={
            "x-tenant-slug": "cafe-du-lac",
            "x-client-fingerprint": "cafe-du-lac-table-4-device",
        },
        json={
            "qr_token": table_tokens[4],
            "client_session_token": session_token,
            "client_order_id": "cafe-du-lac-table-4-order-001",
            "items": [
                {"menu_item_id": str(cafe.espresso_id), "quantity": 2},
                {"menu_item_id": str(cafe.chicha_id), "quantity": 1},
            ],
        },
    )
    assert order_response.status_code == 200, order_response.text
    created_order = order_response.json()
    assert created_order["order_status"] == "pending_verification"
    assert created_order["is_verified_by_manager"] is False
    assert Decimal(created_order["total_ht"]) == Decimal("24.000")
    assert Decimal(created_order["total_tva"]) == Decimal("1.680")
    assert Decimal(created_order["total_fodec"]) == Decimal("0.240")
    assert Decimal(created_order["tax_stamp_amount"]) == Decimal("1.000")
    assert Decimal(created_order["total_ttc"]) == Decimal("26.920")

    order_row = await _fetch_order_row(created_order["id"], cafe.tenant_id)
    assert order_row["order_status"] == "pending_verification"
    assert order_row["total_ttc"] == Decimal("26.920")
    assert await _fetch_stock(cafe.tenant_id, cafe.espresso_id) == 10
    assert await _fetch_stock(cafe.tenant_id, cafe.chicha_id) == 5

    verify_response = await client.post(
        f"/orders/{created_order['id']}/verify",
        headers=_auth_headers(token),
    )
    assert verify_response.status_code == 200, verify_response.text
    assert verify_response.json()["order"]["order_status"] == "pending"
    assert await _fetch_stock(cafe.tenant_id, cafe.espresso_id) == 8
    assert await _fetch_stock(cafe.tenant_id, cafe.chicha_id) == 4

    sold_out_response = await client.post(
        "/public/table/4/orders",
        headers={
            "x-tenant-slug": "cafe-du-lac",
            "x-client-fingerprint": "cafe-du-lac-table-4-device",
        },
        json={
            "qr_token": table_tokens[4],
            "client_session_token": session_token,
            "client_order_id": "cafe-du-lac-table-4-order-sold-out",
            "items": [{"menu_item_id": str(cafe.sold_out_id), "quantity": 1}],
        },
    )
    assert sold_out_response.status_code == 422, sold_out_response.text
    assert "out of stock" in sold_out_response.json()["detail"]

    async with AsyncSessionLocal() as session:
        await session.execute(
            text("SELECT set_config('app.current_tenant', :tenant_id, true)"),
            {"tenant_id": str(cafe.tenant_id)},
        )
        await session.execute(
            text(
                """
                UPDATE orders
                SET order_status = 'paid'
                WHERE tenant_id = :tenant_id AND id = :order_id
                """
            ),
            {"tenant_id": cafe.tenant_id, "order_id": UUID(created_order["id"])},
        )
        for index, subtotal in enumerate((Decimal("9.000"), Decimal("30.000"), Decimal("60.000"))):
            created_at = datetime.now(UTC) - timedelta(days=(index + 1) * 20)
            await session.execute(
                text(
                    """
                    INSERT INTO orders (
                      tenant_id,
                      table_id,
                      subtotal_amount,
                      total_ht,
                      total_tva,
                      total_fodec,
                      tax_stamp_amount,
                      total_amount,
                      total_ttc,
                      is_verified_by_manager,
                      order_status,
                      created_at
                    )
                    SELECT
                      :tenant_id,
                      id,
                      :subtotal_amount,
                      :subtotal_amount,
                      :total_tva,
                      :total_fodec,
                      1.000,
                      :total_amount,
                      :total_amount,
                      true,
                      'paid',
                      :created_at
                    FROM restaurant_tables
                    WHERE tenant_id = :tenant_id AND table_number = '4'
                    """
                ),
                {
                    "tenant_id": cafe.tenant_id,
                    "subtotal_amount": subtotal,
                    "total_tva": (subtotal * Decimal("0.070")).quantize(Decimal("0.001")),
                    "total_fodec": (subtotal * Decimal("0.010")).quantize(Decimal("0.001")),
                    "total_amount": (
                        subtotal
                        + (subtotal * Decimal("0.070")).quantize(Decimal("0.001"))
                        + (subtotal * Decimal("0.010")).quantize(Decimal("0.001"))
                        + Decimal("1.000")
                    ),
                    "created_at": created_at,
                },
            )
        await session.commit()

    for period in ("daily", "weekly", "yearly"):
        response = await client.get(
            "/metrics/revenue",
            headers=_auth_headers(token),
            params={"period": period},
        )
        assert response.status_code == 200, response.text
        api_total = sum(Decimal(point["revenue"]) for point in response.json())

        async with AsyncSessionLocal() as session:
            await session.execute(
                text("SELECT set_config('app.current_tenant', :tenant_id, true)"),
                {"tenant_id": str(cafe.tenant_id)},
            )
            expected_total = await session.scalar(
                text(
                    """
                    SELECT COALESCE(SUM(total_ttc), 0)
                    FROM orders
                    WHERE tenant_id = :tenant_id AND order_status = 'paid'
                    """
                ),
                {"tenant_id": cafe.tenant_id},
            )
        assert api_total == expected_total
        assert expected_total == Decimal("142.640")

    cross_tenant_worker_response = await client.post(
        "/workers/clock-in",
        headers={"x-tenant-slug": "cafe-du-lac"},
        json={
            "worker_id": str(cafe.other_worker_id),
            "pin_code": cafe.other_worker_pin,
            "current_lat": 36.838100,
            "current_long": 10.246900,
            "connected_bssid": "aa:bb:cc:dd:ee:ff",
            "gateway_public_ip": "41.231.10.10",
        },
    )
    assert cross_tenant_worker_response.status_code == 401

    token_mismatch_response = await client.get(
        "/stock/live",
        headers=_auth_headers(token, tenant_slug="cross-tenant-cafe"),
    )
    assert token_mismatch_response.status_code == 403

    async with AsyncSessionLocal() as session:
        await session.execute(
            text("SELECT set_config('app.current_tenant', :tenant_id, true)"),
            {"tenant_id": str(cafe.tenant_id)},
        )
        leaked_rows = (
            await session.execute(
                text(
                    """
                    SELECT name
                    FROM menu_items
                    WHERE tenant_id = :other_tenant_id
                    """
                ),
                {"other_tenant_id": cafe.other_tenant_id},
            )
        ).all()
        assert leaked_rows == []
